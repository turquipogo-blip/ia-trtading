#!/usr/bin/env python3
"""octodesk_server.py - charge l'implementation compressée (base64)."""
from __future__ import annotations
import base64, sys, zlib
from pathlib import Path
_HERE = Path(__file__).resolve().parent
_blob = base64.b64decode((_HERE / "octodesk_server.py.z.b64").read_text(encoding="ascii").strip())
_SRC = zlib.decompress(_blob).decode("utf-8")
sys.path.insert(0, str(_HERE))
exec(compile(_SRC, str(Path(__file__).resolve()), "exec"), {"__name__": "__main__", "__file__": str(Path(__file__).resolve())})
