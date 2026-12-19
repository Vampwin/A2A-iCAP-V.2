"""Input validation and session boundaries for the demonstration UI.

This module deliberately contains no scientific scoring. Replacing candidates
invalidates all derived evidence; editing one evidence stream invalidates its
combined report. The explicit local mode never opens an account connection.
"""
from __future__ import annotations

import hashlib
import io
import json
import math
import os
import re
from datetime import datetime, timezone
from pathlib import Path

import pandas as pd
import streamlit as st
from rdkit import Chem, rdBase
from rdkit.Chem import Descriptors, rdMolDescriptors

ROOT = Path(__file__).resolve().parents[1]
MAX_INPUT_ROWS = 5000
MAX_CSV_BYTES = 10 * 1024 * 1024
RESULT_KEYS = {
    "ml": ("ml_result_df", "ml_settings", "ml_manifest"),
    "docking": ("docking_df", "docking_manifest"),
    "developability": ("druglikeness_df", "developability_manifest"),
    "report": ("consensus_df", "run_manifest", "report_zip"),
}


def is_demo_mode() -> bool:
    """Demonstration mode is a server-side opt-in, never a URL option.

    Either the A2A_DEMO_MODE environment variable or a secret of the same name,
    so a hosted deployment can turn it on from its own secrets panel without
    depending on the host also exporting secrets as environment variables.
    """
    if os.environ.get("A2A_DEMO_MODE", "").strip() == "1":
        return True
    try:
        return str(st.secrets.get("A2A_DEMO_MODE", "")).strip() == "1"
    except Exception:
        # No secrets file configured: that is simply "not opted in".
        return False


def utc_now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def input_fingerprint(frame: pd.DataFrame) -> str:
    columns = ["compound_id", "canonical_smiles"]
    payload = frame[columns].sort_values("compound_id").to_json(orient="records")
    return hashlib.sha256(payload.encode("utf-8")).hexdigest()


def validate_compounds(raw: pd.DataFrame) -> tuple[pd.DataFrame, pd.DataFrame]:
    """Validate molecular graphs; preserve supplied stereo and public metadata.

    Invalid rows are returned separately for an explicit user decision. No
    neutralisation, fragment stripping or hidden replacement structure is used.
    """
    if raw.empty:
        raise ValueError("The candidate table is empty.")
    if len(raw) > MAX_INPUT_ROWS:
        raise ValueError(f"This interactive workspace accepts up to {MAX_INPUT_ROWS:,} rows per run.")
    if "canonical_smiles" not in raw.columns:
        raise ValueError("Choose the column containing SMILES structures.")
    frame = raw.copy().reset_index(drop=True)
    if "compound_name" not in frame:
        frame["compound_name"] = [f"Candidate {i + 1}" for i in range(len(frame))]
    provided_ids = "compound_id" in frame.columns
    if provided_ids:
        identifiers = frame["compound_id"].fillna("").astype(str).str.strip()
        if identifiers.eq("").any() or identifiers.duplicated().any():
            raise ValueError("Compound IDs must be nonempty and unique. Fix the ID column or use generated IDs.")
        if not identifiers.map(lambda value: bool(re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9_.:\-]{0,119}", value))).all():
            raise ValueError("Compound IDs must start with a letter or number and use letters, numbers, dots, underscores, colons or hyphens.")
        frame["compound_id"] = identifiers

    valid, rejected = [], []
    for index, row in frame.iterrows():
        name = "" if pd.isna(row["compound_name"]) else str(row["compound_name"]).strip()
        value = row["canonical_smiles"]
        smiles = "" if pd.isna(value) else str(value).strip()
        reason = ""
        if not name:
            reason = "Candidate name is empty."
        elif not smiles:
            reason = "SMILES is empty."
        elif len(smiles) > 10000:
            reason = "SMILES exceeds the interactive input limit."
        mol = None
        if not reason:
            with rdBase.BlockLogs():
                try:
                    mol = Chem.MolFromSmiles(smiles)
                except Exception:
                    mol = None
            if mol is None or mol.GetNumAtoms() == 0:
                reason = "RDKit could not parse a molecular structure."
        if reason:
            rejected.append({"source_row": index + 2, "compound_name": name,
                             "input_smiles": smiles, "reason": reason})
            continue
        canonical = Chem.MolToSmiles(mol, canonical=True, isomericSmiles=True)
        record = row.to_dict()
        record.update({
            "compound_id": str(row["compound_id"]) if provided_ids else
                f"CMP-{index + 1:05d}-{hashlib.sha256(canonical.encode()).hexdigest()[:8]}",
            "compound_name": name,
            "input_smiles": smiles,
            "canonical_smiles": canonical,
            "molecular_formula": rdMolDescriptors.CalcMolFormula(mol),
            "molecular_weight": round(Descriptors.MolWt(mol), 3),
            "structure_note": "Multiple fragments retained" if len(Chem.GetMolFrags(mol)) > 1 else "",
            "status": "Valid structure",
        })
        valid.append(record)
    return pd.DataFrame(valid), pd.DataFrame(rejected,
        columns=["source_row", "compound_name", "input_smiles", "reason"])


def invalidate_results(stage: str = "input", state=None) -> None:
    state = st.session_state if state is None else state
    if stage == "input":
        for key in list(state):
            if key.startswith("mpo_"):
                state.pop(key, None)
    groups = list(RESULT_KEYS) if stage == "input" else [stage, "report"]
    for group in groups:
        for key in RESULT_KEYS[group]:
            state.pop(key, None)
    for key in list(state):
        if key.startswith("candidate_"):
            state.pop(key, None)


def commit_compounds(frame: pd.DataFrame, *, source: str, rejected_count: int = 0,
                     state=None) -> None:
    if frame.empty:
        raise ValueError("At least one valid candidate is required.")
    state = st.session_state if state is None else state
    invalidate_results("input", state)
    state["compound_df"] = frame.copy().reset_index(drop=True)
    state["input_digest"] = input_fingerprint(frame)
    state["input_manifest"] = {
        "source": source, "loaded_at_utc": utc_now(),
        "valid_compounds": len(frame), "excluded_invalid_rows": rejected_count,
        "structure_sha256": state["input_digest"],
        "standardization": "RDKit parse and canonical isomeric SMILES only; fragments, charge and supplied stereo preserved",
    }


def save_result(stage: str, frame: pd.DataFrame, metadata: dict | None = None,
                state=None) -> None:
    state = st.session_state if state is None else state
    invalidate_results(stage, state)
    state[RESULT_KEYS[stage][0]] = frame.copy()
    key = {"ml": "ml_manifest", "docking": "docking_manifest",
           "developability": "developability_manifest"}.get(stage)
    if key:
        state[key] = {"created_at_utc": utc_now(), "input_sha256": state.get("input_digest"),
                      **(metadata or {})}


def docking_origin(manifest: dict | None) -> str:
    """One label for where the docking evidence came from.

    Steps 3 and 5 both print it, and separate copies had already drifted to
    different names for the same engine.
    """
    manifest = manifest or {}
    origin = manifest.get("origin", "Not supplied")
    if "recorded_run" in manifest:
        return f"{origin} · AutoDock Vina · 5IU4-derived receptor"
    if "method" in manifest:
        # "Vina" is the value stored in the evidence and the manifest; the
        # engine's full name is what every other screen prints.
        method = manifest["method"]
        return f"{origin} · {'AutoDock Vina' if method == 'Vina' else method}"
    if "runs" in manifest:
        return f"{origin} · AutoDock Vina"
    return origin


def reset_workspace(state=None) -> None:
    state = st.session_state if state is None else state
    invalidate_results("input", state)
    for key in ("compound_df", "input_digest", "input_manifest", "pending_candidates", "input_issues"):
        state.pop(key, None)


def load_demo_compounds() -> pd.DataFrame:
    frame, rejected = validate_compounds(pd.read_csv(ROOT / "data" / "demo_compounds.csv"))
    if not rejected.empty:
        raise ValueError("The bundled reference structures failed validation.")
    return frame


def is_reference_set(frame: pd.DataFrame) -> bool:
    return input_fingerprint(frame) == input_fingerprint(load_demo_compounds())


def read_csv_upload(upload) -> pd.DataFrame:
    payload = upload.getvalue()
    if len(payload) > MAX_CSV_BYTES:
        raise ValueError("CSV files must be 10 MB or smaller.")
    try:
        frame = pd.read_csv(io.BytesIO(payload), dtype=str, keep_default_na=False)
    except (pd.errors.EmptyDataError, pd.errors.ParserError, UnicodeDecodeError) as exc:
        raise ValueError("Could not read this CSV. Save it as a UTF-8 CSV with a header row.") from exc
    if frame.empty or not len(frame.columns):
        raise ValueError("The CSV contains no data rows.")
    if len(frame) > MAX_INPUT_ROWS:
        raise ValueError(f"Limit this interactive run to {MAX_INPUT_ROWS:,} rows.")
    return frame


def csv_bytes(frame: pd.DataFrame) -> bytes:
    """Prevent spreadsheet formulas in free-text fields without changing numbers."""
    def safe_cell(value):
        if not isinstance(value, str) or not value.lstrip().startswith(("=", "+", "-", "@")):
            return value
        # A supplied negative logD/pKa may still be a string after CSV input.
        # Preserve finite numeric literals so the evidence bundle round-trips.
        if re.fullmatch(r"[+-]?(?:\d+(?:\.\d*)?|\.\d+)(?:[eE][+-]?\d+)?", value.strip()):
            try:
                if math.isfinite(float(value)):
                    return value
            except ValueError:
                pass
        return "'" + value
    safe = frame.copy()
    for column in safe.select_dtypes(include=["object", "string"]).columns:
        safe[column] = safe[column].map(safe_cell)
    return safe.to_csv(index=False).encode("utf-8-sig")


def require_compounds() -> pd.DataFrame:
    if "compound_df" not in st.session_state or st.session_state["compound_df"].empty:
        st.info("Add candidate structures in Step 1 to open this part of the workflow.")
        st.page_link("pages/1_Compound_Input.py", label="Go to Step 1 · Add candidates", icon=":material/science:")
        st.stop()
    return st.session_state["compound_df"].copy()


def candidate_selector(frame: pd.DataFrame, *, key: str):
    labels = {str(row.compound_id): f"{row.compound_name} · {row.compound_id}"
              for row in frame.itertuples()}
    selected = st.selectbox("Inspect candidate", list(labels), format_func=labels.get, key=key)
    return frame.loc[frame["compound_id"].astype(str).eq(selected)].iloc[0]


def render_step_footer(step: int) -> None:
    pages = ["1_Compound_Input", "2_ML_Prediction", "3_Docking_Evidence",
             "4_Drug_Likeness", "5_Consensus_Ranking"]
    labels = ["Add candidates", "AI target screen", "Docking evidence",
              "Early developability", "Evidence report"]
    st.divider()
    left, right = st.columns(2)
    if step > 1:
        with left:
            st.page_link(f"pages/{pages[step - 2]}.py", label=f"← Step {step - 1} · {labels[step - 2]}")
    if step < 5:
        with right:
            st.page_link(f"pages/{pages[step]}.py", label=f"Step {step + 1} · {labels[step]} →")


def json_bytes(value) -> bytes:
    return json.dumps(value, indent=2, ensure_ascii=False, default=str, allow_nan=False).encode("utf-8")
