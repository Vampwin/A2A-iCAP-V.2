"""Structure-matched docking imports, recorded replay, and optional local Vina."""
import hashlib
import importlib.util
import json
from pathlib import Path

import pandas as pd
import streamlit as st

from utils.demo_session import (ROOT, candidate_selector, csv_bytes, docking_origin,
    is_reference_set, read_csv_upload, render_step_footer, require_compounds, save_result)
from utils.ui_style import render_workflow_page
from utils.workflow import import_docking_evidence, unavailable_docking

render_workflow_page(3, "Docking evidence", "Match evidence by candidate ID and structure. You can leave docking missing and still export a report.")
compounds = require_compounds()

has_result = "docking_df" in st.session_state
with st.expander("Change docking evidence") if has_result else st.container():
    if has_result:
        st.caption("Saving another source replaces the current docking evidence and clears the report.")
    mode = st.radio("Evidence source", ["Recorded reference run", "Import results CSV", "Continue without docking", "Local Vina (advanced)"], key="docking_source_mode", horizontal=True)

    if mode == "Recorded reference run":
        st.write("**Recorded AutoDock Vina · 5IU4-derived receptor**  \nLoad existing scores and poses for the three reference molecules. No docking runs during replay.")
        st.caption("Exploratory evidence only. This replay supplies no GNINA CNN scores and does not reproduce the 5IU7 research protocol.")
        evidence_path = ROOT / "data" / "demo_vina_evidence.csv"
        manifest_path = ROOT / "data" / "demo_vina_manifest.json"
        matches = is_reference_set(compounds)
        available = evidence_path.exists() and manifest_path.exists()
        if not matches:
            st.info("This replay belongs to the public reference set. Import matching evidence for your own candidates, run Vina locally, or continue with the gap visible.")
        elif not available:
            st.info("No recorded run is included in this installation. Import real docking output or continue without docking.")
        if st.button("Load recorded Vina results", type="primary", disabled=not (matches and available), key="load_recorded_docking"):
            try:
                evidence = pd.read_csv(evidence_path)
                recorded_manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
                if recorded_manifest.get("csv_sha256") != hashlib.sha256(evidence_path.read_bytes()).hexdigest():
                    raise ValueError("The recorded CSV no longer matches its provenance manifest. Restore the bundled files before replaying it.")
                result = import_docking_evidence(compounds, evidence,
                    source_label="Bundled recorded reference run · AutoDock Vina", method="Vina")
                save_result("docking", result, {"origin": "Recorded calculation replay", "recorded_run": recorded_manifest,
                    "file_sha256": hashlib.sha256(evidence_path.read_bytes()).hexdigest()})
                st.rerun()
            except (ValueError, OSError, KeyError) as exc:
                st.error(f"The recorded evidence could not be loaded: {exc}")
        if available:
            with st.expander("Recorded run settings and provenance"):
                st.json(json.loads(manifest_path.read_text(encoding="utf-8")), expanded=False)

    elif mode == "Import results CSV":
        method = st.selectbox("Docking engine used for these scores", ["GNINA", "Vina"], key="docking_import_method")
        st.write("Each row must contain `compound_id` plus `canonical_smiles` or `structure_sha256`. Names alone cannot safely match structures. Supply original numeric scores from the stated method.")
        st.caption("GNINA: CNNscore and minimizedAffinity (kcal/mol); CNNaffinity is optional. Vina: vina_affinity_kcal_mol. Multiple poses are allowed; the selected pose is shown in the output.")
        template = compounds[["compound_id", "compound_name", "canonical_smiles"]].copy()
        template["CNNscore" if method == "GNINA" else "vina_affinity_kcal_mol"] = ""
        if method == "GNINA":
            template["minimizedAffinity"] = ""
            template["CNNaffinity"] = ""
        st.download_button("Download structure-matched import template", csv_bytes(template), "docking_import_template.csv", "text/csv")
        source_label = st.text_input("Evidence source / run identifier", placeholder="Example: GNINA run 2026-12-19, receptor ...", key="docking_source_label")
        upload = st.file_uploader("Docking results CSV", type=["csv"], key="docking_csv")
        if upload is not None:
            try:
                raw = read_csv_upload(upload)
                st.dataframe(raw.head(15), hide_index=True, width="stretch")
                if st.button("Validate and import docking results", type="primary"):
                    if not source_label.strip():
                        st.error("Describe the original evidence source or run identifier.")
                    else:
                        result = import_docking_evidence(compounds, raw, source_label=source_label, method=method)
                        save_result("docking", result, {"origin": "User-imported docking output", "method": method,
                            "source": source_label, "file_name": upload.name,
                            "file_sha256": hashlib.sha256(upload.getvalue()).hexdigest()})
                        st.rerun()
            except (ValueError, KeyError) as exc:
                st.error(str(exc))

    elif mode == "Continue without docking":
        st.info("You can finish the evidence report without docking. Required docking fields remain missing and those candidates stay untiered.")
        if st.button("Record missing docking evidence", type="primary", key="skip_docking"):
            save_result("docking", unavailable_docking(compounds), {"origin": "Explicitly not supplied"})
            st.rerun()

    else:
        st.write("Run a new exploratory AutoDock Vina calculation on this machine. Runtime varies with molecular size and the available CPU; the recorded example is the quickest presentation path.")
        st.caption("This uses the bundled receptor and a short demonstration configuration. Receptor validation and a full research docking protocol are separate prerequisites for scientific interpretation.")
        installed = all(importlib.util.find_spec(package) is not None for package in ("vina", "meeko"))
        config_path = ROOT / "data" / "demo_vina_config.json"
        if not installed or not config_path.exists():
            st.info("Local docking dependencies or demonstration configuration are not installed. Use the recorded run or import results.")
        scope = st.radio("Run scope", ["Selected candidate", "All saved candidates"], horizontal=True)
        selected = candidate_selector(compounds, key="candidate_docking_local")
        if st.button("Run local Vina", type="primary", disabled=not installed or not config_path.exists(), key="run_local_vina"):
            from utils.vina_runner import run_vina_docking_for_compound
            run_set = compounds if scope == "All saved candidates" else compounds.loc[compounds["compound_id"].eq(selected["compound_id"])]
            results, failures = [], []
            progress = st.progress(0)
            for index, row in enumerate(run_set.to_dict(orient="records"), 1):
                try:
                    with st.spinner(f"Docking {row['compound_name']} ({index}/{len(run_set)})…"):
                        evidence = run_vina_docking_for_compound(row["compound_name"], row["canonical_smiles"],
                            config_path=str(config_path), output_root=str(ROOT / "outputs"),
                            compound_id=row["compound_id"], timeout_seconds=180)
                    evidence["compound_id"] = row["compound_id"]
                    evidence["canonical_smiles"] = row["canonical_smiles"]
                    results.append(evidence)
                except Exception as exc:
                    failures.append({"compound_id": row["compound_id"], "reason": str(exc)})
                progress.progress(index / len(run_set))
            if results:
                try:
                    result = import_docking_evidence(compounds, pd.DataFrame(results), method="Vina", source_label="New local AutoDock Vina calculation")
                    save_result("docking", result, {"origin": "Computed in this session", "runs": results, "failures": failures})
                    st.rerun()
                except ValueError as exc:
                    st.error(str(exc))
            if failures:
                st.warning("Some calculations failed. The saved evidence has not changed.")
                st.dataframe(pd.DataFrame(failures), hide_index=True, width="stretch")

if "docking_df" in st.session_state:
    result = st.session_state["docking_df"]
    provenance = st.session_state["docking_manifest"]
    origin = docking_origin(provenance)
    summary, advance = st.columns([3, 2], vertical_alignment="center")
    with summary:
        st.subheader("Saved docking evidence")
        st.markdown(f"**{origin}**")
    if advance.button("Continue to properties →", type="primary", width="stretch", key="continue_3"):
        st.switch_page("pages/4_Drug_Likeness.py")
    available_count = int(result["docking_status"].eq("Available").sum())
    st.write(f"**{available_count} of {len(compounds)}** with docking evidence · {len(compounds) - available_count} missing")
    if "source" in provenance:
        st.text(provenance["source"])
    if provenance.get("failures"):
        st.warning("Some local calculations failed. Their scores remain missing.")
        st.dataframe(pd.DataFrame(provenance["failures"]), hide_index=True, width="stretch")
    columns = ["compound_name", "docking_method", "docking_status", "vina_affinity_kcal_mol"]
    if result["docking_method"].eq("GNINA").any():
        columns.append("cnn_score")
    columns.append("compound_id")
    st.dataframe(result[[c for c in columns if c in result]], hide_index=True, width="stretch",
        column_config={"compound_id": "Candidate ID", "compound_name": "Candidate", "docking_method": "Method", "docking_status": "Evidence status",
                       "vina_affinity_kcal_mol": st.column_config.NumberColumn("Affinity · kcal/mol", format="%.3f"),
                       "cnn_score": st.column_config.NumberColumn("GNINA CNNscore", format="%.3f")})
    st.caption("Compare scores only within the same method and protocol. Vina does not produce a CNN score.")
    pose_runs = provenance.get("runs", provenance.get("recorded_run", {}).get("runs", []))
    if pose_runs:
        row = candidate_selector(result, key="candidate_docking_pose")
        pose_record = next((run for run in pose_runs if run.get("compound_id") == row["compound_id"]), None)
        if pose_record and pose_record.get("output_pose_pdbqt"):
            pose_path = Path(pose_record["output_pose_pdbqt"])
            pose_path = (pose_path if pose_path.is_absolute() else ROOT / pose_path).resolve()
            if pose_path.is_relative_to(ROOT) and pose_path.is_file():
                st.download_button("Download selected Vina pose file", pose_path.read_bytes(),
                    f"{row['compound_id']}_poses.pdbqt", "chemical/x-pdb", key="download_pose")
                if st.checkbox("Show interactive 3D pose", value=True, key="show_docking_pose"):
                    from utils.pose_viewer import render_docking_pose_3d
                    render_docking_pose_3d(ligand_pose_pdbqt_path=str(pose_path), height=430)
                    st.caption("First (best-ranked) Vina pose · ligand in magenta · nearby receptor residues shown. The viewer uses bundled files and works offline.")
    with st.expander("All docking output fields"):
        st.dataframe(result, hide_index=True, width="stretch")
    st.download_button("Download docking evidence CSV", csv_bytes(result), "a2a_docking_evidence.csv", "text/csv")
    render_step_footer(3)
