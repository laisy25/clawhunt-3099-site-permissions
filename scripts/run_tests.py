"""Run pytest and store the full output as evidence/tests.txt (UTF-8, LF).

    python scripts/run_tests.py

Shell redirection on Windows can silently produce UTF-16 files, which the
review tooling then cannot read; writing from Python keeps the encoding explicit.
"""

from __future__ import annotations

import subprocess
import sys
from pathlib import Path

REPO = Path(__file__).resolve().parents[1]
OUT = REPO / "evidence" / "tests.txt"


def main() -> int:
    proc = subprocess.run(
        [sys.executable, "-m", "pytest", "-v"],
        cwd=str(REPO),
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
    )
    output = (proc.stdout or "") + (proc.stderr or "")
    OUT.parent.mkdir(parents=True, exist_ok=True)
    OUT.write_text(output, encoding="utf-8", newline="\n")
    summary = ""
    for line in reversed((proc.stdout or "").splitlines()):
        if "passed" in line or "failed" in line:
            summary = line.strip()
            break
    print(summary or "no pytest summary line found")
    print(f"wrote {OUT}")
    return proc.returncode


if __name__ == "__main__":
    raise SystemExit(main())
