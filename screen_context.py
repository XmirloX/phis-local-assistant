"""Cattura del contesto schermo su richiesta esplicita (mai in background).

Flusso: finestra usata di recente -> testo selezionato (se la finestra e'
ancora in foreground) -> screenshot della finestra (PrintWindow, fallback
ImageGrab) -> OCR locale Windows.Media.Ocr via screen_ocr.ps1.
Nessun modello vision: zero VRAM aggiuntiva.
"""
from __future__ import annotations

import ctypes
import json
import os
import re
import subprocess
import tempfile
import time
from ctypes import wintypes
from pathlib import Path
from typing import Any

import config

_MAX_CHARS = config.SCREEN_CONTEXT_MAX_CHARS
_MAX_IMAGE_DIM = 2200
_TRACKER_MAX_AGE = 120.0
_OWN_PROCESS_NAMES = {"msedgewebview2.exe"}

_user32 = ctypes.windll.user32 if os.name == "nt" else None
_gdi32 = ctypes.windll.gdi32 if os.name == "nt" else None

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
        saved = None
    previous_foreground = _foreground_hwnd()
    focused = previous_foreground == target_hwnd
    # Default: mai rubare il focus (niente SW_RESTORE/SetForegroundWindow) per
    # non ridimensionare/spostare le finestre durante la cattura. La selezione
    # si legge solo se il target e' gia' in foreground; altrimenti si passa
    # direttamente all'OCR su bitmap, che non tocca affatto le finestre.
    if not focused and getattr(config, "SCREEN_STEAL_FOCUS", False):
        focused = _set_foreground(target_hwnd)
    try:
        if not focused and previous_foreground != target_hwnd:
            return None
        time.sleep(0.15)
        _send_ctrl_c()
        time.sleep(0.25)
        try:
            copied = pyperclip.paste()
        except Exception:
            copied = ""
        if copied and copied != saved:
            return copied
        return None
    finally:
        try:
            if saved is not None:
                pyperclip.copy(saved)
            elif saved is None:
                pyperclip.copy("")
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
    bitmap = None
    try:
        bitmap = _user32.CreateCompatibleBitmap(hwnd_dc, width, height)
        _gdi32.SelectObject(mem_dc, bitmap)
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
        _gdi32.GetDIBits(mem_dc, bitmap, 0, height, buffer, ctypes.byref(bmi), 0)
        image = Image.frombuffer("RGBA", (width, height), buffer, "raw", "BGRA", 0, 1)
        _gdi32.DeleteObject(bitmap)
        return image.convert("RGB")
    except Exception:
        return None
    finally:
        try:
            _gdi32.DeleteDC(mem_dc)
            _user32.ReleaseDC(hwnd, hwnd_dc)
        except Exception:
            pass


def _capture_screen_fallback(rect: tuple[int, int, int, int]):
    from PIL import ImageGrab
    left, top, right, bottom = rect
    return ImageGrab.grab(bbox=(left, top, right, bottom), all_screens=True)


def _ocr_image(image) -> str:
    """OCR locale via Windows.Media.Ocr; ritorna il testo o solleva RuntimeError."""
    config.RUNTIME_DIR.mkdir(parents=True, exist_ok=True)
    with tempfile.NamedTemporaryFile(suffix=".png", dir=config.RUNTIME_DIR,
                                     prefix="screen-", delete=False) as tmp:
        tmp_path = Path(tmp.name)
    try:
        if max(image.size) > _MAX_IMAGE_DIM:
            scale = _MAX_IMAGE_DIM / max(image.size)
            image = image.resize((max(1, int(image.width * scale)),
                                  max(1, int(image.height * scale))))
        image.save(tmp_path, "PNG")
        script = config.ROOT / "screen_ocr.ps1"
        result = subprocess.run(
            ["powershell.exe", "-NoProfile", "-NonInteractive", "-ExecutionPolicy", "Bypass",
             "-File", str(script), "-Path", str(tmp_path)],
            capture_output=True, timeout=30,
            creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
        )
        if result.returncode != 0:
            detail = (result.stderr or result.stdout or b"").decode("utf-8", errors="replace").strip()[:300]
            raise RuntimeError(f"OCR non riuscito: {detail or f'exit code {result.returncode}'}")
        text = result.stdout.decode("utf-8", errors="replace").strip()
        return text
    finally:
        try:
            tmp_path.unlink(missing_ok=True)
        except OSError:
            pass


# --- Router deterministico: selezione -> keyword -> OCR -> vision ---------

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
_OCR_MIN_CHARS = 80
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
    """True se l'OCR ha estratto testo sufficiente e leggibile."""
    compact = "".join(text.split())
    if len(compact) < _OCR_MIN_CHARS:
        return False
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
        image = _capture_window_bitmap(target, rect) or _capture_screen_fallback(rect)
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


def _vision_prompt(exercise: bool) -> str:
    if exercise:
        return (
            "Trascrivi fedelmente il testo dell'esercizio, tutte le formule, "
            "pedici, apici, simboli matematici/operatori e la struttura di "
            "eventuali tabelle, grafi o alberi presenti nell'immagine. "
            "Non risolvere l'esercizio: restituisci solo i dati estratti "
            "in modo preciso."
        )
    return (
        "Descrivi in modo preciso e conciso ciò che vedi in questa immagine: "
        "trascrivi tutto il testo leggibile, indica diagrammi, grafici, "
        "formule, colori e struttura del layout rilevanti. "
        "Rispondi in italiano, solo con i dati estratti."
    )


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
            "prompt": _vision_prompt(exercise),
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


def capture_screen_context(user_query: str = "", mode: str = "auto",
                           keep_image: bool = False) -> dict[str, Any]:
    """Cattura contesto schermo con router deterministico.

    mode: "auto" (selezione -> keyword -> OCR -> vision), "ocr" (solo
    selezione+OCR), "vision" (solo modello Vision on-demand).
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
    target, via = _pick_target(user_query)
    if not target:
        return {"ok": False, "window_title": "", "process": "", "source": "none",
                "text": "", "error": "Nessuna finestra esterna recente da analizzare.",
                "route_mode": mode, "motivo": "nessun_target", "vision_ms": 0,
                "vision_model": None, "target_via": "nessuno", "_image": None}

    def done(*args, **kwargs):
        kwargs.setdefault("via", via)
        return _result(*args, **kwargs)

    # Step A — testo selezionato (auto e ocr; in vision si salta il router).
    if mode in {"auto", "ocr"}:
        try:
            selection = _read_selection(target)
        except Exception:
            selection = None
        if selection and selection.strip():
            return done(target, "selection", selection.strip()[:_MAX_CHARS],
                           "selezione_testo", mode, image=None)

    # Vision forzata (mode="vision") oppure keyword nella domanda (auto).
    keyword = _match_keyword(user_query) if mode == "auto" else None
    if mode == "vision" or keyword:
        image, img_err = _capture_target_image(target)
        motivo = "forzata" if mode == "vision" else f"keyword:{keyword}"
        if image is not None:
            vision = vision_describe(image, user_query)
            if vision["ok"]:
                return done(target, "vision", vision["text"], motivo, mode,
                               image=image if keep_image else None,
                               vision_ms=vision["ms"], vision_model=vision["model"])
            vision_error = vision["error"]
        else:
            vision_error = img_err or "Screenshot non riuscito."
        # Fallback: se la vision fallisce (modello mancante, timeout, OCR
        # mai eseguito), riprova con l'OCR locale prima di arrendersi.
        ocr = _run_ocr(target)
        if ocr["text"]:
            return done(target, "ocr", ocr["text"], "vision_fallback", mode,
                           image=ocr["image"] if keep_image else None,
                           extra={"vision_error": vision_error,
                                  "vision_ms": vision.get("ms", 0) if image is not None else 0,
                                  "vision_model": config.VISION_MODEL_NAME})
        return done(target, "none", "", motivo, mode,
                       error=f"Vision non riuscita ({vision_error})"
                             + (f"; OCR: {ocr['error']}" if ocr["error"] else ""),
                       image=None)

    # Step C — OCR locale (default auto e mode="ocr").
    ocr = _run_ocr(target)
    if not ocr["text"]:
        return done(target, "none", "", "ocr", mode, error=ocr["error"],
                       image=None)
    text = ocr["text"]
    if mode == "ocr":
        return done(target, "ocr", text, "forzato", mode,
                       image=ocr["image"] if keep_image else None)
    if _ocr_quality(text):
        return done(target, "ocr", text, "testo_sufficiente", mode,
                       image=ocr["image"] if keep_image else None)

    # OCR povero -> fallback Vision (solo auto).
    image = ocr["image"]
    vision = vision_describe(image, user_query) if image is not None else {
        "ok": False, "text": "", "ms": 0, "model": config.VISION_MODEL_NAME,
        "error": "Screenshot non disponibile per la Vision."}
    if vision["ok"]:
        return done(target, "vision", vision["text"], "ocr_povero", mode,
                       image=image if keep_image else None,
                       vision_ms=vision["ms"], vision_model=vision["model"])
    # Vision fallita: restituisci comunque l'OCR con avviso.
    return done(target, "ocr", text, "ocr_povero_vision_fallback", mode,
                   image=image if keep_image else None,
                   vision_ms=vision.get("ms", 0),
                   vision_model=config.VISION_MODEL_NAME,
                   extra={"vision_error": vision["error"]})


def _window_pid(hwnd: int) -> int:
    pid = wintypes.DWORD(0)
    _user32.GetWindowThreadProcessId(hwnd, ctypes.byref(pid))
    return pid.value
