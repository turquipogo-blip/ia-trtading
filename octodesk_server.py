#!/usr/bin/env python3
"""octodesk_server.py - Serveur API local Octo Desk (lecture seule, 127.0.0.1 uniquement).

Modes autorises : research ou paper (simule). Le mode LIVE est toujours refuse.

stdlib uniquement (Python >= 3.11). Sert octo-desk.html et des endpoints GET en
lecture seule. Toute autre methode HTTP -> 405. Aucun endpoint financier.

Usage:
  python octodesk_server.py --check-safety   (alias : --check-research)
  python octodesk_server.py [--port 8787]
"""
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
        "research_verified": guard_now["research_verified"],
        "safety_verified": guard_now["safety_verified"],
        "wallet_connected": guard_now["wallet_connected"],
        "live_blocked": True,
        "financial_endpoints": 0,
        "read_only": True,
        "server_time_utc": oc.utc_now_iso(),
        "server_started_at_utc": STARTED_AT,
        "server_pid": os.getpid(),
    }


ALLOWED = oc.ALLOWED_HOST


class Handler(BaseHTTPRequestHandler):
    server_version = "OctoDeskLocal/1.0"
    sys_version = ""

    def log_message(self, fmt, *args):  # journalise dans runtime/server.log
        try:
            log(f"{self.client_address[0]} {fmt % args}")
        except Exception:
            pass

    def _send(self, code: int, body: bytes, ctype: str, extra: dict | None = None) -> None:
        self.send_response(code)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        self.send_header("X-Content-Type-Options", "nosniff")
        self.send_header("Referrer-Policy", "no-referrer")
        self.send_header(
            "Content-Security-Policy",
            "default-src 'none'; script-src 'unsafe-inline'; style-src 'unsafe-inline'; "
            "connect-src 'self'; img-src 'self' data:; base-uri 'none'; form-action 'none'",
        )
        for k, v in (extra or {}).items():
            self.send_header(k, v)
        self.end_headers()
        if self.command != "HEAD" or True:
            self.wfile.write(body)

    def _json(self, code: int, payload: dict, extra: dict | None = None) -> None:
        self._send(code, json.dumps(payload, ensure_ascii=False, indent=2).encode("utf-8"),
                   "application/json; charset=utf-8", extra)

    def _method_not_allowed(self) -> None:
        self._json(405, {
            "error": "method_not_allowed",
            "detail": "Octo Desk est en lecture seule: seules les requetes GET sont acceptees.",
            "allowed": ["GET"],
        }, {"Allow": "GET"})

    do_POST = _method_not_allowed
    do_PUT = _method_not_allowed
    do_DELETE = _method_not_allowed
    do_PATCH = _method_not_allowed
    do_HEAD = _method_not_allowed
    do_OPTIONS = _method_not_allowed

    def do_GET(self) -> None:  # noqa: N802
        path = urlsplit(self.path).path
        if path in ("/", "/octo-desk.html", "/index.html"):
            try:
                body = DASHBOARD.read_bytes()
            except OSError:
                self._json(500, {"error": "dashboard_missing", "detail": "octo-desk.html introuvable"})
                return
            self._send(200, body, "text/html; charset=utf-8")
            return
        if path == "/favicon.ico":
            self._send(204, b"", "image/x-icon")
            return
        if path not in READ_ENDPOINTS:
            self._json(404, {"error": "not_found", "detail": f"Endpoint inconnu: {path}",
                             "available": list(READ_ENDPOINTS)})
            return
        try:
            self._api(path)
        except Exception as exc:
            log(f"erreur interne {path}: {type(exc).__name__}: {exc}")
            self._json(500, {"error": "internal_error", "connection_state": "ERROR",
                             "detail": f"{type(exc).__name__}: {exc}"})

    def _api(self, path: str) -> None:
        guard_now = oc.research_guard(CFG)
        if path == "/api/health":
            self._json(200 if guard_now["ok"] else 503, server_health(guard_now))
            return
        state, err = read_bridge_state()
        leverage, max_leverage = oc.current_leverage(CFG)
        lev_fields = {"leverage": leverage, "max_leverage": max_leverage}
        if path == "/api/state":
            conn, age, reason = compute_connection(state, err, guard_now)
            payload = dict(state) if isinstance(state, dict) else {}
            payload.update({
                **lev_fields,
                "connection_state": conn,
                "connection_reason": reason,
                "bridge_age_seconds": round(age, 1) if age is not None else None,
                "engagement": guard_now.get("engagement"),
                "mode_label": guard_now.get("mode_label"),
                "simulated_only": True,
                "safety_verified": guard_now["safety_verified"],
                "wallet_connected": guard_now["wallet_connected"],
                "live_blocked": True,
                "financial_endpoints": 0,
                "read_only": True,
                "paper": read_paper_state(),
                "server_time_utc": oc.utc_now_iso(),
            })
            self._json(200, payload)
            return
        if path == "/api/status":
            conn, age, reason = compute_connection(state, err, guard_now)
            self._json(200, {
                **lev_fields,
                "connection_state": conn,
                "engagement": guard_now.get("engagement"),
                "mode_label": guard_now.get("mode_label"),
                "simulated_only": True,
                "safety_verified": guard_now["safety_verified"],
                "wallet_connected": guard_now["wallet_connected"],
                "live_blocked": True,
                "financial_endpoints": 0,
                "connection_reason": reason,
                "bridge_age_seconds": round(age, 1) if age is not None else None,
                "stale_after_seconds": CFG["stale_after_seconds"],
                "poll_interval_seconds": CFG["poll_interval_seconds"],
                "server": server_health(guard_now),
                "research_guard_now": guard_now,
                "safety_guard_now": guard_now,
                "bridge": state,
                "bridge_error": err,
                "paper": read_paper_state(),
                "processes": {
                    "bridge": pid_alive(CFG["_runtime_dir"] / "bridge.pid"),
                    "server": pid_alive(CFG["_runtime_dir"] / "server.pid"),
                    "paper": pid_alive(CFG["_runtime_dir"] / "paper.pid"),
                },
            })
            return
        if path == "/api/logs":
            rt = CFG["_runtime_dir"]
            self._json(200, {
                "bridge_log": oc.tail_lines(rt / "bridge.log", 50),
                "server_log": oc.tail_lines(rt / "server.log", 50),
                "bridge_stderr": oc.tail_lines(rt / "bridge.stderr.log", 20),
                "server_stderr": oc.tail_lines(rt / "server.stderr.log", 20),
                "paper_log": oc.tail_lines(rt / "paper.log", 50),
                "paper_stderr": oc.tail_lines(rt / "paper.stderr.log", 20),
                "server_time_utc": oc.utc_now_iso(),
            })
            return
        if path == "/api/paper":
            pst = read_paper_state()
            self._json(200, {
                **lev_fields,
                "engagement": guard_now.get("engagement"),
                "mode_label": guard_now.get("mode_label"),
                "simulated_only": True,
                "safety_verified": guard_now["safety_verified"],
                "paper": pst,
                "server_time_utc": oc.utc_now_iso(),
            })
            return
        if state is None:
            self._json(503, {"error": "bridge_state_unavailable", "detail": err, "connection_state": "ERROR"})
            return
        key = {"/api/desk": "desk", "/api/bots": "seats", "/api/skills": "skills", "/api/ledger": "ledger"}[path]
        self._json(200, {
            "updated_at_utc": state.get("updated_at_utc"),
            "sequence": state.get("sequence"),
            "research_verified": state.get("research_verified"),
            "safety_verified": state.get("safety_verified", state.get("research_verified")),
            "engagement": state.get("engagement"),
            "mode_label": state.get("mode_label"),
            key: state.get(key),
        })


class LocalServer(ThreadingHTTPServer):
    daemon_threads = True
    allow_reuse_address = os.name != "nt"  # sous Windows, evite le detournement de port


def main(argv=None) -> int:
    global CFG
    ap = argparse.ArgumentParser(description="Serveur API local Octo Desk (127.0.0.1, lecture seule)")
    ap.add_argument("--check-safety", action="store_true")
    ap.add_argument("--check-research", action="store_true", help="alias de --check-safety")
    ap.add_argument("--port", type=int, default=None, help="port local (defaut: config.json)")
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
        print(f"[server] VERIFICATION SECURITE: OK (engagement={guard['engagement']}, mode={guard['mode_label']})")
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
        log(f"bind echoue {ALLOWED}:{CFG['port']}: {exc}")
        return 4
    bound_host = httpd.server_address[0]
    if bound_host != ALLOWED:
        httpd.server_close()
        sys.stderr.write(f"[server] DEMARRAGE REFUSE: adresse liee {bound_host} != {ALLOWED}\n")
        return oc.EXIT_CONFIG

    pid_path = runtime / "server.pid"
    pid_path.write_text(str(os.getpid()), encoding="ascii")
    log(f"server demarre pid={os.getpid()} sur http://{ALLOWED}:{CFG['port']}/ (RESEARCH verifie, lecture seule)")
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
