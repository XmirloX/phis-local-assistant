# -*- coding: utf-8 -*-
"""Catalogo di azioni deterministiche per le app piu' importanti.

Ogni azione ha un id, un livello di permesso (1/2/3 come in config), una
funzione di esecuzione e restituisce un risultato strutturato onesto:
{ok, azione, messaggio, errore, app}. `match_intent` riconosce le frasi
(anche le varianti di trascrizione in app_actions.json) e `execute` logga
sempre PHIS_APP_REQUEST: l'esito dello strumento e' l'unica fonte della
risposta — mai fallback inventati.
"""
from __future__ import annotations

import ctypes
import json
import os
import re
import shutil
import subprocess
import webbrowser
from pathlib import Path
from typing import Any
from urllib.parse import quote

import config
import tools

APP_ACTIONS_PATH = config.ROOT / "app_actions.json"

# --- Configurazione (default + app_actions.json) ---------------------------

_DEFAULT_SETTINGS_PAGES: dict[str, str] = {
    "wifi": "ms-settings:network-wifi",
    "wi fi": "ms-settings:network-wifi",
    "wi-fi": "ms-settings:network-wifi",
    "bluetooth": "ms-settings:bluetooth",
    "bt": "ms-settings:bluetooth",
    "audio": "ms-settings:sound",
    "suono": "ms-settings:sound",
    "schermo": "ms-settings:display",
    "display": "ms-settings:display",
    "monitor": "ms-settings:display",
    "aggiornamenti": "ms-settings:windowsupdate",
    "windows update": "ms-settings:windowsupdate",
    "update": "ms-settings:windowsupdate",
    "app": "ms-settings:appsfeatures",
    "applicazioni": "ms-settings:appsfeatures",
    "programmi": "ms-settings:appsfeatures",
    "privacy": "ms-settings:privacy",
    "rete": "ms-settings:network",
    "batteria": "ms-settings:powersleep",
    "alimentazione": "ms-settings:powersleep",
    "power": "ms-settings:powersleep",
    "account": "ms-settings:yourinfo",
    "account microsoft": "ms-settings:emailandaccounts",
    "microsoft account": "ms-settings:emailandaccounts",
    "email": "ms-settings:emailandaccounts",
    "telefono": "ms-settings:phones",
    "telefono collegato": "ms-settings:yourphone",
    "suoni": "ms-settings:sound",
    "microfono": "ms-settings:privacy-microphone",
    "fotocamera": "ms-settings:privacy-webcam",
    "fotocamere": "ms-settings:privacy-webcam",
    "bluetooth e dispositivi": "ms-settings:bluetooth",
}

_DEFAULT_VSCODE_PROJECTS: dict[str, str] = {}

_DEFAULT_SEARCH_ENGINES: dict[str, dict[str, str]] = {
    "brave": {
        "label": "Brave",
        "search_url": "https://search.brave.com/search?q=",
        "exe": "brave",
    },
    "chrome": {
        "label": "Chrome",
        "search_url": "https://www.google.com/search?q=",
        "exe": "chrome",
    },
    "google chrome": {
        "label": "Chrome",
        "search_url": "https://www.google.com/search?q=",
        "exe": "chrome",
    },
    "edge": {
        "label": "Edge",
        "search_url": "https://www.google.com/search?q=",
        "exe": "msedge",
    },
    "msedge": {
        "label": "Edge",
        "search_url": "https://www.google.com/search?q=",
        "exe": "msedge",
    },
    "firefox": {
        "label": "Firefox",
        "search_url": "https://www.google.com/search?q=",
        "exe": "firefox",
    },
}

_DEFAULT_SITES: dict[str, str] = {
    "youtube": "https://www.youtube.com",
    "github": "https://github.com",
    "gmail": "https://mail.google.com",
    "google mail": "https://mail.google.com",
    "maps": "https://maps.google.com",
    "google maps": "https://maps.google.com",
    "drive": "https://drive.google.com",
    "google drive": "https://drive.google.com",
    "calendar": "https://calendar.google.com",
    "google calendar": "https://calendar.google.com",
    "netflix": "https://www.netflix.com",
    "whatsapp": "https://web.whatsapp.com",
    "instagram": "https://www.instagram.com",
    "facebook": "https://www.facebook.com",
    "twitter": "https://x.com",
    "x": "https://x.com",
    "reddit": "https://www.reddit.com",
    "stackoverflow": "https://stackoverflow.com",
    "wikipedia": "https://www.wikipedia.org",
    "amazon": "https://www.amazon.it",
    "microsoft store": "https://apps.microsoft.com",
    "ms store": "https://apps.microsoft.com",
}

_DEFAULT_MEDIA_PHRASES: dict[str, list[str]] = {
    "play_pause": [
        "metti in pausa", "metti pausa", "pausa", "ferma la musica",
        "stop la musica", "metti in play", "play", "riproduci",
        "avvia la musica", "metti la musica", "resume",
    ],
    "next": [
        "avanti", "prossima canzone", "canzone successiva", "salta canzone",
        "prossimo brano", "brano successivo", "canzone prossima",
    ],
    "prev": [
        "indietro", "canzone precedente", "precedente", "brano precedente",
        "canzone scorsa", "brano scorsa",
    ],
    "vol_up": [
        "alza il volume", "alza volume", "volume su", "aumenta il volume",
        "aumenta volume", "alza audio", "volume piu alto",
    ],
    "vol_down": [
        "abbassa il volume", "abbassa volume", "volume giu",
        "diminuisci il volume", "abbassa audio", "volume piu basso",
    ],
    "mute": ["muto", "silenzia", "togli il muto", "attiva il muto"],
}

_MEDIA_ACTION_FOR_PHRASE = {
    "play_pause": "media.play_pause",
    "next": "media.next",
    "prev": "media.prev",
    "vol_up": "media.vol_up",
    "vol_down": "media.vol_down",
    "mute": "media.mute",
}

_MEDIA_VK = {
    "media.play_pause": 0xB3,   # VK_MEDIA_PLAY_PAUSE
    "media.next": 0xB0,         # VK_MEDIA_NEXT_TRACK
    "media.prev": 0xB1,         # VK_MEDIA_PREV_TRACK
    "media.vol_up": 0xAF,       # VK_VOLUME_UP
    "media.vol_down": 0xAE,     # VK_VOLUME_DOWN
    "media.mute": 0xAD,         # VK_VOLUME_MUTE
}

_MEDIA_MESSAGES = {
    "media.play_pause": "Riproduzione messa in pausa/riavviata.",
    "media.next": "Brano successivo.",
    "media.prev": "Brano precedente.",
    "media.vol_up": "Volume alzato.",
    "media.vol_down": "Volume abbassato.",
    "media.mute": "Muto attivato/disattivato.",
}

# Parole iniziali/finali da ignorare nel match delle frasi media.
_MEDIA_LEAD_FILLER = {"per", "favore", "piacere", "puoi", "potresti", "posso",
                      "allora", "ehi", "hey", "senti", "dai"}
_MEDIA_TAIL_FILLER = {"la", "il", "lo", "i", "gli", "le", "un", "una", "pure",
                      "musica", "canzone", "canzoni", "brano", "brani",
                      "streaming", "riproduzione", "audio", "per", "favore",
                      "piacere", "adesso", "ora", "grazie"}


def _load_catalog_config() -> dict[str, Any]:
    """Carica app_actions.json; JSON non valido -> default + warning."""
    config_out = {
        "settings_pages": dict(_DEFAULT_SETTINGS_PAGES),
        "vscode_projects": {},
        "search_engines": {k: dict(v) for k, v in _DEFAULT_SEARCH_ENGINES.items()},
        "sites": dict(_DEFAULT_SITES),
        "media_phrases": {k: list(v) for k, v in _DEFAULT_MEDIA_PHRASES.items()},
    }
    try:
        raw = json.loads(APP_ACTIONS_PATH.read_text(encoding="utf-8"))
    except FileNotFoundError:
        return config_out
    except (OSError, json.JSONDecodeError) as exc:
        print(f"PHIS_STATUS:WARNING | app_actions.json illeggibile ({exc}); "
              "uso solo le frasi predefinite.", flush=True)
        return config_out
    if not isinstance(raw, dict):
        print("PHIS_STATUS:WARNING | app_actions.json: atteso un oggetto; "
              "uso solo le frasi predefinite.", flush=True)
        return config_out

    def _str_map(section: str, norm_keys: bool = True) -> dict[str, str]:
        table = raw.get(section)
        if not isinstance(table, dict):
            return {}
        out = {}
        for key, value in table.items():
            if isinstance(key, str) and isinstance(value, str) and value.strip():
                out[config.normalize_app_key(key) if norm_keys else key] = value.strip()
        return out

    config_out["settings_pages"].update(_str_map("settings_pages"))
    config_out["sites"].update(_str_map("sites"))
    config_out["vscode_projects"].update(_str_map("vscode_projects"))

    engines = raw.get("search_engines")
    if isinstance(engines, dict):
        for key, value in engines.items():
            if not isinstance(key, str) or not isinstance(value, dict):
                continue
            entry = dict(_DEFAULT_SEARCH_ENGINES.get(key, {}))
            entry.update({k: v for k, v in value.items()
                          if isinstance(v, str) and v.strip()})
            if entry.get("label") and entry.get("search_url") and entry.get("exe"):
                config_out["search_engines"][config.normalize_app_key(key)] = entry
            else:
                print(f"PHIS_STATUS:WARNING | app_actions.json: search_engines «{key}» "
                      "incompleto (servono label, search_url, exe).", flush=True)

    phrases = raw.get("media_phrases")
    if isinstance(phrases, dict):
        for action, values in phrases.items():
            if action in config_out["media_phrases"] and isinstance(values, list):
                config_out["media_phrases"][action].extend(
                    str(v).strip().lower() for v in values if str(v).strip())
            elif action not in _MEDIA_ACTION_FOR_PHRASE:
                print(f"PHIS_STATUS:WARNING | app_actions.json: media_phrases «{action}» "
                      "sconosciuta, ignorata.", flush=True)
    return config_out


CATALOG = _load_catalog_config()


# --- Risultati e logging -----------------------------------------------------

def _result(action_id: str, ok: bool, message: str | None = None,
            error: str | None = None, app: str | None = None,
            extra: dict[str, Any] | None = None) -> dict[str, Any]:
    result = {"ok": ok, "azione": action_id, "messaggio": message,
              "errore": error, "app": app}
    if extra:
        result.update(extra)
    return result


def _log_action(action_id: str, result: dict[str, Any], transcript: str | None) -> None:
    record = {
        "tool": "app_action", "action": action_id, "ok": result["ok"],
        "app": result.get("app"), "error": result.get("errore"),
    }
    if transcript:
        record["transcript"] = transcript[:300]
    print("PHIS_APP_REQUEST | " + json.dumps(record, ensure_ascii=False), flush=True)


# --- Esecuzione azioni --------------------------------------------------------

def _send_vk(vk: int) -> None:
    """Premere e rilasciare un tasto virtuale (multimedia/volume)."""
    if os.name != "nt":
        raise RuntimeError("I tasti multimediali sono disponibili solo su Windows.")
    user32 = ctypes.windll.user32
    user32.keybd_event(vk, 0, 0, 0)
    user32.keybd_event(vk, 0, 2, 0)  # KEYEVENTF_KEYUP


def _open_uri(uri: str) -> None:
    allowed = re.match(r"^(?:ms-settings:|spotify:|discord://|ms-teams:|msteams:)", uri, re.I)
    if not allowed and not _is_teams_url(uri):
        raise ValueError("URI non consentito.")
    os.startfile(uri)


def _is_teams_url(uri: str) -> bool:
    if not tools._validated_web_url(uri):
        return False
    from urllib.parse import urlsplit
    parsed = urlsplit(uri)
    return parsed.scheme.lower() == "https" and parsed.hostname in {
        "teams.microsoft.com", "teams.live.com"}


_CMD_META_RE = re.compile(r'[&|^%<>!"\r\n\x00]')


def _validate_cmd_script_args(args: list[str]) -> None:
    """Rifiuta caratteri interpretati da cmd.exe negli argomenti verso .cmd/.bat."""
    for arg in args:
        text = str(arg)
        if _CMD_META_RE.search(text):
            raise ValueError(
                "Argomento non consentito per script .cmd/.bat: contiene caratteri speciali della shell."
            )


def _popen_cli(exe: str, args: list[str]) -> None:
    """Lancia un eseguibile o script .cmd/.bat senza shell=True e bloccando metacaratteri cmd."""
    exe_str = str(exe)
    safe_args = [str(a) for a in args]
    if exe_str.lower().endswith((".cmd", ".bat")):
        _validate_cmd_script_args(safe_args)
    subprocess.Popen([exe_str, *safe_args], shell=False)


def _wrap_open_app(app_key: str, action_id: str, app_label: str) -> dict[str, Any]:
    res = tools.open_app(app_key)
    if res["ok"]:
        return _result(action_id, True, res["message"], app=app_label or res.get("app"))
    return _result(action_id, False, error=res.get("error") or "App non trovata.",
                   app=app_label)


def _reuse_browser_window(query_or_url: str) -> str | None:
    """Se una finestra browser con quei termini e' gia' aperta, la porta
    in primo piano e ritorna il titolo; altrimenti None."""
    if os.name != "nt":
        return None
    terms = tools._browser_window_terms(query_or_url)
    found = tools._find_open_page_window(terms)
    if found is not None:
        hwnd, title = found
        if tools._focus_window(hwnd):
            return title
    return None


def _browser_exe(browser_key: str, *, allow_launch_fallback: bool = True
                 ) -> tuple[str | None, str]:
    """Percorso eseguibile del browser (o None) e la sua etichetta.

    Con allow_launch_fallback=True, se l'exe non e' trovato ma l'app e'
    installata, open_app la avvia e si ritorna "__launched__".
    """
    key = config.normalize_app_key(browser_key)
    key = {"google chrome": "chrome", "ms edge": "edge",
           "microsoft edge": "edge"}.get(key, key)
    engine = CATALOG["search_engines"].get(key)
    if engine is None:
        return None, key
    if key == "brave":
        exe = tools._find_brave_executable()
        if exe:
            return exe, engine["label"]
    exe_name = engine.get("exe", "")
    path = tools._find_executable(exe_name) if exe_name else None
    if path is not None:
        return str(path), engine["label"]
    if not allow_launch_fallback:
        return None, engine["label"]
    # Ripiego: prova a risolvere il nome dell'app via menu Start/App Paths.
    fallback = tools.open_app(key)
    if fallback["ok"]:
        # open_app ha gia' lanciato il browser: lo segnaliamo come apertura.
        return "__launched__", engine["label"]
    return None, engine["label"]


def _browser_search_url(engine_key: str, query: str) -> str | None:
    engine = CATALOG["search_engines"].get(config.normalize_app_key(engine_key))
    if engine is None:
        return None
    return engine["search_url"] + quote(query.strip(), safe="")


# --- Azioni -------------------------------------------------------------------

def _act_settings_page(params: dict[str, Any]) -> dict[str, Any]:
    page = config.normalize_app_key(params.get("page", ""))
    if page in {"windows", "sistema", "del", "di", "pc", "del pc", "impostazioni"}:
        uri, label = "ms-settings:", "Impostazioni"
    else:
        uri = CATALOG["settings_pages"].get(page)
        if uri is None:
            known = ", ".join(sorted(CATALOG["settings_pages"])[:14])
            return _result("settings.open_page", False,
                           error=f"Non conosco la pagina «{params.get('page', '')}» "
                                 f"delle impostazioni. Posso aprire: {known}.")
        label = tools._pretty_name(page.replace("-", " "))
    try:
        _open_uri(uri)
    except OSError as exc:
        return _result("settings.open_page", False,
                       error=f"Non riesco ad aprire «{label}»: {exc}", app=label)
    return _result("settings.open_page", True,
                   message=f"Aperta la pagina delle impostazioni: {label}.",
                   app=label)


def _act_browser_open(params: dict[str, Any]) -> dict[str, Any]:
    browser = str(params.get("browser", ""))
    exe, label = _browser_exe(browser)
    if exe == "__launched__":
        return _result("browser.open", True, f"Avviato {label}.", app=label)
    if exe is None:
        return _result("browser.open", False,
                       error=f"Non trovo il browser «{browser}».", app=browser)
    try:
        _popen_cli(exe, [])
    except OSError as exc:
        return _result("browser.open", False,
                       error=f"Non riesco ad avviare {label}: {exc}", app=label)
    return _result("browser.open", True, f"Avviato {label}.", app=label)


def _act_browser_search(params: dict[str, Any]) -> dict[str, Any]:
    browser = str(params.get("browser", ""))
    query = str(params.get("query", "")).strip()
    engine_key = config.normalize_app_key(browser)
    url = _browser_search_url(engine_key, query)
    label = (CATALOG["search_engines"].get(engine_key) or {}).get("label", browser)
    if not query or url is None:
        return _result("browser.search", False,
                       error=f"Non so cercare con «{browser}».", app=label)
    title = _reuse_browser_window(query)
    if title:
        return _result("browser.search", True,
                       message=f"Portata in primo piano la finestra già aperta: {title[:120]}",
                       app=label)
    exe, label = _browser_exe(browser)
    if exe == "__launched__":
        return _result("browser.search", True,
                       message=f"Avviato {label}; la ricerca «{query}» va aperta a mano.",
                       app=label)
    if exe is None:
        return _result("browser.search", False,
                       error=f"Non trovo il browser «{label}».", app=label)
    try:
        _popen_cli(exe, [url])
    except OSError as exc:
        return _result("browser.search", False,
                       error=f"Non riesco ad avviare {label}: {exc}", app=label)
    return _result("browser.search", True,
                   message=f"Aperta la ricerca «{query}» in {label}.", app=label)


def _act_browser_open_url(params: dict[str, Any]) -> dict[str, Any]:
    browser = str(params.get("browser", ""))
    url = str(params.get("url", "")).strip()
    engine_key = config.normalize_app_key(browser)
    label = (CATALOG["search_engines"].get(engine_key) or {}).get("label", browser)
    if not re.match(r"^https?://", url, re.I):
        url = "https://" + url
    if not tools._validated_web_url(url):
        return _result("browser.open_url", False, error="URL web non valido.")
    title = _reuse_browser_window(url)
    if title:
        return _result("browser.open_url", True,
                       message=f"Portata in primo piano la finestra già aperta: {title[:120]}",
                       app=label)
    exe, label = _browser_exe(browser)
    if exe == "__launched__":
        return _result("browser.open_url", True,
                       message=f"Avviato {label}; apri a mano {url}.", app=label)
    if exe is None:
        return _result("browser.open_url", False,
                       error=f"Non trovo il browser «{label}».", app=label)
    try:
        _popen_cli(exe, [url])
    except OSError as exc:
        return _result("browser.open_url", False,
                       error=f"Non riesco ad avviare {label}: {exc}", app=label)
    return _result("browser.open_url", True,
                   message=f"Aperto {url} in {label}.", app=label)


def _act_browser_new_tab(params: dict[str, Any]) -> dict[str, Any]:
    browser = str(params.get("browser", "")).strip()
    engine_key = config.normalize_app_key(browser)
    if not browser or engine_key not in CATALOG["search_engines"]:
        # Nessun browser specificato: nuova scheda del browser predefinito.
        try:
            if not webbrowser.open_new_tab("about:blank"):
                raise OSError("nessun browser predefinito")
        except Exception as exc:
            return _result("browser.new_tab", False,
                           error=f"Non riesco ad aprire una nuova scheda: {exc}")
        return _result("browser.new_tab", True,
                       message="Aperta una nuova scheda nel browser predefinito.")
    exe, label = _browser_exe(browser)
    if exe == "__launched__":
        return _result("browser.new_tab", True,
                       message=f"Avviato {label}.", app=label)
    if exe is None:
        return _result("browser.new_tab", False,
                       error=f"Non trovo il browser «{label}».", app=label)
    try:
        _popen_cli(exe, [])
    except OSError as exc:
        return _result("browser.new_tab", False,
                       error=f"Non riesco ad avviare {label}: {exc}", app=label)
    return _result("browser.new_tab", True,
                   message=f"Avviato {label}.", app=label)


def _act_browser_incognito(params: dict[str, Any]) -> dict[str, Any]:
    browser = str(params.get("browser", "")).strip()
    url = str(params.get("url", "")).strip()
    engine_key = config.normalize_app_key(browser)
    if not browser or engine_key not in CATALOG["search_engines"]:
        # Incognito senza browser: solo exe reali, niente lanci di comodo.
        exe, label = _browser_exe("brave", allow_launch_fallback=False)
        if exe is None:
            exe, label = _browser_exe("chrome", allow_launch_fallback=False)
        if exe is None:
            return _result("browser.incognito", False,
                           error="Non trovo un browser per la finestra privata.")
    else:
        exe, label = _browser_exe(browser, allow_launch_fallback=False)
    if exe == "__launched__":
        return _result("browser.incognito", True,
                       message=f"Avviato {label}; la modalità privata va aperta a mano.",
                       app=label)
    if exe is None:
        return _result("browser.incognito", False,
                       error=f"Non trovo il browser «{label}».", app=label)
    args = ["--incognito"]
    if url:
        args.append(url if re.match(r"^https?://", url, re.I) else "https://" + url)
    try:
        _popen_cli(exe, args)
    except OSError as exc:
        return _result("browser.incognito", False,
                       error=f"Non riesco ad avviare {label}: {exc}", app=label)
    return _result("browser.incognito", True,
                   message=f"Aperta la finestra privata in {label}.", app=label)


def _act_spotify_open(_params: dict[str, Any]) -> dict[str, Any]:
    return _wrap_open_app("spotify", "spotify.open", "Spotify")


def _act_spotify_search(params: dict[str, Any]) -> dict[str, Any]:
    query = str(params.get("query", "")).strip()
    if not query:
        return _result("spotify.search", False, error="Indicami cosa cercare su Spotify.")
    play_intent = bool(params.get("play_intent"))
    uri = "spotify:search:" + quote(query, safe="")
    try:
        _open_uri(uri)
    except OSError as exc:
        # spotify: non registrato: prova ad aprire l'app e poi la ricerca.
        opened = tools.open_app("spotify")
        if not opened["ok"]:
            return _result("spotify.search", False,
                           error=f"Spotify non è raggiungibile: {exc}", app="Spotify")
        message = (f"Spotify aperto; non posso riprodurre «{query}» direttamente, "
                   "ma puoi cercarlo nell'app." if play_intent else
                   f"Spotify aperto; cerca «{query}» nell'app.")
        return _result("spotify.search", True, message=message, app="Spotify")
    if play_intent:
        message = (f"Non posso avviare un brano specifico su Spotify; "
                   f"ho aperto la ricerca «{query}».")
    else:
        message = f"Aperta la ricerca «{query}» su Spotify."
    return _result("spotify.search", True, message=message, app="Spotify")


def _act_media(action_id: str, _params: dict[str, Any]) -> dict[str, Any]:
    vk = _MEDIA_VK.get(action_id)
    if vk is None:
        return _result(action_id, False, error="Azione multimediale sconosciuta.")
    try:
        _send_vk(vk)
    except (OSError, RuntimeError) as exc:
        return _result(action_id, False, error=f"Tasto multimediale non inviato: {exc}")
    return _result(action_id, True, message=_MEDIA_MESSAGES[action_id])


def _code_executable() -> str | None:
    for candidate in (shutil.which("code"), shutil.which("code.cmd")):
        if candidate:
            return candidate
    local = (Path(os.environ.get("LOCALAPPDATA", ""))
             / "Programs" / "Microsoft VS Code" / "bin" / "code.cmd")
    if local.is_file():
        return str(local)
    return None


def _safe_vscode_target(path: Path) -> Path | None:
    try:
        resolved = tools._within_roots(path, config.ALLOWED_READ_ROOTS)
        if any(part.casefold() == ".runtime" for part in resolved.parts):
            return None
        return resolved if resolved.exists() else None
    except (OSError, RuntimeError, tools.ToolError):
        return None


def _resolve_vscode_target(target: str) -> tuple[str | None, str | None]:
    """Risolve un progetto/cartella/file per VS Code.

    Ritorna (path, nome_progetto). Prova: progetti configurati, percorso
    esistente, cartelle omonime sotto le radici consentite (profondita' max 5).
    """
    key = config.normalize_app_key(target)
    projects = {config.normalize_app_key(k): v
                for k, v in CATALOG["vscode_projects"].items()}
    if key in projects:
        path = _safe_vscode_target(Path(projects[key]).expanduser())
        if path is not None:
            return str(path), target
        return None, f"progetto «{target}» (percorso non trovato: {projects[key]})"
    candidate = _safe_vscode_target(Path(target).expanduser())
    if candidate is not None:
        return str(candidate), candidate.name
    wanted = key
    for root in config.ALLOWED_READ_ROOTS:
        direct = root / target
        safe_direct = _safe_vscode_target(direct)
        if safe_direct is not None and safe_direct.is_dir():
            return str(safe_direct), safe_direct.name
        visited = 0
        for current, dirs, _files in os.walk(root):
            visited += 1
            if visited > 20000:
                break
            dirs[:] = [d for d in dirs
                       if d not in {".git", ".venv", "node_modules", "__pycache__",
                                    ".runtime", "models"}]
            for dirname in dirs:
                if config.normalize_app_key(dirname) == wanted:
                    found = _safe_vscode_target(Path(current, dirname))
                    if found is not None:
                        return str(found), dirname
            if len(Path(current).relative_to(root).parts) >= 5:
                dirs[:] = []
    return None, None


def _act_vscode_open(_params: dict[str, Any]) -> dict[str, Any]:
    exe = _code_executable()
    if exe is None:
        return _result("vscode.open", False,
                       error="Non trovo il comando 'code' di VS Code nel PATH "
                             "né in %LOCALAPPDATA%\\Programs\\Microsoft VS Code.")
    try:
        _popen_cli(exe, [])
    except OSError as exc:
        return _result("vscode.open", False, error=f"Non riesco ad avviare VS Code: {exc}")
    return _result("vscode.open", True, message="Avviato VS Code.", app="VS Code")


def _act_vscode_new_window(_params: dict[str, Any]) -> dict[str, Any]:
    exe = _code_executable()
    if exe is None:
        return _result("vscode.new_window", False,
                       error="Non trovo il comando 'code' di VS Code nel PATH.")
    try:
        _popen_cli(exe, ["-n"])
    except OSError as exc:
        return _result("vscode.new_window", False,
                       error=f"Non riesco ad aprire una nuova finestra: {exc}")
    return _result("vscode.new_window", True,
                   message="Aperta una nuova finestra di VS Code.", app="VS Code")


def _act_vscode_open_target(params: dict[str, Any]) -> dict[str, Any]:
    target = str(params.get("target", "")).strip()
    if not target:
        return _result("vscode.open_target", False, error="Indicami cosa aprire in VS Code.")
    exe = _code_executable()
    if exe is None:
        return _result("vscode.open_target", False,
                       error="Non trovo il comando 'code' di VS Code nel PATH.")
    path, label = _resolve_vscode_target(target)
    if path is None:
        known = ", ".join(CATALOG["vscode_projects"]) or "nessuno configurato"
        return _result("vscode.open_target", False,
                       error=f"Non trovo «{target}» tra progetti e cartelle. "
                             f"Progetti noti: {known}.")
    try:
        _popen_cli(exe, [path])
    except OSError as exc:
        return _result("vscode.open_target", False,
                       error=f"Non riesco ad aprire {label} in VS Code: {exc}",
                       app="VS Code")
    return _result("vscode.open_target", True,
                   message=f"Aperto {label} in VS Code.", app="VS Code")


def _act_discord_open(_params: dict[str, Any]) -> dict[str, Any]:
    res = tools.open_app("discord")
    if res["ok"]:
        return _result("discord.open", True, res["message"], app="Discord")
    try:
        _open_uri("discord://")
        return _result("discord.open", True,
                       message="Aperto Discord.", app="Discord")
    except OSError as exc:
        return _result("discord.open", False,
                       error=f"Non riesco ad aprire Discord: {exc}", app="Discord")


def _act_teams_open(_params: dict[str, Any]) -> dict[str, Any]:
    for uri in ("ms-teams:", "msteams:"):
        try:
            _open_uri(uri)
            return _result("teams.open", True,
                           message="Aperto Microsoft Teams.", app="Microsoft Teams")
        except OSError:
            continue
    for name in ("ms teams", "microsoft teams", "teams"):
        res = tools.open_app(name)
        if res["ok"]:
            return _result("teams.open", True, res["message"], app="Microsoft Teams")
    return _result("teams.open", False,
                   error="Non trovo Microsoft Teams (né ms-teams: né msteams:).",
                   app="Microsoft Teams")


def _act_teams_meeting(params: dict[str, Any]) -> dict[str, Any]:
    url = str(params.get("url", "")).strip()
    if not _is_teams_url(url):
        return _result("teams.meeting", False, error="Link Teams non valido.")
    try:
        _open_uri(url)
    except OSError as exc:
        return _result("teams.meeting", False,
                       error=f"Non riesco ad aprire il link della riunione: {exc}")
    return _result("teams.meeting", True,
                   message="Aperto il link della riunione Teams.", app="Microsoft Teams")


# --- Registry -----------------------------------------------------------------

_ACTIONS: dict[str, dict[str, Any]] = {
    "settings.open_page": {"level": 1, "run": _act_settings_page},
    "browser.open": {"level": 1, "run": _act_browser_open},
    "browser.search": {"level": 1, "run": _act_browser_search},
    "browser.open_url": {"level": 1, "run": _act_browser_open_url},
    "browser.new_tab": {"level": 1, "run": _act_browser_new_tab},
    "browser.incognito": {"level": 1, "run": _act_browser_incognito},
    "spotify.open": {"level": 1, "run": _act_spotify_open},
    "spotify.search": {"level": 1, "run": _act_spotify_search},
    "media.play_pause": {"level": 1, "run": lambda p: _act_media("media.play_pause", p)},
    "media.next": {"level": 1, "run": lambda p: _act_media("media.next", p)},
    "media.prev": {"level": 1, "run": lambda p: _act_media("media.prev", p)},
    "media.vol_up": {"level": 1, "run": lambda p: _act_media("media.vol_up", p)},
    "media.vol_down": {"level": 1, "run": lambda p: _act_media("media.vol_down", p)},
    "media.mute": {"level": 1, "run": lambda p: _act_media("media.mute", p)},
    "vscode.open": {"level": 1, "run": _act_vscode_open},
    "vscode.new_window": {"level": 1, "run": _act_vscode_new_window},
    "vscode.open_target": {"level": 1, "run": _act_vscode_open_target},
    "discord.open": {"level": 1, "run": _act_discord_open},
    "teams.open": {"level": 1, "run": _act_teams_open},
    "teams.meeting": {"level": 1, "run": _act_teams_meeting},
}


def execute(action_id: str, params: dict[str, Any] | None = None,
            *, transcript: str | None = None) -> dict[str, Any]:
    """Esegue un'azione del catalogo e logga PHIS_APP_REQUEST."""
    spec = _ACTIONS.get(action_id)
    if spec is None:
        result = _result(action_id, False, error="Azione non riconosciuta.")
    else:
        try:
            result = spec["run"](params or {})
        except Exception as exc:  # noqa: BLE001 - boundary onesto
            result = _result(action_id, False,
                             error=f"{type(exc).__name__}: {exc}"[:300])
    _log_action(action_id, result, transcript)
    return result


def action_level(action_id: str) -> int:
    return int(_ACTIONS.get(action_id, {}).get("level", 3))


def action_preview(action_id: str, params: dict[str, Any]) -> str:
    """Anteprima breve per le richieste di conferma (livelli 2-3)."""
    labels = {
        "settings.open_page": f"Apro le impostazioni: {params.get('page', '')}",
        "browser.search": f"Cerco «{params.get('query', '')}» in {params.get('browser', '')}",
        "browser.open_url": f"Apro {params.get('url', '')} in {params.get('browser', '')}",
        "browser.new_tab": "Apro una nuova scheda",
        "browser.incognito": "Apro una finestra privata",
        "spotify.open": "Apro Spotify",
        "spotify.search": f"Cerco «{params.get('query', '')}» su Spotify",
        "media.play_pause": "Controllo la riproduzione multimediale",
        "media.next": "Brano successivo",
        "media.prev": "Brano precedente",
        "media.vol_up": "Alzo il volume",
        "media.vol_down": "Abbasso il volume",
        "media.mute": "Attivo/disattivo il muto",
        "vscode.open": "Avvio VS Code",
        "vscode.new_window": "Apro una nuova finestra di VS Code",
        "vscode.open_target": f"Apro {params.get('target', '')} in VS Code",
        "discord.open": "Apro Discord",
        "teams.open": "Apro Microsoft Teams",
        "teams.meeting": "Apro il link della riunione Teams",
    }
    return labels.get(action_id, f"Azione «{action_id}»") + ". Confermi?"


# --- Riconoscimento intent ----------------------------------------------------

_LEAD = (r"^(?:per favore\s+|per piacere\s+|posso\s+|potresti\s+|puoi\s+|"
         r"per me\s+|hey\s+|ehi\s+)?")
_VERBS = r"(?:apri|aprimi|avvia|lancia|mostra|vai a|portami a|portami in|"
_OPEN_VERB = r"(?:apri|aprimi|avvia|lancia|mostra|portami)"
_BROWSERS_RE = "|".join(
    sorted((re.escape(k) for k in CATALOG["search_engines"]), key=len, reverse=True))
_SITES_RE = "|".join(
    sorted((re.escape(k) for k in CATALOG["sites"]), key=len, reverse=True))
_VSCODE_NAMES = r"(?:vs ?code|visual studio code|vscode|\bcode\b)"
_TEAMS_URL_RE = re.compile(
    r"https?://(?:teams\.microsoft\.com|teams\.live\.com)/\S+", re.IGNORECASE)
_MEDIA_LOOKUP: dict[str, str] = {}
for _phrase_key, _action in _MEDIA_ACTION_FOR_PHRASE.items():
    for _phrase in CATALOG["media_phrases"].get(_phrase_key, []):
        _MEDIA_LOOKUP.setdefault(config.normalize_app_key(_phrase), _action)


def _media_intent(command: str) -> str | None:
    words = [w for w in config.normalize_app_key(command).split()
             if w not in _MEDIA_LEAD_FILLER]
    # Togli parole coda generiche ("la musica", "per favore"...).
    while len(words) > 1 and words[-1] in _MEDIA_TAIL_FILLER:
        words.pop()
    while words and words[0] in _MEDIA_LEAD_FILLER:
        words.pop(0)
    phrase = " ".join(words)
    return _MEDIA_LOOKUP.get(phrase)


def match_intent(command: str) -> tuple[str, dict[str, Any]] | None:
    """Riconosce un'azione del catalogo; None se la frase non corrisponde."""
    text = str(command or "").strip()
    if not text or len(text) > 400:
        return None
    norm = config.normalize_app_key(text)

    # Link riunione Teams: il dominio basta, niente ambiguita'.
    teams_url = _TEAMS_URL_RE.search(text)
    if teams_url:
        return "teams.meeting", {"url": teams_url.group(0)}

    # --- Impostazioni Windows: pagina specifica ---
    m = re.match(
        _LEAD + r"(?:(?:apri|aprimi|avvia|lancia|mostra|vai a|portami a|portami in)\s+)?"
        r"(?:le\s+|la\s+)?impostazioni(?:\s+(?:di|del|della|per|su|del pc|windows))?\s+"
        r"(.+?)[.!,\s]*$", text, re.IGNORECASE)
    if not m:
        m = re.match(
            _LEAD + r"(?:apri|aprimi|avvia|lancia|mostra|vai a|portami a|portami in)\s+"
            r"(?:la\s+)?pagina\s+(?:delle\s+|dei\s+)?impostazioni(?:\s+(?:di|del|della|per))?\s+"
            r"(.+?)[.!,\s]*$", text, re.IGNORECASE)
    if m:
        page = m.group(1).strip()
        page_key = config.normalize_app_key(page)
        if page_key in CATALOG["settings_pages"] or page_key in {
                "windows", "sistema", "pc", "del pc", "impostazioni", "di sistema"}:
            return "settings.open_page", {"page": page}
        # Pagina sconosciuta: lo segnala l'azione (elenca le pagine note).
        return "settings.open_page", {"page": page}

    # --- Spotify ---
    m = re.match(
        _LEAD + r"(?:(?:cerca|cercami|trova)\s+(.+?)\s+(?:su|in|nel|nello|sullo)\s+spotify"
        r"|spotify\s+(?:cerca|cercami|trova)\s+(.+?)"
        r"|(?:riproduci|metti|avvia|riprendi)\s+(.+?)\s+(?:su|in)\s+spotify"
        r"|apri\s+spotify\s+e\s+cerca\s+(.+?))[.!,\s]*$", text, re.IGNORECASE)
    if m:
        query = next((g for g in m.groups() if g), "").strip()
        play = m.group(3) is not None
        return "spotify.search", {"query": query, "play_intent": play}
    if re.match(_LEAD + r"apri\s+spotify\b[.!,\s]*$", text, re.IGNORECASE):
        return "spotify.open", {}

    # --- Discord / Teams ---
    if re.match(_LEAD + r"apri\s+discord\b[.!,\s]*$", text, re.IGNORECASE) or \
            re.match(_LEAD + r"(?:avvia|lancia)\s+discord\b[.!,\s]*$", text, re.IGNORECASE):
        return "discord.open", {}
    if re.match(_LEAD + r"apri\s+(?:ms\s?)?teams\b[.!,\s]*$", text, re.IGNORECASE):
        return "teams.open", {}

    # --- VS Code ---
    m = re.match(
        _LEAD + r"apri\s+nuova finestra\s+(?:in|con|per|su|tramite)?\s*"
        + _VSCODE_NAMES + r"[.!,\s]*$", text, re.IGNORECASE)
    if m:
        return "vscode.new_window", {}
    m = re.match(
        _LEAD + r"apri\s+" + _VSCODE_NAMES + r"[.!,\s]*$", text, re.IGNORECASE)
    if m:
        return "vscode.open", {}
    m = re.match(
        _LEAD + r"apri\s+(?:la\s+|il\s+|lo\s+)?(?:cartella|progetto|file|directory|repo)\s+"
        r"(.+?)\s+(?:in|con|usando|tramite|per)\s+" + _VSCODE_NAMES + r"[.!,\s]*$",
        text, re.IGNORECASE)
    if m:
        return "vscode.open_target", {"target": m.group(1).strip()}
    m = re.match(
        _LEAD + r"apri\s+(.+?)\s+(?:in|con|usando|tramite)\s+" + _VSCODE_NAMES + r"[.!,\s]*$",
        text, re.IGNORECASE)
    if m:
        target = m.group(1).strip()
        # Solo se e' un progetto noto o un percorso plausibile: evita di
        # catturare "apri github in vscode" come cartella.
        if config.normalize_app_key(target) in {
                config.normalize_app_key(k) for k in CATALOG["vscode_projects"]} \
                or Path(target).expanduser().exists():
            return "vscode.open_target", {"target": target}

    # --- Browser: azioni composte e specifiche ---
    m = re.match(
        _LEAD + r"apri\s+(" + _BROWSERS_RE + r")\s+e\s+(?:cerca|cercami|googla)\s+"
        r"(.+?)[.!,\s]*$", text, re.IGNORECASE)
    if m:
        return "browser.search", {"browser": m.group(1), "query": m.group(2).strip()}
    m = re.match(
        _LEAD + r"cerca\s+(.+?)\s+su\s+(" + _BROWSERS_RE + r")[.!,\s]*$",
        text, re.IGNORECASE)
    if m:
        return "browser.search", {"browser": m.group(2), "query": m.group(1).strip()}
    m = re.match(
        _LEAD + r"(?:" + "(" + _BROWSERS_RE + r")" + r")\s+cerca\s+(.+?)[.!,\s]*$",
        text, re.IGNORECASE)
    if m:
        return "browser.search", {"browser": m.group(1), "query": m.group(2).strip()}
    m = re.match(
        _LEAD + r"(?:apri\s+)?(?:una\s+)?nuova scheda(?:\s+(?:in|su|con|per)\s+("
        + _BROWSERS_RE + r"))?[.!,\s]*$", text, re.IGNORECASE)
    if m:
        return "browser.new_tab", {"browser": m.group(1) or ""}
    m = re.match(
        _LEAD + r"(?:apri\s+)?finestra\s+(?:privata|anonima|incognito)"
        r"(?:\s+(?:in|su|con|per)\s+(" + _BROWSERS_RE + r"))?[.!,\s]*$",
        text, re.IGNORECASE)
    if m:
        return "browser.incognito", {"browser": m.group(1) or "", "url": ""}
    m = re.match(
        _LEAD + r"(?:apri\s+)?(?:in|su|con)\s+(" + _BROWSERS_RE + r")\s+"
        r"(?:in\s+)?(?:modalita\s+)?(?:privata|anonima|incognito)[.!,\s]*$",
        text, re.IGNORECASE)
    if m:
        return "browser.incognito", {"browser": m.group(1), "url": ""}
    m = re.match(
        _LEAD + r"apri\s+(https?://\S+|www\.\S+|\S+\.(?:com|it|net|org|io|dev|ai|app)\S*)"
        r"\s+(?:in|con|su)\s+(" + _BROWSERS_RE + r")[.!,\s]*$",
        text, re.IGNORECASE)
    if m:
        return "browser.open_url", {"url": m.group(1), "browser": m.group(2)}
    m = re.match(
        _LEAD + r"apri\s+(" + _SITES_RE + r")\s+(?:in|con|su)\s+(" + _BROWSERS_RE + r")"
        r"[.!,\s]*$", text, re.IGNORECASE)
    if m:
        site = CATALOG["sites"].get(config.normalize_app_key(m.group(1)))
        if site:
            return "browser.open_url", {"url": site, "browser": m.group(2)}
    m = re.match(
        _LEAD + r"apri\s+(" + _BROWSERS_RE + r")[.!,\s]*$", text, re.IGNORECASE)
    if m:
        return "browser.open", {"browser": m.group(1), "label": m.group(1)}

    # --- Media (frasi esatte dopo normalizzazione) ---
    media_action = _media_intent(command)
    if media_action:
        return media_action, {}

    return None
