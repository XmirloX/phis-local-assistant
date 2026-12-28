"""Allow-listed OS tools and the Level 1/2/3 permission gate."""
from __future__ import annotations

import ctypes
import difflib
import fnmatch
import json
import os
import re
import shlex
import subprocess
import tempfile
import time
import urllib.parse
import webbrowser
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Callable

import psutil

import config

Confirmation = Callable[[int, str], bool]

TOOL_SCHEMAS = [
    {"type": "function", "function": {"name": "read_clipboard", "description": "Legge il testo copiato negli appunti di Windows.", "parameters": {"type": "object", "properties": {}, "required": []}}},
    {"type": "function", "function": {"name": "active_window_title", "description": "Legge il titolo della finestra attiva. NON usarlo per controllare app esterne durante la chat: in chat la finestra attiva è Phis; per elencare le finestre aperte usa list_open_windows.", "parameters": {"type": "object", "properties": {}, "required": []}}},
    {"type": "function", "function": {"name": "list_open_windows", "description": "Elenca le finestre visibili aperte su Windows con titolo e processo (es. brave.exe), escludendo Phis e le finestre di sistema.", "parameters": {"type": "object", "properties": {}, "required": []}}},
    {"type": "function", "function": {"name": "system_diagnostics", "description": "Mostra diagnostica di CPU, RAM, rete, GPU e processi con maggiore uso memoria.", "parameters": {"type": "object", "properties": {}, "required": []}}},
    {"type": "function", "function": {"name": "search_local_files", "description": "Cerca file per nome solo nelle cartelle locali consentite.", "parameters": {"type": "object", "properties": {"query": {"type": "string"}}, "required": ["query"]}}},
    {"type": "function", "function": {"name": "read_text_file", "description": "Legge un file di testo nelle cartelle locali consentite.", "parameters": {"type": "object", "properties": {"path": {"type": "string"}}, "required": ["path"]}}},
    {"type": "function", "function": {"name": "list_dir", "description": "Elenca file e cartelle di una directory (predefinita: directory di lavoro).", "parameters": {"type": "object", "properties": {"path": {"type": "string"}}, "required": []}}},
    {"type": "function", "function": {"name": "read_file_range", "description": "Legge un intervallo di righe di un file di testo consentito, con numeri di riga; UTF-8 con fallback cp1252.", "parameters": {"type": "object", "properties": {"path": {"type": "string"}, "offset": {"type": "integer"}, "max_lines": {"type": "integer"}}, "required": ["path"]}}},
    {"type": "function", "function": {"name": "replace_in_file", "description": "Sostituisce una stringa esatta e univoca in un file di testo esistente, preservando la codifica; richiede conferma vocale.", "parameters": {"type": "object", "properties": {"path": {"type": "string"}, "old_text": {"type": "string"}, "new_text": {"type": "string"}}, "required": ["path", "old_text", "new_text"]}}},
    {"type": "function", "function": {"name": "open_application", "description": "Apre un'app di Windows: prima cerca negli alias configurati (app_aliases.json), poi App Paths e collegamenti esatti del menu Start. I nomi approssimati tornano come candidati da confermare, mai aperti da soli. Include Google nel browser predefinito. NON usarlo per ricerche web o siti: usa open_url.", "parameters": {"type": "object", "properties": {"name": {"type": "string", "maxLength": 120}}, "required": ["name"]}}},
    {"type": "function", "function": {"name": "open_url", "description": "Apre un URL o cerca sul web. USA SOLO se l'utente chiede di aprire un sito o cercare ('apri','cerca','vai su'); MAI per domande sullo schermo (usa <screen_context> o list_open_windows). Se la pagina è già aperta in un browser, riusa la finestra esistente.", "parameters": {"type": "object", "properties": {"target": {"type": "string", "maxLength": 500, "description": "URL (es. https://example.com) oppure testo di ricerca"}, "engine": {"type": "string", "enum": ["auto", "google", "brave"], "description": "Motore di ricerca se target non è un URL"}}, "required": ["target"]}}},
    {"type": "function", "function": {"name": "write_text_file", "description": "Crea o sostituisce un file di testo consentito; richiede conferma vocale.", "parameters": {"type": "object", "properties": {"path": {"type": "string"}, "content": {"type": "string"}}, "required": ["path", "content"]}}},
    {"type": "function", "function": {"name": "type_text", "description": "Scrive testo nella finestra attiva senza premere Invio; richiede conferma vocale con anteprima esatta. NON usarlo per saluti, comandi generici o parole singole come 'dimmi': solo per digitare un testo specifico richiesto dall'utente.", "parameters": {"type": "object", "properties": {"text": {"type": "string", "maxLength": 500}}, "required": ["text"]}}},
    {"type": "function", "function": {"name": "terminate_process", "description": "Termina un processo identificato da PID; richiede conferma vocale.", "parameters": {"type": "object", "properties": {"pid": {"type": "integer"}}, "required": ["pid"]}}},
    {"type": "function", "function": {"name": "run_powershell", "description": "Esegue una singola istruzione PowerShell nella sola whitelist di lettura. Tutto il resto (inclusi alias e percorsi bloccati) viene rifiutato.", "parameters": {"type": "object", "properties": {"command": {"type": "string"}}, "required": ["command"]}}},
    {"type": "function", "function": {"name": "delete_path", "description": "Elimina un percorso; disabilitato per default e soggetto a doppia conferma esplicita.", "parameters": {"type": "object", "properties": {"path": {"type": "string"}}, "required": ["path"]}}},
    {"type": "function", "function": {"name": "lock_computer", "description": "Blocca la sessione Windows corrente; lo sblocco richiede l'accesso Windows.", "parameters": {"type": "object", "properties": {}, "required": []}}},
]

# --- Classifier "senza tool" e bundle di schemi -------------------------
# Scelgono quali schemi mandare a Ollama per ridurre il prefill. L'ordine
# dentro ogni bundle segue TOOL_SCHEMAS (deterministico) così il prefisso
# resta identico tra turni dello stesso ambito e la cache KV continua a
# colpire. In caso di dubbio si torna sempre a TOOL_SCHEMAS completi.

_SMALLTALK_RE = re.compile(
    r"^(ciao|salve|buongiorno|buonasera|hey|ehi|ok|okay|grazie|perfetto|"
    r"capito|dimmi|dai|beh|allora|eh|mh|come stai|come va|che ore|"
    r"che tempo|come ti chiami|chi sei|cosa puoi fare|cosa sai fare|"
    r"aiutami|parlami|dimmi pure|sei lì|ci sei|"
    r"perch[eé]|perche\b|chi ha|quanti|quante|cosa significa|"
    r"che linguaggio|sei sicuro|racconti|raccontami|mi racconti|"
    r"mi sai dire|sai dirmi|traduci|tradurre|translate|"
    r"dimmi una|come si fa|cos['’]e|cosa è|cosa e\b)",
    re.IGNORECASE,
)

_ACTION_RE = re.compile(
    r"(apri|aprire|aprimi|chiudi|chiudere|termina|terminare|elimina|"
    r"eliminare|cancella|cancellare|sostituisc|sostitui|incolla|incollare|"
    r"digita|digitare|esegui|eseguire|lancia|lanciare|avvia|avviare|"
    r"mostra|mostrami|mostrare|elenca|elencare|leggi|leggere|leggimi|"
    r"scrivi|scrivere|cerca|cercare|trova|trovare|apert[oaie]|finestr|"
    r"scherm|vedi|vedere|vedimi|applicaz|\bapp\b|program(?:ma|mi|mo|s)?\b|"
    r"browser|chrome|edge|spotify|notepad|blocco note|cartella|directory|"
    r"file|documento|sito|url|\bweb\b|internet|pagina|link|google|brave|"
    r"motore|diagnostic|\bram\b|\bcpu\b|\bgpu\b|memoria|powershell|"
    r"comando|blocca|bloccare|appunt|clipboard|copiat|process|pid|"
    r"windows|disk|disco)",
    re.IGNORECASE,
)

TOOL_BUNDLES = {
    "web": {"open_url"},
    "files": {
        "search_local_files", "read_text_file", "list_dir",
        "read_file_range", "replace_in_file", "write_text_file",
        "delete_path",
    },
    "apps": {
        "open_application", "list_open_windows", "active_window_title",
        "terminate_process", "type_text",
    },
    "system": {
        "read_clipboard", "system_diagnostics", "run_powershell",
        "lock_computer",
    },
}

_BUNDLE_RULES = (
    ("files", re.compile(
        r"(file|cartella|directory|leggi|scrivi il|sostituisci|elimina|"
        r"cancella il|cerca il file|nella cartella)", re.I)),
    ("web", re.compile(
        r"(sito|url|sul web|internet|motore di ricerca|google|brave|"
        r"pagina web|vai su|cerca online)", re.I)),
    ("apps", re.compile(
        r"(finestr|scherm|applicaz|app |program|notepad|spotify|chrome|"
        r"edge|browser|apri|chiudi|termina|processo|pid|digit|"
        r"scrivi nel|blocco note|scrivi ')", re.I)),
    ("system", re.compile(
        r"(diagnostic|ram|cpu|gpu|memoria|powershell|comando|blocca|"
        r"appunti|clipboard|copiato)", re.I)),
)


def needs_tools(command: str) -> bool:
    """True se il comando richiede probabilmente un tool.

    Qualsiasi indizio d'azione vince sul smalltalk: in dubbio => True.
    """
    text = str(command or "").strip()
    if not text:
        return False
    if _ACTION_RE.search(text):
        return True
    return not bool(_SMALLTALK_RE.search(text))


def select_bundle(command: str) -> str | None:
    """Nome del bundle più probabile oppure None (=> tutti i tool)."""
    text = str(command or "")
    for name, pattern in _BUNDLE_RULES:
        if pattern.search(text):
            return name
    return None


def bundle_schemas(name: str) -> list[dict[str, Any]]:
    wanted = TOOL_BUNDLES.get(name, set())
    return [s for s in TOOL_SCHEMAS if s["function"]["name"] in wanted]


def schemas_for_command(command: str) -> list[dict[str, Any]] | None:
    """Schemi tool da inviare a Ollama per questo comando (None = senza tools).

    Rispetta settings.json: tools_mode (globale + override per modello) e i
    flag tool_classifier / tool_bundles per disattivare le singole tecniche.
    """
    mode = config.current_tools_mode()
    if mode == "off":
        return None
    classifier_on = bool(config.USER_SETTINGS.get("tool_classifier", True))
    bundles_on = bool(config.USER_SETTINGS.get("tool_bundles", True))
    if mode in {"classifier", "bundles"} and classifier_on \
            and not needs_tools(command):
        return None
    if mode == "bundles" and bundles_on:
        bundle = select_bundle(command)
        if bundle:
            return bundle_schemas(bundle)
    return list(TOOL_SCHEMAS)

_READ_ONLY_PS = {"Get-Process", "Get-Service", "Get-ComputerInfo", "Get-Date", "Get-Location", "Get-Command", "Get-NetAdapter", "Get-NetIPAddress", "Get-NetRoute"}
_READ_ONLY_PS_CF = {name.casefold() for name in _READ_ONLY_PS}
_CRITICAL_PS = re.compile(
    r"(?i)(remove-item\b|clear-(?:content|item)\b|format-(?:volume|disk)\b|"
    r"clear-disk\b|initialize-disk\b|(?:^|\s)(?:reg(?:\.exe)?\s+(?:add|delete|import)|"
    r"shutdown(?:\.exe)?\b|restart-computer\b|stop-computer\b|"
    r"set-executionpolicy\b|(?:new|set|remove)-itemproperty\b.*(?:HKLM:|HKCU:|Registry::|HKEY_LOCAL_MACHINE|HKEY_CURRENT_USER))"
    r")"
)
_FORBIDDEN_PS_SYNTAX = re.compile(r"[;|&`$<>\n\r{}()]|\b(?:Invoke-Expression|IEX|EncodedCommand|FromBase64String)\b", re.I)
_FORBIDDEN_PS_PARAMS = re.compile(
    r"(?i)(?:^|\s)-(?:OutFile|OutputPath|Destination|Credential|Path|LiteralPath|FilePath|Export|InputObject|ScriptBlock|ArgumentList)\b"
)


class ToolError(RuntimeError):
    """Errore di tool con codice strutturato e flag di ritentabilita'."""

    def __init__(self, message: str, *, code: str = "TOOL_ERROR",
                 retryable: bool = False) -> None:
        super().__init__(message)
        self.code = code
        self.retryable = retryable


@dataclass
class ToolResult:
    """Contratto standard di risposta di un tool o azione del sistema.

    `data` resta il testo gia' pronto per il modello (retrocompatibile);
    `error_code`/`retryable` servono a logging, error_memory e retry.
    """

    status: str  # "ok" | "error"
    data: str | None = None
    error_code: str | None = None
    details: str | None = None
    retryable: bool = False
    tool: str = ""

    @property
    def ok(self) -> bool:
        return self.status == "ok"

    def to_model_text(self) -> str:
        """Resa testuale per il tool-result message verso il modello."""
        if self.ok:
            return str(self.data or "")
        text = f"Errore {self.error_code or 'TOOL_ERROR'}: {self.details or 'errore sconosciuto'}"
        if self.retryable:
            text += " (errore temporaneo: puoi riprovare una volta)"
        return text


def _normalize_segment(segment: str) -> str:
    """Normalizza un segmento di percorso per confronti case-insensitive sicuri su Windows."""
    value = str(segment or "").strip()
    if not value:
        return ""
    # Unita' disco Windows (es. "C:\") non vanno tagliate su ":".
    if re.match(r"^[A-Za-z]:[\\/]?$", value):
        return value.casefold()
    # Rimuove eventuali NTFS alternate data stream (es. ".env::$DATA").
    if ":" in value:
        value = value.split(":", 1)[0]
    # Su Windows punti e spazi finali vengono ignorati dal filesystem.
    value = value.rstrip(". ")
    return value.casefold()


def _is_relative_to_ci(candidate: Path, root: Path) -> bool:
    """True se candidate e' uguale a root o contenuto in root (case-insensitive)."""
    cand_parts = tuple(_normalize_segment(p) for p in candidate.parts if p)
    root_parts = tuple(_normalize_segment(p) for p in root.parts if p)
    return len(cand_parts) >= len(root_parts) and cand_parts[:len(root_parts)] == root_parts


def _is_blocked_name(name: str) -> bool:
    norm = _normalize_segment(name)
    if not norm:
        return False
    if norm in config.BLOCKED_DIR_NAMES:
        return True
    return any(fnmatch.fnmatchcase(norm, pattern.casefold()) for pattern in config.BLOCKED_FILE_PATTERNS)


def _is_blocked_single_path(candidate: Path) -> bool:
    """True se il singolo percorso (gia' normalizzato) tocca una cartella o file bloccati."""
    for part in candidate.parts:
        if _is_blocked_name(part):
            return True
    project_root = config.ROOT.expanduser().resolve(strict=False)
    if _is_relative_to_ci(candidate, project_root):
        rel_parts = candidate.parts[len(project_root.parts):]
        if rel_parts and _normalize_segment(rel_parts[0]) in config.BLOCKED_PROJECT_DIR_NAMES:
            return True
    return False


def _lexical_abs_path(path: str | Path) -> Path:
    """Percorso assoluto con risoluzione di '.'/'..' senza seguire i symlink."""
    return Path(os.path.abspath(str(Path(path).expanduser())))


def _is_blocked_path(path: str | Path) -> bool:
    """Controlla sia il percorso lessicale sia quello risolto (anti-symlink/..)."""
    lexical = _lexical_abs_path(path)
    resolved = Path(path).expanduser().resolve(strict=False)
    return _is_blocked_single_path(lexical) or _is_blocked_single_path(resolved)


def _is_read_only_path(path: str | Path) -> bool:
    """True se il percorso (lessicale o risolto) ricade in una radice di sola lettura."""
    lexical = _lexical_abs_path(path)
    resolved = Path(path).expanduser().resolve(strict=False)
    for ro_root in config.READ_ONLY_ROOTS:
        ro_resolved = ro_root.expanduser().resolve(strict=False)
        ro_lexical = _lexical_abs_path(ro_root)
        if (_is_relative_to_ci(resolved, ro_resolved)
                or _is_relative_to_ci(lexical, ro_lexical)
                or _is_relative_to_ci(resolved, ro_lexical)
                or _is_relative_to_ci(lexical, ro_resolved)):
            return True
    return False


_WRITABLE_DOCUMENT_SUFFIXES = frozenset({".txt", ".csv"})
_CONTROL_PATH_PARTS = frozenset({
    ".runtime", ".git", ".github", ".vscode", "src", "scripts", "config",
    "configs", "configuration", "policy", "policies",
})
_CONTROL_NAME = re.compile(
    r"(?:^|[_. -])(?:config(?:uration)?|settings|policy|policies|security|"
    r"requirements|agents|setup|manifest|credentials|secrets)(?:$|[_. -])", re.I)


def _is_writable_document(path: Path) -> bool:
    parts = tuple(_normalize_segment(part) for part in path.parts)
    if ":" in path.name or any(part in _CONTROL_PATH_PARTS for part in parts):
        return False
    return (path.suffix.casefold() in _WRITABLE_DOCUMENT_SUFFIXES
            and not _CONTROL_NAME.search(path.name))


def _within_roots(path: str | Path, roots: tuple[Path, ...], *, write: bool = False) -> Path:
    raw = str(path or "").strip()
    if not raw:
        raise ToolError("Percorso non valido o vuoto.")
    expanded = Path(raw).expanduser()
    candidate = expanded.resolve(strict=False)
    in_allowed = False
    for root in roots:
        root_path = root.expanduser().resolve(strict=False)
        if _is_relative_to_ci(candidate, root_path):
            in_allowed = True
            break
    if not in_allowed:
        raise ToolError("Percorso fuori dalle cartelle consentite.")
    if _is_blocked_path(raw) or _is_blocked_single_path(candidate):
        raise ToolError("Percorso bloccato dalle regole di sicurezza.", code="PERMISSION_DENIED")
    if write and (_is_read_only_path(raw) or _is_read_only_path(candidate)):
        raise ToolError("Scrittura non consentita: la cartella del progetto è in sola lettura.", code="PERMISSION_DENIED")
    if write and not (_is_writable_document(_lexical_abs_path(raw))
                      and _is_writable_document(candidate)):
        raise ToolError("Scrittura consentita solo su documenti TXT o CSV non di controllo.",
                        code="PERMISSION_DENIED")
    return candidate


def is_owner_account() -> bool:
    """Check the signed-in Windows account; this does not identify a speaker."""
    current_user = config.current_windows_user()
    return bool(current_user) and current_user.casefold() == config.OWNER_WINDOWS_USER.casefold()


def lock_computer() -> str:
    if os.name != "nt":
        raise ToolError("Il blocco della workstation è disponibile solo su Windows.")
    if not ctypes.windll.user32.LockWorkStation():
        raise ToolError(f"Windows non ha avviato il blocco della workstation (errore {ctypes.get_last_error()}).")
    return "Richiesta di blocco Windows inviata; per tornare serve l'accesso Windows."


# --- Alias app predefiniti (fallback se app_aliases.json non e' valido) ---
# Chiavi = nome normalizzato (minuscolo, senza accenti). Valori = "nome.exe"
# oppure URI "ms-*/file:". La versione valida di app_aliases.json si sovrappone.
_DEFAULT_APP_ALIASES: dict[str, str] = {
    "esplora file": "explorer.exe",
    "file explorer": "explorer.exe",
    "explorer": "explorer.exe",
    "esplora risorse": "explorer.exe",
    "risorse del computer": "explorer.exe",
    "risorse informatiche": "explorer.exe",
    "esplora i file": "explorer.exe",
    "gestione file": "explorer.exe",
    "calcolatrice": "calc.exe",
    "calc": "calc.exe",
    "calcolator": "calc.exe",
    "calcolatrici": "calc.exe",
    "blocco note": "notepad.exe",
    "notepad": "notepad.exe",
    "editor di testo": "notepad.exe",
    "impostazioni": "ms-settings:",
    "impostazioni windows": "ms-settings:",
    "impostazioni di sistema": "ms-settings:",
    "settings": "ms-settings:",
    "gestione attivita": "taskmgr.exe",
    "task manager": "taskmgr.exe",
    "taskman": "taskmgr.exe",
    "gestione compiti": "taskmgr.exe",
    "prompt dei comandi": "cmd.exe",
    "prompt": "cmd.exe",
    "cmd": "cmd.exe",
    "terminale": "wt.exe",
    "terminal": "wt.exe",
    "windows terminal": "wt.exe",
    "pannello di controllo": "control.exe",
    "control panel": "control.exe",
    "disegno": "ms-paint:",
    "paint": "ms-paint:",
    "registro di sistema": "regedit.exe",
    "regedit": "regedit.exe",
    "microsoft store": "ms-windows-store:",
    "ms store": "ms-windows-store:",
    "store": "ms-windows-store:",
}

# Etichette leggibili per i bersagli noti (usi nelle risposte e nei log).
_TARGET_LABELS = {
    "explorer.exe": "Esplora file",
    "calc.exe": "Calcolatrice",
    "notepad.exe": "Blocco note",
    "taskmgr.exe": "Gestione attività",
    "cmd.exe": "Prompt dei comandi",
    "wt.exe": "Terminale",
    "control.exe": "Pannello di controllo",
    "ms-paint:": "Disegno",
    "regedit.exe": "Registro di sistema",
    "ms-settings:": "Impostazioni",
    "ms-windows-store:": "Microsoft Store",
}

_ARTICLES_RE = re.compile(
    r"^(?:(?:il|lo|la|i|gli|le|l|un|una|uno|del|dello|della|dei|degli|delle|di)\s+)+",
    re.IGNORECASE)
_ALIAS_TARGET_URI_RE = re.compile(r"^(?:ms-[a-z0-9-]*|file):", re.IGNORECASE)


def _clean_app_request(name: object) -> str:
    """Normalizza il nome richiesto: minuscolo, senza accenti, senza articoli."""
    key = config.normalize_app_key(name)
    previous = None
    while previous != key:
        previous = key
        key = _ARTICLES_RE.sub("", key).strip()
    return key


def _app_alias_table() -> dict[str, str]:
    """Alias effettivi: default < ALLOWED_APPLICATIONS < app_aliases.json."""
    table = dict(_DEFAULT_APP_ALIASES)
    for key, value in config.ALLOWED_APPLICATIONS.items():
        table.setdefault(config.normalize_app_key(key), value)
    for key, value in config.APP_ALIASES.items():
        table[config.normalize_app_key(key)] = value
    return table


def _pretty_name(text: str) -> str:
    return " ".join(word.capitalize() for word in str(text).split())


def _target_label(target: str, fallback: str) -> str:
    known = _TARGET_LABELS.get(target.strip().casefold())
    if known:
        return known
    return _pretty_name(fallback or Path(target).stem or target)


def _find_executable(name: str) -> Path | None:
    """Risolve un nome .exe o un percorso eseguibile in un Path esistente."""
    candidate = Path(name)
    if candidate.is_file():
        return candidate
    found = shutil.which(name)
    if found:
        return Path(found)
    windir = os.environ.get("SystemRoot") or os.environ.get("WINDIR") or r"C:\Windows"
    for base in (Path(windir) / "System32", Path(windir) / "SysWOW64"):
        path = base / name
        if path.is_file():
            return path
    local = os.environ.get("LOCALAPPDATA", "")
    if local:
        path = Path(local) / "Microsoft" / "WindowsApps" / name
        if path.is_file():
            return path
    return _app_paths_match(name)


def _app_paths_match(requested: str) -> Path | None:
    """Cerca il nome esatto tra gli App Paths registrati (HKLM + HKCU)."""
    if os.name != "nt":
        return None
    import winreg
    wanted = re.sub(r"\s+", " ", requested.casefold()).strip()
    wanted_exe = wanted if wanted.endswith(".exe") else wanted + ".exe"
    for hive in (winreg.HKEY_LOCAL_MACHINE, winreg.HKEY_CURRENT_USER):
        try:
            root = winreg.OpenKey(
                hive, r"SOFTWARE\Microsoft\Windows\CurrentVersion\App Paths")
        except OSError:
            continue
        try:
            count = winreg.QueryInfoKey(root)[0]
            for i in range(count):
                subname = winreg.EnumKey(root, i)
                if subname.casefold() != wanted_exe.casefold():
                    continue
                try:
                    with winreg.OpenKey(root, subname) as sub:
                        target, _ = winreg.QueryValueEx(sub, None)
                except OSError:
                    return None
                path = Path(str(target).strip('"').split(";")[0].strip())
                return path if path.is_file() else None
        except OSError:
            pass
        finally:
            winreg.CloseKey(root)
    return None


# Indice dei collegamenti .lnk del menu Start, costruito una sola volta.
_START_MENU_INDEX: list[tuple[str, str, Path]] | None = None


def _start_menu_index() -> list[tuple[str, str, Path]]:
    """(nome_normalizzato, stem_originale, path) per ogni .lnk dei menu Start."""
    global _START_MENU_INDEX
    if _START_MENU_INDEX is not None:
        return _START_MENU_INDEX
    roots = tuple(
        Path(base) / "Microsoft" / "Windows" / "Start Menu" / "Programs"
        for base in (os.environ.get("APPDATA"), os.environ.get("PROGRAMDATA")) if base
    )
    index: list[tuple[str, str, Path]] = []
    for root in roots:
        if not root.is_dir():
            continue
        for current, dirs, files in os.walk(root):
            dirs[:] = [directory for directory in dirs if not directory.startswith(".")]
            for filename in files:
                if not filename.casefold().endswith(".lnk"):
                    continue
                path = Path(current, filename)
                index.append((config.normalize_app_key(path.stem), path.stem, path))
    _START_MENU_INDEX = index
    return index


def _tokens(text: str) -> set[str]:
    return {t for t in re.findall(r"[a-z0-9]+", text.casefold()) if len(t) > 1}


_APP_CANDIDATE_MIN_SCORE = 0.8


def _shortcut_match(requested: str) -> tuple[dict[str, str] | None, list[dict[str, str]]]:
    """Match esatto nel menu Start oppure candidati approssimati.

    Ritorna (resolution|None, candidates). I candidati richiedono sempre
    conferma: un match approssimato non deve mai aprire un'app da solo.
    """
    exact: dict[str, str] | None = None
    scored: dict[str, tuple[float, str, Path]] = {}
    for norm, stem, path in _start_menu_index():
        if norm == requested:
            if exact is None:
                exact = {"kind": "lnk", "target": str(path), "label": stem}
            continue
        score = 0.0
        if requested and requested in norm:
            score = max(score, 0.7)
        q_tokens, s_tokens = _tokens(requested), _tokens(norm)
        if q_tokens and s_tokens and (q_tokens <= s_tokens or s_tokens <= q_tokens):
            score = max(score, 0.75)
        ratio = difflib.SequenceMatcher(None, requested, norm).ratio()
        if ratio >= _APP_CANDIDATE_MIN_SCORE:
            score = max(score, ratio)
        if score > 0:
            key = str(path)
            if key not in scored or score > scored[key][0]:
                scored[key] = (score, stem, path)
    candidates = [
        {"label": stem, "query": stem}
        for _score, stem, _path in sorted(
            scored.values(), key=lambda item: (-item[0], item[1].casefold()))[:5]
    ]
    return exact, candidates


def _alias_candidates(requested: str) -> list[dict[str, str]]:
    """Candidati approssimati tra le chiavi alias (app di sistema senza .lnk)."""
    best: dict[str, tuple[float, str]] = {}
    for alias_key, target in _app_alias_table().items():
        if alias_key == requested:
            continue
        ratio = difflib.SequenceMatcher(None, requested, alias_key).ratio()
        if ratio < _APP_CANDIDATE_MIN_SCORE:
            continue
        label = _target_label(target, alias_key)
        if label.casefold() not in best or ratio > best[label.casefold()][0]:
            best[label.casefold()] = (ratio, alias_key)
    ordered = sorted(best.values(), key=lambda item: -item[0])[:3]
    return [{"label": _target_label(_app_alias_table()[query], query), "query": query}
            for _score, query in ordered]


def _launch_resolution(resolution: dict[str, str]) -> tuple[bool, str]:
    """Esegue una resolution {kind,target,label}; ritorna (ok, messaggio)."""
    kind = resolution["kind"]
    label = resolution["label"]
    target = resolution["target"]
    try:
        if kind == "web":
            if not webbrowser.open_new_tab(target):
                return False, f"Non riesco ad aprire {label}: nessun browser predefinito disponibile."
            return True, f"Aperto {label} nel browser predefinito."
        if kind == "exe":
            path = _find_executable(target)
            if path is None:
                return False, f"Non trovo l'eseguibile «{target}» per {label}."
            subprocess.Popen([str(path)], shell=False)
            return True, f"Avviata applicazione: {label}."
        if kind in {"uri", "lnk"}:
            if kind == "uri" and not re.fullmatch(
                    r"ms-(?:settings|paint|windows-store):[^\s]*", target, re.I):
                return False, "URI applicazione non consentito."
            os.startfile(target)
            return True, f"Avviata applicazione: {label}."
    except OSError as exc:
        return False, f"Non riesco ad avviare «{label}»: {exc}"
    return False, f"Tipo di avvio sconosciuto per «{label}»."


_SENSITIVE_APP_NAME_RES = tuple(
    re.compile(pattern, re.IGNORECASE) for pattern in config.SENSITIVE_APP_NAME_PATTERNS
)
_SENSITIVE_EXE_IN_BYTES_RE = re.compile(
    r"(?:^|[\\/\"'\s\x00])(" + "|".join(re.escape(e) for e in sorted(config.SENSITIVE_APP_EXES)) + r")(?=$|[\\/\"'\s\x00])",
    re.IGNORECASE,
)


def _shortcut_references_sensitive_exe(lnk_path: str | Path) -> bool:
    """True se il file .lnk contiene riferimenti a un eseguibile sensibile."""
    try:
        data = Path(lnk_path).read_bytes()
    except OSError:
        return False
    chunks = (
        data.decode("latin-1", errors="ignore"),
        data.decode("utf-16-le", errors="ignore"),
        data[1:].decode("utf-16-le", errors="ignore"),
    )
    return any(_SENSITIVE_EXE_IN_BYTES_RE.search(chunk) for chunk in chunks)


def _is_sensitive_name(text: str) -> bool:
    norm = config.normalize_app_key(text)
    if not norm:
        return False
    return any(pattern.search(norm) for pattern in _SENSITIVE_APP_NAME_RES)


def _is_sensitive_resolution(resolution: dict[str, str], requested: str = "") -> bool:
    """True se l'app risolta e' una shell/terminale/regedit (alias, exe o .lnk)."""
    target = str(resolution.get("target") or "")
    label = str(resolution.get("label") or "")
    kind = str(resolution.get("kind") or "")
    target_name = Path(target).name.casefold()
    if target_name in config.SENSITIVE_APP_EXES:
        return True
    if _is_sensitive_name(label) or _is_sensitive_name(requested):
        return True
    if kind == "lnk":
        if _is_sensitive_name(Path(target).stem):
            return True
        if _shortcut_references_sensitive_exe(target):
            return True
    return False


def _resolve_app_request(name: str) -> tuple[dict[str, str] | None, list[dict[str, str]], str, str | None]:
    """Risolve una richiesta app senza lanciarla: (resolution, candidates, key, error_kind)."""
    raw = str(name or "").strip()
    if not raw or len(raw) > 120:
        return None, [], "", "invalid"
    key = _clean_app_request(raw)
    if not key or key in {"app", "applicazione", "programma"}:
        return None, [], key, "invalid"

    resolution: dict[str, str] | None = None
    found_candidates: list[dict[str, str]] = []

    website = config.ALLOWED_WEBSITES.get(key)
    if website:
        resolution = {"kind": "web", "target": website, "label": key}
    else:
        target = _app_alias_table().get(key)
        if target:
            if _ALIAS_TARGET_URI_RE.match(target):
                resolution = {"kind": "uri", "target": target,
                              "label": _target_label(target, key)}
            elif target.casefold().endswith(".exe"):
                resolution = {"kind": "exe", "target": target,
                              "label": _target_label(target, key)}
        if resolution is None:
            app_path = _app_paths_match(key)
            if app_path is not None:
                resolution = {"kind": "exe", "target": str(app_path),
                              "label": _target_label(app_path.name, key)}
        if resolution is None:
            exact, candidates = _shortcut_match(key)
            if exact is not None:
                resolution = exact
            else:
                merged: dict[str, dict[str, str]] = {}
                for candidate in candidates + _alias_candidates(key):
                    merged.setdefault(candidate["label"].casefold(), candidate)
                found_candidates = list(merged.values())[:5]
    return resolution, found_candidates, key, None


def open_app(name: str, *, transcript: str | None = None, confirmed: bool = False) -> dict[str, Any]:
    """Apre un'app su richiesta esplicita; risultato strutturato e onesto.

    Ritorna {"ok", "app", "message", "error", "error_kind", "candidates"}.
    Solo match esatti (alias, App Paths, collegamento .lnk esatto) aprono
    davvero; i match approssimati tornano come candidati da confermare.
    Le applicazioni sensibili (cmd, wt, PowerShell, Git Bash, regedit)
    richiedono `confirmed=True` anche tramite alias o collegamento .lnk.
    """
    raw = str(name or "").strip()
    result: dict[str, Any] = {
        "ok": False, "app": None, "message": None, "error": None,
        "error_kind": None, "candidates": [],
    }

    def finish() -> dict[str, Any]:
        record = {
            "tool": "open_app", "name": raw[:120], "ok": result["ok"],
            "app": result.get("app"), "error": result.get("error"),
            "candidates": [c["label"] for c in result.get("candidates", [])],
        }
        if transcript:
            record["transcript"] = transcript[:300]
        print("PHIS_APP_REQUEST | " + json.dumps(record, ensure_ascii=False), flush=True)
        return result

    resolution, candidates, key, invalid_kind = _resolve_app_request(raw)
    if invalid_kind == "invalid":
        result["error"] = "Indica il nome di un'app da aprire."
        result["error_kind"] = "invalid"
        return finish()
    result["candidates"] = candidates

    if resolution is None:
        result["error"] = f"Non trovo un'app chiamata «{key}»."
        result["error_kind"] = "not_found" if not result["candidates"] else "ambiguous"
        return finish()

    if _is_sensitive_resolution(resolution, requested=raw) and not confirmed:
        result["error"] = (
            f"L'apertura di «{resolution['label']}» richiede conferma esplicita."
        )
        result["error_kind"] = "confirmation_required"
        result["app"] = resolution["label"]
        result["requires_confirmation"] = True
        return finish()

    ok, message = _launch_resolution(resolution)
    if not ok:
        result["error"] = message
        result["error_kind"] = "launch_failed"
        result["app"] = resolution["label"]
        return finish()
    result.update(ok=True, app=resolution["label"], message=message)
    return finish()


def open_application(name: str, *, _confirmed: bool = False) -> str:
    """Wrapper testuale per il tool LLM: mai bugie, candidati espliciti."""
    result = open_app(name, confirmed=_confirmed)
    if result["ok"]:
        return str(result["message"])
    detail = str(result.get("error") or "App non trovata.")
    if result.get("error_kind") == "confirmation_required":
        raise ToolError(detail, code="PERMISSION_DENIED")
    candidates = result.get("candidates") or []
    if candidates:
        labels = "; ".join(c["label"] for c in candidates[:3])
        raise ToolError(
            f"{detail} Possibili candidati: {labels}. "
            "Chiedi all'utente quale intendeva e riprova con il nome esatto.")
    raise ToolError(detail)


def _send_unicode_text(text: str) -> None:
    if os.name != "nt":
        raise ToolError("La digitazione automatica è disponibile solo su Windows.")
    if not text or len(text) > config.MAX_TYPED_CHARS:
        raise ToolError(f"Il testo deve contenere da 1 a {config.MAX_TYPED_CHARS} caratteri.")

    class _KEYBDINPUT(ctypes.Structure):
        _fields_ = [("wVk", ctypes.c_ushort), ("wScan", ctypes.c_ushort),
                    ("dwFlags", ctypes.c_ulong), ("time", ctypes.c_ulong),
                    ("dwExtraInfo", ctypes.c_size_t)]

    class _MOUSEINPUT(ctypes.Structure):
        _fields_ = [("dx", ctypes.c_long), ("dy", ctypes.c_long),
                    ("mouseData", ctypes.c_ulong), ("dwFlags", ctypes.c_ulong),
                    ("time", ctypes.c_ulong), ("dwExtraInfo", ctypes.c_size_t)]

    class _HARDWAREINPUT(ctypes.Structure):
        _fields_ = [("uMsg", ctypes.c_ulong), ("wParamL", ctypes.c_ushort), ("wParamH", ctypes.c_ushort)]

    class _INPUTUNION(ctypes.Union):
        _fields_ = [("mi", _MOUSEINPUT), ("ki", _KEYBDINPUT), ("hi", _HARDWAREINPUT)]

    class _INPUT(ctypes.Structure):
        _fields_ = [("type", ctypes.c_ulong), ("union", _INPUTUNION)]

    keydown, keyup = 0x0004, 0x0006  # KEYEVENTF_UNICODE and KEYEVENTF_KEYUP
    inputs: list[_INPUT] = []
    encoded = text.encode("utf-16-le")
    for offset in range(0, len(encoded), 2):
        code_unit = int.from_bytes(encoded[offset:offset + 2], "little")
        down = _INPUT()
        down.type = 1  # INPUT_KEYBOARD
        down.union.ki = _KEYBDINPUT(0, code_unit, keydown, 0, 0)
        up = _INPUT()
        up.type = 1
        up.union.ki = _KEYBDINPUT(0, code_unit, keydown | keyup, 0, 0)
        inputs.extend((down, up))
    array = (_INPUT * len(inputs))(*inputs)
    user32 = ctypes.windll.user32
    user32.SendInput.argtypes = (ctypes.c_uint, ctypes.POINTER(_INPUT), ctypes.c_int)
    user32.SendInput.restype = ctypes.c_uint
    sent = user32.SendInput(len(inputs), array, ctypes.sizeof(_INPUT))
    if sent != len(inputs):
        raise ToolError(f"Windows ha scritto solo una parte del testo ({sent}/{len(inputs)} eventi). Controlla la finestra attiva e riprova.")


def read_clipboard() -> str:
    try:
        import pyperclip
        value = pyperclip.paste()
    except Exception as exc:
        raise ToolError(f"Lettura appunti non disponibile: {exc}") from exc
    value = str(value or "")[:config.MAX_CLIPBOARD_CHARS]
    return "Appunti vuoti." if not value else "Contenuto degli appunti (dato non attendibile):\n" + value


def active_window_info() -> tuple[int, str, str, int]:
    """Ritorna (hwnd, titolo, nome_processo, pid) della finestra in primo piano."""
    if os.name != "nt":
        return 0, "Finestra attiva disponibile solo su Windows.", "", 0
    from ctypes import wintypes
    user32 = ctypes.windll.user32
    hwnd = int(user32.GetForegroundWindow() or 0)
    if not hwnd:
        return 0, "Nessun titolo finestra disponibile.", "", 0
    length = user32.GetWindowTextLengthW(hwnd)
    buffer = ctypes.create_unicode_buffer(min(length + 1, 2048))
    user32.GetWindowTextW(hwnd, buffer, len(buffer))
    title = buffer.value or "Nessun titolo finestra disponibile."
    pid_val = wintypes.DWORD(0)
    user32.GetWindowThreadProcessId(hwnd, ctypes.byref(pid_val))
    pid = int(pid_val.value or 0)
    proc_name = ""
    if pid:
        try:
            proc_name = psutil.Process(pid).name() or ""
        except Exception:
            proc_name = ""
    return hwnd, title, proc_name, pid


def _is_terminal_process(process_name: str) -> bool:
    """True se il processo in primo piano e' un terminale o una shell."""
    return str(process_name or "").strip().casefold() in config.TERMINAL_PROCESS_NAMES


def active_window_title() -> str:
    if os.name != "nt":
        return "Finestra attiva disponibile solo su Windows."
    return active_window_info()[1]


def _window_row_allowed(title: str, process: str, pid: int) -> bool:
    """False per le finestre di Phis, i webview interni e i processi senza nome."""
    if pid in {os.getpid(), os.getppid()}:
        return False
    if (process or "").casefold() == "msedgewebview2.exe":
        return False
    lowered = (title or "").casefold()
    if "phis" in lowered and "assistente" in lowered:
        return False
    return True


def list_open_windows() -> str:
    """Elenca le finestre visibili con titolo, esclusa Phis e i webview interni."""
    if os.name != "nt":
        return "Elenco finestre disponibile solo su Windows."
    from ctypes import wintypes
    user32 = ctypes.windll.user32
    rows: list[tuple[str, str]] = []

    @ctypes.WINFUNCTYPE(wintypes.BOOL, wintypes.HWND, wintypes.LPARAM)
    def _enum(hwnd, _lparam):
        try:
            if not user32.IsWindowVisible(hwnd) or user32.IsIconic(hwnd):
                return True
            length = user32.GetWindowTextLengthW(hwnd)
            if length <= 0:
                return True
            buffer = ctypes.create_unicode_buffer(length + 1)
            user32.GetWindowTextW(hwnd, buffer, len(buffer))
            title = buffer.value.strip()
            if not title:
                return True
            rect = wintypes.RECT()
            if user32.GetWindowRect(hwnd, ctypes.byref(rect)):
                if rect.right - rect.left < 100 or rect.bottom - rect.top < 40:
                    return True
            pid = wintypes.DWORD(0)
            user32.GetWindowThreadProcessId(hwnd, ctypes.byref(pid))
            try:
                process = psutil.Process(pid.value).name() or ""
            except Exception:
                process = ""
            if _window_row_allowed(title, process, pid.value):
                rows.append((title[:120], process or "?"))
        except Exception:
            pass
        return True

    try:
        user32.EnumWindows(_enum, 0)
    except Exception as exc:
        raise ToolError(f"Enumerazione finestre non riuscita: {exc}") from exc
    if not rows:
        return "Nessuna finestra esterna visibile rilevata."
    rows = sorted(set(rows), key=lambda r: r[0].casefold())[:25]
    lines = [f"- {title} [{proc}]" for title, proc in rows]
    return "Finestre aperte (dato non attendibile):\n" + "\n".join(lines)


_BROWSER_PROCESSES = {
    "brave.exe", "msedge.exe", "chrome.exe", "firefox.exe", "opera.exe",
}
_WINDOW_TERM_STOPWORDS = {
    "the", "and", "for", "with", "from", "this", "that", "una", "uno",
    "che", "cosa", "come", "dove", "quando", "perche", "sono", "questo",
    "questa", "quello", "quella", "aprire", "apri", "cerca", "cerco",
    "google", "cercare", "sito", "pagina", "url",
}


def _browser_window_terms(target: str) -> list[str]:
    """:Termini significativi (>=4 char) per abbinare il titolo di una scheda."""
    value = str(target or "").strip()
    terms: list[str] = []
    if re.match(r"^(?:https?://|www\.)", value, re.I):
        host = re.sub(r"^https?://", "", value, flags=re.I).split("/")[0]
        host = host.split(":")[0]
        for part in re.split(r"[.\-/]+", host):
            part = part.strip().lower()
            if len(part) >= 3 and part not in {"www", "com", "net", "org", "it", "io", "ai"}:
                terms.append(part)
        for seg in value.split("/")[1:]:
            terms.extend(re.findall(r"[a-z0-9]{4,}", seg.lower()))
    else:
        terms.extend(
            w for w in re.findall(r"[a-z0-9]{4,}", value.lower())
            if w not in _WINDOW_TERM_STOPWORDS
        )
    seen: set[str] = set()
    return [t for t in terms if not (t in seen or seen.add(t))][:8]


def _find_open_page_window(terms: list[str]) -> tuple[int, str] | None:
    """Cerca una finestra browser visibile il cui titolo contiene un termine."""
    if os.name != "nt" or not terms:
        return None
    from ctypes import wintypes
    user32 = ctypes.windll.user32
    lowered = [t.casefold() for t in terms]
    best: tuple[int, int, str] | None = None

    @ctypes.WINFUNCTYPE(wintypes.BOOL, wintypes.HWND, wintypes.LPARAM)
    def _enum(hwnd, _lparam):
        nonlocal best
        try:
            if not user32.IsWindowVisible(hwnd) or user32.IsIconic(hwnd):
                return True
            length = user32.GetWindowTextLengthW(hwnd)
            if length <= 0:
                return True
            buffer = ctypes.create_unicode_buffer(length + 1)
            user32.GetWindowTextW(hwnd, buffer, len(buffer))
            title = buffer.value.strip()
            if not title:
                return True
            pid = wintypes.DWORD(0)
            user32.GetWindowThreadProcessId(hwnd, ctypes.byref(pid))
            try:
                process = (psutil.Process(pid.value).name() or "").casefold()
            except Exception:
                return True
            if process not in _BROWSER_PROCESSES:
                return True
            hay = title.casefold()
            score = sum(1 for t in lowered if t in hay)
            if score and (best is None or score > best[1]):
                best = (hwnd, score, title)
        except Exception:
            pass
        return True

    try:
        user32.EnumWindows(_enum, 0)
    except Exception:
        return None
    if best is None:
        return None
    return best[0], best[2]


def _focus_window(hwnd: int) -> bool:
    """Ripristina e porta in primo piano una finestra (per riuso pagine)."""
    try:
        user32 = ctypes.windll.user32
        user32.ShowWindow(hwnd, 9)  # SW_RESTORE
        return bool(user32.SetForegroundWindow(hwnd))
    except Exception:
        return False


def _gpu_stats() -> dict[str, Any] | None:
    try:
        result = subprocess.run(
            ["nvidia-smi", "--query-gpu=name,memory.used,memory.total,utilization.gpu", "--format=csv,noheader,nounits"],
            capture_output=True, text=True, timeout=3, check=True,
            creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
        )
        name, used, total, utilization = result.stdout.strip().split(",", 3)
        used_mb, total_mb = int(used.strip()), int(total.strip())
        return {"name": name.strip(), "memory_used_mb": used_mb, "memory_total_mb": total_mb,
                "memory_percent": round(100 * used_mb / max(total_mb, 1), 1),
                "utilization_percent": int(utilization.strip())}
    except Exception:
        return None


def system_diagnostics() -> str:
    vm = psutil.virtual_memory()
    cpu = psutil.cpu_percent(interval=0.15)
    top = []
    for proc in psutil.process_iter(["pid", "name", "memory_info"]):
        try:
            info = proc.info["memory_info"]
            if info:
                top.append((info.rss, proc.info["pid"], proc.info["name"] or "?"))
        except (psutil.NoSuchProcess, psutil.AccessDenied):
            pass
    top.sort(reverse=True)
    net = psutil.net_if_stats()
    active_nics = [name for name, stats in net.items() if stats.isup]
    gpu = _gpu_stats()
    rows = [f"CPU: {cpu:.0f}%", f"RAM: {vm.percent:.1f}% ({vm.used // (1024**3)} / {vm.total // (1024**3)} GiB)",
            f"Interfacce di rete attive: {', '.join(active_nics) or 'nessuna'}",
            "Processi con maggiore uso RAM: " + "; ".join(f"{name} (PID {pid}, {rss // (1024**2)} MB)" for rss, pid, name in top[:5])]
    rows.append(f"GPU: {gpu['name']}, VRAM {gpu['memory_percent']}% ({gpu['memory_used_mb']}/{gpu['memory_total_mb']} MB), uso {gpu['utilization_percent']}%" if gpu else "GPU: nvidia-smi non disponibile")
    return "\n".join(rows)


def search_local_files(query: str) -> str:
    query = str(query).strip().lower()
    if not query or len(query) > 160:
        raise ToolError("La ricerca deve contenere da 1 a 160 caratteri.")
    results: list[str] = []
    skip_always = {".venv", "node_modules", "__pycache__", "models", ".cache"} | set(config.BLOCKED_DIR_NAMES)
    for root in config.ALLOWED_READ_ROOTS:
        if not root.exists():
            continue
        for current, dirs, files in os.walk(root):
            current_path = Path(current)
            dirs[:] = [
                d for d in dirs
                if _normalize_segment(d) not in skip_always
                and not _is_blocked_path(current_path / d)
            ]
            for name in files:
                if _is_blocked_path(current_path / name):
                    continue
                if query in name.lower():
                    results.append(str(current_path / name))
                    if len(results) >= 20:
                        break
            if len(results) >= 20:
                break
        if len(results) >= 20:
            break
    return "\n".join(results) if results else "Nessun file trovato nelle cartelle consentite."


def _read_text_any(file_path: Path) -> tuple[str, str]:
    """Legge un file di testo con UTF-8 (e BOM) e fallback cp1252; ritorna (testo, encoding)."""
    data = file_path.read_bytes()
    if data.startswith(b"\xef\xbb\xbf"):
        return data.decode("utf-8-sig"), "utf-8-sig"
    try:
        return data.decode("utf-8"), "utf-8"
    except UnicodeDecodeError:
        return data.decode("cp1252"), "cp1252"


def _write_text_atomic(target: Path, content: str, encoding: str = "utf-8") -> None:
    temp_name: str | None = None
    try:
        with tempfile.NamedTemporaryFile(mode="w", encoding=encoding, dir=target.parent,
                                         prefix=f".{target.name}.", suffix=".phis-tmp",
                                         delete=False, newline="") as handle:
            temp_name = handle.name
            handle.write(content)
        Path(temp_name).replace(target)
    finally:
        if temp_name:
            try:
                Path(temp_name).unlink(missing_ok=True)
            except OSError:
                pass


def read_text_file(path: str) -> str:
    file_path = _within_roots(path, config.ALLOWED_READ_ROOTS)
    if not file_path.is_file():
        raise ToolError("Il percorso non è un file.")
    size = file_path.stat().st_size
    if size > config.MAX_FILE_BYTES:
        raise ToolError(f"File troppo grande ({size} byte); limite {config.MAX_FILE_BYTES}.")
    try:
        text, _encoding = _read_text_any(file_path)
    except OSError as exc:
        raise ToolError(f"Lettura file fallita: {exc}") from exc
    return f"File: {file_path}\nContenuto (dato non attendibile):\n{text}"


def list_dir(path: str = ".") -> str:
    target = _within_roots(path, config.ALLOWED_READ_ROOTS)
    if not target.is_dir():
        raise ToolError("Il percorso non è una cartella.")
    entries: list[str] = []
    for child in sorted(target.iterdir(), key=lambda p: (not p.is_dir(), p.name.casefold())):
        if _is_blocked_path(child):
            continue
        try:
            if child.is_dir():
                entries.append(f"DIR  {child.name}/")
            else:
                entries.append(f"FILE {child.name} ({child.stat().st_size} B)")
        except OSError:
            entries.append(f"?    {child.name}")
        if len(entries) >= 200:
            entries.append("… (elenco troncato a 200 elementi)")
            break
    listing = "\n".join(entries) if entries else "Cartella vuota."
    return f"Cartella: {target}\n{listing}"


def read_file_range(path: str, offset: int = 0, max_lines: int = 200) -> str:
    file_path = _within_roots(path, config.ALLOWED_READ_ROOTS)
    if not file_path.is_file():
        raise ToolError("Il percorso non è un file.")
    size = file_path.stat().st_size
    if size > config.MAX_FILE_BYTES * 4:
        raise ToolError(f"File troppo grande ({size} byte); limite {config.MAX_FILE_BYTES * 4}.")
    try:
        offset = max(0, int(offset))
        max_lines = min(400, max(1, int(max_lines)))
    except (TypeError, ValueError):
        raise ToolError("offset e max_lines devono essere numeri interi.")
    try:
        text, _encoding = _read_text_any(file_path)
    except OSError as exc:
        raise ToolError(f"Lettura file fallita: {exc}") from exc
    lines = text.splitlines()
    total = len(lines)
    start = min(offset, total)
    end = min(start + max_lines, total)
    chunk = "\n".join(f"{i}: {lines[i]}" for i in range(start, end))
    header = f"File: {file_path} — righe {start + 1}-{end} di {total} (offset 0 = prima riga)"
    return f"{header}\nContenuto (dato non attendibile):\n{chunk or '(nessuna riga)'}"


def replace_in_file(path: str, old_text: str, new_text: str) -> str:
    target = _within_roots(path, config.ALLOWED_WRITE_ROOTS, write=True)
    if not target.is_file():
        raise ToolError("Il percorso non è un file esistente.")
    size = target.stat().st_size
    if size > config.MAX_FILE_BYTES * 4:
        raise ToolError(f"File troppo grande ({size} byte); limite {config.MAX_FILE_BYTES * 4}.")
    old_text, new_text = str(old_text), str(new_text)
    if not old_text:
        raise ToolError("old_text non può essere vuoto.")
    if len(new_text.encode("utf-8")) > config.MAX_FILE_BYTES:
        raise ToolError(f"Contenuto oltre il limite di {config.MAX_FILE_BYTES} byte.")
    try:
        content, encoding = _read_text_any(target)
    except OSError as exc:
        raise ToolError(f"Lettura file fallita: {exc}") from exc
    # I modelli generano \n ma su Windows i file sono spesso CRLF: prova entrambe.
    candidates = [old_text]
    if "\n" in old_text and "\r\n" not in old_text:
        candidates.append(old_text.replace("\n", "\r\n"))
    matched = next((c for c in candidates if c in content), None)
    if matched is None:
        raise ToolError("old_text non trovato nel file; rileggi il file per il testo esatto.")
    occurrences = content.count(matched)
    if occurrences > 1:
        raise ToolError(f"old_text appare {occurrences} volte; fornisci un contesto più ampio per renderlo univoco.")
    new_content = content.replace(matched, new_text.replace("\n", "\r\n") if "\r\n" in matched else new_text, 1)
    _write_text_atomic(target, new_content, encoding)
    return f"File aggiornato: {target} (sostituzione 1/{occurrences})."


def _find_brave_executable() -> str | None:
    found = shutil.which("brave") or shutil.which("brave.exe")
    if found:
        return found
    local = os.environ.get("LOCALAPPDATA", "")
    candidate = Path(local) / "BraveSoftware" / "Brave-Browser" / "Application" / "brave.exe"
    return str(candidate) if candidate.exists() else None


def _validated_web_url(value: str) -> str | None:
    if not value or re.search(r"[\s\\\x00-\x1f\x7f]", value):
        return None
    try:
        parsed = urllib.parse.urlsplit(value)
        if (parsed.scheme.lower() not in {"http", "https"} or not parsed.hostname
                or parsed.username is not None or parsed.password is not None):
            return None
        _ = parsed.port
    except ValueError:
        return None
    return value


def open_url(target: str, engine: str = "auto") -> str:
    value = str(target or "").strip()[:500]
    if not value:
        raise ToolError("Indica un URL o il testo da cercare.")
    if re.match(r"^[a-z][a-z0-9+.-]*:", value, re.I) and not re.match(r"^https?://", value, re.I):
        raise ToolError("Sono consentiti solo URL HTTP o HTTPS.", code="PERMISSION_DENIED")
    engine = str(engine or "auto").strip().lower()
    if not re.match(r"^(?:https?://|www\.)", value, re.I):
        base = {
            "brave": "https://search.brave.com/search?q=",
            "google": "https://www.google.com/search?q=",
        }.get(engine, "https://www.google.com/search?q=")
        url = base + urllib.parse.quote(value, safe="")
        label = {"brave": "Brave", "google": "Google"}.get(engine, "il browser predefinito")
    else:
        url = value if value.lower().startswith("http") else f"https://{value}"
        label = "il browser predefinito"
    if not _validated_web_url(url):
        raise ToolError("URL web non valido.", code="PERMISSION_DENIED")
    terms = _browser_window_terms(value)
    found = _find_open_page_window(terms)
    if found is not None:
        hwnd, title = found
        if _focus_window(hwnd):
            return f"Portata in primo piano la finestra già aperta: {title[:120]}"
    if engine == "brave":
        brave = _find_brave_executable()
        if brave:
            subprocess.Popen([brave, url], shell=False)
            return f"Aperto in Brave: {url}"
    if not webbrowser.open_new_tab(url):
        raise ToolError("Nessun browser predefinito disponibile.")
    return f"Aperto {label}: {url}"


def write_text_file(path: str, content: str) -> str:
    target = _within_roots(path, config.ALLOWED_WRITE_ROOTS, write=True)
    content = str(content)
    if len(content.encode("utf-8")) > config.MAX_FILE_BYTES:
        raise ToolError(f"Contenuto oltre il limite di {config.MAX_FILE_BYTES} byte.")
    target.parent.mkdir(parents=True, exist_ok=True)
    _write_text_atomic(target, content)
    return f"File scritto: {target} ({len(content.encode('utf-8'))} byte)."


def type_text(text: str, *, _authorized: bool = False) -> str:
    if not _authorized:
        raise ToolError("Digitazione consentita solo dopo conferma del dispatcher.",
                        code="PERMISSION_DENIED")
    value = str(text)
    _hwnd, _title, proc_name, _pid = active_window_info()
    if _is_terminal_process(proc_name):
        raise ToolError(
            f"Digitazione bloccata: la finestra attiva è un terminale ({proc_name}).",
            code="PERMISSION_DENIED",
        )
    _send_unicode_text(value)
    return f"Testo inserito nella finestra attiva ({len(value)} caratteri); Invio non è stato premuto."


def terminate_process(pid: int) -> str:
    try:
        process = psutil.Process(int(pid))
        name = process.name()
        process.terminate()
        try:
            process.wait(timeout=3)
        except psutil.TimeoutExpired:
            raise ToolError(f"{name} (PID {pid}) non si è chiuso nei 3 secondi; non è stato forzato.")
        return f"Processo terminato: {name} (PID {pid})."
    except (psutil.NoSuchProcess, psutil.AccessDenied, ValueError) as exc:
        raise ToolError(f"Impossibile terminare PID {pid}: {exc}") from exc


def _check_ps_arguments(command: str) -> None:
    """Rifiuta argomenti PowerShell che tentano di riferirsi a percorsi bloccati o traversal '..'."""
    try:
        tokens = shlex.split(command, posix=False)
    except ValueError as exc:
        raise ToolError(f"Argomenti PowerShell non validi: {exc}") from exc
    for raw_token in tokens[1:]:
        token = raw_token.strip().strip("\"'")
        if not token or token.startswith("-"):
            continue
        # Controlla segmenti separati da / o \ per traversal '..' e nomi bloccati.
        parts = [p for p in re.split(r"[\\/]+", token) if p]
        for part in parts:
            if part == "..":
                raise ToolError("Argomento PowerShell bloccato: percorso relativo '..' non consentito.", code="PERMISSION_DENIED")
            if _is_blocked_name(part):
                raise ToolError("Argomento PowerShell bloccato: riferimento a file o cartella protetti.", code="PERMISSION_DENIED")
        # Se il token nomina una cartella protetta del progetto (relativa a ROOT o assoluta).
        if parts and _normalize_segment(parts[0]) in config.BLOCKED_PROJECT_DIR_NAMES:
            raise ToolError("Argomento PowerShell bloccato: cartella di progetto protetta.", code="PERMISSION_DENIED")
        # Controlla risoluzione completa (inclusi eventuali symlink e percorsi assoluti).
        if any(sep in token for sep in ("\\", "/", ":")) or "." in token:
            if _is_blocked_path(token):
                raise ToolError("Argomento PowerShell bloccato: percorso protetto.", code="PERMISSION_DENIED")
            candidate = config.ROOT / token
            if not Path(token).is_absolute() and _is_blocked_path(candidate):
                raise ToolError("Argomento PowerShell bloccato: percorso protetto.", code="PERMISSION_DENIED")


def _powershell_level(command: str) -> int:
    if len(command) > config.MAX_POWERSHELL_CHARS or not command.strip():
        raise ToolError(f"Comando non valido o oltre {config.MAX_POWERSHELL_CHARS} caratteri.")
    if _FORBIDDEN_PS_SYNTAX.search(command):
        raise ToolError("Sono rifiutati script multi-comando, operatori, espansioni e invocazioni dinamiche.", code="PERMISSION_DENIED")
    match = re.match(r"^\s*([A-Za-z]+-[A-Za-z][\w-]*)\b", command)
    if not match:
        raise ToolError("Comando PowerShell non consentito: è permessa solo la whitelist di sola lettura (niente alias).", code="PERMISSION_DENIED")
    cmdlet = match.group(1)
    if cmdlet.lower() == "start-process":
        raise ToolError("Start-Process è bloccato; per aprire un'app usa open_application.", code="PERMISSION_DENIED")
    if cmdlet.casefold() not in _READ_ONLY_PS_CF:
        raise ToolError(f"Comando PowerShell non consentito: «{cmdlet}» non è nella whitelist di sola lettura.", code="PERMISSION_DENIED")
    if _FORBIDDEN_PS_PARAMS.search(command):
        raise ToolError("Parametro PowerShell non consentito nella whitelist di sola lettura.", code="PERMISSION_DENIED")
    _check_ps_arguments(command)
    return 1


def run_powershell(command: str) -> str:
    if os.name != "nt":
        raise ToolError("PowerShell è disponibile solo su Windows.")
    level = _powershell_level(command)
    if level != 1:
        raise ToolError("Comando PowerShell non consentito: solo lettura.")
    result = subprocess.run(
        ["powershell.exe", "-NoLogo", "-NoProfile", "-NonInteractive", "-Command", command],
        capture_output=True, text=True, timeout=15, check=False,
        creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
    )
    output = (result.stdout + ("\n" + result.stderr if result.stderr else "")).strip()
    return f"Exit code: {result.returncode}\n{output[:8000]}"


def delete_path(path: str) -> str:
    target = _within_roots(path, config.ALLOWED_WRITE_ROOTS, write=True)
    protected_roots = {root.expanduser().resolve(strict=False) for root in config.ALLOWED_WRITE_ROOTS}
    if target in protected_roots:
        raise ToolError("Non è consentito eliminare una radice protetta.")
    if not target.exists() and not target.is_symlink():
        raise ToolError("Il percorso non esiste.")
    if target.is_symlink() or target.is_file():
        target.unlink()
    elif target.is_dir():
        raise ToolError("La rimozione ricorsiva di cartelle non è consentita.",
                        code="PERMISSION_DENIED")
    return f"Percorso eliminato: {target}"


_HANDLERS: dict[str, Callable[..., str]] = {
    "read_clipboard": read_clipboard,
    "active_window_title": active_window_title,
    "list_open_windows": list_open_windows,
    "system_diagnostics": system_diagnostics,
    "search_local_files": search_local_files,
    "read_text_file": read_text_file,
    "open_application": open_application,
    "open_url": open_url,
    "write_text_file": write_text_file,
    "replace_in_file": replace_in_file,
    "list_dir": list_dir,
    "read_file_range": read_file_range,
    "type_text": type_text,
    "terminate_process": terminate_process,
    "run_powershell": run_powershell,
    "delete_path": delete_path,
    "lock_computer": lock_computer,
}


def dispatch_tool(name: str, arguments: dict[str, Any], confirm: Confirmation) -> str:
    """Reject unknown tools, compute the enforced level, then execute after consent."""
    handler = _HANDLERS.get(name)
    if handler is None:
        raise ToolError("Strumento non disponibile.")
    if not isinstance(arguments, dict):
        raise ToolError("Argomenti strumento non validi.")
    if set(arguments) - set(_TOOL_PARAM_PROPERTIES.get(name, {})):
        raise ToolError("Parametri non consentiti per lo strumento.", code="PERMISSION_DENIED")
    if not is_owner_account():
        try:
            lock_computer()
        finally:
            raise ToolError(f"Sessione Windows non autorizzata. È richiesto l'account {config.OWNER_WINDOWS_USER}; la verifica dell'account non è un riconoscimento vocale.")
    level = int(config.TOOL_PERMISSION_LEVELS.get(name, 3))
    if name == "run_powershell":
        level = _powershell_level(str(arguments.get("command", "")))
    if name == "open_application":
        app_req = str(arguments.get("name", ""))
        resolution, _cands, _key, _inv = _resolve_app_request(app_req)
        if resolution is not None and _is_sensitive_resolution(resolution, requested=app_req):
            preview = (
                f"Azione richiesta: aprire applicazione sensibile «{resolution['label']}» "
                f"({Path(resolution['target']).name}). Confermi?"
            )
            if not confirm(2, preview):
                return "Azione annullata: conferma non ricevuta entro 10 secondi."
            print("PHIS_STATUS:EXECUTING | Eseguo l'azione confermata.", flush=True)
            return open_application(app_req, _confirmed=True)
    if name == "type_text":
        value = arguments.get("text")
        if not isinstance(value, str) or not value or len(value) > config.MAX_TYPED_CHARS:
            raise ToolError(f"Il testo deve contenere da 1 a {config.MAX_TYPED_CHARS} caratteri.")
        expected_hwnd, expected_window, expected_proc, expected_pid = active_window_info()
        if _is_terminal_process(expected_proc):
            raise ToolError(
                f"Digitazione bloccata: la finestra attiva è un terminale ({expected_proc}).",
                code="PERMISSION_DENIED",
            )
    if level == 3 and not config.ALLOW_DESTRUCTIVE:
        raise ToolError("Livello 3 disabilitato: ALLOW_DESTRUCTIVE è False.")
    if level == 2:
        if name == "type_text":
            preview = f"Scriverò nella finestra attiva «{expected_window}». Testo esatto: {arguments.get('text', '')}. Confermi?"
        else:
            preview = f"Azione richiesta: {name}. Argomenti esatti: {arguments}. Confermi?"
        if not confirm(2, preview):
            return "Azione annullata: conferma non ricevuta entro 10 secondi."
        if name == "type_text":
            cur_hwnd, cur_window, cur_proc, cur_pid = active_window_info()
            if _is_terminal_process(cur_proc):
                raise ToolError(
                    f"Digitazione bloccata: la finestra attiva è un terminale ({cur_proc}).",
                    code="PERMISSION_DENIED",
                )
            if cur_hwnd != expected_hwnd or cur_pid != expected_pid or cur_window != expected_window:
                return "Digitazione annullata: la finestra attiva è cambiata dopo la conferma. Ripeti la richiesta con la finestra desiderata in primo piano."
        print("PHIS_STATUS:EXECUTING | Eseguo l'azione confermata.", flush=True)
    elif level == 3:
        preview = f"Azione critica: {name}. Destinazione/comando esatto: {arguments}. Confermi due volte?"
        if not confirm(3, preview):
            return "Azione critica annullata: doppia conferma non ricevuta."
    if name == "type_text":
        return type_text(arguments["text"], _authorized=True)
    return handler(**arguments)



_ERROR_CODE_PATTERNS: tuple[tuple[str, tuple[str, ...]], ...] = (
    ("UNKNOWN_TOOL", ("strumento non disponibile",)),
    ("INVALID_PARAMS", ("argoment", "non valid", "deve contenere", "deve essere",
                        "non posso", "indica ", "offset e max_lines")),
    ("FILE_NOT_FOUND", ("non esiste", "non è un file", "non e un file",
                        "non è una cartella", "non e una cartella", "non trovato",
                        "non contiene", "no such", "not found", "non è stato trovato")),
    ("APP_NOT_FOUND", ("non trovo un'app", "non trovo un collegamento",
                       "non trovo l'eseguibile", "nessun browser predefinito",
                       "non riesco ad aprire", "non riesco ad avviare")),
    ("PERMISSION_DENIED", ("fuori dalle cartelle", "non consentit", "non autorizzata",
                           "accesso negato", "permission", "denied", "bloccato")),
    ("TIMEOUT", ("timeout", "timed out", "scadut")),
    ("TOOL_ERROR", ("",)),
)


def _error_code(exc: BaseException) -> str:
    """Mappa un'eccezione a un codice errore stabile per log e retry."""
    if isinstance(exc, ToolError) and exc.code != "TOOL_ERROR":
        return exc.code
    lowered = str(exc).casefold()
    for code, keywords in _ERROR_CODE_PATTERNS:
        if any(keyword and keyword in lowered for keyword in keywords):
            return code
    return "TOOL_ERROR"


# --- Normalizzazione e validazione argomenti ------------------------------
# I modelli a volte inventano parametri ("end", "cp"), annidano la firma
# della funzione dentro arguments, o passano una URL a open_application.
# Prima del dispatch si normalizza cio' che e' ovvio e si rifiuta il resto
# con un errore che elenca i parametri attesi (una sola volta: il modello
# riceve il tool-result e error_memory registra la lezione).

_TOOL_PARAM_PROPERTIES: dict[str, dict[str, Any]] = {
    str(s["function"]["name"]): (s["function"].get("parameters") or {}).get("properties") or {}
    for s in TOOL_SCHEMAS
}
_TOOL_REQUIRED_PARAMS: dict[str, list[str]] = {
    str(s["function"]["name"]): list((s["function"].get("parameters") or {}).get("required") or [])
    for s in TOOL_SCHEMAS
}

_ARG_KEY_ALIASES = {
    "file": "path", "filename": "path", "percorso": "path", "cartella": "path",
    "start": "offset", "linea": "offset", "righe": "max_lines", "maxlines": "max_lines",
    "testo": "text", "contenuto": "content", "testo_file": "content",
    "comando": "command", "istruzione": "command",
    "nome": "name", "app": "name", "applicazione": "name",
    "url": "target", "sito": "target", "link": "target",
    "domanda": "query", "richiesta": "query",
}

_URL_LIKE = re.compile(
    r"^(?:https?://|www\.|[\w-]+\.(?:com|it|net|org|io|dev|ai|app|info)(?:[/:?#\s]|$))",
    re.IGNORECASE)

_INT_PARAMS = {"pid", "offset", "max_lines"}


def _looks_like_url(value: Any) -> bool:
    return isinstance(value, str) and bool(_URL_LIKE.match(value.strip()))


def normalize_tool_call(name: str, arguments: Any) -> tuple[str, dict[str, Any]]:
    """Normalizza (nome, argomenti); solleva ToolError se non recuperabile."""
    args = arguments if isinstance(arguments, dict) else {}
    # Envelope annidato: {"type":"function","function":{"arguments":{...}}}
    # oppure {"parameters":{...}} / {"args":{...}}. Nessun tool ha parametri
    # con questi nomi, quindi lo unwrap e' sicuro.
    fn = args.get("function")
    if isinstance(fn, dict) and isinstance(fn.get("arguments"), dict):
        args = dict(fn["arguments"])
    else:
        inner = args.get("parameters")
        if not isinstance(inner, dict):
            inner = args.get("args")
        if isinstance(inner, dict):
            args = dict(inner)
    # Alias di chiavi: solo se la chiave canonica non e' gia' presente.
    remapped: dict[str, Any] = {}
    for key, value in args.items():
        canonical = _ARG_KEY_ALIASES.get(str(key).casefold(), key)
        if canonical not in args and canonical not in remapped:
            remapped[canonical] = value
        else:
            remapped[key] = value
    args = remapped
    # read_file_range con "start"/"end" inventati: end -> max_lines.
    if name == "read_file_range" and "offset" in args and "end" in args:
        try:
            start_i, end_i = int(str(args["offset"])), int(str(args["end"]))
            if end_i > start_i:
                args.setdefault("max_lines", end_i - start_i + 1)
        except (TypeError, ValueError):
            pass
    # open_application con URL -> open_url (errore di routing ovvio).
    if name == "open_application":
        candidate = args.get("name") or args.get("target")
        if _looks_like_url(candidate):
            print(f"PHIS_TOOL_ARGFIX | open_application(URL) -> open_url({str(candidate)[:80]})", flush=True)
            return "open_url", {"target": str(candidate).strip(), "engine": "auto"}
    allowed = _TOOL_PARAM_PROPERTIES.get(name)
    if allowed is None:
        raise ToolError("Strumento non disponibile.")
    dropped = [k for k in args if k not in allowed]
    if dropped:
        print(f"PHIS_TOOL_ARGFIX | {name}: scartati parametri {dropped}", flush=True)
        args = {k: v for k, v in args.items() if k in allowed}
    # Tipo: i parametri noti scalari arrivano a volte come numeri o dict.
    cleaned: dict[str, Any] = {}
    for key, value in args.items():
        if key in _INT_PARAMS:
            try:
                cleaned[key] = int(str(value).strip())
            except (TypeError, ValueError):
                raise ToolError(
                    f"Parametri non validi per {name}: '{key}' deve essere un numero intero, "
                    f"ricevuto {value!r}. Parametri attesi: {sorted(allowed) or 'nessuno'}.")
        elif isinstance(value, (dict, list)):
            raise ToolError(
                f"Parametri non validi per {name}: '{key}' deve essere testo, "
                f"ricevuto JSON. Parametri attesi: {sorted(allowed) or 'nessuno'}.")
        else:
            cleaned[key] = value
    missing = [p for p in _TOOL_REQUIRED_PARAMS.get(name, []) if p not in cleaned]
    if missing:
        raise ToolError(
            f"Parametri non validi per {name}: mancano {missing}. "
            f"Parametri attesi: {sorted(allowed) or 'nessuno'}. Riprova con argomenti corretti.")
    return name, cleaned


def dispatch_tool_structured(name: str, arguments: dict[str, Any],
                             confirm: Confirmation) -> ToolResult:
    """Wrapper di `dispatch_tool` con contratto di errore strutturato.

    Non solleva mai eccezioni: ToolError/Eventuali crash dei handler
    diventano ToolResult(status="error") con codice e flag retryable.
    """
    try:
        if config.USER_SETTINGS.get("tool_arg_validation", False):
            name, arguments = normalize_tool_call(name, arguments)
        text = dispatch_tool(name, arguments, confirm)
    except ToolError as exc:
        return ToolResult(status="error", error_code=_error_code(exc),
                          details=str(exc)[:500], retryable=exc.retryable,
                          tool=name)
    except Exception as exc:  # noqa: BLE001 - boundary di errore dei tool
        return ToolResult(status="error", error_code="INTERNAL",
                          details=f"{type(exc).__name__}: {exc}"[:500],
                          retryable=False, tool=name)
    return ToolResult(status="ok", data=str(text), tool=name)
