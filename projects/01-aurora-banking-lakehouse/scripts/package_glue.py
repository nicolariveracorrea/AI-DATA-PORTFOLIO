#!/usr/bin/env python3
"""Build the zip uploaded as Glue's --extra-py-files."""

from __future__ import annotations

import zipfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
DESTINATION = ROOT / "dist" / "aurora-glue.zip"


def main() -> int:
    files = sorted(
        path for path in (ROOT / "aurora").rglob("*.py") if "__pycache__" not in path.parts
    )
    DESTINATION.parent.mkdir(parents=True, exist_ok=True)
    with zipfile.ZipFile(DESTINATION, "w", compression=zipfile.ZIP_DEFLATED) as archive:
        for path in files:
            archive.write(path, path.relative_to(ROOT).as_posix())
    size_kb = DESTINATION.stat().st_size / 1024
    print(f"built {DESTINATION} ({len(files)} files, {size_kb:.1f} KiB)")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
