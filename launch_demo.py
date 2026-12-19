#!/usr/bin/env python3
"""Start the local iCAP demonstration using a chosen, already-installed Python."""
from __future__ import annotations

import argparse
import os
from pathlib import Path
import shutil
import subprocess
import sys

ROOT = Path(__file__).resolve().parent


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__,
        epilog="No dependencies are installed automatically. See README.md for the one-time virtual-environment setup.")
    parser.add_argument("--python", default=os.environ.get("A2A_PYTHON", sys.executable),
                        help="Python executable to run (default: this interpreter, or A2A_PYTHON).")
    parser.add_argument("--port", type=int, default=8501, help="Local port, default 8501.")
    parser.add_argument("--headless", action="store_true", help="Do not ask Streamlit to open a browser.")
    parser.add_argument("--check-only", action="store_true", help="Run readiness checks, then exit without starting the web app.")
    parser.add_argument("--require-docking", action="store_true", help="Require optional live Vina dependencies during readiness checks.")
    args = parser.parse_args(argv)
    if not 1 <= args.port <= 65535:
        parser.error("--port must be from 1 to 65535")
    interpreter = shutil.which(args.python)
    if interpreter is None and Path(args.python).expanduser().is_file():
        interpreter = str(Path(args.python).expanduser().resolve())
    if interpreter is None:
        parser.error(f"Python executable not found: {args.python}. Select your environment with --python.")
    doctor = [interpreter, str(ROOT / "scripts/demo_doctor.py")]
    if args.require_docking:
        doctor.append("--require-docking")
    print(f"Checking the demonstration environment with {interpreter}", flush=True)
    result = subprocess.run(doctor, cwd=ROOT)
    if result.returncode:
        print("\nSetup is incomplete. Install requirements-demo.txt in that environment, then rerun this launcher.", file=sys.stderr)
        return result.returncode
    if args.check_only:
        return 0
    env = os.environ.copy()
    env["A2A_DEMO_MODE"] = "1"
    command = [interpreter, "-m", "streamlit", "run", str(ROOT / "app.py"),
               "--server.address", "127.0.0.1", "--server.port", str(args.port),
               "--server.headless", str(args.headless).lower(), "--browser.gatherUsageStats", "false"]
    print(f"\nStarting local demonstration at http://127.0.0.1:{args.port}", flush=True)
    print("Local demo mode is enabled for this process. Press Ctrl+C to stop.", flush=True)
    try:
        return subprocess.run(command, cwd=ROOT, env=env).returncode
    except KeyboardInterrupt:
        print("\nDemonstration stopped.")
        return 130


if __name__ == "__main__":
    raise SystemExit(main())
