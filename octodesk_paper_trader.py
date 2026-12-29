#!/usr/bin/env python3
"""octodesk_paper_trader.py - assemble les parties en clair (pas de base64/zlib)."""
from pathlib import Path
_HERE = Path(__file__).resolve().parent
_parts = []
for i in range(1, 20):
    p = _HERE / f"octodesk_paper_part{i}.py"
    if not p.is_file():
        break
    _parts.append(p.read_text(encoding="utf-8"))
if not _parts:
    raise SystemExit(
        "Fichiers octodesk_paper_part1.py .. manquants.\n"
        "Faites: git pull  dans ce dossier."
    )
_SRC = "\n".join(_parts)
exec(compile(_SRC, str(Path(__file__).resolve()), "exec"), {"__name__": "__main__", "__file__": str(Path(__file__).resolve())})
