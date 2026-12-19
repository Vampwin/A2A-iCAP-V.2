"""Reproducible demonstration workflow with explicit evidence provenance.

This module runs the shipped legacy RF and local screening heuristics. It does
not reproduce the frozen KNIME C6 pipeline, establish A2A antagonism, calculate
GNINA CNN evidence from Vina scores, or establish CNS exposure.
"""

from datetime import datetime, timezone
from functools import lru_cache
import hashlib
from importlib.metadata import PackageNotFoundError, version
import json
import math
from pathlib import Path

import joblib
import numpy as np
import pandas as pd
from rdkit import Chem
from rdkit.Chem import Crippen, Descriptors, Lipinski, rdMolDescriptors

from utils.activity_screening import classify_activity_signal, PROMISING_LABEL, POSSIBLE_LABEL, UNAVAILABLE_LABEL
from utils.ad_assessment import assess_applicability_domain_for_features, HIGH_COVERAGE, UNAVAILABLE_COVERAGE
from utils.ml_features import calculate_ml_features_from_smiles, validate_feature_names

ROOT = Path(__file__).resolve().parents[1]
IDENTITY = ["compound_id", "compound_name", "canonical_smiles", "structure_sha256"]
RULE_VERSION = "local-demonstration-v1"
CNS_MPO_SOURCE = "https://doi.org/10.1021/cn100008c"


def _finite(value):
    try:
        return math.isfinite(float(value))
    except (TypeError, ValueError, OverflowError):
        return False


def _missing(value):
    return value is None or (isinstance(value, str) and not value.strip()) or bool(pd.isna(value))


def _sha256(path):
    digest = hashlib.sha256()
    with Path(path).open("rb") as handle:
        for chunk in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def structure_hash(canonical_smiles):
    return hashlib.sha256(canonical_smiles.encode("utf-8")).hexdigest()


def prepare_compounds(compound_df):
    """Validate unique IDs and canonicalize without inventing protonation states.

    Invalid structures are retained with an explicit error so screening counts
    cannot conceal rejected rows. Repeated names are allowed; IDs must be unique.
    """
    if not isinstance(compound_df, pd.DataFrame):
        raise TypeError("Compounds must be a pandas DataFrame.")
    if "compound_id" not in compound_df:
        raise ValueError("Provide a stable, unique compound_id for every compound.")
    result = compound_df.copy().reset_index(drop=True)
    if result["compound_id"].map(_missing).any():
        raise ValueError("compound_id cannot be empty.")
    result["compound_id"] = result["compound_id"].astype(str).str.strip()
    if result["compound_id"].duplicated().any():
        raise ValueError("compound_id must be unique; repeated display names are allowed.")
    smiles_column = next((c for c in ("canonical_smiles", "smiles", "SMILES") if c in result), None)
    if smiles_column is None:
        raise ValueError("Provide canonical_smiles or smiles for every compound.")
    if "compound_name" not in result:
        result["compound_name"] = result["compound_id"]
    result["compound_name"] = [cid if _missing(name) else str(name) for cid, name in
                               zip(result["compound_id"], result["compound_name"])]
    canonical, hashes, valid, errors = [], [], [], []
    for value in result[smiles_column]:
        mol = Chem.MolFromSmiles(value.strip()) if isinstance(value, str) and value.strip() else None
        ok = mol is not None and mol.GetNumAtoms() > 0
        smi = Chem.MolToSmiles(mol, isomericSmiles=True) if ok else ""
        canonical.append(smi)
        hashes.append(structure_hash(smi) if ok else "")
        valid.append(ok)
        errors.append("" if ok else "Invalid or empty SMILES; no result calculated.")
    result["canonical_smiles"] = canonical
    result["structure_sha256"] = hashes
    result["structure_valid"] = valid
    result["structure_error"] = errors
    return result


@lru_cache(maxsize=4)
def load_model_artifacts(artifacts_dir=None):
    """Load only the repository's trusted artifact files and validate their schema."""
    directory = Path(artifacts_dir).resolve() if artifacts_dir else ROOT / "models"
    paths = {key: directory / filename for key, filename in {
        "model": "final_model.pkl", "feature_names": "feature_names.pkl",
        "threshold": "threshold.json", "ad_reference": "ad_reference.json",
    }.items()}
    for path in paths.values():
        if not path.is_file():
            raise FileNotFoundError(f"Required model artifact not found: {path.name}")
    model = joblib.load(paths["model"])
    names = validate_feature_names(joblib.load(paths["feature_names"]))
    threshold_data = json.loads(paths["threshold"].read_text())
    threshold = float(threshold_data["active_probability_threshold"])
    possible = float(threshold_data["possible_activity_threshold"])
    classify_activity_signal(0.0, threshold, possible)  # Validates both thresholds.
    classes = list(model.classes_)
    active_class = threshold_data["active_class_label"]
    if active_class not in classes or len(classes) != 2:
        raise ValueError("Model classes do not match the configured binary active label.")
    if int(model.n_features_in_) != len(names):
        raise ValueError("Model width and stored feature schema do not match.")
    if hasattr(model, "feature_names_in_") and list(model.feature_names_in_) != names:
        raise ValueError("Model's stored feature order disagrees with feature_names.pkl.")
    ad_reference = json.loads(paths["ad_reference"].read_text())
    if not ad_reference or set(ad_reference) - set(names):
        raise ValueError("Descriptor coverage reference is empty or incompatible with the feature schema.")
    for name, stats in ad_reference.items():
        if not all(_finite(stats.get(k)) for k in ("min", "max")) or stats["min"] > stats["max"]:
            raise ValueError(f"Invalid descriptor coverage reference: {name}")
    provenance = {
        "model": type(model).__name__,
        "artifact_role": "Legacy demonstration RF; not frozen KNIME C6",
        "frozen_knime_parity_verified": False,
        "feature_count": len(names),
        "fingerprint": {"type": "RDKit path", "bits": 1024, "min_path": 1, "max_path": 7,
                        "use_hs": True, "branched_paths": True, "use_bond_order": True,
                        "num_bits_per_feature": 2, "count_simulation": False},
        "active_class_label": active_class,
        "active_cutoff": threshold,
        "possible_cutoff": possible,
        "score_interpretation": "Uncalibrated RF class score, not probability of binding or clinical efficacy",
        "descriptor_coverage": "Fraction of all required descriptors inside stored min-max ranges; no fingerprint similarity",
        "artifact_sha256": {name: _sha256(path) for name, path in paths.items()},
        "published_benchmark_reproduced": False,
    }
    return {"model": model, "feature_names": names, "threshold": threshold,
            "possible_threshold": possible, "threshold_data": threshold_data,
            "ad_reference": ad_reference, "provenance": provenance}


def predict_compounds(compound_df, active_cutoff=None, possible_cutoff=None):
    compounds = prepare_compounds(compound_df)
    artifacts = load_model_artifacts()
    active_cutoff = artifacts["threshold"] if active_cutoff is None else float(active_cutoff)
    possible_cutoff = artifacts["possible_threshold"] if possible_cutoff is None else float(possible_cutoff)
    classify_activity_signal(0.0, active_cutoff, possible_cutoff)
    X, valid = calculate_ml_features_from_smiles(compounds["canonical_smiles"], artifacts["feature_names"])
    result = compounds[IDENTITY + ["structure_valid", "structure_error"]].copy()
    scores = np.full(len(compounds), np.nan)
    if valid.any():
        model = artifacts["model"]
        model_input = X.loc[valid]
        if not hasattr(model, "feature_names_in_"):
            model_input = model_input.to_numpy()
        probabilities = np.asarray(model.predict_proba(model_input), dtype=float)
        if probabilities.shape != (int(valid.sum()), len(model.classes_)) or not np.isfinite(probabilities).all():
            raise ValueError("The model returned invalid probability values.")
        if (probabilities < 0).any() or (probabilities > 1).any() or not np.allclose(probabilities.sum(axis=1), 1.0):
            raise ValueError("The model returned values outside its binary class-score contract.")
        class_index = list(model.classes_).index(artifacts["threshold_data"]["active_class_label"])
        scores[valid.to_numpy()] = probabilities[:, class_index]
    result["active_probability"] = scores
    result["ml_prediction"] = [classify_activity_signal(score, active_cutoff, possible_cutoff) for score in scores]
    result["prediction_status"] = np.where(valid, "Calculated", "Unavailable")
    result["active_cutoff"] = active_cutoff
    result["possible_cutoff"] = possible_cutoff
    # Descriptor failures and invalid molecules must not receive a coverage label.
    X_ad = X.copy()
    X_ad.loc[~valid, :] = np.nan
    coverage = assess_applicability_domain_for_features(X_ad, artifacts["ad_reference"])
    return pd.concat([result, coverage.reset_index(drop=True)], axis=1)


def _decreasing(value, best, worst):
    return max(0.0, min(1.0, (worst - value) / (worst - best)))


def cns_mpo_components(*, logp, logd7_4, mw, tpsa, hbd, pka):
    """Wager et al. 2010 desirability curves (DOI:10.1021/cn100008c).

    logd7_4 and the most-basic pKa must be supplied, with provenance. These
    property desirabilities are not a BBB permeability probability. Substituting
    RDKit cLogP for the paper's property tool can change scores.
    """
    values = (logp, logd7_4, mw, tpsa, hbd, pka)
    if not all(_finite(x) for x in values):
        raise ValueError("CNS MPO requires all six finite properties, including logD7.4 and most-basic pKa.")
    logp, logd7_4, mw, tpsa, hbd, pka = map(float, values)
    if mw <= 0 or tpsa < 0 or hbd < 0:
        raise ValueError("CNS MPO requires positive MW and non-negative TPSA/HBD.")
    tpsa_score = min(max(0.0, min(1.0, (tpsa - 20.0) / 20.0)), _decreasing(tpsa, 90.0, 120.0))
    return {
        "logp": _decreasing(logp, 3.0, 5.0),
        "logd7_4": _decreasing(logd7_4, 2.0, 4.0),
        "mw": _decreasing(mw, 360.0, 500.0),
        "tpsa": tpsa_score,
        "hbd": _decreasing(hbd, .5, 3.5),
        "pka": _decreasing(pka, 8.0, 10.0),
    }


def calculate_developability(compound_df):
    compounds = prepare_compounds(compound_df)
    rows = []
    for _, compound in compounds.iterrows():
        row = {key: compound[key] for key in IDENTITY}
        row.update({key: np.nan for key in ("mw", "logp", "tpsa", "hbd", "hba", "rotatable_bonds",
                                             "lipinski_violations", "cns_mpo", "logd7_4", "pka")})
        row.update(lipinski_pass=None, veber_pass=None, developability_status="Unavailable",
                   cns_mpo_status="Not computed: requires supplied logD7.4 and most-basic pKa",
                   cns_mpo_source=CNS_MPO_SOURCE, property_method="RDKit descriptors",
                   cns_input_source="Not supplied")
        if compound["structure_valid"]:
            mol = Chem.MolFromSmiles(compound["canonical_smiles"])
            row.update(mw=Descriptors.MolWt(mol), logp=Crippen.MolLogP(mol), tpsa=rdMolDescriptors.CalcTPSA(mol),
                       hbd=Lipinski.NumHDonors(mol), hba=Lipinski.NumHAcceptors(mol),
                       rotatable_bonds=Lipinski.NumRotatableBonds(mol))
            if all(_finite(row[key]) for key in ("mw", "logp", "tpsa", "hbd", "hba", "rotatable_bonds")):
                violations = int(row["mw"] > 500) + int(row["logp"] > 5) + int(row["hbd"] > 5) + int(row["hba"] > 10)
                row.update(lipinski_violations=violations, lipinski_pass=violations <= 1,
                           veber_pass=row["rotatable_bonds"] <= 10 and row["tpsa"] <= 140)
                row["developability_status"] = "Pass" if row["lipinski_pass"] and row["veber_pass"] else "Review"
                sources = []
                for field in ("logd7_4", "pka"):
                    value = compound.get(field)
                    source = compound.get(field + "_source", compound.get("cns_input_source"))
                    source = "" if _missing(source) else str(source).strip()
                    if _finite(value) and not isinstance(value, (bool, np.bool_)):
                        row[field] = float(value)
                        if source.lower() not in ("", "not supplied", "nan", "none"):
                            row[field + "_source"] = source
                            sources.append(source)
                if sources:
                    row["cns_input_source"] = " | ".join(dict.fromkeys(sources))
                if len(sources) == 2:
                    components = cns_mpo_components(**{key: row[key] for key in ("logp", "logd7_4", "mw", "tpsa", "hbd", "pka")})
                    row["cns_mpo"] = sum(components.values())
                    row["cns_mpo_status"] = "Calculated from supplied properties; not BBB evidence"
                    row.update({f"cns_component_{key}": value for key, value in components.items()})
                elif any(not _missing(compound.get(k)) for k in ("logd7_4", "pka")):
                    row["cns_mpo_status"] = "Not computed: supply finite logD7.4 and most-basic pKa with sources"
        else:
            row["cns_mpo_status"] = "Not computed: invalid structure"
        rows.append(row)
    if not rows:
        return pd.DataFrame(columns=IDENTITY + ["mw", "logp", "tpsa", "hbd", "hba", "rotatable_bonds", "lipinski_violations", "lipinski_pass", "veber_pass", "developability_status", "cns_mpo", "cns_mpo_status"])
    return pd.DataFrame(rows)


def unavailable_docking(compound_df):
    result = prepare_compounds(compound_df)[IDENTITY].copy()
    result["docking_method"] = "Not supplied"
    result["docking_status"] = "Missing"
    result["docking_gate_pass"] = None
    for field in ("cnn_score", "cnn_affinity", "vina_affinity_kcal_mol"):
        result[field] = np.nan
    result["docking_source"] = "Not supplied"
    result["docking_note"] = "No docking evidence; candidate cannot receive an evidence tier."
    result["docking_pose_id"] = ""
    result["docking_poses_supplied"] = 0
    return result


def _numeric_cell(row, names, *, required=False, bounded=None):
    present = [name for name in names if name in row.index and not _missing(row[name])]
    if not present:
        return np.nan
    values = [float(row[name]) if _finite(row[name]) else np.nan for name in present]
    if not all(math.isfinite(value) for value in values):
        raise ValueError(f"Non-finite/non-numeric {present[0]} for compound {row['compound_id']}.")
    if not all(math.isclose(values[0], value, abs_tol=1e-9) for value in values):
        raise ValueError(f"Conflicting aliases {present} for compound {row['compound_id']}.")
    value = values[0]
    if bounded is not None and not bounded[0] <= value <= bounded[1]:
        raise ValueError(f"{present[0]} must be between {bounded[0]} and {bounded[1]}.")
    return value


def import_docking_evidence(compound_df, evidence_df, *, source_label, method="GNINA"):
    """Import measured docking output bound to compound ID AND molecular structure.

    Multiple poses are allowed. GNINA selects highest CNNscore then lowest
    affinity; Vina selects lowest affinity. Gate values always come from the same
    selected pose. No CNN values are synthesized for Vina. Missing values stay
    missing, while malformed values, unknown IDs and stale structures are errors.
    """
    compounds = prepare_compounds(compound_df)
    method = str(method).strip().upper()
    if method not in {"GNINA", "VINA"}:
        raise ValueError("Docking method must be GNINA or Vina.")
    method = "Vina" if method == "VINA" else method
    if not isinstance(source_label, str) or not source_label.strip():
        raise ValueError("Describe the source of the docking evidence.")
    result = unavailable_docking(compounds)
    if evidence_df is None or evidence_df.empty:
        return result
    if "compound_id" not in evidence_df:
        raise ValueError("Docking evidence must contain compound_id; names cannot identify a structure uniquely.")
    if not any(key in evidence_df for key in ("canonical_smiles", "smiles", "SMILES", "structure_sha256")):
        raise ValueError("Docking evidence must include canonical_smiles or structure_sha256 to prevent stale structure matches.")
    data = evidence_df.copy()
    if data["compound_id"].map(_missing).any():
        raise ValueError("Docking compound_id cannot be empty.")
    data["compound_id"] = data["compound_id"].astype(str).str.strip()
    reference = compounds.set_index("compound_id")
    unknown = set(data["compound_id"]) - set(reference.index)
    if unknown:
        raise ValueError("Unknown docking compound IDs: " + ", ".join(sorted(unknown)[:8]))
    rows = []
    for position, (_, evidence) in enumerate(data.iterrows(), start=1):
        cid = evidence["compound_id"]
        expected = reference.loc[cid]
        if not expected["structure_valid"]:
            raise ValueError(f"Cannot attach docking evidence to invalid compound {cid}.")
        matched = False
        for key in ("canonical_smiles", "smiles", "SMILES"):
            if key in evidence and not _missing(evidence[key]):
                mol = Chem.MolFromSmiles(str(evidence[key]))
                if mol is None or mol.GetNumAtoms() == 0 or Chem.MolToSmiles(mol, isomericSmiles=True) != expected["canonical_smiles"]:
                    raise ValueError(f"Docking structure does not match current compound {cid}; rerun or correct the input.")
                matched = True
        if "structure_sha256" in evidence and not _missing(evidence["structure_sha256"]):
            if str(evidence["structure_sha256"]).strip() != expected["structure_sha256"]:
                raise ValueError(f"Docking structure hash does not match current compound {cid}.")
            matched = True
        if not matched:
            raise ValueError(f"Docking evidence lacks molecular identity for compound {cid}.")
        for key in ("docking_method", "method"):
            if key in evidence and not _missing(evidence[key]) and str(evidence[key]).strip().upper() != method.upper():
                raise ValueError(f"Docking method in the file does not match selected method for {cid}.")
        affinity = _numeric_cell(evidence, ("vina_affinity_kcal_mol", "minimizedAffinity", "affinity_kcal_mol"))
        cnn_score = _numeric_cell(evidence, ("cnn_score", "CNNscore"), bounded=(0, 1)) if method == "GNINA" else np.nan
        cnn_affinity = _numeric_cell(evidence, ("cnn_affinity", "CNNaffinity")) if method == "GNINA" else np.nan
        available = _finite(affinity) and (method == "Vina" or _finite(cnn_score))
        gate = bool(affinity <= (-7.5 if method == "Vina" else -7.4) and
                    (method == "Vina" or cnn_score >= .65)) if available else None
        rows.append({"compound_id": cid, "docking_method": method,
                     "docking_status": "Available" if available else "Missing",
                     "docking_gate_pass": gate, "cnn_score": cnn_score, "cnn_affinity": cnn_affinity,
                     "vina_affinity_kcal_mol": affinity, "docking_source": source_label.strip(),
                     "docking_pose_id": str(evidence.get("pose_id", position)),
                     "docking_note": ("Exploratory Vina output; no GNINA CNN score or validated receptor claim." if method == "Vina"
                                      else "Imported GNINA output; local demonstration gate, not independent validation.") if available
                                      else "Missing required docking values; no evidence tier assigned."})
    parsed = pd.DataFrame(rows)
    sort_columns = ["compound_id", "docking_status"] + (["cnn_score"] if method == "GNINA" else []) + ["vina_affinity_kcal_mol", "docking_pose_id"]
    ascending = [True, True] + ([False] if method == "GNINA" else []) + [True, True]
    best = parsed.sort_values(sort_columns, ascending=ascending, na_position="last", kind="stable").drop_duplicates("compound_id")
    best = best.set_index("compound_id")
    counts = parsed.groupby("compound_id").size()
    result = result.set_index("compound_id")
    for cid, row in best.iterrows():
        for key, value in row.items():
            result.at[cid, key] = value
        result.at[cid, "docking_poses_supplied"] = int(counts.loc[cid])
    return result.reset_index()


def _join_stage(base, stage, stage_name):
    if stage is None or stage.empty:
        return base
    if "compound_id" not in stage or "structure_sha256" not in stage:
        raise ValueError(f"{stage_name} results require compound_id and structure_sha256.")
    other = stage.copy()
    if other["compound_id"].map(_missing).any():
        raise ValueError(f"{stage_name} results contain missing compound IDs.")
    other["compound_id"] = other["compound_id"].astype(str).str.strip()
    if other["compound_id"].duplicated().any():
        raise ValueError(f"{stage_name} results contain duplicate compound IDs.")
    expected = base.set_index("compound_id")["structure_sha256"]
    unknown = set(other["compound_id"]) - set(expected.index)
    if unknown:
        raise ValueError(f"{stage_name} contains results for compounds absent from this run.")
    for _, row in other.iterrows():
        if row["structure_sha256"] != expected.loc[row["compound_id"]]:
            raise ValueError(f"Stale {stage_name} result for compound {row['compound_id']}: molecular structure changed.")
    new_columns = [column for column in other if column not in base.columns and column not in IDENTITY]
    return base.merge(other[["compound_id"] + new_columns], on="compound_id", how="left", validate="one_to_one", sort=False)


def rank_candidates(ml_df, docking_df=None, drug_df=None):
    """Assign transparent local heuristic categories, never substitute missing data.

    GNINA Demo Tier 1: active RF score + high descriptor coverage + GNINA gate +
    property filters; Tier 2: possible/active score + GNINA gate + property
    filters; Tier 3: remaining complete evidence. Vina has a separate exploratory
    priority/review path. Ranking is within each method, not across methods.
    These rules are not the published research C6 tiers. CNS MPO is descriptive
    only, since required experimental/predicted inputs may not be supplied.
    """
    if "structure_sha256" not in ml_df:
        raise ValueError("ML results require structure_sha256 from the current prediction run.")
    base = prepare_compounds(ml_df)
    if list(base["structure_sha256"]) != list(ml_df["structure_sha256"]):
        raise ValueError("ML results do not match their molecular structures; rerun prediction.")
    base = _join_stage(base, docking_df, "docking")
    base = _join_stage(base, drug_df, "developability")
    labels, reasons, groups, priorities = [], [], [], []
    for _, row in base.iterrows():
        missing = []
        probability = row.get("active_probability")
        if not row["structure_valid"]:
            missing.append("valid molecular structure")
        if not _finite(probability) or not 0 <= float(probability) <= 1:
            missing.append("valid RF score")
        ratio = row.get("ad_inside_ratio")
        checked, required = row.get("ad_features_checked"), row.get("ad_features_required")
        complete_coverage = (_finite(ratio) and 0 <= float(ratio) <= 1 and _finite(checked) and _finite(required)
                             and float(required) > 0 and float(checked) == float(required))
        if not complete_coverage:
            missing.append("complete descriptor coverage")
        method = row.get("docking_method", "Not supplied")
        affinity, cnn = row.get("vina_affinity_kcal_mol"), row.get("cnn_score")
        docking_complete = (row.get("docking_status") == "Available" and method in {"GNINA", "Vina"}
                            and _finite(affinity) and (method == "Vina" or (_finite(cnn) and 0 <= float(cnn) <= 1)))
        if not docking_complete:
            missing.append("docking evidence")
        properties = [row.get(key) for key in ("mw", "logp", "tpsa", "hbd", "hba", "rotatable_bonds")]
        if not all(_finite(value) for value in properties):
            missing.append("developability properties")
        if missing:
            labels.append("Untiered")
            reasons.append("Missing: " + ", ".join(missing) + ". No missing evidence is treated as a pass.")
            groups.append("Pending evidence")
            priorities.append(99)
            continue
        active_cutoff = row.get("active_cutoff", .50)
        possible_cutoff = row.get("possible_cutoff", .40)
        signal = classify_activity_signal(probability, active_cutoff, possible_cutoff)
        mw, logp, tpsa, hbd, hba, rb = map(float, properties)
        violations = int(mw > 500) + int(logp > 5) + int(hbd > 5) + int(hba > 10)
        property_pass = violations <= 1 and rb <= 10 and tpsa <= 140
        high_coverage = float(ratio) >= .90
        docking_pass = float(affinity) <= (-7.5 if method == "Vina" else -7.4) and (method == "Vina" or float(cnn) >= .65)
        if method == "Vina":
            priority = signal == PROMISING_LABEL and high_coverage and docking_pass and property_pass
            labels.append("Exploratory priority" if priority else "Exploratory review")
            groups.append("Vina exploratory")
            priorities.append(1 if priority else 2)
        else:
            if signal == PROMISING_LABEL and high_coverage and docking_pass and property_pass:
                tier = 1
            elif signal in {PROMISING_LABEL, POSSIBLE_LABEL} and docking_pass and property_pass:
                tier = 2
            else:
                tier = 3
            labels.append(f"Demo Tier {tier}")
            groups.append("GNINA local demonstration")
            priorities.append(tier)
        flags = [f"RF: {signal}", f"descriptor range coverage: {float(ratio):.1%}",
                 f"{method} local gate: {'pass' if docking_pass else 'review'}",
                 f"property filters: {'pass' if property_pass else 'review'}"]
        reasons.append("; ".join(flags) + ". Local heuristic; laboratory confirmation required.")
    base["tier"] = labels
    base["tier_reason"] = reasons
    base["ranking_group"] = groups
    base["rule_version"] = RULE_VERSION
    base["_priority"] = priorities
    if "vina_affinity_kcal_mol" not in base:
        base["vina_affinity_kcal_mol"] = np.nan
    if "active_probability" not in base:
        base["active_probability"] = np.nan
    base = base.sort_values(["_priority", "ranking_group", "active_probability", "vina_affinity_kcal_mol", "compound_id"],
                            ascending=[True, True, False, True, True], na_position="last", kind="stable").reset_index(drop=True)
    base["rank"] = pd.Series(pd.NA, index=base.index, dtype="Int64")
    eligible = base["tier"] != "Untiered"
    base.loc[eligible, "rank"] = base.loc[eligible].groupby("ranking_group", sort=False).cumcount().add(1).astype("Int64")
    return base.drop(columns="_priority")


def _json_safe(value):
    if isinstance(value, dict):
        return {str(key): _json_safe(item) for key, item in value.items()}
    if isinstance(value, (list, tuple)):
        return [_json_safe(item) for item in value]
    if isinstance(value, np.generic):
        return _json_safe(value.item())
    if value is pd.NA or value is None:
        return None
    if isinstance(value, float) and not math.isfinite(value):
        return None
    if isinstance(value, Path):
        return str(value)
    return value


def build_run_manifest(compound_df, ml_df=None, docking_df=None, drug_df=None, ranked_df=None):
    """A portable JSON-safe record of inputs, artifact hashes, rules and outcomes."""
    compounds = prepare_compounds(compound_df)
    identities = compounds[IDENTITY].sort_values("compound_id").to_dict(orient="records")
    candidate_digest = hashlib.sha256(json.dumps(identities, sort_keys=True, separators=(",", ":")).encode()).hexdigest()
    packages = {}
    for package in ("rdkit", "scikit-learn", "numpy", "pandas", "streamlit"):
        try:
            packages[package] = version(package)
        except PackageNotFoundError:
            packages[package] = "Not installed"
    stages = {"ml": ml_df, "docking": docking_df, "developability": drug_df, "ranking": ranked_df}
    manifest = {
        "schema_version": 1,
        "created_at_utc": datetime.now(timezone.utc).isoformat(),
        "workflow": "iCAP demonstration",
        "rule_version": RULE_VERSION,
        "compound_set_sha256": candidate_digest,
        "counts": {"submitted": len(compounds), "valid_structures": int(compounds["structure_valid"].sum()),
                   "rf_scores_calculated": int(ml_df["active_probability"].notna().sum()) if ml_df is not None and "active_probability" in ml_df else 0,
                   "docking_available": int(docking_df["docking_status"].eq("Available").sum()) if docking_df is not None and "docking_status" in docking_df else 0,
                   "tiered_or_exploratory": int(ranked_df["tier"].ne("Untiered").sum()) if ranked_df is not None and "tier" in ranked_df else 0},
        "model_provenance": load_model_artifacts()["provenance"],
        "software_versions": packages,
        "structure_handling": "RDKit isomeric canonical SMILES. No salt stripping, pH/protonation enumeration or stereochemical completion.",
        "rules": {
            "descriptor_coverage": "All supplied reference descriptors required; high >=90%, partial >=75%, low <75% in min-max ranges.",
            "gnina_local_gate": "Same pose: CNNscore >=0.65 and minimizedAffinity <=-7.4 kcal/mol.",
            "vina_exploratory_gate": "Vina affinity <=-7.5 kcal/mol; no CNN evidence, no validated receptor claim.",
            "property_filter": "Lipinski <=1 violation (MW<=500,cLogP<=5,HBD<=5,HBA<=10), plus RB<=10 and TPSA<=140.",
            "gnina_demo_tiers": "1:active+high coverage+docking+properties; 2:possible/active+docking+properties; 3:other complete evidence.",
            "vina_priority": "Active+high coverage+Vina gate+properties; remaining complete evidence receives exploratory review.",
            "missing_evidence": "Untiered; no imputation or compensating weighted points.",
            "ranking": "Within each docking method; tier then RF score descending, affinity ascending, compound ID.",
            "cns_mpo": "Wager 2010 curves; all six inputs required; RDKit cLogP/MW/TPSA/HBD plus supplied logD7.4/basic pKa. Descriptive, not a ranking gate or BBB probability.",
            "cns_mpo_reference": CNS_MPO_SOURCE,
        },
        "limitations": ["Legacy RF has no verified parity with the frozen KNIME research pipeline.",
                        "Published benchmark/assay metrics are historical evidence, not reproduced by this run.",
                        "Descriptor coverage does not establish structural applicability or calibrated uncertainty.",
                        "Docking and physicochemical heuristics do not establish receptor antagonism, BBB penetration, efficacy or safety."],
        "inputs": compounds.to_dict(orient="records"),
        "results": {name: frame.to_dict(orient="records") if frame is not None else [] for name, frame in stages.items()},
    }
    return _json_safe(manifest)
