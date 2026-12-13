"""Minimal example: invoking campusflow-prep from an external CampusFlow backend/UI process.

Uses safe subprocess argument arrays (shell=False), isolated job directories,
explicit timeout handling, and strict stdout JSON parsing.
"""

from __future__ import annotations

import json
import subprocess
import sys
from pathlib import Path
from typing import Any


def run_prepared_demo_subprocess(
    *,
    cli_executable: str,
    input_dir: Path,
    output_dir: Path,
    runs_dir: Path,
    reuse_run_id: str | None = None,
    corrections_file: Path | None = None,
    provider: str = "ollama",
    model: str = "qwen3.5:9b",
    temperature: float = 0.01,
    timeout_seconds: int = 300,
) -> tuple[int, dict[str, Any] | None, str]:
    """Invoke `campusflow-prep demo` safely via subprocess without shell interpolation."""
    cmd: list[str] = [
        cli_executable,
        "--runs-dir",
        str(runs_dir),
        "demo",
        "--input",
        str(input_dir),
        "--output",
        str(output_dir),
    ]
    if reuse_run_id:
        cmd.extend(["--reuse-run-id", reuse_run_id])
    else:
        cmd.extend(
            [
                "--provider",
                provider,
                "--model",
                model,
                "--temperature",
                str(temperature),
            ]
        )
    if corrections_file:
        cmd.extend(["--corrections", str(corrections_file)])

    proc = subprocess.run(
        cmd,
        shell=False,
        capture_output=True,
        text=True,
        timeout=timeout_seconds,
        check=False,
    )
    parsed: dict[str, Any] | None = None
    if proc.stdout.strip():
        parsed = json.loads(proc.stdout)
    return proc.returncode, parsed, proc.stderr


if __name__ == "__main__":
    cli_bin = str(Path(".venv/bin/campusflow-prep"))
    rc, payload, stderr_txt = run_prepared_demo_subprocess(
        cli_executable=cli_bin,
        input_dir=Path("data/demo/input"),
        output_dir=Path("data/demo/output"),
        runs_dir=Path("data/output/runs"),
        reuse_run_id="demo_seed42_matched_25pdf_v1",
        corrections_file=Path("data/demo/input/manual_corrections.json"),
    )
    print(f"Exit code: {rc}")
    if payload:
        print(
            json.dumps(
                {
                    "status": payload.get("status"),
                    "execution_mode": payload.get("execution_mode"),
                    "zip_path": payload.get("zip_path"),
                    "manifest_sha256": payload.get("manifest_sha256"),
                },
                indent=2,
            )
        )
    if stderr_txt:
        print("STDERR:", stderr_txt, file=sys.stderr)
    raise SystemExit(rc)
