"""Installation/readiness boundaries: no silent install or account connection."""
from pathlib import Path
from types import SimpleNamespace

import launch_demo
from scripts import demo_doctor


def test_launcher_stops_if_readiness_check_fails(monkeypatch):
    calls = []
    monkeypatch.setattr(launch_demo.shutil, "which", lambda command: "/existing/python")
    def fail_check(command, **kwargs):
        calls.append(command)
        return SimpleNamespace(returncode=1)
    monkeypatch.setattr(launch_demo.subprocess, "run", fail_check)
    assert launch_demo.main(["--python", "chosen-python"]) == 1
    assert len(calls) == 1
    assert "demo_doctor.py" in calls[0][1]
    assert not any("pip" in command for command in calls)


def test_launcher_explicitly_enables_local_mode_only_for_child(monkeypatch):
    calls = []
    monkeypatch.delenv("A2A_DEMO_MODE", raising=False)
    monkeypatch.setattr(launch_demo.shutil, "which", lambda command: "/existing/python")
    def success(command, **kwargs):
        calls.append((command, kwargs))
        return SimpleNamespace(returncode=0)
    monkeypatch.setattr(launch_demo.subprocess, "run", success)
    assert launch_demo.main(["--headless", "--port", "8601"]) == 0
    command, options = calls[-1]
    assert options["env"]["A2A_DEMO_MODE"] == "1"
    assert "A2A_DEMO_MODE" not in launch_demo.os.environ
    assert "127.0.0.1" in command and "8601" in command
    assert command[:3] == ["/existing/python", "-m", "streamlit"]


def test_bad_artifact_hash_blocks_model_loading(tmp_path, monkeypatch):
    (tmp_path / "requirements-demo.txt").write_text("")
    (tmp_path / "models").mkdir()
    paths = ["models/final_model.pkl", "models/feature_names.pkl", "models/ad_reference.json", "models/threshold.json"]
    for relative in paths:
        (tmp_path / relative).write_bytes(b"not the trusted artifact")
    import json
    (tmp_path / "models/demo_artifact_checksums.json").write_text(json.dumps({"sha256": {relative: "0" * 64 for relative in paths}}))
    monkeypatch.setattr(demo_doctor, "ROOT", tmp_path)
    from utils import workflow
    def must_not_load(*args, **kwargs):
        raise AssertionError("A modified pickle must not be loaded by readiness checks")
    monkeypatch.setattr(workflow, "load_model_artifacts", must_not_load)
    findings = demo_doctor.run_checks()
    failed = [item for item in findings if item["check"] == "Trusted artifact checksums"]
    assert len(failed) == 1
    assert failed[0]["level"] == "ERROR" and "mismatch" in failed[0]["detail"]
    assert demo_doctor.main(["--json"]) == 1
