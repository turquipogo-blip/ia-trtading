#!/usr/bin/env python3
"""octodesk_paper_trader.py - charge payload zlib (fichier unique .z.b64 ou multi .p*)."""
from __future__ import annotations
import base64, sys, zlib
from pathlib import Path
_HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(_HERE))
_b64 = ""
_single = _HERE / "octodesk_paper_trader.z.b64"
if _single.is_file():
    _b64 = "".join(_single.read_text(encoding="ascii").split())
else:
    _parts = []
    for i in range(1, 50):
        p = _HERE / f"octodesk_paper_trader.p{i}"
        if not p.is_file():
            break
        _parts.append(p)
    if not _parts:
        raise SystemExit(
            "Payload manquant: octodesk_paper_trader.z.b64 ou .p1..pN\n"
            "Faites git pull dans ce dossier."
        )
    _b64 = "".join("".join(p.read_text(encoding="ascii").split()) for p in _parts)
_pad = (4 - len(_b64) % 4) % 4
if _pad:
    _b64 += "=" * _pad
try:
    _SRC = zlib.decompress(base64.b64decode(_b64)).decode("utf-8")
except Exception as exc:
    raise SystemExit(f"Payload paper_trader invalide (b64={len(_b64)}): {exc}") from exc
exec(compile(_SRC, str(Path(__file__).resolve()), "exec"), {"__name__": "__main__", "__file__": str(Path(__file__).resolve())})
