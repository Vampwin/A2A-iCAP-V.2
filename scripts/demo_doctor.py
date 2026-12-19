#!/usr/bin/env python3
"""Check demonstration readiness without account access, downloads or installation."""
from __future__ import annotations

import argparse
import hashlib
import importlib
import importlib.metadata
import json
from pathlib import Path
import platform
import re
import sys

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))


def sha256(path):
    digest = hashlib.sha256()
    with Path(path).open("rb") as handle:
        for block in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(block)
    return digest.hexdigest()


def checked_path(relative):
    path = (ROOT / relative).resolve()
    if not path.is_relative_to(ROOT.resolve()):
        raise ValueError("Manifest path escapes the project directory.")
    return path


def run_checks(require_docking=False):
    findings = []
    def report(level, name, detail):
        findings.append({"level": level, "check": name, "detail": str(detail)})
    report("OK" if sys.version_info[:2] == (3, 12) else "WARN", "Python",
           f"{platform.python_version()} at {sys.executable}; tested with CPython 3.12.16")
    if sys.version_info < (3, 11):
        report("ERROR", "Python compatibility", "Use Python 3.12. The pinned numerical stack requires Python >=3.11.")
    import_names = {"scikit-learn": "sklearn", "Pillow": "PIL"}
    core_ok = True
    for line in (ROOT / "requirements-demo.txt").read_text().splitlines():
        match = re.fullmatch(r"([A-Za-z0-9_.-]+)==([^\s#]+)", line.strip())
        if not match:
            continue
        name, expected = match.groups()
        try:
            actual = importlib.metadata.version(name)
            if actual != expected:
                core_ok = False
                report("ERROR", f"Dependency {name}", f"Installed {actual}, expected {expected}. Install requirements-demo.txt in the chosen environment.")
                continue
            importlib.import_module(import_names.get(name, name.replace("-", "_")))
            report("OK", f"Dependency {name}", actual)
        except (ImportError, importlib.metadata.PackageNotFoundError, OSError) as exc:
            core_ok = False
            report("ERROR", f"Dependency {name}", f"Cannot import pinned runtime: {exc}")
    artifact_ok = True
    try:
        checksums = json.loads((ROOT / "models/demo_artifact_checksums.json").read_text())["sha256"]
        required_artifacts = {"models/final_model.pkl", "models/feature_names.pkl", "models/ad_reference.json", "models/threshold.json"}
        if set(checksums) != required_artifacts:
            raise ValueError("Artifact checksum inventory is incomplete or unexpected.")
        for relative, expected in checksums.items():
            if sha256(checked_path(relative)) != expected:
                raise ValueError(f"Artifact checksum mismatch: {relative}. Restore the trusted bundled file.")
        report("OK", "Trusted artifact checksums", f"{len(checksums)} bundled artifacts match; no external pickle is loaded.")
    except (OSError, ValueError, KeyError) as exc:
        artifact_ok = False
        report("ERROR", "Trusted artifact checksums", exc)
    replay_ok = True
    try:
        manifest = json.loads((ROOT / "data/demo_vina_manifest.json").read_text())
        if sha256(ROOT / "data/demo_vina_evidence.csv") != manifest["csv_sha256"]:
            raise ValueError("Recorded docking CSV checksum mismatch.")
        if not manifest.get("file_sha256") or len(manifest.get("runs", [])) != 3:
            raise ValueError("Recorded demonstration manifest is incomplete.")
        for relative, expected in manifest["file_sha256"].items():
            if sha256(checked_path(relative)) != expected:
                raise ValueError(f"Recorded artifact checksum mismatch: {relative}")
        for run in manifest["runs"]:
            receptor_path = checked_path(run["config"]["receptor_pdbqt"])
            if sha256(receptor_path) != run["receptor_sha256"]:
                raise ValueError("Recorded receptor checksum differs from the bundled receptor.")
            if sha256(ROOT / "data/demo_vina_config.json") != run["config_sha256"]:
                raise ValueError("Recorded docking config checksum differs from the bundled config.")
        report("OK", "Recorded Vina evidence", f"3 runs and {len(manifest['file_sha256'])} archived files verified; playback is not a new calculation.")
    except (OSError, ValueError, KeyError) as exc:
        replay_ok = False
        report("ERROR", "Recorded Vina evidence", exc)
    for relative in ("assets/a2a_icap_logo.png", "assets/ai_longevity_logo.jpg", "assets/vendor/3Dmol-3.0.0-min.js"):
        path = ROOT / relative
        report("OK" if path.is_file() and path.stat().st_size else "ERROR", "Local asset", relative)
    if core_ok and artifact_ok:
        try:
            import pandas as pd
            from utils.workflow import (load_model_artifacts, predict_compounds, calculate_developability,
                                        import_docking_evidence, rank_candidates, build_run_manifest)
            model = load_model_artifacts()
            if len(model["feature_names"]) != 1096 or len(model["ad_reference"]) != 72:
                raise ValueError("Unexpected feature schema; expected 1,024 path bits and 72 descriptors.")
            report("OK", "Model contract", "Binary RF, 1,096 ordered features, Active cutoff 0.50, Possible cutoff 0.40; frozen KNIME parity unverified.")
            compounds = pd.read_csv(ROOT / "data/demo_compounds.csv")
            ml = predict_compounds(compounds)
            properties = calculate_developability(compounds)
            if len(compounds) != 3 or ml["active_probability"].isna().any():
                raise ValueError("Public reference structures could not all be scored.")
            if replay_ok:
                docking = import_docking_evidence(compounds, pd.read_csv(ROOT / "data/demo_vina_evidence.csv"),
                                                  source_label="Bundled recorded reference run", method="Vina")
                ranked = rank_candidates(ml, docking, properties)
                if not docking["docking_status"].eq("Available").all() or not ranked["tier"].str.startswith("Exploratory").all():
                    raise ValueError("Recorded reference workflow is incomplete or assigned an invalid scientific tier.")
                json.dumps(build_run_manifest(compounds, ml, docking, properties, ranked), allow_nan=False)
                report("OK", "Five-stage backend", "3 valid reference structures; live RF/properties + matching Vina replay + portable evidence manifest.")
        except Exception as exc:
            report("ERROR", "Model / evidence workflow", f"{type(exc).__name__}: {exc}")
    optional_ok = True
    for name, expected in (("vina", "1.2.7"), ("meeko", "0.9.0"), ("gemmi", "0.7.5")):
        try:
            actual = importlib.metadata.version(name)
            importlib.import_module(name)
            if actual != expected:
                raise ValueError(f"Installed {actual}; tested {expected}")
            report("OK", f"Optional live docking {name}", actual)
        except (ImportError, importlib.metadata.PackageNotFoundError, OSError, ValueError) as exc:
            optional_ok = False
            report("ERROR" if require_docking else "INFO", f"Optional live docking {name}", f"{exc}; recorded replay remains available.")
    if platform.system() == "Windows":
        report("WARN", "Platform", "Windows launch/replay scripts are supplied; Windows live Vina has not been tested.")
    report("OK", "Account boundary", "Doctor never reads credentials, signs in, contacts Supabase, or downloads data.")
    return findings


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--require-docking", action="store_true", help="Treat missing optional Python Vina packages as errors.")
    parser.add_argument("--json", action="store_true", help="Print a machine-readable readiness report.")
    args = parser.parse_args(argv)
    findings = run_checks(args.require_docking)
    passed = not any(item["level"] == "ERROR" for item in findings)
    if args.json:
        print(json.dumps({"ready": passed, "project_root": str(ROOT), "checks": findings}, indent=2))
    else:
        for item in findings:
            print(f"[{item['level']}] {item['check']}: {item['detail']}")
        print("\nDemo ready." if passed else "\nDemo not ready. Resolve the ERROR items above before presenting.")
    return 0 if passed else 1


if __name__ == "__main__":
    raise SystemExit(main())
