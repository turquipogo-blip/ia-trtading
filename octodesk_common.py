"""Octo Desk - utilitaires communs (stdlib uniquement, Python >= 3.11).

Garde de securite partagee par octodesk_bridge.py et octodesk_server.py.
Modes autorises : "research" et "paper" (paper = SIMULE uniquement).
Le mode LIVE est toujours refuse. Aucune cle privee, aucun wallet, aucune signature,
aucune transaction reelle.
"""
from __future__ import annotations

import fnmatch
import json
import os
import re
import sys
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parent
CONFIG_PATH = ROOT / "config.json"
ALLOWED_HOST = "127.0.0.1"
DEFAULT_PORT = 8787

DEFAULT_CONFIG = {
    "host": "127.0.0.1",
    "port": 8787,
    "engagement": "paper",
    "allow_live": False,
    "poll_interval_seconds": 5,
    "stale_after_seconds": 30,
    "pumpdesk_dir": "./PumpDesk",
    "desk_dir": "./trading-desk",
    "runtime_dir": "./runtime",
    "enable_doctor_poll": True,
}

# Noms de variables d'environnement interdits (comparaison insensible a la casse).
FORBIDDEN_ENV_EXACT = {
    "PUMPGROK_LIVE_ENABLE",
    "SOLANA_PRIVATE_KEY",
    "WALLET_PRIVATE_KEY",
    "PUMPGROK_WALLET",
    "PUMPGROK_EXECUTION",
    "PUMPGROK_EXECUTION__MODE",
}
FORBIDDEN_ENV_PATTERNS = [
    "*PRIVATE_KEY*",
    "*PRIVATEKEY*",
    "*SEED_PHRASE*",
    "*SEEDPHRASE*",
    "*SECRET_KEY*",
    "*MNEMONIC*",
    "*KEYPAIR*",
    "PUMPGROK_WALLET__*",
    "PUMPGROK_LIVE*",
]
# Variables dont la valeur "live" indique une tentative de mode LIVE.
MODE_ENV_NAMES = ("PUMPGROK_MODE", "PUMPDESK_MODE", "OCTODESK_MODE", "ENGAGEMENT")

EXIT_SAFETY = 2
EXIT_CONFIG = 3

ALLOWED_ENGAGEMENTS = ("research", "paper")
MODE_LABELS = {"research": "RESEARCH", "paper": "PAPER (SIMULÉ)"}


def normalize_engagement(value) -> str | None:
    if not isinstance(value, str):
        return None
    v = value.strip().lower()
    # tolere une annotation du type "paper (simule)"
    v = re.split(r"[\s(]", v, maxsplit=1)[0]
    return v or None


def mode_label(engagement: str | None) -> str:
    return MODE_LABELS.get(engagement or "", "INCONNU")


def utc_now_iso() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def parse_utc(value: str) -> datetime | None:
    if not isinstance(value, str) or not value:
        return None
    try:
        v = value.strip().replace("Z", "+00:00")
        dt = datetime.fromisoformat(v)
        if dt.tzinfo is None:
            dt = dt.replace(tzinfo=timezone.utc)
        return dt.astimezone(timezone.utc)
    except ValueError:
        return None


class ConfigError(Exception):
    pass


def resolve_path(value: str) -> Path:
    p = Path(str(value)).expanduser()
    if not p.is_absolute():
        p = ROOT / p
    return p.resolve()


def load_config(path: Path = CONFIG_PATH) -> dict:
    cfg = dict(DEFAULT_CONFIG)
    if path.exists():
        try:
            raw = json.loads(path.read_text(encoding="utf-8-sig"))
        except (OSError, ValueError) as exc:
            raise ConfigError(f"config.json illisible ou JSON invalide: {exc}") from exc
        if not isinstance(raw, dict):
            raise ConfigError("config.json doit contenir un objet JSON")
        cfg.update(raw)
    try:
        cfg["port"] = int(cfg.get("port", DEFAULT_PORT))
        cfg["poll_interval_seconds"] = max(1, int(cfg.get("poll_interval_seconds", 5)))
        cfg["stale_after_seconds"] = max(1, int(cfg.get("stale_after_seconds", 30)))
    except (TypeError, ValueError) as exc:
        raise ConfigError(f"valeur numerique invalide dans config.json: {exc}") from exc
    if not (1 <= cfg["port"] <= 65535):
        raise ConfigError(f"port invalide: {cfg['port']}")
    cfg["_config_path"] = Path(path)
    cfg["_pumpdesk_dir"] = resolve_path(cfg.get("pumpdesk_dir", "./PumpDesk"))
    cfg["_desk_dir"] = resolve_path(cfg.get("desk_dir", "./trading-desk"))
    cfg["_runtime_dir"] = resolve_path(cfg.get("runtime_dir", "./runtime"))
    cfg["_ledger_path"] = resolve_path(cfg.get("ledger_path", str(cfg["_pumpdesk_dir"] / "var" / "ledger.sqlite")))
    cfg["_journal_dir"] = resolve_path(cfg.get("journal_dir", str(cfg["_desk_dir"] / "journal")))
    cfg["_positions_dir"] = resolve_path(cfg.get("positions_dir", str(cfg["_desk_dir"] / "positions")))
    cfg["_control_path"] = resolve_path(cfg.get("control_path", str(cfg["_runtime_dir"] / "control.json")))
    cfg["_commands_path"] = resolve_path(cfg.get("commands_path", str(cfg["_runtime_dir"] / "commands.jsonl")))
    return cfg


def host_violation(cfg: dict) -> str | None:
    host = cfg.get("host")
    if host != ALLOWED_HOST:
        return (
            f"host={host!r} refuse: Octo Desk n'ecoute QUE sur {ALLOWED_HOST} "
            "(acces local uniquement)."
        )
    return None


def _read_text(path: Path) -> str | None:
    try:
        return path.read_text(encoding="utf-8-sig", errors="replace")
    except OSError:
        return None


def read_field(text: str | None, field: str) -> str | None:
    """Lit 'Field: value' dans un fichier markdown, en ignorant un commentaire '# ...'."""
    if text is None:
        return None
    pat = re.compile(r"^\s*(?:[-*]\s*)?\**" + re.escape(field) + r"\**\s*:\s*(.+?)\s*$", re.I | re.M)
    m = pat.search(text)
    if not m:
        return None
    value = m.group(1)
    value = re.split(r"\s+#", value, maxsplit=1)[0]
    return value.strip().strip("*").strip()


def forbidden_env_detected(environ=None) -> list[str]:
    env = os.environ if environ is None else environ
    found: list[str] = []
    for name, value in env.items():
        upper = name.upper()
        if value is None or str(value).strip() == "":
            continue
        hit = upper in FORBIDDEN_ENV_EXACT or any(
            fnmatch.fnmatchcase(upper, pat) for pat in FORBIDDEN_ENV_PATTERNS
        )
        if not hit and upper in MODE_ENV_NAMES and str(value).strip().lower() == "live":
            hit = True
        if hit:
            found.append(name)  # nom seulement, jamais la valeur
    return sorted(found)


def safety_guard(cfg: dict) -> dict:
    """Verification stricte : engagement research|paper, jamais live, aucun wallet/cle,
    host == 127.0.0.1. Retourne un dict avec 'ok' et 'violations'."""
    violations: list[str] = []
    checks: dict = {}

    eng_raw = cfg.get("engagement")
    eng = normalize_engagement(eng_raw)
    checks["config_engagement"] = eng_raw
    if eng not in ALLOWED_ENGAGEMENTS:
        violations.append(
            f"config.json: engagement={eng_raw!r} (attendu research ou paper ; live est interdit)"
        )

    allow_live = cfg.get("allow_live")
    checks["config_allow_live"] = allow_live
    if allow_live is not False:
        violations.append(f"config.json: allow_live={allow_live!r} (attendu false)")

    hv = host_violation(cfg)
    checks["config_host"] = cfg.get("host")
    if hv:
        violations.append("config.json: " + hv)

    desk_dir: Path = cfg["_desk_dir"]
    desk_md = desk_dir / "desk.md"
    desk_text = _read_text(desk_md)
    desk_eng_raw = read_field(desk_text, "Engagement")
    desk_eng = normalize_engagement(desk_eng_raw)
    checks["desk_md_engagement"] = desk_eng_raw
    if desk_text is None:
        violations.append(f"{desk_md} introuvable")
    elif desk_eng not in ALLOWED_ENGAGEMENTS:
        violations.append(
            f"trading-desk/desk.md: Engagement={desk_eng_raw!r} (attendu research ou paper ; live interdit)"
        )
    elif eng in ALLOWED_ENGAGEMENTS and desk_eng != eng:
        violations.append(
            f"incoherence de mode: config.json engagement={eng!r} mais trading-desk/desk.md Engagement={desk_eng!r}"
        )

    wallet_line = read_field(desk_text, "Throwaway wallet")
    checks["desk_md_wallet"] = wallet_line
    wallet_connected = bool(wallet_line) and "not yet connected" not in wallet_line.lower()         and "non connect" not in wallet_line.lower() and "not connected" not in wallet_line.lower()
    if wallet_connected:
        violations.append(
            f"trading-desk/desk.md: Throwaway wallet={wallet_line!r} (attendu 'not yet connected')"
        )

    rl_text = _read_text(desk_dir / "risk-limits.md")
    rl_eng_raw = read_field(rl_text, "Engagement")
    rl_eng = normalize_engagement(rl_eng_raw)
    checks["risk_limits_engagement"] = rl_eng_raw
    checks["risk_limits_status"] = read_field(rl_text, "Status")
    if rl_eng_raw is not None and rl_eng not in ALLOWED_ENGAGEMENTS:
        violations.append(
            f"trading-desk/risk-limits.md: Engagement={rl_eng_raw!r} (attendu research ou paper ; live interdit)"
        )

    # Fichiers de secrets / wallet deposes dans l'installation
    secret_files: list[str] = []
    for base in (ROOT, desk_dir, cfg["_pumpdesk_dir"]):
        for pattern in (".env", "*.keypair.json", "id.json", "wallet.json", "keypair.json"):
            for p in base.glob(pattern):
                if p.is_file() and p.name != ".env.example":
                    secret_files.append(str(p.relative_to(ROOT)) if p.is_relative_to(ROOT) else str(p))
    if secret_files:
        violations.append("fichier secret/wallet detecte: " + ", ".join(sorted(set(secret_files))))

    forbidden = forbidden_env_detected()
    if forbidden:
        violations.append("variables d'environnement interdites detectees: " + ", ".join(forbidden))

    ok = not violations
    effective = eng if eng in ALLOWED_ENGAGEMENTS else None
    return {
        "ok": ok,
        "safety_verified": ok,
        "research_verified": ok,  # alias historique (vrai si research OU paper, jamais live)
        "engagement": effective if ok else eng,
        "mode_label": mode_label(effective) if ok else "REFUSÉ",
        "simulated_only": True,
        "wallet_connected": wallet_connected,
        "live_blocked": True,
        "financial_endpoints": 0,
        "forbidden_env_detected": forbidden,
        "secret_files_detected": sorted(set(secret_files)),
        "checks": checks,
        "violations": violations,
        "checked_at_utc": utc_now_iso(),
    }


# Alias retro-compatible
research_guard = safety_guard


def enforce_safety_or_exit(cfg: dict, who: str) -> dict:
    guard = safety_guard(cfg)
    if not guard["ok"]:
        sys.stderr.write(f"[{who}] DEMARRAGE REFUSE - verification de securite echouee:\n")
        for v in guard["violations"]:
            sys.stderr.write(f"  - {v}\n")
        sys.stderr.write(
            "Octo Desk fonctionne uniquement en mode research ou paper (simule), "
            "sans wallet ni cle privee. Le mode LIVE est interdit.\n"
        )
        sys.stderr.flush()
        raise SystemExit(EXIT_SAFETY)
    return guard


enforce_research_or_exit = enforce_safety_or_exit


def load_config_or_exit(who: str) -> dict:
    try:
        return load_config()
    except ConfigError as exc:
        sys.stderr.write(f"[{who}] ERREUR CONFIG: {exc}\n")
        raise SystemExit(EXIT_CONFIG) from exc


def atomic_write_json(path: Path, data: dict) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(path.name + f".{os.getpid()}.tmp")
    with open(tmp, "w", encoding="utf-8", newline="\n") as fh:
        json.dump(data, fh, ensure_ascii=False, indent=2)
        fh.write("\n")
        fh.flush()
        os.fsync(fh.fileno())
    os.replace(tmp, path)


def leverage_settings(cfg: dict) -> tuple[float, float]:
    """Levier simule effectif, limite a [1, max_leverage]."""
    import math

    def number(value, default):
        if isinstance(value, bool):
            return default
        try:
            n = float(value)
        except (TypeError, ValueError, OverflowError):
            return default
        if not math.isfinite(n):
            return default
        return n

    pe = cfg.get("paper_engine")
    if not isinstance(pe, dict):
        pe = {}
    # paper_engine est l'emplacement principal ; les cles racine restent acceptees.
    raw_max = pe.get("max_leverage", cfg.get("max_leverage", 20.0))
    raw_lev = pe.get("leverage", cfg.get("leverage", 1.0))
    mx = number(raw_max, 20.0)
    mx = max(1.0, min(20.0, mx))
    lev = number(raw_lev, 1.0)
    return max(1.0, min(mx, lev)), mx


def read_leverage_config(path: Path = CONFIG_PATH) -> dict:
    try:
        raw = json.loads(Path(path).read_text(encoding="utf-8-sig"))
    except (OSError, ValueError) as exc:
        raise ConfigError(f"config.json illisible ou JSON invalide: {exc}") from exc
    if not isinstance(raw, dict):
        raise ConfigError("config.json doit contenir un objet JSON")
    return raw


def current_leverage(cfg: dict) -> tuple[float, float]:
    path = cfg.get("_config_path")
    if path:
        try:
            return leverage_settings(read_leverage_config(Path(path)))
        except ConfigError:
            pass
    return leverage_settings(cfg)


def save_leverage(value, path: Path = CONFIG_PATH) -> tuple[float, float]:
    """Valide et enregistre atomiquement le levier simule, sans toucher aux autres reglages."""
    import math
    import time

    path = Path(path)
    raw = read_leverage_config(path)
    _, mx = leverage_settings(raw)
    try:
        if isinstance(value, bool):
            raise ValueError()
        text = str(value).strip().lower().replace(",", ".")
        if text.startswith("x"):
            text = text[1:]
        elif text.endswith("x"):
            text = text[:-1]
        lev = float(text)
    except (TypeError, ValueError, OverflowError):
        raise ValueError(f"levier invalide: {value}. Entrez un nombre entre 1 et {mx:g}.") from None
    if not math.isfinite(lev) or not (1.0 <= lev <= mx):
        raise ValueError(f"levier hors bornes: {value}. Valeurs autorisees: 1 a {mx:g}.")

    pe = raw.get("paper_engine")
    if pe is None:
        pe = {}
        raw["paper_engine"] = pe
    if not isinstance(pe, dict):
        raise ConfigError("paper_engine doit contenir un objet JSON")
    if "leverage" in raw and "leverage" not in pe:
        raw["leverage"] = lev
    else:
        pe["leverage"] = lev
        if "leverage" in raw:
            raw["leverage"] = lev

    import tempfile
    fd, name = tempfile.mkstemp(prefix=path.name + ".", suffix=".tmp", dir=str(path.parent))
    tmp = Path(name)
    try:
        with os.fdopen(fd, "w", encoding="utf-8", newline="\n") as fh:
            json.dump(raw, fh, ensure_ascii=False, indent=2)
            fh.write("\n")
            fh.flush()
            os.fsync(fh.fileno())
        try:
            os.chmod(tmp, path.stat().st_mode & 0o777)
        except OSError:
            pass
        for attempt in range(10):
            try:
                os.replace(tmp, path)
                break
            except PermissionError:
                if attempt == 9:
                    raise
                time.sleep(0.1)
    finally:
        if tmp.exists():
            tmp.unlink()
    return lev, mx


def leverage_prompt() -> int:
    try:
        raw = read_leverage_config(CONFIG_PATH)
        lev, mx = leverage_settings(raw)
        print("Octo Desk - levier 100% SIMULE (paper trading)")
        print(f"Levier actuel : x{lev:g}")
        print(f"Valeurs possibles : 1, 2, 3, 5, 10... jusqu'a {mx:g} (minimum 1).")
        print("Un levier plus eleve multiplie les gains ET les pertes simulees.")
        while True:
            try:
                answer = input("Nouveau levier (Entree pour annuler) : ").strip()
            except EOFError:
                print("\nAnnule. Aucun changement.")
                return 0
            if not answer:
                print("Annule. Aucun changement.")
                return 0
            try:
                lev, mx = save_leverage(answer, CONFIG_PATH)
            except ValueError as exc:
                print(f"[ERREUR] {exc}")
                continue
            print(f"[OK] Levier enregistre : x{lev:g}.")
            print("Prise en compte automatique sous 4 secondes, sans redemarrage.")
            print("Les positions deja ouvertes conservent leur levier d'origine.")
            return 0
    except (ConfigError, OSError) as exc:
        print(f"[ERREUR] {exc}")
        return 1


_REDACT = [
    re.compile(r"(?i)(private[_ ]?key|seed[_ ]?phrase|mnemonic|secret[_ ]?key)\s*[:=]\s*\S+"),
    re.compile(r"\b[1-9A-HJ-NP-Za-km-z]{64,90}\b"),  # cles base58 longues
    re.compile(r"\[\s*(?:\d{1,3}\s*,\s*){31,}\d{1,3}\s*\]"),  # keypair JSON
]


def sanitize_log_line(line: str) -> str:
    out = line.rstrip("\r\n")
    for rx in _REDACT:
        out = rx.sub("[REDACTED]", out)
    return out[:500]


def tail_lines(path: Path, n: int = 50) -> list[str]:
    try:
        with open(path, "rb") as fh:
            fh.seek(0, os.SEEK_END)
            size = fh.tell()
            fh.seek(max(0, size - 65536))
            data = fh.read().decode("utf-8", errors="replace")
    except OSError:
        return []
    return [sanitize_log_line(x) for x in data.splitlines()[-n:]]


def append_log(path: Path, message: str) -> None:
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        with open(path, "a", encoding="utf-8", newline="\n") as fh:
            fh.write(f"{utc_now_iso()} {sanitize_log_line(message)}\n")
    except OSError:
        pass


if __name__ == "__main__":
    if sys.argv[1:] == ["--leverage"]:
        raise SystemExit(leverage_prompt())
    raise SystemExit("Utilisation: octodesk_common.py --leverage")
