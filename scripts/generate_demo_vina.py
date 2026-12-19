"""Regenerate the public reference docking recording with actual local Vina.

Run from the project root: python scripts/generate_demo_vina.py
Requires requirements-docking.txt. The generated scores are demonstration
evidence, not the study's qualified GNINA results or experimental activities.
"""
from __future__ import annotations

import hashlib
import importlib.metadata
import json
from pathlib import Path
import sys

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
import pandas as pd
from utils.vina_runner import run_vina_docking_for_compound


def portable(value):
    if isinstance(value, dict):
        return {key: portable(item) for key, item in value.items()}
    if isinstance(value, str) and value.startswith(str(ROOT) + "/"):
        return Path(value).relative_to(ROOT).as_posix()
    return value


def main():
    compounds = pd.read_csv(ROOT / "data/demo_compounds.csv")
    records, runs = [], []
    for compound in compounds.to_dict("records"):
        print(f"Docking {compound['compound_id']}...", flush=True)
        result = run_vina_docking_for_compound(
            compound["compound_name"], compound["canonical_smiles"],
            config_path="data/demo_vina_config.json", output_root="data/demo_vina_runs",
            compound_id=compound["compound_id"], timeout_seconds=180,
        )
        result = portable(result)
        result["evidence_kind"] = "recorded_calculation"
        result["source_url"] = compound["source_url"]
        run_dir = ROOT / Path(result["run_manifest"]).parent
        for file in ("request.json", "manifest.json"):
            path = run_dir / file
            data = result if file == "manifest.json" else portable(json.loads(path.read_text()))
            path.write_text(json.dumps(data, indent=2, allow_nan=False), encoding="utf-8")
        records.append({key: result[key] for key in (
            "compound_id", "compound_name", "canonical_smiles", "structure_sha256",
            "vina_affinity_kcal_mol", "engine_version", "receptor_sha256", "config_sha256",
            "seed", "evidence_kind", "output_pose_pdbqt", "source_url")})
        records[-1]["pose_id"] = "1"
        runs.append(result)
        print(f"  {result['vina_affinity_kcal_mol']:.3f} kcal/mol; {result['elapsed_seconds']:.2f}s", flush=True)
    csv = ROOT / "data/demo_vina_evidence.csv"
    pd.DataFrame(records).to_csv(csv, index=False)
    hashes = {}
    for run in runs:
        for field in ("ligand_sdf", "ligand_pdbqt", "output_pose_pdbqt", "vina_log", "run_manifest"):
            path = ROOT / run[field]
            hashes[run[field]] = hashlib.sha256(path.read_bytes()).hexdigest()
    manifest = {
        "schema_version": 1,
        "description": "Actual Vina calculations recorded for an offline software demonstration; never presented as a new live calculation.",
        "scope": "Three public reference structures, supplied protonation/stereochemistry, RDKit ETKDGv3 seed42 and converged MMFF94/UFF, Meeko preparation, bundled 5IU4-derived receptor/grid, Vina seed20261219/exhaustiveness4/CPU2/3poses.",
        "limitation": "Exploratory receptor/grid. The later research receptor qualification is not reproduced. No GNINA CNN score, experimental inhibition, affinity measurement or CNS exposure is established.",
        "csv_sha256": hashlib.sha256(csv.read_bytes()).hexdigest(),
        "file_sha256": hashes,
        "package_versions": {name: importlib.metadata.version(name) for name in ("rdkit", "vina", "meeko", "gemmi")},
        "runs": runs,
    }
    (ROOT / "data/demo_vina_manifest.json").write_text(json.dumps(manifest, indent=2, allow_nan=False), encoding="utf-8")
    print("Recorded evidence and manifests written.", flush=True)


if __name__ == "__main__":
    main()
