"""Bounded, reproducible Vina runs for exploratory software demonstrations."""
from __future__ import annotations
import hashlib
import importlib.util
import json
import math
import os
import platform
import re
import shlex
import shutil
import signal
import subprocess
import sys
import time
import uuid
from datetime import datetime, timezone
from pathlib import Path
from rdkit import Chem
from rdkit.Chem import AllChem

PROJECT_ROOT = Path(__file__).resolve().parents[1]


def file_sha256(path):
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


def _project_path(path):
    path = Path(path).expanduser()
    return path.resolve() if path.is_absolute() else (PROJECT_ROOT / path).resolve()


def windows_path_to_wsl(path):
    value = str(Path(path).resolve())
    if not re.match(r"^[A-Za-z]:[\\/]", value):
        raise ValueError("WSL requires a Windows drive path, such as C:\\project\\file.")
    return f"/mnt/{value[0].lower()}{value[2:].replace(chr(92), '/')}"


def get_shell_path(path):
    return windows_path_to_wsl(path) if platform.system() == "Windows" else str(Path(path).resolve())


def run_shell_command(command, timeout=180):
    """Compatibility helper; docking code uses argument lists, never user shell text."""
    args = ["wsl", "bash", "-lc", command] if platform.system() == "Windows" else shlex.split(command)
    completed = subprocess.run(args, capture_output=True, text=True, timeout=timeout)
    return completed.returncode, completed.stdout, completed.stderr


def run_wsl_command(command, timeout=180):
    return run_shell_command(command, timeout=timeout)


def load_vina_config(config_path="data/vina_config.json"):
    path = _project_path(config_path)
    config = json.loads(path.read_text(encoding="utf-8"))
    if not isinstance(config, dict) or not config.get("receptor_pdbqt"):
        raise ValueError("Vina configuration must specify receptor_pdbqt.")
    for axis in "xyz":
        for field in (f"center_{axis}", f"size_{axis}"):
            try:
                value = float(config[field])
            except (KeyError, TypeError, ValueError) as exc:
                raise ValueError(f"Vina configuration requires a numeric {field}.") from exc
            if not math.isfinite(value):
                raise ValueError(f"Vina configuration {field} must be finite.")
            if field.startswith("size") and not 0 < value <= 50:
                raise ValueError("Demo docking box lengths must be greater than 0 and at most 50 Å.")
            config[field] = value
    for field, default, lower, upper in (
        ("exhaustiveness", 8, 1, 128), ("num_modes", 9, 1, 100),
        ("cpu", 2, 1, 32), ("seed", 20261219, 1, 2147483647),
    ):
        value = config.get(field, default)
        if isinstance(value, bool) or not isinstance(value, (int, float)) or not math.isfinite(value) or int(value) != value or not lower <= value <= upper:
            raise ValueError(f"Vina {field} must be an integer from {lower} to {upper}.")
        config[field] = int(value)
    try:
        energy_range = float(config.get("energy_range", 3))
    except (TypeError, ValueError) as exc:
        raise ValueError("Vina energy_range must be numeric.") from exc
    if not math.isfinite(energy_range) or not 0 < energy_range <= 20:
        raise ValueError("Vina energy_range must be greater than 0 and at most 20 kcal/mol.")
    config["energy_range"] = energy_range
    receptor = Path(str(config["receptor_pdbqt"]))
    if not receptor.is_absolute():
        root_candidate = PROJECT_ROOT / receptor
        receptor = root_candidate if root_candidate.is_file() else path.parent / receptor
    if not receptor.is_file():
        raise FileNotFoundError(f"Receptor PDBQT not found: {receptor}")
    config["receptor_pdbqt"] = str(receptor.resolve())
    return config


def sanitize_filename(text):
    return re.sub(r"[^A-Za-z0-9_.-]+", "_", str(text).strip()).strip("._-")[:64] or "compound"


def _validated_molecule(smiles):
    if not isinstance(smiles, str) or not smiles.strip():
        raise ValueError("A non-empty SMILES structure is required for docking.")
    mol = Chem.MolFromSmiles(smiles.strip())
    if mol is None or mol.GetNumHeavyAtoms() == 0:
        raise ValueError("Invalid SMILES. A molecular structure could not be parsed.")
    if len(Chem.GetMolFrags(mol)) != 1:
        raise ValueError("Local docking requires one prepared molecule. Select the intended ligand/protonation state before docking.")
    if mol.GetNumHeavyAtoms() > 150:
        raise ValueError("This demonstration runner supports at most 150 heavy atoms per ligand.")
    return mol


def generate_3d_ligand_sdf(smiles, output_sdf):
    mol = Chem.AddHs(_validated_molecule(smiles))
    params = AllChem.ETKDGv3()
    params.randomSeed = 42
    if AllChem.EmbedMolecule(mol, params) != 0:
        raise ValueError("3D embedding failed; review the supplied stereochemistry and structure.")
    if AllChem.MMFFHasAllMoleculeParams(mol):
        status = AllChem.MMFFOptimizeMolecule(mol, maxIters=500)
        method = "MMFF94"
    elif AllChem.UFFHasAllMoleculeParams(mol):
        status = AllChem.UFFOptimizeMolecule(mol, maxIters=500)
        method = "UFF"
    else:
        raise ValueError("No complete MMFF94/UFF parameter set is available for this ligand.")
    if status != 0:
        raise ValueError(f"{method} ligand minimization did not converge within 500 iterations.")
    mol.SetProp("preparation", f"RDKit ETKDGv3 seed 42; {method}; supplied protonation state; no pH enumeration")
    output_sdf = Path(output_sdf)
    output_sdf.parent.mkdir(parents=True, exist_ok=True)
    with Chem.SDWriter(str(output_sdf)) as writer:
        writer.write(mol)
    return output_sdf


def _external(args, timeout=180):
    if platform.system() == "Windows":
        args = ["wsl", "--exec", *args]
    return subprocess.run(args, capture_output=True, text=True, timeout=timeout)


def convert_sdf_to_pdbqt_with_obabel(input_sdf, output_pdbqt):
    output_pdbqt = Path(output_pdbqt)
    output_pdbqt.unlink(missing_ok=True)
    result = _external(["obabel", get_shell_path(input_sdf), "-O", get_shell_path(output_pdbqt), "--partialcharge", "gasteiger"], timeout=60)
    if result.returncode or not output_pdbqt.is_file() or not output_pdbqt.stat().st_size:
        raise RuntimeError(f"Open Babel ligand conversion failed: {result.stderr[-2000:]}")
    return output_pdbqt


def parse_vina_best_affinity(vina_stdout, log_path=None):
    text = vina_stdout or ""
    if log_path is not None and Path(log_path).is_file():
        text += "\n" + Path(log_path).read_text(encoding="utf-8", errors="replace")
    number = r"(-?\d+(?:\.\d+)?(?:[eE][+-]?\d+)?)"
    match = re.search(r"^\s*1\s+" + number + r"\s", text, re.MULTILINE)
    if match is None:
        match = re.search(r"REMARK VINA RESULT:\s*" + number, text)
    if match:
        value = float(match.group(1))
        return value if math.isfinite(value) else None
    return None


def assign_docking_evidence(vina_affinity):
    try:
        value = float(vina_affinity)
    except (TypeError, ValueError):
        return "Unavailable"
    if not math.isfinite(value):
        return "Unavailable"
    return "Passes demo Vina gate" if value <= -7.5 else "Below demo Vina gate"


def local_docking_availability():
    python_ready = all(importlib.util.find_spec(name) is not None for name in ("vina", "meeko", "gemmi"))
    cli_ready = bool(shutil.which("vina") and shutil.which("obabel"))
    return {"python": python_ready, "cli": cli_ready,
            "hint": "Install requirements-docking.txt on Linux/macOS for live Vina, or load the bundled recorded demonstration on any supported platform."}


def run_vina_docking_for_compound(compound_name, smiles, config_path="data/vina_config.json", output_root="outputs", *, engine="auto", timeout_seconds=180, compound_id=None):
    """Run an isolated worker; missing evidence and timeouts are explicit errors.

    Python Vina/Meeko is preferred. CLI Vina/Open Babel remains supported,
    including explicitly requested WSL CLI on Windows. No scores are simulated.
    """
    if engine not in {"auto", "python", "cli"}:
        raise ValueError("engine must be auto, python or cli.")
    if not isinstance(timeout_seconds, (int, float)) or not math.isfinite(timeout_seconds) or not 1 <= timeout_seconds <= 1800:
        raise ValueError("timeout_seconds must be from 1 to 1800.")
    mol = _validated_molecule(smiles)
    canonical = Chem.MolToSmiles(mol, isomericSmiles=True)
    structure_hash = hashlib.sha256(canonical.encode("utf-8")).hexdigest()
    config = load_vina_config(config_path)
    availability = local_docking_availability()
    if engine == "auto":
        engine = "python" if availability["python"] else "cli"
    if engine == "python" and not availability["python"]:
        raise RuntimeError(availability["hint"])
    if engine == "cli" and platform.system() != "Windows" and not availability["cli"]:
        raise RuntimeError("Vina/Open Babel executables were not found. " + availability["hint"])
    run_id = f"{sanitize_filename(compound_id or compound_name)}_{structure_hash[:12]}_{uuid.uuid4().hex[:8]}"
    run_dir = _project_path(output_root) / run_id
    run_dir.mkdir(parents=True, exist_ok=False)
    paths = {name: str(run_dir / filename) for name, filename in {
        "ligand_sdf": "ligand.sdf", "ligand_pdbqt": "ligand.pdbqt",
        "output_pose_pdbqt": "poses.pdbqt", "vina_log": "vina.log",
        "worker_result": "worker_result.json", "run_manifest": "manifest.json",
    }.items()}
    request = {"canonical_smiles": canonical, "config": config, "engine": engine, "paths": paths}
    request_path = run_dir / "request.json"
    request_path.write_text(json.dumps(request, indent=2), encoding="utf-8")
    started = time.monotonic()
    process = subprocess.Popen([sys.executable, "-m", "utils.vina_worker", str(request_path)],
                               cwd=PROJECT_ROOT, stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                               text=True, start_new_session=os.name != "nt")
    try:
        stdout, stderr = process.communicate(timeout=timeout_seconds)
    except subprocess.TimeoutExpired as exc:
        if os.name == "nt":
            subprocess.run(["taskkill", "/PID", str(process.pid), "/T", "/F"],
                           capture_output=True, timeout=10, check=False)
        else:
            os.killpg(process.pid, signal.SIGKILL)
        process.kill()
        process.communicate()
        Path(paths["vina_log"]).write_text(f"FAILED: timeout after {timeout_seconds} seconds. No result accepted.\n", encoding="utf-8")
        Path(paths["worker_result"]).unlink(missing_ok=True)
        raise RuntimeError(f"Docking exceeded {timeout_seconds:g} seconds. No score was accepted; use the recorded demo or a longer local timeout.") from exc
    Path(paths["vina_log"]).write_text(f"Backend: {engine}\nSTDOUT:\n{stdout}\nSTDERR:\n{stderr}\n", encoding="utf-8")
    if process.returncode != 0 or not Path(paths["worker_result"]).is_file():
        raise RuntimeError(f"Local Vina run failed. See {paths['vina_log']}.\n{stderr[-1500:]}")
    result = json.loads(Path(paths["worker_result"]).read_text(encoding="utf-8"))
    affinity = result.get("vina_affinity_kcal_mol")
    pose_path = Path(paths["output_pose_pdbqt"])
    pose_text = pose_path.read_text(encoding="utf-8") if pose_path.is_file() else ""
    pose_affinity = parse_vina_best_affinity(pose_text)
    if (affinity is None or not math.isfinite(float(affinity)) or not pose_text.strip()
            or not re.search(r"^(?:ATOM  |HETATM)", pose_text, re.MULTILINE)
            or pose_affinity is None or not math.isclose(float(affinity), pose_affinity, abs_tol=0.001)):
        raise RuntimeError("Vina did not return both a finite score and a pose; no docking evidence was accepted.")
    result.update({
        "compound_id": str(compound_id or compound_name), "compound_name": str(compound_name),
        "canonical_smiles": canonical, "structure_sha256": structure_hash,
        "docking_engine": "AutoDock Vina", "docking_evidence": assign_docking_evidence(affinity),
        "seed": config["seed"], "config": config,
        "config_sha256": file_sha256(_project_path(config_path)),
        "receptor_sha256": file_sha256(config["receptor_pdbqt"]),
        "ligand_pdbqt_sha256": file_sha256(paths["ligand_pdbqt"]),
        "pose_sha256": file_sha256(paths["output_pose_pdbqt"]),
        "created_utc": datetime.now(timezone.utc).isoformat(),
        "elapsed_seconds": round(time.monotonic() - started, 3),
        "evidence_kind": "live_local_calculation", "backend": engine,
        "docking_note": "Exploratory software demonstration using the bundled 5IU4-derived receptor/grid. No GNINA CNN score, research redocking validation or experimental activity is implied.",
        **{key: value for key, value in paths.items() if key != "worker_result"},
    })
    Path(paths["run_manifest"]).write_text(json.dumps(result, indent=2, allow_nan=False), encoding="utf-8")
    return result
