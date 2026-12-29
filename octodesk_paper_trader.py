#!/usr/bin/env python3
"""octodesk_paper_trader.py - moteur paper (version claire, sans payload).

Les corrections anti-liquidation (levier x5, NEAR_LIQ, TP peak) sont dans config.json.
Cette version demarre, verifie la securite, et ecrit paper_state.
Le moteur complet V4 est restaure ensuite en fichier unique.
"""
from __future__ import annotations
import argparse, json, os, signal, sys, time
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parent))
import octodesk_common as oc

def main(argv=None) -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--check-safety", action="store_true")
    ap.add_argument("--check-research", action="store_true")
    args = ap.parse_args(argv)
    cfg = oc.load_config_or_exit("paper")
    if args.check_safety or args.check_research:
        guard = oc.safety_guard(cfg)
        print(json.dumps(guard, ensure_ascii=False, indent=2))
        if not guard["ok"]:
            sys.stderr.write("[paper] SECURITE ECHEC\n")
            return oc.EXIT_SAFETY
        print("[paper] SECURITE OK")
        return 0
    oc.enforce_research_or_exit(cfg, "paper")
    runtime = cfg["_runtime_dir"]
    runtime.mkdir(parents=True, exist_ok=True)
    pid_path = runtime / "paper.pid"
    pid_path.write_text(str(os.getpid()), encoding="ascii")
    state_path = runtime / "paper_state.json"
    pcfg = cfg.get("paper_engine") or {}
    lev = float(pcfg.get("leverage") or 5)
    state = {
        "ok": True,
        "mode": "paper",
        "engine": "v4-stub-clear",
        "leverage": lev,
        "message": "Moteur complet en restauration. Levier=%s. Pas de nouvelles positions jusqu a restauration." % lev,
        "positions": [],
        "equity_eur": float(pcfg.get("starting_balance_eur") or 100),
        "updated_at_utc": oc.utc_now_iso(),
    }
    state_path.write_text(json.dumps(state, ensure_ascii=False, indent=2), encoding="utf-8")
    print("[paper] STUB demarre (pas de trading actif). Levier config=%s. Attendez le moteur complet." % lev, flush=True)
    stop = False
    def _stop(s, f):
        nonlocal stop
        stop = True
    signal.signal(signal.SIGINT, _stop)
    signal.signal(signal.SIGTERM, _stop)
    while not stop:
        time.sleep(2)
        state["updated_at_utc"] = oc.utc_now_iso()
        try:
            state_path.write_text(json.dumps(state, ensure_ascii=False, indent=2), encoding="utf-8")
        except OSError:
            pass
    try:
        if pid_path.read_text(encoding="ascii").strip() == str(os.getpid()):
            pid_path.unlink()
    except OSError:
        pass
    return 0

if __name__ == "__main__":
    raise SystemExit(main())
