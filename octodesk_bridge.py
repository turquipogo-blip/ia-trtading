#!/usr/bin/env python3
"""octodesk_bridge.py - Connecteur local PumpDesk -> Octo Desk (lecture seule).

stdlib uniquement (Python >= 3.11). Collecte periodiquement l'etat reel local de
PumpDesk et l'ecrit atomiquement dans runtime/bridge_state.json.

Mode RESEARCH strict : refuse de demarrer si le mode n'est pas RESEARCH, si une
variable d'environnement interdite (cle privee, seed, LIVE...) est definie.
Aucun wallet, aucune signature, aucune transaction, aucun appel reseau.

Usage:
  python octodesk_bridge.py --check-research   # verification seule (exit 0 / 2 / 3)
  python octodesk_bridge.py --once             # une collecte puis sortie
  python octodesk_bridge.py                    # boucle (poll_interval_seconds)
"""
from __future__ import annotations

import argparse
import json
import os
import re
import shutil
import signal
import sqlite3
import subprocess
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import octodesk_common as oc  # noqa: E402

SEAT_ORDER = ["CHIEF", "SCOUT", "RISK", "WHALE", "SNIPER", "RUG", "EXIT", "SHILL", "SIGNAL", "JOURNAL"]
FILL_TYPES = ("FillRecorded", "trade")
POSITION_OPEN_TYPES = ("PositionOpened", "position_opened")
POSITION_CLOSE_TYPES = ("PositionClosed", "position_closed")
LAMPORTS_PER_SOL = 1_000_000_000

_stop = False
_doctor_cache: dict = {"at": 0.0, "data": None}


def log(cfg: dict, msg: str) -> None:
    oc.append_log(cfg["_runtime_dir"] / "bridge.log", msg)


# ---------------------------------------------------------------- parsing
def parse_frontmatter(text: str) -> dict:
    if not text.startswith("---"):
        return {}
    end = text.find("\n---", 3)
    if end == -1:
        return {}
    block = text[3:end]
    data: dict = {}
    current_list = None
    for raw in block.splitlines():
        line = raw.rstrip()
        if not line.strip():
            continue
        m = re.match(r"^\s+-\s+(.*)$", line)
        if m and current_list is not None:
            data[current_list].append(m.group(1).strip().strip("\"'"))
            continue
        m = re.match(r"^([A-Za-z_][\w-]*):\s*(.*)$", line)
        if m:
            key, val = m.group(1), m.group(2).strip()
            if val == "":
                data[key] = []
                current_list = key
            else:
                current_list = None
                if val.lower() in ("true", "false"):
                    data[key] = val.lower() == "true"
                else:
                    data[key] = val.strip("\"'")
    return data


def collect_seats(pumpdesk: Path) -> dict:
    agents_dir = pumpdesk / "agents"
    seats = []
    if agents_dir.is_dir():
        for p in sorted(agents_dir.glob("*.md")):
            if p.name.lower() == "readme.md":
                continue
            try:
                fm = parse_frontmatter(p.read_text(encoding="utf-8-sig", errors="replace"))
            except OSError:
                continue
            name = fm.get("name") or p.stem.upper()
            seats.append({
                "name": name,
                "title": fm.get("title"),
                "description": fm.get("description"),
                "seat": fm.get("seat"),
                "skills": fm.get("skills") if isinstance(fm.get("skills"), list) else [],
                "writes_to_exchange": fm.get("writes_to_exchange"),
                "file": f"agents/{p.name}",
            })
    seats.sort(key=lambda s: (SEAT_ORDER.index(s["name"]) if s["name"] in SEAT_ORDER else 99, s["name"]))
    names = [s["name"] for s in seats]
    return {
        "count": len(seats),
        "expected": len(SEAT_ORDER),
        "missing": [n for n in SEAT_ORDER if n not in names],
        "seats": seats,
        "source": "PumpDesk/agents/*.md",
    }


def collect_skills(pumpdesk: Path) -> dict:
    skills_dir = pumpdesk / "skills"
    names = []
    if skills_dir.is_dir():
        for d in sorted(skills_dir.iterdir()):
            if d.is_dir() and (d / "SKILL.md").is_file():
                names.append(d.name)
    return {"count": len(names), "skills": names, "source": "PumpDesk/skills/*/SKILL.md"}


def _sqlite_ro_uri(path: Path) -> str:
    return path.resolve().as_uri() + "?mode=ro"


def _open_ledger_snapshot(ledger: Path):
    """Ouvre le ledger en lecture seule SANS jamais modifier le dossier source.

    - Si un WAL non vide existe (commits recents en mode paper), on copie
      ledger.sqlite + ledger.sqlite-wal dans un dossier temporaire et on lit la
      copie : les commits WAL sont visibles et la source reste intacte.
    - Sinon, ouverture mode=ro&immutable=1 (aucune creation de -shm/-wal).
    Retourne (connection, tmpdir_a_supprimer_ou_None, methode).
    """
    wal = ledger.with_name(ledger.name + "-wal")
    try:
        wal_size = wal.stat().st_size if wal.exists() else 0
    except OSError:
        wal_size = 0
    if wal_size > 0:
        import shutil
        import tempfile
        tmp = Path(tempfile.mkdtemp(prefix="octodesk-ledger-"))
        try:
            shutil.copyfile(ledger, tmp / ledger.name)
            shutil.copyfile(wal, tmp / wal.name)
            con = sqlite3.connect(str(tmp / ledger.name), timeout=5)
            con.execute("SELECT COUNT(*) FROM sqlite_master").fetchone()
            return con, tmp, "snapshot_copy_with_wal"
        except (OSError, sqlite3.Error):
            shutil.rmtree(tmp, ignore_errors=True)
            # repli : lecture immutable (peut ignorer les commits WAL)
    con = sqlite3.connect(ledger.resolve().as_uri() + "?mode=ro&immutable=1", uri=True, timeout=5)
    return con, None, ("immutable_wal_ignored" if wal_size > 0 else "immutable_no_wal")


def _payload(raw) -> dict:
    try:
        d = json.loads(raw)
        return d if isinstance(d, dict) else {}
    except (TypeError, ValueError):
        return {}


def _int(v):
    try:
        return int(v)
    except (TypeError, ValueError):
        return None


def collect_ledger(pumpdesk: Path, engagement: str | None = None) -> dict:
    ledger = pumpdesk / "var" / "ledger.sqlite"
    paper = engagement == "paper"
    tag = "SIMULÉ — PAPER" if paper else "RESEARCH"
    base = {
        "path": "PumpDesk/var/ledger.sqlite",
        "exists": ledger.is_file(),
        "read_only": True,
        "read_method": None,
        "wal_present": ledger.with_name(ledger.name + "-wal").exists(),
        "events": None,
        "trades": None,
        "fills": None,
        "positions_opened": None,
        "positions_closed": None,
        "open_positions": None,
        "wins": None,
        "losses": None,
        "breakeven": None,
        "pnl": None,
        "realized_pnl_lamports": None,
        "realized_pnl_sol": None,
        "pnl_label": "PnL simulé : N/A — aucun trade paper" if paper else "N/A — aucune donnée de trade",
        "trade_label": "Aucun trade paper simulé" if paper else "Aucun trade réel (mode RESEARCH)",
        "tag": tag,
        "recent_fills": [],
        "open_positions_list": [],
        "closed_positions": [],
        "by_type": {},
        "error": None,
    }
    if not ledger.is_file():
        base["error"] = "ledger absent (PumpDesk/var/ledger.sqlite introuvable)"
        base.update({"events": 0, "trades": 0, "fills": 0, "open_positions": 0,
                     "positions_opened": 0, "positions_closed": 0})
        return base
    tmp = None
    try:
        con, tmp, method = _open_ledger_snapshot(ledger)
        base["read_method"] = method
        try:
            tables = {r[0] for r in con.execute("SELECT name FROM sqlite_master WHERE type='table'")}
            if "events" not in tables:
                base["error"] = "table 'events' absente du ledger"
                return base
            base["events"] = con.execute("SELECT COUNT(*) FROM events").fetchone()[0]
            by_type = {t: n for t, n in con.execute("SELECT type, COUNT(*) FROM events GROUP BY type")}
            base["by_type"] = by_type
            fills = sum(by_type.get(t, 0) for t in FILL_TYPES)
            opened = sum(by_type.get(t, 0) for t in POSITION_OPEN_TYPES)
            closed = sum(by_type.get(t, 0) for t in POSITION_CLOSE_TYPES)
            base["fills"] = fills
            base["trades"] = fills
            base["positions_opened"] = opened
            base["positions_closed"] = closed
            last = con.execute("SELECT ts_utc FROM events ORDER BY seq DESC LIMIT 1").fetchone()
            base["last_event_utc"] = last[0] if last else None

            # Fills recents (reels, depuis le ledger)
            rows = con.execute(
                "SELECT seq, ts_utc, type, payload_json FROM events WHERE type IN (?, ?) ORDER BY seq DESC LIMIT 20",
                FILL_TYPES,
            ).fetchall()
            for seq, ts, typ, raw in rows:
                pl = _payload(raw)
                base["recent_fills"].append({
                    "seq": seq, "ts_utc": ts, "type": typ,
                    "side": pl.get("side"),
                    "mint": pl.get("mint"),
                    "filled_lamports": _int(pl.get("filled_lamports")),
                    "ticket_id": pl.get("ticket_id") or pl.get("decision_id"),
                    "tag": tag,
                })

            # Positions : ouvertes moins fermees, par mint, dans l'ordre du ledger
            open_by_mint: dict = {}
            closed_list = []
            realized = 0
            wins = losses = breakeven = 0
            realized_known = True
            for seq, ts, typ, raw in con.execute(
                "SELECT seq, ts_utc, type, payload_json FROM events "
                "WHERE type IN (?, ?, ?, ?) ORDER BY seq ASC",
                POSITION_OPEN_TYPES + POSITION_CLOSE_TYPES,
            ):
                pl = _payload(raw)
                mint = pl.get("mint") or f"?{seq}"
                if typ in POSITION_OPEN_TYPES:
                    open_by_mint[mint] = {
                        "mint": pl.get("mint"), "symbol": pl.get("symbol") or None,
                        "ticket_id": pl.get("ticket_id") or None,
                        "opened_ts_utc": pl.get("opened_ts_utc") or ts,
                        "cost_basis_lamports": _int(pl.get("cost_basis_lamports")),
                        "tag": tag,
                    }
                else:
                    open_by_mint.pop(mint, None)
                    rp = _int(pl.get("realized_pnl_lamports"))
                    if rp is None:
                        realized_known = False
                    else:
                        realized += rp
                        if rp > 0:
                            wins += 1
                        elif rp < 0:
                            losses += 1
                        else:
                            breakeven += 1
                    closed_list.append({
                        "mint": pl.get("mint"), "closed_ts_utc": ts,
                        "realized_pnl_lamports": rp, "reason": pl.get("reason"), "tag": tag,
                    })
            base["open_positions_list"] = list(open_by_mint.values())
            base["open_positions"] = len(open_by_mint) if (opened or closed) else 0
            base["closed_positions"] = closed_list[-20:]
            if closed > 0:
                base["wins"], base["losses"], base["breakeven"] = wins, losses, breakeven
                if realized_known:
                    base["realized_pnl_lamports"] = realized
                    base["realized_pnl_sol"] = realized / LAMPORTS_PER_SOL
                    base["pnl"] = realized / LAMPORTS_PER_SOL
                    base["pnl_unit"] = "SOL"
                    base["pnl_label"] = (
                        f"PnL simulé réalisé : {realized / LAMPORTS_PER_SOL:+.6f} SOL ({tag})" if paper
                        else f"PnL réalisé (ledger) : {realized / LAMPORTS_PER_SOL:+.6f} SOL"
                    )
                else:
                    base["pnl_label"] = "N/A — PnL réalisé absent de certaines lignes du ledger"
            else:
                base["wins"] = base["losses"] = base["breakeven"] = 0
        finally:
            con.close()
    except (sqlite3.Error, OSError) as exc:
        base["error"] = f"lecture ledger impossible: {exc}"
        return base
    finally:
        if tmp is not None:
            import shutil
            shutil.rmtree(tmp, ignore_errors=True)

    if (base["trades"] or 0) == 0 and (base["positions_opened"] or 0) == 0:
        base["trade_label"] = "Aucun trade paper simulé" if paper else "Aucun trade réel (mode RESEARCH)"
        if base["positions_closed"] in (0, None):
            base["pnl_label"] = "PnL simulé : N/A — aucun trade paper" if paper else "N/A — aucune donnée de trade"
    else:
        base["trade_label"] = (
            f"Trades paper simulés enregistrés dans le ledger local ({tag})" if paper
            else "Événements enregistrés dans le ledger local (lecture seule)"
        )
    return base


def collect_risk_limits_summary(desk_dir: Path) -> dict:
    p = desk_dir / "risk-limits.md"
    try:
        text = p.read_text(encoding="utf-8-sig", errors="replace")
    except OSError:
        return {"exists": False, "status": None, "engagement": None, "parameters": {}, "lines": []}
    params = {}
    lines = []
    for raw in text.splitlines():
        line = raw.strip()
        if line.startswith("- ") and ":" in line:
            k, v = line[2:].split(":", 1)
            params[k.strip()] = v.strip()
            lines.append(line[2:].strip())
    return {
        "exists": True,
        "status": oc.read_field(text, "Status"),
        "engagement": oc.read_field(text, "Engagement"),
        "date": oc.read_field(text, "Date"),
        "parameters": params,
        "lines": lines[:40],
        "source": "trading-desk/risk-limits.md",
    }


def _list_folder(desk_dir: Path, sub: str) -> list[dict]:
    d = desk_dir / sub
    out = []
    if d.is_dir():
        for x in sorted(d.iterdir()):
            if x.is_file() and x.name != ".gitkeep":
                try:
                    st = x.stat()
                    out.append({"name": x.name, "bytes": st.st_size})
                except OSError:
                    out.append({"name": x.name, "bytes": None})
    return out


def collect_desk(desk_dir: Path) -> dict:
    out = {}
    for fname in ("desk.md", "risk-limits.md"):
        p = desk_dir / fname
        try:
            text = p.read_text(encoding="utf-8-sig", errors="replace")
        except OSError:
            text = None
        out[fname] = {
            "exists": text is not None,
            "engagement": oc.read_field(text, "Engagement"),
            "status": oc.read_field(text, "Status"),
            "throwaway_wallet": oc.read_field(text, "Throwaway wallet"),
            "date": oc.read_field(text, "Date"),
        }
    counts = {}
    for sub in ("proposals", "briefs", "leads", "research", "journal", "incidents", "positions", "watch"):
        d = desk_dir / sub
        counts[sub] = len([x for x in d.iterdir() if x.is_file() and x.name != ".gitkeep"]) if d.is_dir() else None
    out["folders"] = counts
    out["positions_files"] = _list_folder(desk_dir, "positions")
    out["journal_files"] = _list_folder(desk_dir, "journal")
    return out


def _find_pumpgrok_cmd(pumpdesk: Path) -> tuple[list[str] | None, str]:
    uv = shutil.which("uv")
    if uv and (pumpdesk / ".venv").is_dir():
        return [uv, "run", "--no-sync", "--offline", "pumpgrok", "doctor", "--json"], "uv run pumpgrok doctor --json"
    if uv:
        return None, "PumpDesk/.venv absent: lancez INSTALL_WINDOWS.ps1 (uv sync)"
    # repli: executable du venv
    for cand in (pumpdesk / ".venv" / "Scripts" / "pumpgrok.exe", pumpdesk / ".venv" / "bin" / "pumpgrok"):
        if cand.is_file():
            return [str(cand), "doctor", "--json"], f"{cand.name} doctor --json"
    return None, "uv introuvable et PumpDesk/.venv absent"


def collect_doctor(cfg: dict) -> dict:
    if not cfg.get("enable_doctor_poll", True):
        return {"enabled": False, "status": "disabled", "detail": "enable_doctor_poll=false"}
    now = time.monotonic()
    if _doctor_cache["data"] is not None and now - _doctor_cache["at"] < 60:
        return _doctor_cache["data"]
    pumpdesk: Path = cfg["_pumpdesk_dir"]
    cmd, label = _find_pumpgrok_cmd(pumpdesk)
    result: dict = {"enabled": True, "command": label, "checked_at_utc": oc.utc_now_iso()}
    if cmd is None:
        result.update({"status": "unavailable", "detail": label, "exit_code": None})
    else:
        env = dict(os.environ)
        env["PYTHONUTF8"] = "1"
        env["UV_OFFLINE"] = "1"
        try:
            proc = subprocess.run(
                cmd, cwd=str(pumpdesk), capture_output=True, text=True, encoding="utf-8",
                errors="replace", timeout=90, env=env,
                creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
            )
            parsed = None
            try:
                parsed = json.loads(proc.stdout)
            except ValueError:
                parsed = None
            result["exit_code"] = proc.returncode
            if isinstance(parsed, list):
                result["inputs"] = [
                    {k: row.get(k) for k in ("name", "required_for_mode", "status", "source")}
                    for row in parsed if isinstance(row, dict)
                ]
                missing = [r["name"] for r in result["inputs"] if r.get("status") == "missing"]
                result["missing_required"] = missing
            elif isinstance(parsed, dict):
                result["report"] = parsed
            if proc.returncode == 0:
                result["status"] = "ok"
                result["detail"] = "doctor exit 0"
            elif parsed is not None:
                result["status"] = "blocked"
                miss = result.get("missing_required") or []
                result["detail"] = f"doctor exit {proc.returncode}" + (
                    f" (manquant: {', '.join(miss)})" if miss else "")
            else:
                result["status"] = "error"
                result["detail"] = f"doctor exit {proc.returncode}, sortie JSON absente"
                result["stderr_tail"] = [oc.sanitize_log_line(x) for x in proc.stderr.splitlines()[-5:]]
        except subprocess.TimeoutExpired:
            result.update({"status": "error", "detail": "doctor: timeout (90 s)", "exit_code": None})
        except OSError as exc:
            result.update({"status": "unavailable", "detail": f"doctor non executable: {exc}", "exit_code": None})
    _doctor_cache["at"] = now
    _doctor_cache["data"] = result
    return result


# ---------------------------------------------------------------- snapshot
def next_sequence(state_path: Path) -> int:
    try:
        prev = json.loads(state_path.read_text(encoding="utf-8"))
        return int(prev.get("sequence", 0)) + 1
    except (OSError, ValueError, TypeError, AttributeError):
        return 1



def collect_paper_state(runtime_dir: Path) -> dict | None:
    p = runtime_dir / "paper_state.json"
    if not p.is_file():
        return None
    try:
        data = json.loads(p.read_text(encoding="utf-8"))
        return data if isinstance(data, dict) else None
    except (OSError, ValueError):
        return None

def build_snapshot(cfg: dict, sequence: int) -> dict:
    guard = oc.safety_guard(cfg)
    engagement = guard.get("engagement") if guard.get("ok") else oc.normalize_engagement(cfg.get("engagement"))
    pumpdesk: Path = cfg["_pumpdesk_dir"]
    errors: list[str] = []
    if not pumpdesk.is_dir():
        errors.append(f"dossier PumpDesk introuvable: {pumpdesk}")
    snap = {
        "schema": "octodesk.bridge_state.v1",
        "updated_at_utc": oc.utc_now_iso(),
        "sequence": sequence,
        "bridge_pid": os.getpid(),
        "research_guard": guard,
        "safety_guard": guard,
        "research_verified": guard["research_verified"],
        "safety_verified": guard["safety_verified"],
        "wallet_connected": False if not guard["wallet_connected"] else True,
        "live_blocked": True,
        "simulated_only": True,
        "financial_endpoints": 0,
        "forbidden_env_detected": guard["forbidden_env_detected"],
        "engagement": engagement,
        "mode_label": oc.mode_label(engagement),
        "seats": collect_seats(pumpdesk),
        "skills": collect_skills(pumpdesk),
        "ledger": collect_ledger(pumpdesk, engagement),
        "risk_limits_summary": collect_risk_limits_summary(cfg["_desk_dir"]),
        "desk": collect_desk(cfg["_desk_dir"]),
        "doctor": collect_doctor(cfg),
        "paper": (paper_state := collect_paper_state(cfg["_runtime_dir"])),
        "quant_metrics": paper_state.get("quant_metrics") if isinstance(paper_state, dict) else None,
        "market_regime": paper_state.get("market_regime") if isinstance(paper_state, dict) else None,
        "poll_interval_seconds": cfg["poll_interval_seconds"],
        "errors": errors,
    }
    snap["leverage"], snap["max_leverage"] = oc.current_leverage(cfg)
    if snap["ledger"].get("error") and snap["ledger"].get("exists"):
        errors.append(snap["ledger"]["error"])
    return snap


def write_snapshot(cfg: dict) -> dict:
    state_path = cfg["_runtime_dir"] / "bridge_state.json"
    snap = build_snapshot(cfg, next_sequence(state_path))
    oc.atomic_write_json(state_path, snap)
    return snap


def _handle_stop(signum, frame):  # noqa: ARG001
    global _stop
    _stop = True


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description="Connecteur local PumpDesk -> Octo Desk (RESEARCH, lecture seule)")
    ap.add_argument("--once", action="store_true", help="une seule collecte puis sortie")
    ap.add_argument("--check-safety", action="store_true", help="verification de securite (research|paper, jamais live)")
    ap.add_argument("--check-research", action="store_true", help="alias retro-compatible de --check-safety")
    args = ap.parse_args(argv)

    cfg = oc.load_config_or_exit("bridge")
    guard = oc.safety_guard(cfg)
    if args.check_research or args.check_safety:
        print(json.dumps(guard, ensure_ascii=False, indent=2))
        if not guard["ok"]:
            sys.stderr.write("[bridge] VERIFICATION SECURITE: ECHEC\n")
            return oc.EXIT_SAFETY
        print(f"[bridge] VERIFICATION SECURITE: OK (engagement={guard['engagement']}, mode={guard['mode_label']}, allow_live=false, aucun wallet, aucune cle, LIVE bloque)")
        return 0
    oc.enforce_research_or_exit(cfg, "bridge")

    runtime: Path = cfg["_runtime_dir"]
    runtime.mkdir(parents=True, exist_ok=True)

    if args.once:
        snap = write_snapshot(cfg)
        log(cfg, f"once: snapshot seq={snap['sequence']} seats={snap['seats']['count']} "
                 f"skills={snap['skills']['count']} events={snap['ledger']['events']} trades={snap['ledger']['trades']}")
        print(json.dumps({
            "written": str(runtime / "bridge_state.json"),
            "sequence": snap["sequence"],
            "research_verified": snap["research_verified"],
            "safety_verified": snap["safety_verified"],
            "engagement": snap["engagement"],
            "mode_label": snap["mode_label"],
            "simulated_only": snap["simulated_only"],
            "wallet_connected": snap["wallet_connected"],
            "live_blocked": snap["live_blocked"],
            "open_positions": snap["ledger"]["open_positions"],
            "pnl": snap["ledger"]["pnl"],
            "seats": snap["seats"]["count"],
            "skills": snap["skills"]["count"],
            "ledger_events": snap["ledger"]["events"],
            "ledger_trades": snap["ledger"]["trades"],
            "doctor_status": snap["doctor"].get("status"),
        }, ensure_ascii=False, indent=2))
        return 0

    pid_path = runtime / "bridge.pid"
    pid_path.write_text(str(os.getpid()), encoding="ascii")
    signal.signal(signal.SIGINT, _handle_stop)
    signal.signal(signal.SIGTERM, _handle_stop)
    if hasattr(signal, "SIGBREAK"):
        signal.signal(signal.SIGBREAK, _handle_stop)
    log(cfg, f"bridge demarre pid={os.getpid()} interval={cfg['poll_interval_seconds']}s (RESEARCH verifie)")
    try:
        while not _stop:
            try:
                snap = write_snapshot(cfg)
                if not snap["research_verified"]:
                    log(cfg, "ALERTE: verification RESEARCH echouee pendant l'execution: "
                        + "; ".join(snap["research_guard"]["violations"]))
            except Exception as exc:  # ne jamais faire planter la boucle
                log(cfg, f"erreur collecte: {type(exc).__name__}: {exc}")
            waited = 0.0
            while not _stop and waited < cfg["poll_interval_seconds"]:
                time.sleep(0.5)
                waited += 0.5
    finally:
        log(cfg, f"bridge arrete pid={os.getpid()}")
        try:
            if pid_path.read_text(encoding="ascii").strip() == str(os.getpid()):
                pid_path.unlink()
        except OSError:
            pass
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
