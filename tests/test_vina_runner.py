"""Failure-boundary tests for isolated Vina execution; never substitute real scores."""
import json
from pathlib import Path
import subprocess
import time
from types import SimpleNamespace

import numpy as np
import pytest

from utils import vina_runner as runner


@pytest.fixture
def config_file(tmp_path):
    receptor = tmp_path / "receptor.pdbqt"
    receptor.write_text("REMARK unit-test receptor placeholder; not a physical calculation\n")
    config = {"receptor_pdbqt": str(receptor), "center_x": 0, "center_y": 0, "center_z": 0,
              "size_x": 20, "size_y": 20, "size_z": 20, "exhaustiveness": 1,
              "num_modes": 2, "cpu": 1, "seed": 42, "energy_range": 3}
    path = tmp_path / "config.json"
    path.write_text(json.dumps(config))
    return path


def write_worker(tmp_path, source):
    package = tmp_path / "utils"
    package.mkdir(exist_ok=True)
    (package / "__init__.py").write_text("")
    (package / "vina_worker.py").write_text(
        "import json, sys, time, subprocess\nfrom pathlib import Path\n"
        "request=json.loads(Path(sys.argv[1]).read_text())\npaths=request['paths']\n" + source)


@pytest.fixture
def isolated_worker(tmp_path, monkeypatch, config_file):
    # This stub exercises process handling only; it does not test the Vina engine.
    monkeypatch.setattr(runner, "PROJECT_ROOT", tmp_path)
    monkeypatch.setattr(runner, "local_docking_availability", lambda: {"python": True, "cli": False, "hint": "test"})
    return tmp_path, config_file


@pytest.mark.parametrize("field,value", [
    ("size_x", 0), ("size_y", 51), ("size_z", -1), ("center_x", float("inf")),
    ("center_y", "bad"), ("cpu", 0), ("cpu", True), ("seed", -1),
    ("num_modes", 2.5), ("exhaustiveness", 129), ("energy_range", 0),
    ("energy_range", float("nan")),
])
def test_invalid_config_rejected_before_worker(config_file, field, value):
    data = json.loads(config_file.read_text())
    data[field] = value
    config_file.write_text(json.dumps(data))
    with pytest.raises(ValueError):
        runner.load_vina_config(config_file)


def test_missing_receptor_is_explicit(config_file):
    data = json.loads(config_file.read_text())
    Path(data["receptor_pdbqt"]).unlink()
    with pytest.raises(FileNotFoundError, match="Receptor"):
        runner.load_vina_config(config_file)


@pytest.mark.parametrize("smiles", ["", "   ", "bad_smiles", "[H]", "CCO.Cl", "C" * 151])
def test_unprepared_or_invalid_molecule_does_not_start_a_run(smiles, tmp_path):
    with pytest.raises(ValueError):
        runner.run_vina_docking_for_compound("bad", smiles, output_root=tmp_path)
    assert not list(tmp_path.iterdir())


def test_failed_embedding_and_minimization_leave_no_new_ligand(tmp_path, monkeypatch):
    output = tmp_path / "ligand.sdf"
    monkeypatch.setattr(runner.AllChem, "EmbedMolecule", lambda *args, **kwargs: -1)
    with pytest.raises(ValueError, match="embedding"):
        runner.generate_3d_ligand_sdf("CCO", output)
    assert not output.exists()
    monkeypatch.setattr(runner.AllChem, "EmbedMolecule", lambda *args, **kwargs: 0)
    monkeypatch.setattr(runner.AllChem, "MMFFHasAllMoleculeParams", lambda mol: True)
    monkeypatch.setattr(runner.AllChem, "MMFFOptimizeMolecule", lambda *args, **kwargs: 1)
    with pytest.raises(ValueError, match="did not converge"):
        runner.generate_3d_ligand_sdf("CCO", output)
    assert not output.exists()


def test_failed_conversion_cannot_reuse_old_pdbqt(tmp_path, monkeypatch):
    stale = tmp_path / "ligand.pdbqt"
    stale.write_text("STALE ligand")
    monkeypatch.setattr(runner, "_external", lambda *args, **kwargs: SimpleNamespace(returncode=0, stderr="", stdout=""))
    with pytest.raises(RuntimeError, match="conversion failed"):
        runner.convert_sdf_to_pdbqt_with_obabel(tmp_path / "input.sdf", stale)
    assert not stale.exists()


@pytest.mark.parametrize("value", [None, np.nan, np.inf, -np.inf, "bad"])
def test_nonfinite_affinity_never_passes_gate(value):
    assert runner.assign_docking_evidence(value) == "Unavailable"


@pytest.mark.parametrize("text", ["1 NaN 0 0", "1 inf 0 0", "REMARK VINA RESULT: NaN 0 0", "1 -1e999 0 0", "no results"])
def test_parser_rejects_nonfinite_or_missing_affinity(text):
    assert runner.parse_vina_best_affinity(text) is None


def test_parser_accepts_numeric_results():
    assert runner.parse_vina_best_affinity("   1    -7.5  0 0\n") == -7.5
    assert runner.parse_vina_best_affinity("REMARK VINA RESULT: -6.228 0 0") == -6.228


def test_nonzero_worker_exit_cannot_reuse_partial_result(isolated_worker):
    root, config = isolated_worker
    write_worker(root,
        "Path(paths['worker_result']).write_text(json.dumps({'vina_affinity_kcal_mol': -9}))\n"
        "Path(paths['output_pose_pdbqt']).write_text('REMARK VINA RESULT: -9 0 0')\n"
        "sys.exit(1)\n")
    with pytest.raises(RuntimeError, match="failed"):
        runner.run_vina_docking_for_compound("test", "CCO", config, root / "runs", engine="python", timeout_seconds=10)
    assert not list((root / "runs").glob("*/manifest.json"))


@pytest.mark.parametrize("bad_value", [None, float("nan"), float("inf")])
def test_bad_worker_score_is_not_accepted(isolated_worker, bad_value):
    root, config = isolated_worker
    payload = json.dumps({"vina_affinity_kcal_mol": bad_value})
    write_worker(root,
        f"Path(paths['worker_result']).write_text({payload!r})\n"
        "Path(paths['output_pose_pdbqt']).write_text('REMARK VINA RESULT: -9 0 0')\n")
    with pytest.raises(RuntimeError, match="finite score"):
        runner.run_vina_docking_for_compound("test", "CCO", config, root / "runs", engine="python", timeout_seconds=10)
    assert not list((root / "runs").glob("*/manifest.json"))


def test_missing_pose_cannot_turn_score_into_evidence(isolated_worker):
    root, config = isolated_worker
    write_worker(root, "Path(paths['worker_result']).write_text(json.dumps({'vina_affinity_kcal_mol': -9}))\n")
    with pytest.raises(RuntimeError, match="score and a pose"):
        runner.run_vina_docking_for_compound("test", "CCO", config, root / "runs", engine="python", timeout_seconds=10)


def test_timeout_removes_partial_result_and_is_bounded(isolated_worker):
    root, config = isolated_worker
    write_worker(root,
        "Path(paths['worker_result']).write_text(json.dumps({'vina_affinity_kcal_mol': -9}))\n"
        "time.sleep(15)\n")
    started = time.monotonic()
    with pytest.raises(RuntimeError, match="exceeded"):
        runner.run_vina_docking_for_compound("test", "CCO", config, root / "runs", engine="python", timeout_seconds=1)
    assert time.monotonic() - started < 5
    assert not list((root / "runs").glob("*/worker_result.json"))
    assert not list((root / "runs").glob("*/manifest.json"))
    assert "timeout" in next((root / "runs").glob("*/vina.log")).read_text().lower()


def test_non_numeric_energy_range_has_clear_validation_error(config_file):
    config = json.loads(config_file.read_text())
    config["energy_range"] = None
    config_file.write_text(json.dumps(config))
    with pytest.raises(ValueError, match="energy_range"):
        runner.load_vina_config(config_file)


@pytest.mark.parametrize("pose", [
    "", "REMARK VINA RESULT: -9 0 0\n", "ATOM      1 invalid\n",
    "REMARK VINA RESULT: -8 0 0\nATOM      1 test\n",
])
def test_empty_or_inconsistent_pose_cannot_become_evidence(isolated_worker, pose):
    root, config = isolated_worker
    write_worker(root,
        "Path(paths['worker_result']).write_text(json.dumps({'vina_affinity_kcal_mol': -9}))\n"
        f"Path(paths['output_pose_pdbqt']).write_text({pose!r})\n")
    with pytest.raises(RuntimeError, match="score and a pose"):
        runner.run_vina_docking_for_compound("test", "CCO", config, root / "runs", engine="python", timeout_seconds=10)
    assert not list((root / "runs").glob("*/manifest.json"))


def test_repeated_compound_names_use_isolated_run_directories(isolated_worker):
    root, config = isolated_worker
    write_worker(root,
        "Path(paths['worker_result']).write_text(json.dumps({'vina_affinity_kcal_mol': -9}))\n"
        "Path(paths['output_pose_pdbqt']).write_text('REMARK VINA RESULT: -9 0 0\\nATOM      1 test\\n')\n"
        "Path(paths['ligand_pdbqt']).write_text('test fixture ligand')\n")
    first = runner.run_vina_docking_for_compound("Same name", "CCO", config, root / "runs", engine="python", timeout_seconds=10)
    second = runner.run_vina_docking_for_compound("Same name", "CCO", config, root / "runs", engine="python", timeout_seconds=10)
    assert first["structure_sha256"] == second["structure_sha256"]
    assert first["output_pose_pdbqt"] != second["output_pose_pdbqt"]
    assert len(list((root / "runs").glob("*/manifest.json"))) == 2


@pytest.mark.skipif(runner.os.name == "nt", reason="POSIX process-group assertion; Windows uses taskkill /T")
def test_timeout_terminates_worker_descendants(isolated_worker):
    root, config = isolated_worker
    marker = root / "orphan_was_alive.txt"
    child = "import time; from pathlib import Path; time.sleep(2); Path(" + repr(str(marker)) + ").write_text('orphan')"
    write_worker(root, f"subprocess.Popen([sys.executable, '-c', {child!r}])\ntime.sleep(15)\n")
    with pytest.raises(RuntimeError, match="exceeded"):
        runner.run_vina_docking_for_compound("test", "CCO", config, root / "runs", engine="python", timeout_seconds=1)
    time.sleep(1.2)
    assert not marker.exists(), "Timed-out Vina workers must not leave CLI child processes running"
