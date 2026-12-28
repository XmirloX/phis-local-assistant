"""Cattura su richiesta di una finestra e analisi locale tramite Vision o OCR."""
from __future__ import annotations

import ctypes
import base64
import io
import json
import os
import re
import subprocess
import time
from ctypes import wintypes
from typing import Any

import config

_MAX_CHARS = config.SCREEN_CONTEXT_MAX_CHARS
_MAX_IMAGE_DIM = 2200
_TRACKER_MAX_AGE = 120.0
_OWN_PROCESS_NAMES = {"msedgewebview2.exe"}

_user32 = ctypes.windll.user32 if os.name == "nt" else None
_gdi32 = ctypes.windll.gdi32 if os.name == "nt" else None

# Win32 handles are pointer-sized. ctypes otherwise truncates them on 64-bit Windows.
if _user32 is not None and _gdi32 is not None:
    _handle = ctypes.c_void_p
    for _dll, _name, _args, _result in (
        (_user32, "GetForegroundWindow", [], _handle),
        (_user32, "GetWindow", [_handle, wintypes.UINT], _handle),
        (_user32, "GetWindowDC", [_handle], _handle),
        (_user32, "ReleaseDC", [_handle, _handle], ctypes.c_int),
        (_user32, "PrintWindow", [_handle, _handle, wintypes.UINT], wintypes.BOOL),
        (_user32, "IsWindow", [_handle], wintypes.BOOL),
        (_user32, "IsWindowVisible", [_handle], wintypes.BOOL),
        (_user32, "IsIconic", [_handle], wintypes.BOOL),
        (_user32, "GetWindowRect", [_handle, _handle], wintypes.BOOL),
        (_user32, "GetWindowTextLengthW", [_handle], ctypes.c_int),
        (_user32, "GetWindowTextW", [_handle, _handle, ctypes.c_int], ctypes.c_int),
        (_user32, "GetWindowThreadProcessId", [_handle, _handle], wintypes.DWORD),
        (_user32, "WindowFromPoint", [wintypes.POINT], _handle),
        (_user32, "GetAncestor", [_handle, wintypes.UINT], _handle),
        (_gdi32, "CreateCompatibleDC", [_handle], _handle),
        (_gdi32, "CreateCompatibleBitmap", [_handle, ctypes.c_int, ctypes.c_int], _handle),
        (_gdi32, "SelectObject", [_handle, _handle], _handle),
        (_gdi32, "DeleteObject", [_handle], wintypes.BOOL),
        (_gdi32, "DeleteDC", [_handle], wintypes.BOOL),
        (_gdi32, "GetDIBits", [_handle, _handle, wintypes.UINT, wintypes.UINT,
                                _handle, _handle, wintypes.UINT], ctypes.c_int),
    ):
        _fn = getattr(_dll, _name)
        _fn.argtypes, _fn.restype = _args, _result

# Ultima finestra esterna usata (hwnd, titolo, processo, timestamp).
_last_window: dict[str, Any] = {"hwnd": 0, "title": "", "process": "", "seen": 0.0}


class RECT(ctypes.Structure):
    _fields_ = [("left", wintypes.LONG), ("top", wintypes.LONG),
                ("right", wintypes.LONG), ("bottom", wintypes.LONG)]


class BITMAPINFOHEADER(ctypes.Structure):
    _fields_ = [("biSize", wintypes.DWORD), ("biWidth", wintypes.LONG),
                ("biHeight", wintypes.LONG), ("biPlanes", wintypes.WORD),
                ("biBitCount", wintypes.WORD), ("biCompression", wintypes.DWORD),
                ("biSizeImage", wintypes.DWORD), ("biXPelsPerMeter", wintypes.LONG),
                ("biYPelsPerMeter", wintypes.LONG), ("biClrUsed", wintypes.DWORD),
                ("biClrImportant", wintypes.DWORD)]


class BITMAPINFO(ctypes.Structure):
    _fields_ = [("bmiHeader", BITMAPINFOHEADER), ("bmiColors", wintypes.DWORD * 3)]


def _is_own_window(pid: int) -> bool:
    if pid in {os.getpid(), os.getppid()}:
        return True
    try:
        import psutil
        return (psutil.Process(pid).name() or "").casefold() in _OWN_PROCESS_NAMES
    except Exception:
        return False


def poll_foreground() -> None:
    """Memorizza l'ultima finestra esterna in foreground (chiamata leggera)."""
    if _user32 is None:
        return
    try:
        hwnd = _user32.GetForegroundWindow()
        if not hwnd or _user32.IsIconic(hwnd):
            return
        pid = wintypes.DWORD(0)
        _user32.GetWindowThreadProcessId(hwnd, ctypes.byref(pid))
        if _is_own_window(pid.value):
            return
        info = _window_info(hwnd)
        if info["title"]:
            _last_window.update({"hwnd": hwnd, "title": info["title"],
                                 "process": info["process"], "seen": time.monotonic()})
    except Exception:
        pass


def _window_info(hwnd: int) -> dict[str, str]:
    title = ""
    try:
        length = _user32.GetWindowTextLengthW(hwnd)
        if length:
            buffer = ctypes.create_unicode_buffer(length + 1)
            _user32.GetWindowTextW(hwnd, buffer, len(buffer))
            title = buffer.value
    except Exception:
        pass
    process = ""
    try:
        pid = wintypes.DWORD(0)
        _user32.GetWindowThreadProcessId(hwnd, ctypes.byref(pid))
        if pid.value:
            import psutil
            process = psutil.Process(pid.value).name() or ""
    except Exception:
        process = ""
    return {"title": title, "process": process}


def _window_rect(hwnd: int) -> tuple[int, int, int, int] | None:
    rect = RECT()
    if not _user32.GetWindowRect(hwnd, ctypes.byref(rect)):
        return None
    left, top, right, bottom = rect.left, rect.top, rect.right, rect.bottom
    if right - left < 50 or bottom - top < 50:
        return None
    return left, top, right, bottom


def _foreground_hwnd() -> int:
    return _user32.GetForegroundWindow() if _user32 else 0


def _is_cloaked(hwnd: int) -> bool:
    """True per le finestre UWP 'fantasma' (DWMWA_CLOAKED)."""
    try:
        import ctypes as _ct
        from ctypes import wintypes as _wt
        val = _wt.DWORD(0)
        # DwmGetWindowAttribute vive in dwmapi.dll
        dwmapi = _ct.windll.dwmapi
        hr = dwmapi.DwmGetWindowAttribute(
            _wt.HWND(hwnd), 14, _ct.byref(val), _ct.sizeof(val))
        return hr == 0 and val.value != 0
    except Exception:
        return False


def _iter_z_order_below(hwnd: int, limit: int = 15):
    """Genera le finestre sotto `hwnd` nello z-order (GW_HWNDNEXT),
    saltando invisibili, minimizzate, cloaked e finestre di Phis."""
    cur = hwnd
    for _ in range(limit):
        try:
            cur = _user32.GetWindow(cur, 2)  # GW_HWNDNEXT
        except Exception:
            return
        if not cur:
            return
        try:
            if not _user32.IsWindow(cur):
                continue
            if not _user32.IsWindowVisible(cur) or _user32.IsIconic(cur):
                continue
            if _is_cloaked(cur):
                continue
            if _is_own_window(_window_pid(cur)):
                continue
            yield cur
        except Exception:
            continue


def _candidate_windows() -> list[int]:
    """Candidate in ordine di priorita': ultima finestra esterna usata,
    poi foreground, poi z-order sotto il foreground (salta le finestre
    di Phis se il click su 'Leggi schermo' l'ha portata in primo piano)."""
    candidates: list[int] = []
    lw = _last_window
    if (lw.get("hwnd")
            and time.monotonic() - lw.get("seen", 0) < _TRACKER_MAX_AGE
            and _user32.IsWindow(lw["hwnd"])):
        candidates.append(lw["hwnd"])
    fg = _foreground_hwnd()
    if fg:
        candidates.append(fg)
        candidates.extend(_iter_z_order_below(fg))
    # dedup preservando ordine
    seen: set[int] = set()
    unique = []
    for h in candidates:
        if h and h not in seen:
            seen.add(h)
            unique.append(h)
    return unique


# --- Ricerca finestra per nome (fallback quando non c'e' target recente) ---

_NAME_STOPWORDS = {
    "che", "cosa", "vedi", "visto", "aperto", "aperta", "sul", "sulla", "nei",
    "negli", "nel", "browser", "finestra", "dimmi", "per", "sto", "questa",
    "questo", "quello", "quella", "sono", "dove", "quando", "perche", "come",
    "quale", "quali", "hai", "aveva", "avevo", "lascio", "lasciato", "uso",
    "usato", "attivo", "attiva", "adesso", "ora", "ieri", "oggi", "molto",
    "davvero", "proprio", "gia", "ancora", "solo", "anche", "mai", "sempre",
    "sito", "pagina", "schermo", "testo", "dettagli", "informazioni", "info",
}


def _iter_visible_windows(limit: int = 60):
    """Enumera le finestre top-level visibili: (hwnd, titolo, processo)."""
    if _user32 is None:
        return
    found: list[tuple[int, str, str]] = []

    @ctypes.WINFUNCTYPE(wintypes.BOOL, wintypes.HWND, wintypes.LPARAM)
    def _enum(hwnd, _lparam):
        try:
            if len(found) >= limit:
                return False
            if not _user32.IsWindowVisible(hwnd) or _user32.IsIconic(hwnd):
                return True
            if _is_cloaked(hwnd):
                return True
            length = _user32.GetWindowTextLengthW(hwnd)
            if length <= 0:
                return True
            buffer = ctypes.create_unicode_buffer(length + 1)
            _user32.GetWindowTextW(hwnd, buffer, len(buffer))
            title = buffer.value.strip()
            if not title:
                return True
            pid = _window_pid(hwnd)
            if _is_own_window(pid):
                return True
            try:
                import psutil
                proc = psutil.Process(pid).name() or ""
            except Exception:
                proc = ""
            found.append((hwnd, title[:160], proc))
        except Exception:
            pass
        return True

    try:
        _user32.EnumWindows(_enum, 0)
    except Exception:
        pass
    return found


def _window_haystack(hwnd: int) -> str:
    """titolo + processo della finestra, in minuscolo, per match con la query."""
    for h, title, proc in _iter_visible_windows() or []:
        if h == hwnd:
            return f"{title} {proc}".casefold()
    return ""


def _query_app_words(user_query: str) -> list[str]:
    words = re.findall(r"[a-zà-ù0-9]{4,}", (user_query or "").lower())
    return [w for w in words if w not in _NAME_STOPWORDS]


def _find_window_by_name(user_query: str) -> tuple[int, int]:
    """Trova la finestra visibile che meglio corrisponde alle parole della
    query (titolo o nome processo). Ritorna (hwnd, score); (0,0) se nessuna.
    """
    words = _query_app_words(user_query)
    if not words:
        return 0, 0
    windows = _iter_visible_windows() or []
    best_hwnd, best_score = 0, 0
    for hwnd, title, proc in windows:
        hay = f"{title} {proc}".casefold()
        score = sum(1 for w in words if w in hay)
        if score > best_score:
            best_hwnd, best_score = hwnd, score
    return best_hwnd, best_score


def _pick_target(user_query: str) -> tuple[int, str]:
    """Target primario: ultima finestra esterna, foreground, z-order.
    Se la query nomina un'app (es. 'brave') e una finestra visibile la
    corrisponde meglio del target, vince quella. Ritorna (hwnd, via)."""
    target = _resolve_target()
    via = "normale"
    named, score = _find_window_by_name(user_query) if user_query else (0, 0)
    if named and score > 0:
        if not target:
            return named, "nome"
        # confronto: la finestra nominata deve battere il target attuale
        words = _query_app_words(user_query)
        named_hay = _window_haystack(named)
        target_hay = _window_haystack(target)
        named_score = sum(1 for w in words if w in named_hay)
        target_score = sum(1 for w in words if w in target_hay)
        if named_score > target_score:
            return named, "nome"
    return target, via


def _set_foreground(hwnd: int) -> bool:
    try:
        _user32.ShowWindow(hwnd, 9)  # SW_RESTORE
        _user32.SetForegroundWindow(hwnd)
        deadline = time.monotonic() + 0.6
        while time.monotonic() < deadline:
            if _foreground_hwnd() == hwnd:
                return True
            time.sleep(0.05)
    except Exception:
        pass
    return False


def _own_top_window() -> int:
    """Trova la finestra top-level del processo corrente (per ripristinare il focus)."""
    found: list[int] = []

    @ctypes.WINFUNCTYPE(wintypes.BOOL, wintypes.HWND, wintypes.LPARAM)
    def _enum(hwnd, _lparam):
        if _user32.IsWindowVisible(hwnd):
            pid = wintypes.DWORD(0)
            _user32.GetWindowThreadProcessId(hwnd, ctypes.byref(pid))
            if pid.value == os.getpid():
                rect = RECT()
                if _user32.GetWindowRect(hwnd, ctypes.byref(rect)) and rect.right > rect.left:
                    found.append(hwnd)
        return True

    try:
        _user32.EnumWindows(_enum, 0)
    except Exception:
        pass
    return found[0] if found else 0


def _send_ctrl_c() -> None:
    """Invia Ctrl+C alla finestra in foreground (selezione -> appunti)."""
    user32 = _user32
    user32.keybd_event(0x11, 0, 0, 0)          # VK_CONTROL down
    user32.keybd_event(0x43, 0, 0, 0)          # 'C' down
    user32.keybd_event(0x43, 0, 2, 0)          # 'C' up
    user32.keybd_event(0x11, 0, 2, 0)          # VK_CONTROL up


def _read_selection(target_hwnd: int) -> str | None:
    """Legge il testo selezionato nella finestra target, se possibile."""
    import pyperclip
    try:
        saved = pyperclip.paste()
    except Exception:
        return None
    if not saved:
        # An empty text result can also mean the clipboard holds non-text data.
        return None
    previous_foreground = _foreground_hwnd()
    focused = previous_foreground == target_hwnd
    # Default: mai rubare il focus (niente SW_RESTORE/SetForegroundWindow) per
    # non ridimensionare/spostare le finestre durante la cattura. La selezione
    # si legge solo se il target e' gia' in foreground; altrimenti si passa
    # direttamente all'OCR su bitmap, che non tocca affatto le finestre.
    if not focused and getattr(config, "SCREEN_STEAL_FOCUS", False):
        focused = _set_foreground(target_hwnd)
    copied = None
    try:
        if not focused and previous_foreground != target_hwnd:
            return None
        time.sleep(0.15)
        if _foreground_hwnd() != target_hwnd:
            return None
        _send_ctrl_c()
        time.sleep(0.25)
        try:
            copied = pyperclip.paste()
        except Exception:
            copied = None
        if copied and copied != saved:
            return copied
        return None
    finally:
        try:
            if copied is not None and copied != saved and pyperclip.paste() == copied:
                pyperclip.copy(saved)
        except Exception:
            pass
        if focused and previous_foreground and previous_foreground != target_hwnd:
            _set_foreground(previous_foreground)


def _capture_window_bitmap(hwnd: int, rect: tuple[int, int, int, int]):
    """Cattura la finestra con PrintWindow; ritorna una PIL Image o None."""
    from PIL import Image
    left, top, right, bottom = rect
    width, height = right - left, bottom - top
    hwnd_dc = _user32.GetWindowDC(hwnd)
    if not hwnd_dc:
        return None
    mem_dc = _gdi32.CreateCompatibleDC(hwnd_dc)
    bitmap = old = None
    try:
        if not mem_dc:
            return None
        bitmap = _gdi32.CreateCompatibleBitmap(hwnd_dc, width, height)
        if not bitmap:
            return None
        old = _gdi32.SelectObject(mem_dc, bitmap)
        if not old:
            return None
        rendered = False
        for flags in (2, 0):  # PW_RENDERFULLCONTENT, poi default
            if _user32.PrintWindow(hwnd, mem_dc, flags):
                rendered = True
                break
        if not rendered:
            return None
        bmi = BITMAPINFO()
        bmi.bmiHeader.biSize = ctypes.sizeof(BITMAPINFOHEADER)
        bmi.bmiHeader.biWidth = width
        bmi.bmiHeader.biHeight = -height  # top-down
        bmi.bmiHeader.biPlanes = 1
        bmi.bmiHeader.biBitCount = 32
        bmi.bmiHeader.biCompression = 0  # BI_RGB
        buffer = ctypes.create_string_buffer(width * height * 4)
        _gdi32.SelectObject(mem_dc, old)
        old = None
        if _gdi32.GetDIBits(mem_dc, bitmap, 0, height, buffer, ctypes.byref(bmi), 0) != height:
            return None
        image = Image.frombytes("RGB", (width, height), buffer.raw, "raw", "BGRX", 0, 1)
        # GPU surfaces can report success while returning a blank bitmap.
        if not _image_has_detail(image):
            return None
        return image
    except Exception:
        return None
    finally:
        try:
            if old and mem_dc:
                _gdi32.SelectObject(mem_dc, old)
            if bitmap:
                _gdi32.DeleteObject(bitmap)
            if mem_dc:
                _gdi32.DeleteDC(mem_dc)
            _user32.ReleaseDC(hwnd, hwnd_dc)
        except Exception:
            pass


def _image_has_detail(image) -> bool:
    """Reject blank PrintWindow results, including common GPU capture failures."""
    try:
        extrema = image.convert("L").resize((64, 64)).getextrema()
        return extrema[1] - extrema[0] >= 8
    except Exception:
        return False


def _target_uncovered(hwnd: int, rect: tuple[int, int, int, int]) -> bool:
    """Only allow screen fallback when sampled points belong to the target."""
    try:
        left, top, right, bottom = rect
        for fx in (0.15, 0.5, 0.85):
            for fy in (0.15, 0.5, 0.85):
                point = wintypes.POINT(int(left + (right-left)*fx), int(top + (bottom-top)*fy))
                child = _user32.WindowFromPoint(point)
                root = _user32.GetAncestor(child, 2) if child else 0
                if root != hwnd:
                    return False
        return True
    except Exception:
        return False


def _capture_screen_fallback(rect: tuple[int, int, int, int]):
    from PIL import ImageGrab
    left, top, right, bottom = rect
    return ImageGrab.grab(bbox=(left, top, right, bottom), all_screens=True)


def _ocr_image(image) -> str:
    """Run local Windows OCR with the PNG held in memory."""
    if max(image.size) > _MAX_IMAGE_DIM:
        scale = _MAX_IMAGE_DIM / max(image.size)
        image = image.resize((max(1, int(image.width * scale)),
                              max(1, int(image.height * scale))))
    buffer = io.BytesIO()
    image.save(buffer, "PNG")
    script = config.ROOT / "screen_ocr.ps1"
    result = subprocess.run(
        ["powershell.exe", "-NoProfile", "-NonInteractive", "-ExecutionPolicy", "Bypass",
         "-File", str(script), "-FromStdin"],
        input=base64.b64encode(buffer.getvalue()), capture_output=True, timeout=30,
        creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
    )
    if result.returncode != 0:
        detail = (result.stderr or result.stdout or b"").decode("utf-8", errors="replace").strip()[:300]
        raise RuntimeError(f"OCR non riuscito: {detail or f'exit code {result.returncode}'}")
    return result.stdout.decode("utf-8", errors="replace").strip()


# --- Router deterministico e modalità di analisi -------------------------

# Keyword visive/esercizi nella domanda utente: bypassano l'OCR e vanno
# direttamente alla Vision on-demand.
_VISUAL_KEYWORDS = (
    "grafico", "diagramma", "schema", "albero", "immagine", "foto", "figura",
    "formula", "frazione", "equazione", "layout", "colore", "bottone", "icona",
    "cosa vedi", "cosa c'e", "disegno", "mappa", "tabella", "grafo", "matrice",
    "esercizio", "risolvi", "dimostra", "calcola", "algebra", "derivata",
    "integrale", "limite", "circuito",
)
_EXERCISE_KEYWORDS = (
    "esercizio", "risolvi", "dimostra", "calcola", "algebra", "tabella",
    "grafo", "albero", "matrice", "derivata", "integrale", "limite",
    "circuito", "formula", "frazione",
)
_OCR_MAX_GARBAGE = 0.30

_PLAIN_CHARS = set(
    "abcdefghijklmnopqrstuvwxyzABCDEFGHIJKLMNOPQRSTUVWXYZ0123456789"
    "àèéìòùÀÈÉÌÒÙ "
    ".,;:!?()[]{}<>+-*/=_%$#&|@^~`'\"\\\n\t"
)


def _match_keyword(user_query: str) -> str | None:
    q = f" {user_query.lower()} "
    for kw in _VISUAL_KEYWORDS:
        if kw in q:
            return kw
    return None


def _is_exercise_query(user_query: str) -> bool:
    q = f" {user_query.lower()} "
    return any(kw in q for kw in _EXERCISE_KEYWORDS)


def _ocr_quality(text: str) -> bool:
    """True se il testo estratto non è vuoto e contiene pochi caratteri anomali."""
    if not text:
        return False
    garbage = sum(1 for ch in text if ch not in _PLAIN_CHARS)
    return (garbage / len(text)) <= _OCR_MAX_GARBAGE


def _resolve_target() -> int:
    for candidate in _candidate_windows():
        if not _user32.IsWindow(candidate):
            continue
        if not _user32.IsWindowVisible(candidate) or _user32.IsIconic(candidate):
            continue
        if _is_cloaked(candidate):
            continue
        if _is_own_window(_window_pid(candidate)):
            continue
        return candidate
    return 0


def _capture_target_image(target: int):
    """Screenshot della finestra target (PrintWindow, fallback ImageGrab)."""
    rect = _window_rect(target)
    if rect is None:
        return None, "Non riesco a ricavare l'area della finestra."
    try:
        image = _capture_window_bitmap(target, rect)
        if image is None and _target_uncovered(target, rect):
            image = _capture_screen_fallback(rect)
            if not _target_uncovered(target, rect) or not _image_has_detail(image):
                image = None
        if image is None:
            return None, ("La finestra non è catturabile o è coperta. "
                          "Portala in primo piano e riprova.")
        return image, None
    except Exception as exc:
        return None, str(exc)[:300]


def _run_ocr(target: int) -> dict[str, Any]:
    """OCR locale sulla finestra target. Ritorna text/error/image."""
    if _user32.IsIconic(target):
        return {"text": "", "error": "La finestra è minimizzata; ripristinala e riprova.",
                "image": None}
    image, err = _capture_target_image(target)
    if image is None:
        return {"text": "", "error": err, "image": None}
    try:
        text = _ocr_image(image).strip()
    except Exception as exc:
        return {"text": "", "error": str(exc)[:300], "image": image}
    if not text:
        return {"text": "", "error": "OCR non ha trovato testo leggibile nella finestra.",
                "image": image}
    return {"text": text[:_MAX_CHARS], "error": None, "image": image}


def _ollama_tags() -> set[str] | None:
    """Modelli installati su Ollama (nome base, casefold). None se irraggiungibile."""
    import urllib.request
    try:
        req = urllib.request.Request(config.OLLAMA_BASE_URL.rstrip("/") + "/api/tags")
        with urllib.request.urlopen(req, timeout=5) as resp:
            data = json.loads(resp.read().decode("utf-8"))
        return {str(m.get("name", "")).split(":")[0].casefold()
                for m in data.get("models", [])}
    except Exception:
        return None


def _vision_prompt(exercise: bool, user_query: str = "") -> str:
    if exercise:
        prompt = (
            "Trascrivi fedelmente il testo dell'esercizio, tutte le formule, "
            "pedici, apici, simboli matematici/operatori e la struttura di "
            "eventuali tabelle, grafi o alberi presenti nell'immagine. "
            "Non risolvere l'esercizio: restituisci solo i dati estratti "
            "in modo preciso."
        )
    else:
        prompt = (
            "Descrivi in modo preciso e conciso ciò che vedi in questa immagine: "
            "trascrivi il testo leggibile, indica diagrammi, grafici, "
            "formule, colori e struttura del layout rilevanti. "
            "Rispondi in italiano, solo con i dati estratti."
        )
    if user_query.strip():
        prompt += ("\nLa richiesta dell'utente riguarda: " + user_query.strip()[:500] +
                   "\nConcentrati sugli elementi pertinenti alla richiesta. "
                   "Descrivi solo ciò che è visibile, segnala ciò che non è leggibile.")
    return prompt


def vision_describe(image, user_query: str = "") -> dict[str, Any]:
    """Descrive uno screenshot tramite il modello Vision Ollama on-demand.

    keep_alive=0: il modello viene scaricato subito dopo la risposta.
    Ritorna {"ok","text","ms","error","model"}.
    """
    import base64
    import io
    import urllib.request

    model = config.VISION_MODEL_NAME
    started = time.perf_counter()

    def _ms() -> int:
        return int((time.perf_counter() - started) * 1000)

    # Pre-check modello: se Ollama risponde e il modello manca, errore subito.
    try:
        tags = _ollama_tags()
        if tags is not None and model.split(":")[0].casefold() not in tags:
            return {"ok": False, "text": "", "ms": _ms(), "model": model,
                    "error": (f"Modello Vision `{model}` non installato. "
                              f"Esegui `ollama pull {model}` oppure resta in "
                              "modalità OCR.")}
    except Exception:
        pass

    try:
        img = image.copy()
        if max(img.size) > config.VISION_MAX_DIM:
            scale = config.VISION_MAX_DIM / max(img.size)
            img = img.resize((max(1, int(img.width * scale)),
                              max(1, int(img.height * scale))))
        buf = io.BytesIO()
        img.save(buf, "PNG")
        b64 = base64.b64encode(buf.getvalue()).decode("ascii")
        exercise = _is_exercise_query(user_query)
        body = json.dumps({
            "model": model,
            "prompt": _vision_prompt(exercise, user_query),
            "images": [b64],
            "stream": False,
            "keep_alive": config.VISION_KEEP_ALIVE,
            "options": {"num_predict": 512, "temperature": 0},
        }).encode("utf-8")
        req = urllib.request.Request(
            config.OLLAMA_BASE_URL.rstrip("/") + "/api/generate",
            data=body, headers={"Content-Type": "application/json"}, method="POST")
        with urllib.request.urlopen(req, timeout=config.VISION_TIMEOUT_SECONDS) as resp:
            data = json.loads(resp.read().decode("utf-8"))
        text = str(data.get("response", "")).strip()
        if not text:
            return {"ok": False, "text": "", "ms": _ms(), "model": model,
                    "error": "Il modello Vision non ha restituito testo."}
        return {"ok": True, "text": text[:_MAX_CHARS], "ms": _ms(),
                "model": model, "error": None}
    except Exception as exc:
        detail = str(exc)[:300]
        if "not found" in detail.casefold() or "does not exist" in detail.casefold():
            detail = (f"Modello Vision `{model}` non installato. "
                      f"Esegui `ollama pull {model}` oppure resta in modalità OCR.")
        return {"ok": False, "text": "", "ms": _ms(), "model": model,
                "error": detail}


def _result(target: int, source: str, text: str, motivo: str, mode: str,
            error: str | None = None, image=None, vision_ms: int = 0,
            vision_model: str | None = None, extra: dict | None = None,
            via: str = "") -> dict[str, Any]:
    info = _window_info(target) if target else {"title": "", "process": ""}
    out = {
        "ok": error is None and bool(text),
        "window_title": info["title"] or "Finestra senza titolo",
        "process": info["process"],
        "source": source,
        "text": text,
        "error": error,
        "route_mode": mode,
        "motivo": motivo,
        "vision_ms": vision_ms,
        "vision_model": vision_model,
        "target_via": via,
        "_image": image,
    }
    if extra:
        out.update(extra)
    return out


def list_screen_targets() -> list[dict[str, Any]]:
    """Return visible external windows for explicit selection in the UI."""
    if _user32 is None:
        return []
    preferred = _resolve_target()
    return [{"id": str(hwnd), "title": title, "process": process,
             "recommended": hwnd == preferred}
            for hwnd, title, process in (_iter_visible_windows() or [])]


def image_thumbnail(image) -> str | None:
    """Encode a small in-memory preview. Never write screenshots to disk."""
    if image is None:
        return None
    try:
        thumb = image.copy()
        thumb.thumbnail((900, 600))
        data = io.BytesIO()
        thumb.convert("RGB").save(data, "JPEG", quality=85)
        return "data:image/jpeg;base64," + base64.b64encode(data.getvalue()).decode("ascii")
    except Exception:
        return None


def _prefers_text(user_query: str) -> bool:
    return bool(re.search(r"\b(?:trascrivi|trascrizione|copia (?:il |tutto il )?testo|estrai (?:il )?testo|"
                          r"leggi (?:il |tutto il )?testo|testo selezionato)\b",
                          user_query.casefold()))


def format_screen_context(result: dict[str, Any]) -> str:
    """Include provenance so the conversational model knows what it received."""
    source = {"vision": "descrizione Vision", "ocr": "OCR",
              "selection": "testo selezionato"}.get(result.get("source"), "sconosciuta")
    title = str(result.get("window_title") or "Finestra")[:120].replace("\n", " ")
    warning = str(result.get("warning") or "")[:200]
    header = f"Fonte: {source}\nFinestra: {title}\n"
    if warning:
        header += f"Avviso: {warning}\n"
    return (header + "Contenuto estratto:\n" + str(result.get("text") or ""))[:_MAX_CHARS]


def capture_screen_context(user_query: str = "", mode: str = "auto",
                           keep_image: bool = False, target_hwnd: int | None = None) -> dict[str, Any]:
    """Cattura contesto schermo con router deterministico.

    Auto uses Vision for visual questions and OCR for explicit text extraction.
    Explicit modes never silently fall back to another engine.
    """
    if os.name != "nt" or _user32 is None:
        return {"ok": False, "window_title": "", "process": "", "source": "none",
                "text": "", "error": "Disponibile solo su Windows.",
                "route_mode": mode, "motivo": "non_windows", "vision_ms": 0,
                "vision_model": None, "_image": None}
    mode = mode if mode in {"auto", "ocr", "vision"} else "auto"

    # Target: ultima finestra esterna / foreground / z-order, con fallback
    # per nome se la query nomina un'app (es. "brave") e non c'e' target
    # recente (es. in modalita' chat Phis e' la finestra attiva).
    if target_hwnd is not None:
        visible = {h for h, _title, _process in (_iter_visible_windows() or [])}
        target, via = (target_hwnd, "scelta_utente") if target_hwnd in visible else (0, "non_valido")
    else:
        target, via = _pick_target(user_query)
    if not target:
        return {"ok": False, "window_title": "", "process": "", "source": "none",
                "text": "", "error": ("La finestra scelta non è più disponibile." if target_hwnd is not None
                                      else "Nessuna finestra esterna recente da analizzare."),
                "route_mode": mode, "motivo": "nessun_target", "vision_ms": 0,
                "vision_model": None, "target_via": "nessuno", "_image": None}

    def done(*args, **kwargs):
        kwargs.setdefault("via", via)
        return _result(*args, **kwargs)

    # Read a selection only when text extraction was explicitly requested.
    textual = mode == "ocr" or (mode == "auto" and _prefers_text(user_query))
    if mode == "auto" and textual:
        try:
            selection = _read_selection(target)
        except Exception:
            selection = None
        if selection and selection.strip():
            image = _capture_target_image(target)[0] if keep_image else None
            return done(target, "selection", selection.strip()[:_MAX_CHARS],
                        "selezione_testo", mode, image=image)

    image, error = _capture_target_image(target)
    if image is None:
        return done(target, "none", "", "cattura_fallita", mode, error=error)
    retained = image if keep_image else None
    if textual:
        try:
            text = _ocr_image(image).strip()[:_MAX_CHARS]
            ocr_error = None if text else "OCR senza testo leggibile."
        except Exception as exc:
            text, ocr_error = "", str(exc)[:300]
        if text and (mode == "ocr" or _ocr_quality(text)):
            return done(target, "ocr", text, "testo_richiesto", mode, image=retained)
        if mode == "ocr":
            return done(target, "none", "", "ocr_fallito", mode, error=ocr_error, image=retained)
        vision = vision_describe(image, user_query)
        if vision.get("ok"):
            return done(target, "vision", vision["text"], "ocr_insufficiente", mode,
                        image=retained, vision_ms=vision["ms"], vision_model=vision["model"])
        if text:
            return done(target, "ocr", text, "ocr_insufficiente", mode, image=retained,
                        extra={"warning": "Vision non riuscita: " + str(vision.get("error"))})
        return done(target, "none", "", "ocr_e_vision_falliti", mode,
                    error=f"{ocr_error} · Vision: {vision.get('error')}")

    # Visual requests and an empty eye action use Vision first.
    vision = vision_describe(image, user_query)
    if vision.get("ok"):
        return done(target, "vision", vision["text"], "vision_richiesta", mode,
                    image=retained, vision_ms=vision["ms"], vision_model=vision["model"])
    if mode == "vision":
        return done(target, "none", "", "vision_fallita", mode,
                    error=str(vision.get("error")), image=retained,
                    vision_model=config.VISION_MODEL_NAME, vision_ms=vision.get("ms", 0))
    try:
        text = _ocr_image(image).strip()[:_MAX_CHARS]
        ocr_error = None
    except Exception as exc:
        text, ocr_error = "", str(exc)[:300]
    if text:
        return done(target, "ocr", text, "vision_fallback_ocr", mode, image=retained,
                    vision_ms=vision.get("ms", 0), vision_model=config.VISION_MODEL_NAME,
                    extra={"warning": "Vision non riuscita: " + str(vision.get("error"))})
    return done(target, "none", "", "vision_e_ocr_falliti", mode,
                error=f"Vision: {vision.get('error')} · OCR: {ocr_error or 'nessun testo'}")


def _window_pid(hwnd: int) -> int:
    pid = wintypes.DWORD(0)
    _user32.GetWindowThreadProcessId(hwnd, ctypes.byref(pid))
    return pid.value
