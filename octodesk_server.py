#!/usr/bin/env python3
"""octodesk_server.py - Serveur API local Octo Desk (127.0.0.1 uniquement)."""
from __future__ import annotations

import argparse
import json
import os
import signal
import sys
import threading
from datetime import datetime, timezone
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import urlsplit

sys.path.insert(0, str(Path(__file__).resolve().parent))
import octodesk_common as oc  # noqa: E402

ROOT = oc.ROOT
DASHBOARD = ROOT / "octo-desk.html"

def _load_dashboard() -> bytes:
    if DASHBOARD.is_file():
        return DASHBOARD.read_bytes()
    zb = ROOT / "octo-desk.html.z.b64"
    if zb.is_file():
        import base64, zlib
        return zlib.decompress(base64.b64decode(zb.read_text(encoding="ascii").strip()))
    z = ROOT / "octo-desk.html.z"
    if z.is_file():
        import zlib
        return zlib.decompress(z.read_bytes())
    raise OSError("octo-desk.html(.z) introuvable")

READ_ENDPOINTS = ("/api/state", "/api/health", "/api/status", "/api/desk", "/api/bots", "/api/skills", "/api/ledger", "/api/logs", "/api/paper")
CFG: dict = {}
STARTED_AT = oc.utc_now_iso()

def log(msg: str) -> None:
    oc.append_log(CFG["_runtime_dir"] / "server.log", msg)

def read_bridge_state() -> tuple[dict | None, str | None]:
    p = CFG["_runtime_dir"] / "bridge_state.json"
    if not p.exists():
        return None, "bridge_state.json absent (connecteur PumpDesk non demarre ?)"
    try:
        data = json.loads(p.read_text(encoding="utf-8"))
    except (OSError, ValueError) as exc:
        return None, f"bridge_state.json illisible ou JSON invalide: {exc}"
    if not isinstance(data, dict):
        return None, "bridge_state.json: format inattendu"
    return data, None

def read_paper_state() -> dict | None:
    p = CFG["_runtime_dir"] / "paper_state.json"
    if not p.is_file():
        return None
    try:
        data = json.loads(p.read_text(encoding="utf-8"))
        return data if isinstance(data, dict) else None
    except (OSError, ValueError):
        return None

def pid_alive(pid_file: Path) -> dict:
    try:
        pid = int(pid_file.read_text(encoding="ascii").strip())
    except (OSError, ValueError):
        return {"pid": None, "pid_file": False}
    return {"pid": pid, "pid_file": True}

def compute_connection(state: dict | None, err: str | None, guard_now: dict) -> tuple[str, float | None, str]:
    if not guard_now["ok"]:
        return "ERROR", None, "Verification de securite echouee: " + "; ".join(guard_now["violations"])
    if err:
        return "ERROR", None, err
    assert state is not None
    verified = state.get("safety_verified", state.get("research_verified"))
    if verified is not True:
        viol = (state.get("safety_guard") or state.get("research_guard") or {}).get("violations") or []
        return "ERROR", None, "Le connecteur signale une violation de securite" + (": " + "; ".join(viol) if viol else "")
    if state.get("errors"):
        return "ERROR", None, "Le connecteur signale une erreur: " + "; ".join(map(str, state["errors"]))
    updated = oc.parse_utc(state.get("updated_at_utc", ""))
    if updated is None:
        return "ERROR", None, "Horodatage updated_at_utc absent ou invalide"
    age = (datetime.now(timezone.utc) - updated).total_seconds()
    if age > CFG["stale_after_seconds"]:
        return "DATA STALE", age, f"Dernier instantane du connecteur vieux de {int(age)} s (> {CFG['stale_after_seconds']} s)"
    return "CONNECTED", age, "Connecteur PumpDesk actif, donnees fraiches"

def server_health(guard_now: dict) -> dict:
    return {
        "status": "ok" if guard_now["ok"] else "error",
        "host": ALLOWED,
        "port": CFG["port"],
        "engagement": guard_now.get("engagement"),
        "mode_label": guard_now.get("mode_label"),
        "simulated_only": True,
        "research_verified": guard_now.get("research_verified", guard_now.get("ok")),
        "safety_verified": guard_now.get("safety_verified", guard_now.get("ok")),
        "wallet_connected": guard_now.get("wallet_connected", False),
        "live_blocked": True,
        "financial_endpoints": 0,
        "read_only": False,
        "paper_commands": True,
        "server_time_utc": oc.utc_now_iso(),
        "server_started_at_utc": STARTED_AT,
        "server_pid": os.getpid(),
    }

ALLOWED = oc.ALLOWED_HOST

class Handler(BaseHTTPRequestHandler):
    server_version = "OctoDeskLocal/1.2"
    sys_version = ""

    def log_message(self, fmt, *args):
        try:
            log("%s - %s" % (self.address_string(), fmt % args))
        except Exception:
            pass

    def _send(self, code: int, body: bytes, content_type: str = "application/json; charset=utf-8") -> None:
        self.send_response(code)
        self.send_header("Content-Type", content_type)
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        self.wfile.write(body)

    def _json(self, code: int, obj: dict) -> None:
        self._send(code, json.dumps(obj, ensure_ascii=False).encode("utf-8"))

    def do_GET(self):
        path = urlsplit(self.path).path
        if path in ("/", "/octo-desk.html", "/index.html"):
            try:
                data = _load_dashboard()
            except OSError as exc:
                self._json(500, {"error": str(exc)})
                return
            self._send(200, data, "text/html; charset=utf-8")
            return
        if path not in READ_ENDPOINTS and path != "/api/health":
            self._json(404, {"error": "not found", "path": path})
            return
        guard = oc.safety_guard(CFG)
        if path == "/api/health":
            self._json(200 if guard["ok"] else 503, server_health(guard))
            return
        state, err = read_bridge_state()
        conn, age, msg = compute_connection(state, err, guard)
        paper = read_paper_state()
        runtime = CFG["_runtime_dir"]
        payload = {
            "connection": conn,
            "connection_message": msg,
            "bridge_age_seconds": age,
            "safety": guard,
            "bridge": state,
            "paper": paper,
            "server": server_health(guard),
            "pids": {
                "bridge": pid_alive(runtime / "bridge.pid"),
                "server": pid_alive(runtime / "server.pid"),
                "paper": pid_alive(runtime / "paper.pid"),
            },
        }
        self._json(200, payload)

    def do_POST(self):
        path = urlsplit(self.path).path
        if path != "/api/command":
            self._json(404, {"error": "not found", "path": path})
            return
        guard = oc.safety_guard(CFG)
        if not guard["ok"]:
            self._json(403, {"error": "safety", "violations": guard.get("violations") or []})
            return
        length = int(self.headers.get("Content-Length") or 0)
        raw = self.rfile.read(length) if length else b"{}"
        try:
            body = json.loads(raw.decode("utf-8") or "{}")
        except ValueError:
            self._json(400, {"error": "invalid json"})
            return
        if not isinstance(body, dict):
            self._json(400, {"error": "body must be object"})
            return

        raw_cmd = str(body.get("cmd") or body.get("command") or "").strip().lower()
        if raw_cmd in ("sell", "close", "paper_sell"):
            cmd = "paper_sell"
        elif raw_cmd in ("flat", "flatten", "flatten_paper", "cancel"):
            cmd = "flatten_paper"
        else:
            self._json(400, {"error": "unsupported command", "got": raw_cmd, "allowed": ["paper_sell", "flatten_paper", "SELL"]})
            return

        mint = str(body.get("mint") or "").strip()
        symbol = str(body.get("symbol") or "").strip()
        if cmd == "paper_sell" and not mint:
            self._json(400, {"error": "mint_required", "detail": "paper_sell exige mint"})
            return

        entry = {
            "cmd": cmd,
            "seat": str(body.get("seat") or "USER").strip().upper()[:32] or "USER",
            "reason": str(body.get("reason") or "vente manuelle UI").strip()[:200],
            "mint": mint,
            "symbol": symbol,
            "source": "octo-desk-ui",
            "ts_utc": oc.utc_now_iso(),
        }
        runtime = CFG["_runtime_dir"]
        runtime.mkdir(parents=True, exist_ok=True)
        cmd_path = runtime / "commands.jsonl"
        with cmd_path.open("a", encoding="utf-8") as f:
            f.write(json.dumps(entry, ensure_ascii=False) + "\n")
        log(f"command enqueued {cmd} mint={mint[:12] if mint else '-'}")
        self._json(200, {"ok": True, "queued": entry})

class LocalServer(ThreadingHTTPServer):
    allow_reuse_address = True

def main(argv=None) -> int:
    global CFG
    ap = argparse.ArgumentParser(description="Octo Desk local API (paper only)")
    ap.add_argument("--check-safety", action="store_true")
    ap.add_argument("--check-research", action="store_true", help="alias de --check-safety")
    ap.add_argument("--port", type=int, default=None)
    args = ap.parse_args(argv)
    CFG = oc.load_config_or_exit("server")
    if args.port is not None:
        CFG["port"] = args.port
    if args.check_research or args.check_safety:
        guard = oc.safety_guard(CFG)
        print(json.dumps(guard, ensure_ascii=False, indent=2))
        if not guard["ok"]:
            sys.stderr.write("[server] VERIFICATION SECURITE: ECHEC\n")
            return oc.EXIT_SAFETY
        print(f"[server] VERIFICATION SECURITE: OK (engagement={guard['engagement']}, mode={guard.get('mode_label')})")
        return 0
    hv = oc.host_violation(CFG)
    if hv:
        sys.stderr.write(f"[server] DEMARRAGE REFUSE: {hv}\n")
        return oc.EXIT_CONFIG
    oc.enforce_research_or_exit(CFG, "server")
    runtime: Path = CFG["_runtime_dir"]
    runtime.mkdir(parents=True, exist_ok=True)
    try:
        httpd = LocalServer((ALLOWED, CFG["port"]), Handler)
    except OSError as exc:
        sys.stderr.write(f"[server] Impossible d'ecouter sur {ALLOWED}:{CFG['port']}: {exc}\n")
        return 4
    bound_host = httpd.server_address[0]
    if bound_host != ALLOWED:
        httpd.server_close()
        sys.stderr.write(f"[server] DEMARRAGE REFUSE: adresse liee {bound_host} != {ALLOWED}\n")
        return oc.EXIT_CONFIG
    pid_path = runtime / "server.pid"
    pid_path.write_text(str(os.getpid()), encoding="ascii")
    log(f"server demarre pid={os.getpid()} sur http://{ALLOWED}:{CFG['port']}/")
    print(f"[server] Octo Desk API locale: http://{ALLOWED}:{CFG['port']}/octo-desk.html", flush=True)

    def _stop(signum, frame):  # noqa: ARG001
        threading.Thread(target=httpd.shutdown, daemon=True).start()

    signal.signal(signal.SIGINT, _stop)
    signal.signal(signal.SIGTERM, _stop)
    if hasattr(signal, "SIGBREAK"):
        signal.signal(signal.SIGBREAK, _stop)
    try:
        httpd.serve_forever(poll_interval=0.5)
    finally:
        httpd.server_close()
        log(f"server arrete pid={os.getpid()}")
        try:
            if pid_path.read_text(encoding="ascii").strip() == str(os.getpid()):
                pid_path.unlink()
        except OSError:
            pass
    return 0

if __name__ == "__main__":
    raise SystemExit(main())
