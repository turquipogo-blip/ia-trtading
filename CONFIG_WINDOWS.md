# PumpDesk → Octo Desk — Installation locale Windows 11

Ce dossier installe **Octo Desk**, un tableau de bord local en lecture seule qui affiche l'état réel de **PumpDesk**, en mode **research** ou **paper (simulé)**. Le mode par défaut de ce paquet est **paper (simulé)**. Le mode **LIVE** est toujours refusé.

- 100 % local : aucun Docker, aucune dépendance au cloud Grok.
- Le serveur écoute **uniquement sur `127.0.0.1`** (port par défaut `8787`). Toute autre adresse dans `config.json` est refusée.
- Aucun wallet, aucune clé privée, aucune seed phrase, aucune signature, aucune transaction réelle, aucun mode LIVE.
- Le mode **paper** est une **simulation** : Octo Desk ne fait qu'afficher les lignes paper déjà présentes dans le ledger local. Il ne passe aucun ordre, même simulé.
- **Aucun endpoint financier** : seuls des `GET` en lecture seule sont servis ; `POST`, `PUT`, `DELETE`, `PATCH`, etc. reçoivent `405 Method Not Allowed`.
- **Aucun faux trade, faux gain ni faux PnL** : les chiffres viennent du ledger local `PumpDesk\var\ledger.sqlite` ouvert en lecture seule. Sans trade, l'écran affiche `0` et « Aucun trade paper simulé » (ou « Aucun trade réel (mode RESEARCH) »), et le PnL affiche « PnL simulé : N/A — aucun trade paper ». Les trades, positions, gains/pertes et le PnL paper ne sont affichés que s'ils existent réellement dans le ledger, avec l'étiquette « SIMULÉ — PAPER ».

> **Note d'honnêteté :** ce paquet a été construit et testé sur **Linux** (logique Python, API HTTP, garde de sécurité research/paper, états de connexion, fins de ligne CRLF). Les scripts Windows (`INSTALL_WINDOWS.ps1`, `START_OCTODESK.bat`, `STOP_OCTODESK.bat`) **n'ont pas été exécutés sous Windows 11**. Lancez-les directement sur votre PC et signalez tout message d'erreur affiché.

---

## 1. Contenu du dossier

| Élément | Rôle |
|---|---|
| `PumpDesk\` | Copie propre du dépôt PumpDesk (sans `.git`, `.venv`, caches). `INSTALL_WINDOWS.ps1` y crée le `.venv` Windows avec `uv sync`. |
| `octo-desk.html` | Tableau de bord (HTML/CSS/JS autonome, fonctionne hors ligne). |
| `octodesk_paper_trader.py` | Moteur Paper Trading 100 % simulé (bibliothèque standard Python) : scanne les vrais memecoins Solana via DexScreener et exécute achats/ventes virtuels en SOL. |
| `octodesk_bridge.py` | Connecteur : lit l'état local de PumpDesk + `runtime\paper_state.json` et écrit `runtime\bridge_state.json`. |
| `octodesk_server.py` | Serveur API local (bibliothèque standard Python), `127.0.0.1` uniquement, lecture seule. |
| `octodesk_common.py` | Garde de sécurité commune (research / paper simulé, jamais live) et utilitaires. |
| `config.json` / `config.example.json` | Configuration locale (`host`, `port`, `engagement`, `allow_live`, intervalles, chemins). |
| `trading-desk\` | Dossier du desk : `desk.md`, `risk-limits.md` et les sous-dossiers `proposals`, `briefs`, `leads`, `research`, `journal`, `incidents`, `positions`, `watch`. |
| `runtime\` | Fichiers d'exécution : `bridge_state.json`, `*.pid`, journaux `*.log`. |
| `INSTALL_WINDOWS.ps1` | Installation. |
| `START_OCTODESK.bat` | Démarrage + ouverture du navigateur. |
| `STOP_OCTODESK.bat` | Arrêt propre. |

## 2. Prérequis

- Windows 11.
- **Python 3.12** (PumpDesk exige `>=3.12,<3.13` ; Octo Desk lui-même fonctionne avec Python 3.11 à 3.13) :
  ```powershell
  winget install Python.Python.3.12
  ```
- **uv** :
  ```powershell
  winget install astral-sh.uv
  ```
  ou
  ```powershell
  powershell -ExecutionPolicy ByPass -c "irm https://astral.sh/uv/install.ps1 | iex"
  ```
  Fermez puis rouvrez PowerShell après l'installation pour que le PATH soit pris en compte.

## 3. Installation

1. Décompressez `PumpDesk-OctoDesk-Windows.zip`, par exemple dans `C:\OctoDesk\` (les chemins avec espaces sont acceptés).
2. Si Windows a marqué le ZIP comme téléchargé : clic droit sur le ZIP → **Propriétés** → cochez **Débloquer** → OK, puis décompressez.
3. Ouvrez **PowerShell** dans le dossier `PumpDesk-OctoDesk-Windows` (clic droit dans le dossier → « Ouvrir dans le terminal »).
4. Lancez :
   ```powershell
   powershell -ExecutionPolicy Bypass -File .\INSTALL_WINDOWS.ps1
   ```

Le script :
1. vérifie Python (via `py -3.12`, `py -3`, puis `python`) et refuse une version hors 3.11–3.13 ;
2. vérifie `uv` (sinon il affiche la commande d'installation et s'arrête, sans modifier vos paramètres système) ;
3. exécute `uv sync` dans `.\PumpDesk` (crée `.\PumpDesk\.venv` pour Windows ; un accès Internet est nécessaire la première fois pour télécharger les paquets) ;
4. crée `trading-desk\`, ses sous-dossiers, `desk.md`, `risk-limits.md`, `config.json` et `runtime\` **sans écraser** vos fichiers existants ;
5. exécute `octodesk_bridge.py --check-safety` et un premier instantané `--once` ;
6. confirme qu'aucune clé privée n'a été demandée, qu'aucun wallet n'a été connecté et que seuls les modes research / paper (simulé) sont autorisés.

## 4. Démarrage

Double-cliquez sur **`START_OCTODESK.bat`**. Le script :

1. se place dans son propre dossier (`%~dp0`), quel que soit le chemin ;
2. vérifie Python ;
3. lance la **vérification automatique de sécurité** (`octodesk_bridge.py --check-safety` puis `octodesk_server.py --check-safety` ; `--check-research` reste accepté comme alias). En cas d'échec, il affiche l'erreur, fait `pause` et ne démarre rien ;
4. détecte si Octo Desk tourne déjà, ou si le port est occupé par un autre programme ;
5. démarre le connecteur `octodesk_bridge.py` puis l'API `octodesk_server.py` en arrière-plan (fenêtres masquées, sorties dans `runtime\`) ;
6. attend jusqu'à 15 s que `http://127.0.0.1:8787/api/health` réponde ;
7. en cas d'échec, affiche les dernières lignes des journaux `runtime\` et fait `pause` ;
8. si tout va bien, ouvre `http://127.0.0.1:8787/octo-desk.html` dans le navigateur par défaut.

## 5. Arrêt

Double-cliquez sur **`STOP_OCTODESK.bat`**. Il arrête les processus inscrits dans `runtime\server.pid` et `runtime\bridge.pid` (`taskkill /PID … /F /T`), après avoir vérifié que ces PID correspondent bien à `octodesk_server.py` / `octodesk_bridge.py`. Un repli PowerShell arrête ensuite tout processus Python restant dont la ligne de commande contient ces deux scripts. Les fichiers `.pid` sont supprimés et l'arrêt est confirmé.

## 6. Vérification automatique de sécurité (research / paper simulé)

Au démarrage du connecteur, du serveur et dans `START_OCTODESK.bat`, les contrôles suivants sont faits. Si l'un échoue, le programme refuse de démarrer (code de sortie non nul) avec un message clair :

- `config.json` : `"engagement"` vaut `"research"` ou `"paper"` (toute autre valeur, dont `"live"`, est refusée) et `"allow_live": false` ;
- `config.json` : `"host": "127.0.0.1"` (sinon refus) ;
- `trading-desk\desk.md` : `Engagement: research` ou `Engagement: paper`, identique à `config.json`, et `Throwaway wallet: not yet connected` ;
- `trading-desk\risk-limits.md` : si `Engagement` est présent, il doit valoir `research` ou `paper` ;
- aucune variable d'environnement interdite définie : `PUMPGROK_LIVE_ENABLE`, `PUMPGROK_MODE=live`, `*PRIVATE_KEY*`, `*SEED_PHRASE*`, `*SECRET_KEY*`, `*MNEMONIC*`, `*KEYPAIR*`, `SOLANA_PRIVATE_KEY`, `WALLET_PRIVATE_KEY`, `PUMPGROK_WALLET*`, etc. (seul le **nom** de la variable est affiché, jamais sa valeur) ;
- aucun fichier `.env`, `wallet.json`, `keypair.json` ou `*.keypair.json` déposé dans l'installation.

La vérification est refaite à chaque instantané du connecteur et à chaque appel de `/api/status`.

## 6 bis. Lecture du ledger paper

Le connecteur lit `PumpDesk\var\ledger.sqlite` sans jamais modifier la base :

- si `ledger.sqlite-wal` existe et contient des données (commits paper récents), il copie la base et son WAL dans un dossier temporaire et lit la copie, afin de voir ces commits ;
- sinon il ouvre la base en `mode=ro&immutable=1`, ce qui ne crée aucun fichier `-shm` / `-wal`.

Il lit aussi `trading-desk\positions\`, `trading-desk\journal\`, `trading-desk\risk-limits.md` (résumé `risk_limits_summary`) et `trading-desk\desk.md`.

## 7. API locale (lecture seule)

| Endpoint | Contenu |
|---|---|
| `GET /` ou `GET /octo-desk.html` | Tableau de bord |
| `GET /api/health` | Santé du serveur, hôte, `engagement` (`paper` ou `research`), `simulated_only`, `safety_verified`, `wallet_connected`, `live_blocked` |
| `GET /api/status` | Santé + `runtime\bridge_state.json` + `connection_state` calculé |
| `GET /api/desk` | `desk.md`, `risk-limits.md`, dossiers du desk |
| `GET /api/bots` | Les 10 sièges lus dans `PumpDesk\agents\*.md` |
| `GET /api/skills` | Nombre exact et liste des skills `PumpDesk\skills\*\SKILL.md` |
| `GET /api/ledger` | Compteurs réels du ledger (lecture seule) |
| `GET /api/logs` | 50 dernières lignes des journaux (nettoyées) |

Toute autre méthode → `405`. Endpoint inconnu → `404`.

## 8. États de connexion dans Octo Desk

| État | Couleur | Signification |
|---|---|---|
| **CONNECTED** | vert | Le serveur local répond, l'instantané du connecteur est valide et plus récent que `stale_after_seconds` (30 s par défaut). |
| **DISCONNECTED** | rouge | Le navigateur n'arrive pas à joindre `127.0.0.1` (services arrêtés, plantage). Affiché par le tableau de bord lui-même. |
| **DATA STALE** | orange/ambre | Le serveur répond mais le dernier instantané du connecteur est plus vieux que `stale_after_seconds` (connecteur arrêté ou bloqué). |
| **ERROR** | orange foncé | Instantané absent ou JSON invalide, erreur signalée par le connecteur, ou vérification de sécurité échouée. |

Le tableau de bord interroge `/api/status` toutes les 2 s (`poll_interval_seconds`).

## 9. Configuration (`config.json`)

```json
{
  "host": "127.0.0.1",
  "port": 8787,
  "engagement": "paper",
  "allow_live": false,
  "poll_interval_seconds": 5,
  "stale_after_seconds": 30,
  "pumpdesk_dir": "./PumpDesk",
  "desk_dir": "./trading-desk",
  "runtime_dir": "./runtime",
  "enable_doctor_poll": true
}
```

- `host` doit rester `127.0.0.1`.
- `engagement` : `"paper"` (PAPER SIMULÉ, défaut) ou `"research"`. La même valeur doit figurer dans `trading-desk\desk.md`. `"live"` est toujours refusé.
- `allow_live` doit rester `false`.
- Si vous changez `port`, `START_OCTODESK.bat` lit le port dans `config.json` ; le tableau de bord utilise des URL relatives et suit donc automatiquement.
- `enable_doctor_poll` : exécute `uv run pumpgrok doctor --json` (lecture seule, hors ligne) au plus une fois par minute. Si `.venv` ou `uv` manque, le diagnostic indique « unavailable » sans planter.

## 9 bis. Moteur Paper Trading simulé (`paper_engine` dans `config.json`)

`octodesk_paper_trader.py` fonctionne en Python standard (sans `uv` ni `.venv`). En mode `paper`, il :

1. récupère en lecture seule les vrais memecoins Solana actifs (DexScreener API publique) et le cours SOL/USD ; le taux **USD/EUR** réel vient de `open.er-api.com` (repli `frankfurter.app`, puis `0,92` seulement si les deux API échouent), rafraîchi toutes les 15 min, et la source utilisée est écrite dans `runtime\paper.log` ;
2. applique les filtres **RISK** (liquidité >= 20 000 $, volume 24 h >= 35 000 $, absence de chute brutale, ratio FDV/liquidité) puis des **filtres d'entrée sur mouvements actifs uniquement** : variation 5 min entre **+1,5 %** et **+35 %** (pas de coin plat, pas de sommet vertical épuisé), variation 1 h entre -15 % et +160 %, au moins **12 achats en 5 min**, acheteurs 5 min > vendeurs 5 min, ratio d'achats 5 min >= 0,56 et ratio d'achats 1 h >= 0,52, score **SIGNAL** >= 55 ;
3. ouvre des positions **BUY PAPER** 100 % simulées sur un capital virtuel de départ de **100,00 €** (converti en SOL au cours SOL/EUR réel du premier scan), taille **15 €** par trade, max **5** positions ouvertes, slippage simulé `35 bps` (0,35 %), max `40` trades/heure ; après un trade **gagnant** sur un mint, ce mint est en pause `3` min ; après **toute perte** sur un mint, ce mint est bloqué **30 min** (`loss_cooldown_minutes`) pour éviter de racheter un perdant ;
4. scanne toutes les **4 s** (prix des positions ouvertes à chaque cycle dans un seul lot DexScreener ; listes de découverte rafraîchies un cycle sur deux, ~8 s) et déclenche un **SELL PAPER** simulé sur `TAKE_PROFIT` (+6 %), `TRAILING_STOP` (repli de 1,8 % depuis le pic dès +2,8 %), `BREAKEVEN_STOP` (pic >= +2 %, sortie si le PnL retombe à <= +0,5 %), `STOP_LOSS` (-4,5 %), `RUG_ALERT` (-28 % de liquidité depuis l'entrée) ou `TIME_STOP` (6 min) ;
5. suit chaque solde, equity, taille de position et PnL (réalisé et latent) **en euros et en SOL**, et enregistre chaque trade simulé dans `PumpDesk\var\ledger.sqlite`, `trading-desk\journal\paper-trades.jsonl` et `runtime\paper_state.json` (persistant entre deux redémarrages).

Le tableau de bord `octo-desk.html` affiche le solde en **euros** avec l'équivalent SOL à côté, et se rafraîchit toutes les **2 s** (`poll_interval_seconds: 2`). Ses animations utilisent une boucle `requestAnimationFrame` à pas de temps réel : elles tournent à la fréquence native de l'écran (120 images/s sur un écran 120 Hz, 60 sur un écran 60 Hz), et un badge **FPS** en haut à droite affiche la cadence réellement mesurée. Aucun gain n'est garanti : les résultats dépendent uniquement des prix réels observés.

En mode `research`, le moteur scanne les marchés en lecture seule sans ouvrir ni fermer de position.

**Réinitialiser le solde virtuel (revenir à 100,00 €) :**
1. Lancez `STOP_OCTODESK.bat` pour arrêter tous les services.
2. Supprimez `runtime\paper_state.json`, `trading-desk\journal\paper-trades.jsonl` et les fichiers `trading-desk\positions\*.md`.
3. (Optionnel, pour remettre aussi le compteur ledger à zéro) supprimez `PumpDesk\var\ledger.sqlite` (ou restaurez-le depuis le ZIP d'origine).
4. Relancez `START_OCTODESK.bat`.

## Changer le levier simulé

Double-cliquez sur **CHANGER_LEVIER.bat**, puis entrez un levier entre **1** et **20** (par exemple 1, 2, 3, 5 ou 10). Le levier par défaut est **1x**. Le réglage est enregistré dans **paper_engine.leverage** de **config.json** et pris en compte automatiquement sous **4 secondes**, sans redémarrage.

Le levier multiplie les gains et les pertes simulés. Seules les nouvelles positions utilisent le nouveau levier ; les positions déjà ouvertes conservent le leur. Une position est liquidée en simulation (**LIQUIDATED**) si sa perte latente atteint 90 % de sa marge restante. La perte reste limitée à la marge isolée de cette position. Tout reste 100 % simulé.

## 10. Dépannage

**« Python est introuvable » / Python absent du PATH**
Installez Python 3.12 (`winget install Python.Python.3.12`) en cochant « Add python.exe to PATH », puis rouvrez le terminal. Vérifiez avec `py -3.12 --version`. Si `python` ouvre le Microsoft Store, désactivez l'alias : Paramètres → Applications → Paramètres avancés des applications → Alias d'exécution d'application → désactivez `python.exe`.

**« uv est introuvable »**
`winget install astral-sh.uv`, puis fermez et rouvrez PowerShell. Vérifiez avec `uv --version`.

**PowerShell refuse d'exécuter le script (« l'exécution de scripts est désactivée »)**
Utilisez exactement :
```powershell
powershell -ExecutionPolicy Bypass -File .\INSTALL_WINDOWS.ps1
```
Cela ne change la politique que pour cette exécution.

**`uv sync` échoue**
Vérifiez la connexion Internet (premier téléchargement des dépendances) et que Python 3.12 est disponible (`uv` peut aussi le télécharger lui-même). Relancez ensuite l'installation.

**Le port 8787 est déjà utilisé**
`START_OCTODESK.bat` l'indique. Lancez `STOP_OCTODESK.bat`, ou identifiez le programme : `netstat -ano | findstr :8787`. Vous pouvez aussi changer `"port"` dans `config.json`.

**Windows Defender / SmartScreen**
SmartScreen peut avertir pour un fichier `.bat` ou `.ps1` téléchargé : « Informations complémentaires » → « Exécuter quand même », ou débloquez le ZIP avant décompression (voir §3). Si Defender bloque `uv sync` ou Python, vérifiez l'historique de protection. Les scripts ne téléchargent rien eux-mêmes hormis les dépendances Python via `uv`.

**Le tableau de bord affiche DISCONNECTED**
Les services ne tournent pas. Relancez `START_OCTODESK.bat` et lisez les journaux `runtime\server.log`, `runtime\server.stderr.log`.

**Le tableau de bord affiche DATA STALE**
Le serveur répond mais le connecteur n'écrit plus `runtime\bridge_state.json`. Consultez `runtime\bridge.log` et `runtime\bridge.stderr.log`, puis redémarrez avec `STOP_OCTODESK.bat` puis `START_OCTODESK.bat`.

**Le tableau de bord affiche ERROR**
Lisez la raison affichée sous la bannière : instantané absent/invalide, erreur du connecteur, ou vérification de sécurité échouée (dans ce cas, corrigez la cause indiquée : mode, variable d'environnement interdite, fichier wallet…).

**« doctor » affiche blocked**
C'est l'état réel de PumpDesk tant que l'onboarding opérateur n'est pas fait (`seat_tool_access` manquant, `doctor --json` sort en code 1). Ce n'est pas une panne d'Octo Desk.

## 11. Sécurité — rappels

- Ne collez jamais de clé privée ou de seed phrase dans ce dossier ni dans une variable d'environnement.
- Ne connectez aucun wallet pour utiliser Octo Desk.
- N'exposez pas le port sur le réseau : le code refuse toute adresse autre que `127.0.0.1`.


## Moteur Paper Trading V2 — Pump.fun Runner / Scale-Out (100 % simulé)

Le moteur local `octodesk_paper_trader.py` (Python standard, sans dépendance externe) scanne de vrais memecoins Solana en lecture seule via l'API publique DexScreener (boosts, profils et recherche rotative PumpSwap / pump.fun / Raydium / Meteora) :

- **Capital virtuel de départ :** `100,00 €` (taux réel USD/EUR), jusqu'à `5` positions simultanées, scan toutes les `4 s` (affichage 120 fps natif avec badge FPS).
- **Découverte élargie :** 80 à 140+ paires Solana actives suivies en pool roulant (actifs majeurs/stables et large caps > 50 M$ FDV exclus).
- **Scoring Runner V2 (0–100) & Sizing adaptatif :**
  - Accélération du volume 5 min, fraîcheur de la paire (< 6 h / < 24 h), bonus PumpSwap/pump.fun, pression acheteuse 5 min (≥ 56 %, ≥ 10 achats), ratio FDV/liquidité ≤ 60x, liquidité ≥ 15 000 $.
  - **Tier A+ Runner (score ≥ 82) :** `18,00 €` par trade.
  - **Tier B Momentum (score 60–81) :** `12,00 €` par trade.
- **Sorties asymétriques (Scale-Out + Moonbag) :**
  - **TP partiel 50 % à +20 % :** vend 50 % en simulé et verrouille les gains, puis laisse courir le moonbag de 50 % avec plancher breakeven à `+2 %` et trailing stop dynamique (`-12 %` depuis le pic sous `+60 %`, resserré à `-8 %` au-dessus de `+60 %`).
  - **Avant TP partiel :** protection breakeven dès `+6 %` (plancher `+1 %`), Stop Loss dur `-8 %`, alerte Rug (`-28 %` de liquidité) et Time Stop stagnation `12 min` (uniquement si PnL < `+3 %`).
- **Circuit Breaker drawdown :** si l'équité virtuelle descend à `-25 %` (`≤ 75,00 €`), les nouvelles entrées automatiques se mettent en pause tout en continuant de gérer les positions ouvertes.
- **Sécurité inchangée :** 100 % simulé, zéro wallet, zéro clé privée, LIVE bloqué, serveur local `GET` uniquement sur `127.0.0.1:8787`.

## Moteur Paper Trading V4 Expert (100 % simulé)

- **Filtre de régime SOL (`market_regime`) :** historique glissant 90 min du cours SOL/USD ; bascule automatique en mode `DEFENSIVE` (pause des nouveaux achats, gestion des sorties maintenue) si SOL chute de `-1,5 %` sur 15 min ou `-3,0 %` sur 60 min (reprise `NORMAL` au-dessus de `-0,8 %` / `-2,0 %`).
- **Confirmation micro-structure 2 ticks & anti-poursuite :** tout candidat `CLEAR` (score ≥ 74) doit être confirmé sur **2 cycles consécutifs** (TTL 60 s) en maintenant `>= 99 %` de son prix initial ; `win_cooldown_minutes` porté à **25 min** (`loss_cooldown_minutes`: **45 min**).
- **Exécution réaliste :** slippage dynamique `25 bps + impact profondeur du pool (max 400 bps)` + frais prioritaires Solana simulés (`0.0005 SOL` par achat, vente partielle et vente finale), tracés dans `paper-trades.jsonl`.
- **Sorties asymétriques en 3 paliers :**
  - **TP1 (+10 %, 40 % vendus)** → verrouille tôt et remonte le plancher breakeven à `+1,8 %`.
  - **TP2 (+28 %, 35 % vendus)** → laisse un **moonbag de 25 %** sans time-stop, plancher `+5,0 %`, trailing `-10 %` (resserré à `-7 %` dès `+50 %`).
  - **Pré-TP1 :** breakeven armé à `+4,5 %` / plancher **`+1,5 %`**, stop-loss `-5,5 %`, alerte rug `-18 %` de liquidité, time-stop `8 min` sous `+2 %`.
- **Métriques quant & réconciliation :** `ledger.sqlite` enregistre le PnL complet (incluant TP1 + TP2 − frais) et `/api/status` expose `quant_metrics` (Profit Factor, espérance, drawdown max, payoff, temps moyen de détention, frais totaux, régime SOL).
