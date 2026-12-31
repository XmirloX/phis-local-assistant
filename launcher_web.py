# -*- coding: utf-8 -*-
"""Launcher desktop di Phis basato su pywebview (frontend in ui/).

Replica la logica di launcher.py senza CustomTkinter: avvia main.py come
sottoprocesso con stdout verso logs/phis.log, legge il file in polling e
inoltra gli eventi PHIS_* al frontend JavaScript via window.evaluate_js.
Le impostazioni e i file in .runtime/ sono gli stessi del launcher Tkinter.
"""
from __future__ import annotations

import codecs
import json
import os
import re
import subprocess
import threading
import time
import urllib.request
from datetime import datetime
from pathlib import Path

import config
import memory_store
import screen_context
import tuning
import turn_control

UI_DIR = config.ROOT / "ui"
INDEX_HTML = UI_DIR / "index.html"
MINI_HTML = UI_DIR / "mini.html"
ICON_ICO = config.ROOT / "assets" / "phis_icon.ico"
APP_ID = "phis.local.assistant"


class Api:
    """Ponte JavaScript ↔ backend esposta come window.pywebview.api."""

    def __init__(self, window_getter) -> None:
        self._window_getter = window_getter
        self.python = config.ROOT / ".venv" / "Scripts" / "python.exe"
        self.main_script = config.ROOT / "main.py"
        self.log_path = config.LOG_DIR / "phis.log"
        self.functions_path = config.ROOT / "FUNZIONI_PROGETTO.md"
        self.process: subprocess.Popen[bytes] | None = None
        self._log_position = 0
        self._pending_log_text = ""
        self._log_decoder = codecs.getincrementaldecoder("utf-8")(errors="replace")
        self._started_at: float | None = None
        self._stop_deadline: float | None = None
        self._stop_requested = False
        self._closing = False
        self._quitting = False
        self._tray_icon = None
        self._ready = False
        self._chat_session = False
        self._chat_only_next_start = False
        self._delta_buffer: list[str] = []
        self._pending_screen: dict | None = None
        self._screen_preview: dict | None = None
        self._screen_busy = False
        self._screen_lock = threading.RLock()
        self._screen_generation = 0
        self._control_lock = threading.RLock()
        self._turn_id = None
        self._confirmation = None
        self._last_user_message = ""
        self._last_assistant_message = ""
        self._reset_ack_pending = False
        self._hotkey_state = None
        self._screen_share = False
        # Mini-Phis galleggiante
        self._holder: dict | None = None
        self._mini_visible = False
        self._mini_expanded = False
        self._mini_hotkey_event = threading.Event()
        self._hotkey = None  # _GlobalHotkey, assegnata in main()
        self._mic_enabled = not config.MIC_LOCK_FILE.exists()
        # stato footer
        self._whisper_state = "in attesa"
        self._piper_state = "in attesa"
        self._ollama_state = "in attesa"
        self._last_asr = self._last_ollama = self._last_tts = self._last_turn = "—"
        # audio
        self._audio_device_keys: dict[str, str] = {}
        self._saved_audio_device_key = str(config.USER_SETTINGS["audio_device"])
        self._mic_test_running = False
        self._calibration_running = False
        self._ollama_models: list[str] = []
        self._ollama_online: bool | None = None
        self._motion_preview = bool(config.USER_SETTINGS.get("reduce_motion", False))
        self._prompt_overhead: int | None = None
        self._calibration_snapshot: dict | None = None
        self._calibration_noise = None
        self._calibration_result: dict | None = None
        self._poll_stop = threading.Event()
        self._purge_stale_chat_inbox()
        # Il poll parte da qui: senza questo, il primo giro leggerebbe
        # phis.log dall'inizio e riproporrebbe in chat le vecchie righe
        # PHIS_CHAT.* di tutte le sessioni precedenti.
        try:
            self._log_position = self.log_path.stat().st_size
        except OSError:
            self._log_position = 0
        threading.Thread(target=self._poll_loop, name="phis-web-poll", daemon=True).start()
        threading.Thread(target=self._load_recent_log, name="phis-web-log", daemon=True).start()

    @staticmethod
    def _purge_stale_chat_inbox() -> None:
        """Drop chat messages left in the inbox by previous sessions.

        ``main.py`` replays every ``*.json`` found in the inbox as a typed
        request, so stale files would resurface as ghost messages.
        """
        try:
            inbox = config.CHAT_INBOX_DIR
            if inbox.is_dir():
                for path in inbox.glob("*.json"):
                    path.unlink(missing_ok=True)
                for path in inbox.glob("*.tmp"):
                    path.unlink(missing_ok=True)
            config.CHAT_RESET_FILE.unlink(missing_ok=True)
        except OSError:
            pass

    # ------------------------------------------------------------------
    # Eventi verso il frontend
    # ------------------------------------------------------------------
    def _window(self):
        return self._window_getter()

    def _emit(self, payload: dict, *, include_mini: bool = True) -> None:
        try:
            data = json.dumps(payload, ensure_ascii=False)
        except (TypeError, ValueError):
            return
        js = f"window.Phis && Phis.onEvent({data})"
        windows = []
        try:
            windows.append(self._window())
        except Exception:
            pass
        if include_mini and self._holder is not None:
            try:
                windows.append(self._holder.get("mini"))
            except Exception:
                pass
        for window in windows:
            if window is None:
                continue
            try:
                window.evaluate_js(js)
            except Exception:
                pass

    def _emit_log(self, text: str) -> None:
        if text:
            self._emit({"type": "log", "text": text}, include_mini=False)

    def _set_screen_share(self, active: bool) -> None:
        """Condivisione schermo attiva: evento UI + titolo finestra + tray."""
        active = bool(active)
        if active == self._screen_share:
            return
        self._screen_share = active
        self._emit({"type": "screen_share", "active": active})
        base = f"{config.ASSISTANT_NAME} · Assistente locale"
        try:
            window = self._window()
            if window is not None:
                window.set_title(
                    ("● Condivisione schermo — " if active else "") + base)
        except Exception:
            pass
        icon = self._tray_icon
        if icon is not None:
            try:
                icon.title = ("Phis — condivisione schermo attiva"
                              if active else config.ASSISTANT_NAME)
            except Exception:
                pass

    # ------------------------------------------------------------------
    # Stato e impostazioni
    # ------------------------------------------------------------------
    def get_state(self) -> dict:
        running = bool(self.process and self.process.poll() is None)
        return {
            "assistant": config.ASSISTANT_NAME,
            "root": str(config.ROOT),
            "running": running,
            "ready": self._ready,
            "mic_enabled": self._mic_enabled,
            "chat_session": self._chat_session,
            "settings": dict(config.USER_SETTINGS),
            "owner": config.current_windows_user() or "",
            "owner_name": config.OWNER_WINDOWS_USER,
            "owner_ok": (not config.OWNER_WINDOWS_USER
                         or (config.current_windows_user() or "").casefold()
                            == config.OWNER_WINDOWS_USER.casefold()),
            "models": list(self._ollama_models),
            "ollama_online": self._ollama_online,
            "engines": {"whisper": self._whisper_state, "piper": self._piper_state,
                        "ollama": self._ollama_state},
            "context": config.OLLAMA_CONTEXT,
            "prompt_overhead": self._prompt_overhead_tokens(),
            "hotkey_status": self._hotkey_state,
            "screen_share": self._screen_share,
            "mini_geometry": self._load_mini_geometry(),
            "motion_preview": self._motion_preview,
            "last_user_message": self._last_user_message,
            "last_assistant_message": self._last_assistant_message,
            "screen_context": (self._pending_screen and {
                k: self._pending_screen.get(k) for k in (
                    "label", "source", "text", "window_title", "process", "self_window",
                    "thumbnail", "warning", "reviewed", "model_text")}),
            "turn_id": self._turn_id,
            "confirmation": self._confirmation,
        }

    def cancel_turn(self, token: str) -> bool:
        with self._control_lock:
            if not token or token != self._turn_id:
                return False
            try:
                turn_control.write_control(config.TURN_CANCEL_DIR, token, True)
                return True
            except (OSError, ValueError):
                return False

    def confirm_action(self, token: str, approved: bool) -> bool:
        with self._control_lock:
            if (not self._confirmation or token != self._confirmation.get("id")
                    or type(approved) is not bool):
                return False
            try:
                turn_control.write_control(config.CONFIRM_REPLY_DIR, token, {"approved": approved})
                self._confirmation = None
                return True
            except (OSError, ValueError):
                return False

    def _prompt_overhead_tokens(self) -> int:
        """Stima dei token di system prompt + schemi strumenti (~1 tok / 4 char)."""
        if self._prompt_overhead is None:
            try:
                import tools as _tools
                chars = len(config.SYSTEM_PROMPT) + len(
                    json.dumps(_tools.TOOL_SCHEMAS, ensure_ascii=False))
                self._prompt_overhead = chars // 4 + 96
            except Exception:
                self._prompt_overhead = 1100
        return self._prompt_overhead

    # -- modelli Ollama --------------------------------------------------
    def refresh_ollama_models(self) -> None:
        def query() -> None:
            names: list[str] = []
            online = False
            try:
                request = urllib.request.Request(
                    config.OLLAMA_BASE_URL.rstrip("/") + "/api/tags", method="GET")
                with urllib.request.urlopen(request, timeout=3) as response:
                    data = json.loads(response.read().decode("utf-8"))
                names = sorted({
                    str(item.get("name", "")).strip()
                    for item in data.get("models", []) if item.get("name")})
                online = True
            except Exception:
                names = []
            saved = str(config.USER_SETTINGS.get("ollama_model") or config.DEFAULT_OLLAMA_MODEL)
            values = list(names)
            if saved and saved not in values:
                values.insert(0, saved)
            if not values:
                values = [saved or config.DEFAULT_OLLAMA_MODEL]
            self._ollama_models = values
            self._ollama_online = online
            self._emit({"type": "models", "names": values, "selected": saved})
            self._emit({"type": "models_status", "online": online,
                        "selected_installed": saved in names})
        threading.Thread(target=query, name="phis-web-models", daemon=True).start()

    def set_ollama_model(self, model: str) -> bool:
        model = str(model or "").strip()[:128]
        if not model:
            return False
        try:
            config.save_user_settings({"ollama_model": model})
        except Exception as exc:
            self._emit({"type": "notify", "level": "error",
                        "text": f"Impossibile salvare il modello: {exc}"})
            return False
        self._emit({"type": "model_saved", "model": model})
        return True

    # -- impostazioni ----------------------------------------------------
    _SETTING_MAP = {
        "response_mode": lambda v: "quality" if v == "Più precisa" else "fast",
        "followup_seconds": lambda v: {"1 minuto": 60, "5 minuti": 300,
                                       "10 minuti": 600}.get(v, 300),
        "ollama_keep_alive": lambda v: {"Scarica subito": "0", "Mantieni 5 minuti": "5m",
                                        "Mantieni 15 minuti": "15m"}.get(v, "5m"),
        "whisper_model": lambda v: "small" if v == "Small · più precisa" else "base",
    }

    def get_settings(self) -> dict:
        return dict(config.USER_SETTINGS)

    def save_settings(self, values: dict) -> dict:
        values = values or {}
        try:
            updates = {
                "response_mode": self._SETTING_MAP["response_mode"](values.get("response_mode")),
                "followup_seconds": self._SETTING_MAP["followup_seconds"](values.get("followup_seconds")),
                "ollama_keep_alive": self._SETTING_MAP["ollama_keep_alive"](values.get("ollama_keep_alive")),
                "whisper_model": self._SETTING_MAP["whisper_model"](values.get("whisper_model")),
                "ollama_model": str(values.get("ollama_model", "")).strip()[:128],
                "audio_device": str(values.get("audio_device", "default"))[:256] or "default",
                "input_gain": round(float(values.get("input_gain", 1.0)), 2),
                "vad_threshold": round(float(values.get("vad_threshold", 0.5)), 2),
                "vad_silence_seconds": float(values.get("vad_silence_seconds", 0.4)),
                "reduce_motion": bool(values.get("reduce_motion", False)),
                "close_to_tray": bool(values.get("close_to_tray", True)),
                "screen_mode": str(values.get("screen_mode", "auto"))[:16],
            }
            saved = config.save_user_settings(updates)
        except (OSError, ValueError, KeyError, TypeError) as exc:
            return {"ok": False, "error": str(exc)}
        self._saved_audio_device_key = str(saved["audio_device"])
        self.preview_motion(bool(saved["reduce_motion"]))
        return {"ok": True, "settings": dict(saved)}

    def preview_motion(self, enabled: bool) -> None:
        """Preview motion in both windows without writing preferences."""
        self._motion_preview = bool(enabled)
        self._emit({"type": "motion_preview", "enabled": bool(enabled)})

    # -- memoria utente (data/ : profile.json, events.jsonl, modifiche) --
    def get_memory(self) -> dict:
        try:
            return {
                "ok": True,
                "facts": memory_store.list_facts(),
                "frozen": memory_store.is_frozen(),
                "pending": len(memory_store.list_pending()),
            }
        except Exception as exc:
            return {"ok": False, "error": str(exc)}

    def memory_delete(self, fact_id: str) -> dict:
        try:
            fact = memory_store.delete_fact(str(fact_id or "")[:40])
            return {"ok": fact is not None}
        except Exception as exc:
            return {"ok": False, "error": str(exc)}

    def memory_set_frozen(self, frozen: bool) -> dict:
        try:
            if frozen:
                memory_store.freeze()
            else:
                memory_store.unfreeze()
            return {"ok": True, "frozen": memory_store.is_frozen()}
        except Exception as exc:
            return {"ok": False, "error": str(exc)}

    # -- tuning controllato (tuning.json / tuning_history.jsonl) ---------
    def get_tuning(self) -> dict:
        try:
            return tuning.public_state()
        except Exception as exc:
            return {"ok": False, "error": str(exc)}

    def tuning_undo(self) -> dict:
        try:
            return {"ok": True, "text": tuning.undo_last()}
        except Exception as exc:
            return {"ok": False, "error": str(exc)}

    def tuning_set_frozen(self, frozen: bool) -> dict:
        try:
            tuning.set_frozen(bool(frozen))
            return {"ok": True, "frozen": tuning.is_frozen()}
        except Exception as exc:
            return {"ok": False, "error": str(exc)}

    # -- microfono / audio -----------------------------------------------
    def set_mic_enabled(self, enabled: bool) -> bool:
        enabled = bool(enabled)
        try:
            config.RUNTIME_DIR.mkdir(parents=True, exist_ok=True)
            if enabled:
                config.MIC_LOCK_FILE.unlink(missing_ok=True)
            else:
                config.MIC_LOCK_FILE.touch()
            self._mic_enabled = enabled
            self._emit({"type": "mic_state", "enabled": enabled})
            return True
        except OSError as exc:
            self._emit({"type": "notify", "level": "error",
                        "text": f"Microfono non aggiornato: {exc}"})
            return False

    def list_audio_devices(self) -> None:
        def query() -> None:
            try:
                from audio_io import list_input_devices
                devices = list_input_devices()
                error = ""
            except Exception as exc:
                devices, error = [], f"Elenco microfoni non leggibile: {exc}"
            labels = ["Predefinito Windows"]
            keys = {"Predefinito Windows": "default"}
            for device in devices:
                label = str(device["label"])
                keys[label] = str(device["key"])
                labels.append(label)
            self._audio_device_keys = keys
            self._emit({"type": "audio_devices", "labels": labels,
                        "keys": keys, "saved_key": self._saved_audio_device_key,
                        "error": error})
        threading.Thread(target=query, name="phis-web-devices", daemon=True).start()

    def test_microphone(self, device_label: str = "", gain: float = 1.0) -> None:
        if self.process and self.process.poll() is None:
            self._emit({"type": "mic_test", "ok": False,
                        "error": "Ferma Phis prima di provare il microfono."})
            return
        if self._mic_test_running or self._calibration_running:
            return
        device_key = self._audio_device_keys.get(device_label, "default")
        self._mic_test_running = True
        self._emit({"type": "mic_test", "ok": None, "busy": True})

        def capture() -> None:
            try:
                from audio_io import measure_input_level
                result = measure_input_level(device_key, float(gain), seconds=2.0)
                error = None
            except Exception as exc:
                result, error = None, str(exc)
            self._mic_test_running = False
            if error:
                self._emit({"type": "mic_test", "ok": False, "error": error})
                return
            rms, peak, clipped = result
            if rms < 0.006:
                hint, level = "Segnale debole: avvicinati o aumenta il guadagno.", "warn"
            elif peak >= 0.98 or clipped >= 0.001:
                hint, level = "Picco alto: riduci il guadagno per evitare distorsione.", "warn"
            else:
                hint, level = "Livello OK.", "ok"
            self._emit({"type": "mic_test", "ok": True, "level": level,
                        "rms": round(rms * 100, 1), "peak": round(peak * 100),
                        "clipped": round(clipped * 100, 2), "hint": hint})
        threading.Thread(target=capture, name="phis-web-mictest", daemon=True).start()

    # -- calibrazione (stessa logica a due fasi del launcher Tkinter) ------
    def calibrate_capture(self, stage: str, device_label: str = "") -> None:
        if self.process and self.process.poll() is None:
            self._emit({"type": "calibration", "stage": "error",
                        "error": "Ferma Phis prima di calibrare il microfono."})
            return
        if self._mic_test_running or self._calibration_running:
            return
        key = self._audio_device_keys.get(device_label, "default")
        self._calibration_running = True

        def capture() -> None:
            from audio_io import (
                analyze_microphone_calibration, capture_input_audio,
                get_input_device_snapshot)
            snapshot = self._calibration_snapshot
            sample = None
            result = None
            error = None
            try:
                if stage == "noise":
                    snapshot = get_input_device_snapshot(key)
                if snapshot is None:
                    raise RuntimeError("Seleziona un microfono e ripeti la calibrazione.")
                sample = capture_input_audio(snapshot, 3.0 if stage == "noise" else 4.0)
                if stage == "speech":
                    if self._calibration_noise is None:
                        raise RuntimeError("Il campione di rumore non è più disponibile. Riparti dalla prima fase.")
                    result = analyze_microphone_calibration(self._calibration_noise, sample)
                    del sample
                    sample = None
            except Exception as exc:
                error = str(exc)
            self._calibration_running = False
            if error:
                self._calibration_noise = self._calibration_snapshot = self._calibration_result = None
                self._emit({"type": "calibration", "stage": "error", "error": error})
                return
            if stage == "noise":
                self._calibration_snapshot = snapshot
                self._calibration_noise = sample
                self._emit({"type": "calibration", "stage": "noise_done"})
                return
            self._calibration_snapshot = snapshot
            self._calibration_noise = None
            self._calibration_result = result or {}
            self._emit({"type": "calibration", "stage": "result",
                        "result": self._calibration_result})
        threading.Thread(target=capture, name=f"phis-web-cal-{stage}", daemon=True).start()

    def calibrate_confirm(self) -> None:
        if not self._calibration_snapshot or not self._calibration_result:
            return
        snapshot = dict(self._calibration_snapshot)
        key = str(snapshot.get("requested_key", "default"))

        def verify() -> None:
            from audio_io import get_input_device_snapshot
            error = None
            try:
                current = get_input_device_snapshot(key)
                if (current.get("key"), current.get("host"), current.get("name")) != (
                        snapshot.get("key"), snapshot.get("host"), snapshot.get("name")):
                    raise RuntimeError("Il microfono è cambiato dopo la registrazione. Ripeti la calibrazione.")
            except Exception as exc:
                error = str(exc)
            if error:
                self._calibration_result = self._calibration_snapshot = self._calibration_noise = None
                self._emit({"type": "calibration", "stage": "error", "error": error})
                return
            result = self._calibration_result
            device_key = str(snapshot.get("requested_key", "default"))
            try:
                config.save_user_settings({
                    "audio_device": device_key,
                    "input_gain": float(result["gain"]),
                    "vad_threshold": float(result["vad_threshold"])})
            except (OSError, ValueError, KeyError) as exc:
                self._emit({"type": "calibration", "stage": "error",
                            "error": f"Impossibile salvare: {exc}"})
                return
            self._saved_audio_device_key = device_key
            self._emit({"type": "calibration", "stage": "saved",
                        "gain": float(result["gain"]),
                        "vad_threshold": float(result["vad_threshold"])})
        threading.Thread(target=verify, name="phis-web-cal-verify", daemon=True).start()

    def calibrate_reset(self) -> None:
        self._calibration_snapshot = self._calibration_noise = self._calibration_result = None

    # -- chat ------------------------------------------------------------
    def new_chat(self) -> None:
        """Azzera la conversazione: UI subito, cronologia backend via file flag."""
        with self._screen_lock:
            self._screen_generation += 1
            self._pending_screen = None
            self._screen_preview = None
            self._set_screen_share(False)
        running = bool(self.process and self.process.poll() is None)
        if running:
            if self._turn_id:
                self.cancel_turn(self._turn_id)
            try:
                config.RUNTIME_DIR.mkdir(parents=True, exist_ok=True)
                self._reset_ack_pending = True
                config.CHAT_RESET_FILE.touch()
            except OSError:
                self._reset_ack_pending = False
                self._emit({"type": "notify", "level": "error", "text": "Nuova chat non avviata."})
                return
        self._last_user_message = self._last_assistant_message = ""
        self._emit({"type": "chat_reset"})
        self._emit({"type": "log_clear"})
        self._emit({"type": "screen_clear"})

    # -- contesto schermo (on-demand) ------------------------------------
    def list_screen_targets(self) -> list[dict]:
        return screen_context.list_screen_targets()

    def open_screen_picker(self) -> None:
        self.show_main()
        self._emit({"type": "open_screen_picker"}, include_mini=False)

    def cancel_screen_preview(self) -> None:
        with self._screen_lock:
            self._screen_generation += 1
            self._screen_preview = None

    def attach_screen_preview(self, token: str) -> bool:
        with self._screen_lock:
            preview = self._screen_preview
            if not preview or preview["id"] != token:
                return False
            self._pending_screen = preview["context"]
            self._screen_preview = None
            self._set_screen_share(True)
            self._emit({"type": "screen_context", "ok": True,
                        **{k: v for k, v in self._pending_screen.items() if k != "image"}})
            return True

    def capture_screen(self, user_query: str = "", target_hwnd=None,
                       mode_override=None, preview_only: bool = False) -> None:
        """Cattura una finestra; in modalità anteprima attende la conferma."""
        with self._screen_lock:
            if self._screen_busy:
                self._emit({"type": "screen_preview" if preview_only else "screen_context",
                            "ok": False, "busy": True,
                            "error": "Cattura già in corso…"})
                return
            self._screen_busy = True
            generation = self._screen_generation
        mode = mode_override or str(config.USER_SETTINGS.get("screen_mode", "auto"))
        mode = mode if mode in {"auto", "ocr", "vision"} else "auto"
        try:
            target = int(target_hwnd) if target_hwnd is not None else None
        except (TypeError, ValueError):
            target = 0
        query = str(user_query or "")[:500]

        def work() -> None:
            self._emit({"type": "screen_analysis", "state": "start",
                        "mode": mode, "target": "", "title": ""})
            try:
                result = screen_context.capture_screen_context(
                    user_query=query, mode=mode, keep_image=True, target_hwnd=target)
            except Exception as exc:
                result = {"ok": False, "window_title": "", "process": "",
                          "source": "none", "text": "", "error": str(exc)[:300],
                          "route_mode": mode, "motivo": "eccezione",
                          "vision_ms": 0, "vision_model": None, "_image": None}
            with self._screen_lock:
                self._screen_busy = False
                if generation != self._screen_generation:
                    self._emit({"type": "screen_analysis", "state": "idle", "mode": "none"})
                    if not preview_only:
                        self._emit({"type": "screen_context", "ok": False, "cancelled": True})
                    return
                ok = bool(result.get("ok"))
                image = result.pop("_image", None)
                if preview_only:
                    self._emit_log(
                        f'[SCREEN_ROUTER] mode={mode} source={result.get("source", "none")} '
                        f'motivo={result.get("motivo", "-")} '
                        f'vision_ms={result.get("vision_ms", 0)} ok={ok}\n'
                    )
                    if ok:
                        token = turn_control.new_id()
                        context = {k: result.get(k) for k in (
                            "source", "text", "window_title", "process", "warning", "motivo",
                            "vision_model")}
                        context.update({"label": self._screen_label(result), "image": image,
                                        "thumbnail": screen_context.image_thumbnail(image),
                                        "reviewed": True, "self_window": False})
                        context["model_text"] = screen_context.format_screen_context(context)
                        self._screen_preview = {"id": token, "context": context}
                        self._emit({"type": "screen_preview", "ok": True, "id": token,
                                    **{k: v for k, v in context.items() if k != "image"}})
                    else:
                        self._screen_preview = None
                        self._emit({"type": "screen_preview", "ok": False,
                                    "error": result.get("error") or "Cattura non riuscita."})
                    self._emit({"type": "screen_analysis", "state": "idle", "mode": "none"})
                    return
                if ok:
                    self._pending_screen = {
                        "text": result["text"],
                        "label": self._screen_label(result),
                        "source": result.get("source"),
                        "window_title": result.get("window_title"),
                        "process": result.get("process"),
                        "self_window": result.get("self_window", False),
                        "image": image,
                    }
                else:
                    self._pending_screen = None
                self._set_screen_share(ok)
                title = str(result.get("window_title") or "-")
                process = str(result.get("process") or "-")
                self._emit({"type": "screen_analysis", "state": "done",
                            "mode": result.get("source") or "none",
                            "target": process, "title": title})
                self_window = ("phis" in title.lower()
                               and process.lower().startswith("python"))
                warn = " [attenzione: possibile finestra Phis]" if self_window else ""
                vision_ms = result.get("vision_ms") or 0
                self._emit_log(
                    f'[SCREEN_ROUTER] mode={result.get("route_mode", mode)} '
                    f'scelta={result.get("source", "none")} '
                    f'motivo="{result.get("motivo", "-")}" '
                    f'target={process} title="{title}" '
                    f'via={result.get("target_via", "-")} '
                    f'source={result.get("source", "none")} '
                    f'chars={len(result.get("text") or "")} vision_ms={vision_ms}'
                    + (f" vision_model={result['vision_model']}" if result.get("vision_model") else "")
                    + (f" error={result.get('error')}" if result.get("error") else "")
                    + warn + "\n"
                )
                self._emit({"type": "screen_context", **result,
                            "self_window": self_window,
                            "label": self._screen_label(result) if ok else ""})

        threading.Thread(target=work, name="phis-screen-capture", daemon=True).start()

    @staticmethod
    def _screen_label(result: dict) -> str:
        title = result.get("window_title") or "Finestra"
        engine = {
            "selection": "Selezione",
            "ocr": "OCR",
            "vision": f"Vision · {result.get('vision_model') or config.VISION_MODEL_NAME}",
        }.get(result.get("source"), "")
        chars = len(result.get("text") or "")
        suffix = f" ({engine})" if engine else ""
        return f"{title}{suffix} · {chars:,} caratteri".replace(",", ".")

    def clear_screen_context(self) -> None:
        with self._screen_lock:
            self._screen_generation += 1
            self._pending_screen = None
            self._screen_preview = None
            self._set_screen_share(False)
            self._emit({"type": "screen_clear"})

    # -- Mini-Phis galleggiante ------------------------------------------
    _MINI_GEOMETRY_FILE = config.RUNTIME_DIR / "mini-geometry.json"
    _MINI_DEFAULT_SIZE = (540, 56)

    def _mini_window(self):
        return self._holder.get("mini") if self._holder is not None else None

    def _load_mini_geometry(self) -> dict:
        try:
            data = json.loads(self._MINI_GEOMETRY_FILE.read_text(encoding="utf-8"))
            w = int(data.get("w", 0)); h = int(data.get("h", 0))
            if 300 <= w <= 1600:
                # Legacy heights at or below 100 belonged to the closed bar.
                expanded = int(data.get("expanded_h", h if h > 120 else 260))
                return {"w": max(440, w), "h": 56, "expanded_h": max(160, min(900, expanded)),
                        "x": int(data.get("x", -1)), "y": int(data.get("y", -1))}
        except (OSError, json.JSONDecodeError, TypeError, ValueError):
            pass
        return {}

    def _save_mini_geometry(self, width: int, height: int, expanded_height=None) -> None:
        window = self._mini_window()
        try:
            config.RUNTIME_DIR.mkdir(parents=True, exist_ok=True)
            payload = {"w": max(440, min(1600, int(width))), "h": 56,
                       "expanded_h": max(160, min(900, int(expanded_height or 260))),
                       "x": int(getattr(window, "x", -1) if getattr(window, "x", None) is not None else -1),
                       "y": int(getattr(window, "y", -1) if getattr(window, "y", None) is not None else -1)}
            tmp = self._MINI_GEOMETRY_FILE.with_suffix(".tmp")
            tmp.write_text(json.dumps(payload), encoding="utf-8")
            os.replace(tmp, self._MINI_GEOMETRY_FILE)
        except (OSError, TypeError, ValueError):
            pass

    def _create_mini_window(self) -> None:
        import webview
        geo = self._load_mini_geometry()
        window = webview.create_window(
            config.ASSISTANT_NAME,
            str(MINI_HTML),
            js_api=self,
            width=geo.get("w", self._MINI_DEFAULT_SIZE[0]),
            height=geo.get("h", self._MINI_DEFAULT_SIZE[1]),
            frameless=True, transparent=False, on_top=True, resizable=True,
            background_color="#0b1220",
        )
        def focus_input():
            try:
                window.evaluate_js("window.__miniFocus && window.__miniFocus()")
            except Exception:
                pass
        window.events.loaded += focus_input
        if geo.get("x", -1) >= 0 and geo.get("y", -1) >= 0:
            try:
                window.move(geo["x"], geo["y"])
            except Exception:
                pass
        self._holder["mini"] = window
        self._mini_visible = True

    def toggle_mini(self) -> None:
        """Mostra/nasconde la mini-finestra (hotkey e toggle sidebar)."""
        window = self._mini_window()
        if window is None:
            self._create_mini_window()
            return
        if self._mini_visible:
            window.hide()
            self._mini_visible = False
        else:
            try:
                window.show()
                window.restore()
            except Exception:
                pass
            self._mini_visible = True
            try:
                window.evaluate_js("window.__miniFocus && window.__miniFocus()")
            except Exception:
                pass

    def set_mini_overlay(self, enabled: bool) -> None:
        """Attiva/disattiva il Mini-Phis: lo crea se serve, lo chiude se no."""
        window = self._mini_window()
        if enabled and window is None:
            self._create_mini_window()
        elif not enabled and window is not None:
            try:
                window.destroy()
            except Exception:
                pass
            self._holder["mini"] = None
            self._mini_visible = False

    def mini_resize(self, width, height) -> None:
        """Ridimensiona la mini-finestra (larghezza opzionale: None = invariata)."""
        window = self._mini_window()
        if window is None:
            return
        try:
            w = int(width) if width else int(window.width)
            h = int(height)
        except (TypeError, ValueError):
            return
        w = max(440, min(1600, w))
        h = max(56, min(900, h))
        try:
            window.resize(w, h)
        except Exception:
            pass

    def mini_save_geometry(self, width: int, height: int, expanded_height=None) -> None:
        self._save_mini_geometry(width, height, expanded_height)

    def update_mini_hotkey(self, combo: str) -> dict:
        """Cambia la scorciatoia globale del Mini-Phis (js_api)."""
        combo = str(combo or "").strip().lower()
        if _parse_hotkey(combo) is None:
            return {"ok": False, "error": "Combinazione non valida o non supportata."}
        if self._hotkey is None:
            return {"ok": False, "error": "Hotkey non disponibile su questo sistema."}
        if not self._hotkey.set(combo):
            return {"ok": False, "error": "Combinazione non valida."}
        try:
            config.save_user_settings({"mini_hotkey": combo})
        except OSError as exc:
            return {"ok": False, "error": str(exc)}
        return {"ok": True, "hotkey": combo}

    def mini_hide(self) -> None:
        window = self._mini_window()
        if window is not None:
            try:
                window.hide()
            except Exception:
                pass
        self._mini_visible = False

    def show_main(self) -> None:
        window = self._window()
        if window is not None:
            try:
                window.show()
                window.restore()
            except Exception:
                pass

    def hide_main(self) -> None:
        window = self._window()
        if window is not None:
            try:
                window.hide()
            except Exception:
                pass

    def close_to_tray_enabled(self) -> bool:
        return bool(config.USER_SETTINGS.get("close_to_tray", True))

    def quit_app(self) -> None:
        """Uscita definitiva: chiude finestre, ferma il tray e il backend."""
        self._quitting = True
        self._closing = True
        icon = self._tray_icon
        self._tray_icon = None
        if icon is not None:
            try:
                icon.stop()
            except Exception:
                pass
        self.stop()
        holder = self._holder or {}
        for key in ("mini", "window"):
            window = holder.get(key)
            if window is not None:
                try:
                    window.destroy()
                except Exception:
                    pass

    def on_main_closing(self):
        """Gestisce la X della finestra principale.

        pywebview annulla la chiusura solo se un handler ritorna False.
        """
        if self._quitting:
            return True
        if self.close_to_tray_enabled() and getattr(self._tray_icon, "visible", False):
            self.hide_main()
            return False
        self.request_close()
        return True

    def send_chat(self, text: str, attach_screen: bool = False) -> bool:
        text = str(text or "").strip()
        if not text:
            return False
        with self._screen_lock:
            original_screen = self._pending_screen if attach_screen else None
            pending_screen = dict(original_screen) if original_screen else None
        if attach_screen and pending_screen is None:
            self._emit({"type": "notify", "level": "warn", "text": "Contesto schermo non più disponibile."})
            return False
        running = bool(self.process and self.process.poll() is None)
        try:
            config.CHAT_INBOX_DIR.mkdir(parents=True, exist_ok=True)
            target = config.CHAT_INBOX_DIR / f"{time.time_ns()}.json"
            temporary = target.with_suffix(".tmp")
            payload: dict = {"text": text}
            if pending_screen:
                pending = pending_screen
                # Upgrade a Vision: se al momento della cattura la query non
                # conteneva keyword visive/esercizi, ma il messaggio ora le
                # contiene, descriviamo lo screenshot con moondream.
                mode = str(config.USER_SETTINGS.get("screen_mode", "auto"))
                image = pending.get("image")
                if (not pending.get("reviewed") and mode == "auto" and image is not None
                        and pending.get("source") == "ocr"
                        and screen_context._match_keyword(text)):
                    self._emit({"type": "screen_analysis", "state": "start",
                                "mode": "vision", "target": "", "title": ""})
                    try:
                        vision = screen_context.vision_describe(image, text)
                    except Exception as exc:
                        vision = {"ok": False, "ms": 0, "error": str(exc)[:200]}
                    if vision.get("ok"):
                        pending["text"] = vision["text"]
                        pending["source"] = "vision"
                        pending["image"] = None
                        self._emit({"type": "screen_analysis", "state": "done",
                                    "mode": "vision", "target": "", "title": ""})
                        self._emit_log(
                            f'[SCREEN_ROUTER] mode=auto scelta=vision '
                            f'motivo="upgrade_send" target=- title="-" '
                            f'source=vision chars={len(vision["text"])} '
                            f'vision_ms={vision.get("ms", 0)} '
                            f'vision_model={config.VISION_MODEL_NAME}\n'
                        )
                    else:
                        self._emit({"type": "screen_analysis", "state": "idle",
                                    "mode": "none", "target": "", "title": ""})
                        self._emit_log(
                            f'[SCREEN_ROUTER] mode=auto scelta={pending.get("source")} '
                            f'motivo="upgrade_send_vision_fallback" '
                            f'error={vision.get("error")}\n'
                        )
                payload["screen"] = (pending["model_text"] if pending.get("reviewed")
                                     else screen_context.format_screen_context(pending))
            temporary.write_text(
                json.dumps(payload, ensure_ascii=False), encoding="utf-8")
            os.replace(temporary, target)
        except OSError as exc:
            self._emit({"type": "notify", "level": "error",
                        "text": f"Messaggio non inviato: {exc}"})
            return False
        if not running:
            self._chat_only_next_start = True
            self.start()
            if not self.process or self.process.poll() is not None:
                target.unlink(missing_ok=True)
                return False
        if original_screen is not None:
            with self._screen_lock:
                if self._pending_screen is original_screen:
                    self._pending_screen = None
                    self._set_screen_share(False)
                    self._emit({"type": "screen_clear"})
        return True

    # -- ciclo di vita del processo ---------------------------------------
    def start(self) -> None:
        chat_only = self._chat_only_next_start
        self._chat_only_next_start = False
        mic_off = chat_only or not self._mic_enabled
        if self.process and self.process.poll() is None:
            return
        if self._mic_test_running or self._calibration_running:
            self._emit({"type": "notify", "level": "warn",
                        "text": "Attendi la fine della prova microfono prima di avviare Phis."})
            return
        if not self.python.is_file() or not self.main_script.is_file():
            self._emit_status("error", "Setup incompleto",
                              "Non trovo l'ambiente Python o main.py. Esegui setup.ps1.")
            return

        config.RUNTIME_DIR.mkdir(parents=True, exist_ok=True)
        config.LOG_DIR.mkdir(parents=True, exist_ok=True)
        config.STOP_FILE.unlink(missing_ok=True)
        self._ready = False
        self._chat_session = False
        self._whisper_state = "caricamento"
        self._piper_state = "caricamento"
        self._ollama_state = "caricamento"
        self._last_asr = self._last_ollama = self._last_tts = self._last_turn = "—"
        self._stop_requested = False
        self._stop_deadline = None
        self._pending_log_text = ""
        self._log_decoder = codecs.getincrementaldecoder("utf-8")(errors="replace")
        self._started_at = time.monotonic()
        self._delta_buffer = []
        marker = f"\n--- Avvio {datetime.now().astimezone().strftime('%d/%m/%Y %H:%M:%S')} ---\n"
        self._emit({"type": "chat_reset"})
        self._emit({"type": "log_clear"})
        self._emit({"type": "chat", "role": "system",
                    "text": "Avvio in chat: il microfono resta spento, scrivi qui sotto."
                    if mic_off else
                    "Avvio in corso. Attendi lo stato verde prima di parlare."})
        self._emit_log(marker)

        try:
            archived = self._archive_non_utf8_log()
            if archived is not None:
                note = f"Registro precedente non UTF-8 conservato in: {archived.name}\n"
                marker += note
                self._emit_log(note)
            with self.log_path.open("ab", buffering=0) as output:
                output.write(marker.encode("utf-8"))
                self._log_position = output.tell()
                child_env = os.environ.copy()
                child_env["PYTHONIOENCODING"] = "utf-8"
                child_env["PYTHONUTF8"] = "1"
                if mic_off:
                    child_env["PHIS_CHAT_ONLY"] = "1"
                    config.MIC_LOCK_FILE.touch()
                else:
                    config.MIC_LOCK_FILE.unlink(missing_ok=True)
                self.process = subprocess.Popen(
                    [str(self.python), "-u", str(self.main_script)],
                    cwd=str(config.ROOT), stdin=subprocess.DEVNULL,
                    stdout=output, stderr=subprocess.STDOUT, env=child_env,
                    creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
        except OSError as exc:
            self.process = None
            self._emit_log(f"Impossibile avviare Python: {exc}\n")
            self._emit_status("error", "Avvio non riuscito", str(exc))
            return
        self._emit({"type": "process", "running": True})
        self._emit_status("starting", "Avvio in corso",
                          "Carico il modello audio e verifico il microfono…")

    def stop(self) -> None:
        if not self.process or self.process.poll() is not None:
            return
        if self._stop_requested:
            return
        config.RUNTIME_DIR.mkdir(parents=True, exist_ok=True)
        config.STOP_FILE.touch()
        self._stop_requested = True
        self._stop_deadline = time.monotonic() + 10
        self._emit_status("stopping", "Chiusura in corso", "Sto rilasciando il microfono…")

    def request_close(self) -> None:
        """Called by pywebview on window close."""
        self._closing = True
        if self.process and self.process.poll() is None:
            self.stop()
        else:
            self._poll_stop.set()

    # ------------------------------------------------------------------
    # Polling del registro (equivalente di _poll_process)
    # ------------------------------------------------------------------
    def _poll_loop(self) -> None:
        last_errors: dict[str, float] = {}
        last_output = 0.0

        def report(component: str, error: Exception) -> None:
            now = time.monotonic()
            if now - last_errors.get(component, float("-inf")) >= 30:
                last_errors[component] = now
                self._emit_log(f"[{component}] {type(error).__name__}: {error}\n")

        while not self._poll_stop.is_set():
            try:
                try:
                    screen_context.poll_foreground()
                except Exception as exc:
                    report("Monitor finestre", exc)
                if self._mini_hotkey_event.is_set():
                    self._mini_hotkey_event.clear()
                    self.toggle_mini()
                if self._read_new_output():
                    last_output = time.monotonic()
                if self.process:
                    return_code = self.process.poll()
                    if return_code is not None:
                        self._read_new_output()
                        self._finish_process(return_code)
                    elif self._stop_deadline and time.monotonic() >= self._stop_deadline:
                        try:
                            self.process.terminate()
                            self._emit_log("Arresto forzato dopo 10 secondi.\n")
                        except OSError as exc:
                            self._emit_log(f"Chiusura del processo non riuscita: {exc}\n")
                        self._stop_deadline = None
            except Exception as exc:
                report("Monitor registro", exc)
            active = self.process is not None
            streaming = time.monotonic() - last_output < 1.0
            self._poll_stop.wait(0.08 if active and streaming else 0.15 if active else 0.3)

    def _read_new_output(self) -> bool:
        if not self.log_path.exists():
            return False
        try:
            size = self.log_path.stat().st_size
            if size < self._log_position:
                self._log_position = 0
                self._pending_log_text = ""
                self._log_decoder = codecs.getincrementaldecoder("utf-8")(errors="replace")
            with self.log_path.open("rb") as handle:
                handle.seek(self._log_position)
                data = handle.read(65536)
                self._log_position = handle.tell()
        except OSError:
            return False
        if data:
            text = self._log_decoder.decode(data, final=False)
            if text:
                self._consume_output_text(text)
        return bool(data)

    def _consume_output_text(self, text: str) -> None:
        self._emit_log(text)
        self._pending_log_text += text
        while "\n" in self._pending_log_text:
            line, self._pending_log_text = self._pending_log_text.split("\n", 1)
            clean = line.strip()
            self._process_status_line(clean)
            self._process_chat_line(clean)
        self._flush_chat_deltas()

    def _flush_chat_deltas(self) -> None:
        """Invia tutti i delta accumulati in una sola chiamata JS."""
        if not self._delta_buffer:
            return
        text = "".join(self._delta_buffer)
        self._delta_buffer.clear()
        self._emit({"type": "chat_delta", "text": text})

    def _process_chat_line(self, line: str) -> None:
        for prefix, event_type in (("PHIS_TURN | ", "turn"), ("PHIS_CONFIRM | ", "confirmation")):
            if line.startswith(prefix):
                self._flush_chat_deltas()
                try:
                    item = json.loads(line[len(prefix):])
                    with self._control_lock:
                        if event_type == "turn":
                            if item.get("state") == "start":
                                self._turn_id = item.get("id")
                            elif item.get("id") == self._turn_id:
                                self._turn_id = None
                                self._confirmation = None
                        elif item.get("state") == "open":
                            self._confirmation = item
                        elif self._confirmation and item.get("id") == self._confirmation.get("id"):
                            self._confirmation = None
                        self._emit({"type": event_type, **item})
                except (ValueError, TypeError, AttributeError):
                    pass
                return
        if line.startswith("PHIS_STREAM_RESET | "):
            self._delta_buffer.clear()
            self._emit({"type": "stream_reset"})
            return
        delta_prefix = "PHIS_CHAT_DELTA | "
        if line.startswith(delta_prefix):
            try:
                item = json.loads(line[len(delta_prefix):])
                delta = item.get("text")
                if isinstance(delta, str):
                    self._delta_buffer.append(delta)
            except (json.JSONDecodeError, AttributeError, TypeError):
                self._flush_chat_deltas()
                self._emit({"type": "chat", "role": "system",
                            "text": "Risposta in streaming non leggibile; consulta il registro tecnico."})
            return
        self._flush_chat_deltas()
        if line.startswith("PHIS_TOKENS | "):
            try:
                item = json.loads(line[len("PHIS_TOKENS | "):])
                self._emit({"type": "tokens",
                            "prompt": item.get("prompt"),
                            "completion": item.get("completion")})
            except (json.JSONDecodeError, AttributeError, TypeError):
                pass
            return
        if line.startswith("PHIS_CHAT_RESET |"):
            self._last_user_message = self._last_assistant_message = ""
            if self._reset_ack_pending:
                self._reset_ack_pending = False
            else:
                self._emit({"type": "chat_reset"})
            return
        prefix = "PHIS_CHAT | "
        if not line.startswith(prefix):
            return
        try:
            item = json.loads(line[len(prefix):])
            role, text = item.get("role"), item.get("text")
            if role in {"user", "assistant"} and isinstance(text, str) and text.strip():
                if role == "user":
                    self._last_user_message = text
                else:
                    self._last_assistant_message = text
                self._emit({"type": "chat", "role": role, "text": text})
        except (json.JSONDecodeError, AttributeError, TypeError):
            self._emit({"type": "chat", "role": "system",
                        "text": "Evento conversazione non leggibile; consulta il registro tecnico."})

    # -- mappatura stati -> eventi UI ------------------------------------
    _STATUS_MAP = {
        "READY": ("In ascolto", "green",
                  "Microfono attivo e pronto. Pronuncia «{name}» seguito dalla richiesta."),
        "VOICE": ("Voce rilevata", "blue",
                  "Il sensore audio ha rilevato la tua voce; sto trascrivendo…"),
        "IGNORED": ("Voce rilevata", "amber",
                    "Il microfono funziona. Prova a dire «{name}» più vicino al microfono."),
        "PROCESSING": ("Richiesta ricevuta", "accent", "Sto elaborando la richiesta…"),
        "ROUTING": ("Analisi richiesta", "blue", "Analizzo la richiesta…"),
        "SYNTHESIZING": ("Elaborazione risposta", "accent", "Elaboro la risposta…"),
        "SPEAKING": ("Phis sta parlando", "accent",
                     "Microfono in pausa durante la risposta audio."),
        "EXECUTING": ("Azione confermata", "accent",
                      "Sto eseguendo l'operazione richiesta…"),
        "TURN_ERROR": ("Errore nella richiesta", "red", "Errore: {detail}"),
    }

    def _emit_status(self, key: str, title: str, detail: str, color: str = "muted") -> None:
        self._emit({"type": "status", "key": key, "title": title,
                    "detail": detail, "color": color})
        self._emit_footer()

    def _emit_footer(self) -> None:
        running = bool(self.process and self.process.poll() is None)
        mic_state = "ATTIVO" if self._ready else ("AVVIO" if running else "SPENTO")
        self._emit({"type": "footer", "mic": mic_state,
                    "whisper": self._whisper_state.upper(),
                    "ollama": self._ollama_state.upper(),
                    "piper": self._piper_state.upper(),
                    "metrics": {"asr": self._last_asr, "ollama": self._last_ollama,
                                "tts": self._last_tts, "turn": self._last_turn}})

    def _process_status_line(self, line: str) -> None:
        if line.startswith("PHIS_AUDIO:DEVICE_FALLBACK"):
            self._emit({"type": "device_fallback"})
            return
        if line.startswith("PHIS_MODEL:WHISPER_READY"):
            self._whisper_state = "pronto"
        elif line.startswith("PHIS_MODEL:PIPER_READY"):
            self._piper_state = "pronto"
        elif line.startswith("PHIS_MODEL:WARMUP |"):
            self._ollama_state = "caricamento"
        elif line.startswith("PHIS_MODEL:READY"):
            self._ollama_state = "pronto"
        elif line.startswith("PHIS_MODEL:WARMUP_ERROR"):
            self._ollama_state = "non pronto"
        elif line.startswith("PHIS_MODEL:WARMUP_SKIPPED"):
            self._ollama_state = "al bisogno"
        elif line.startswith("PHIS_MODEL:AUDIO_WARMUP_ERROR"):
            if "WHISPER_READY" in line:
                self._whisper_state = "non pronto"
            if "PIPER_READY" in line:
                self._piper_state = "non pronto"
            self._emit_footer()
            return
        for prefix, attr in (("PHIS_METRIC:ASR seconds=", "_last_asr"),
                             ("PHIS_METRIC:OLLAMA seconds=", "_last_ollama"),
                             ("PHIS_METRIC:TTS seconds=", "_last_tts"),
                             ("PHIS_METRIC:TURN seconds=", "_last_turn")):
            if line.startswith(prefix):
                setattr(self, attr, line.split("seconds=", 1)[-1].strip())
                self._emit_footer()
                return
        if line.startswith("PHIS_SETTINGS:MODEL"):
            model = line.split("|", 1)[-1].strip()
            self._emit({"type": "model_saved", "model": model})
            return

        key = line.split(":", 2)[1].split(" ", 1)[0] if line.startswith("PHIS_STATUS:") else ""
        if key == "STARTING":
            detail = line.split("|", 1)[-1].strip()
            self._emit_status("starting", "Avvio in corso", detail or "Carico il modello audio…", "amber")
        elif key == "READY":
            self._ready = True
            self._chat_session = False
            self._mic_enabled = True
            self._emit({"type": "mic_state", "enabled": True})
            self._emit_status("ready", "In ascolto",
                              f"Microfono attivo e pronto. Pronuncia «{config.ASSISTANT_NAME}» seguito dalla richiesta.",
                              "green")
        elif key == "CHATMODE":
            self._ready = True
            self._chat_session = True
            self._mic_enabled = False
            self._emit({"type": "mic_state", "enabled": False})
            detail = line.split("|", 1)[-1].strip() or "Modalità chat attiva."
            self._emit_status("chat", "Chat pronta", f"{detail} Per la voce attiva il microfono.", "blue")
        elif key == "SPEAK_DONE":
            if self._chat_session:
                self._emit_status("chat_done", "Risposta parlata",
                                  "Ho finito di parlare. Scrivi un altro messaggio.", "muted")
            else:
                self._emit_status("ready", "Microfono attivo",
                                  "Sono pronto ad ascoltare la prossima frase.", "green")
        elif key == "FOLLOWUP":
            minutes = max(1, int(config.USER_SETTINGS["followup_seconds"]) // 60)
            self._emit_status("followup", "Sessione attiva",
                              f"Puoi continuare senza ripetere il nome per {minutes} minuti.", "blue")
        elif key == "CONFIRMATION":
            detail = line.split("|", 1)[-1].strip()
            self._emit_status("confirmation", "Attendo conferma",
                              detail or "Conferma richiesta.", "amber")
        elif key == "SCREEN_ANALYSIS":
            # PHIS_STATUS:SCREEN_ANALYSIS | state=start|done mode=ocr|vision|none target=.. title=".."
            detail = line.split("|", 1)[-1] if "|" in line else ""
            fields = {}
            for m in re.finditer(r'(\w+)=(?:"([^"]*)"|(\S+))', detail):
                fields[m.group(1)] = m.group(2) if m.group(2) is not None else m.group(3)
            self._emit({"type": "screen_analysis",
                        "state": fields.get("state", "done"),
                        "mode": fields.get("mode", "none"),
                        "target": fields.get("target", ""),
                        "title": fields.get("title", "")})
        elif key == "ERROR":
            self._ready = False
            self._emit_status("error", "Avvio non riuscito",
                              line.split("|", 1)[-1].strip(), "red")
        elif key in self._STATUS_MAP:
            title, color, detail_tpl = self._STATUS_MAP[key]
            detail = line.split("|", 1)[-1].strip() if "|" in line else ""
            try:
                rendered = detail_tpl.format(name=config.ASSISTANT_NAME,
                                             detail=detail or "dettaglio non disponibile")
            except (KeyError, IndexError):
                rendered = detail_tpl
            # EXECUTING porta il nome del tool nel dettaglio: "Eseguo: type_text"
            if key == "EXECUTING" and detail:
                rendered = f"Eseguo: {detail}"
            self._emit_status(key.lower(), title, rendered or detail, color)
        elif line.startswith("PHIS_STATUS:"):
            self._emit_status(key.lower() or "info", key, line.split("|", 1)[-1].strip() or key)

    # ------------------------------------------------------------------
    # File system / utilità
    # ------------------------------------------------------------------
    def _archive_non_utf8_log(self) -> Path | None:
        if not self.log_path.is_file():
            return None
        try:
            with self.log_path.open("r", encoding="utf-8", errors="strict") as handle:
                for _line in handle:
                    pass
            return None
        except UnicodeDecodeError:
            stamp = datetime.now().strftime("%Y%m%d-%H%M%S")
            archive = self.log_path.with_name(f"phis-legacy-{stamp}.log")
            suffix = 2
            while archive.exists():
                archive = self.log_path.with_name(f"phis-legacy-{stamp}-{suffix}.log")
                suffix += 1
            self.log_path.replace(archive)
            self._log_position = 0
            return archive

    def _load_recent_log(self) -> None:
        config.LOG_DIR.mkdir(parents=True, exist_ok=True)
        self.log_path.touch(exist_ok=True)
        try:
            size = self.log_path.stat().st_size
            offset = max(0, size - 16000)
            with self.log_path.open("rb") as handle:
                handle.seek(offset)
                if offset:
                    handle.readline()
                content = handle.read()
                self._log_position = handle.tell()
            if content:
                self._emit_log(content.decode("utf-8", errors="replace"))
            self._log_decoder = codecs.getincrementaldecoder("utf-8")(errors="replace")
        except OSError as exc:
            self._emit_log(f"Registro non leggibile: {exc}\n")

    def _finish_process(self, return_code: int) -> None:
        tail = self._log_decoder.decode(b"", final=True)
        if tail:
            self._consume_output_text(tail)
        if self._pending_log_text:
            clean = self._pending_log_text.strip()
            self._process_status_line(clean)
            self._process_chat_line(clean)
            self._pending_log_text = ""
        self._flush_chat_deltas()
        was_ready = self._ready
        was_stopping = self._stop_requested
        self.process = None
        self._started_at = None
        self._stop_deadline = None
        self._stop_requested = False
        self._pending_log_text = ""
        self._log_decoder = codecs.getincrementaldecoder("utf-8")(errors="replace")
        config.STOP_FILE.unlink(missing_ok=True)
        self._ready = False
        self._chat_session = False
        self._reset_ack_pending = False
        self._mic_enabled = not config.MIC_LOCK_FILE.exists()
        self._whisper_state = "fermo"
        self._piper_state = "fermo"
        self._ollama_state = "non precaricato"
        self._emit({"type": "process", "running": False})
        self._emit({"type": "mic_state", "enabled": self._mic_enabled})
        self._emit_footer()
        if return_code != 0:
            self._emit_status("error", "Avvio non riuscito" if not was_ready else "Phis si è fermata",
                              self._error_summary(), "red")
        elif was_stopping:
            self._emit_status("stopped", "Spenta",
                              "Microfono rilasciato. Premi Avvia ascolto per ripartire.", "muted")
        else:
            self._emit_status("stopped", "Phis si è fermata",
                              "Puoi riavviarla con Avvia ascolto.", "muted")
        if self._closing:
            self._poll_stop.set()

    def _error_summary(self) -> str:
        try:
            lines = self.log_path.read_text(encoding="utf-8", errors="replace").splitlines()[-200:]
        except OSError:
            return "Apri il registro per vedere gli ultimi dettagli."
        for line in reversed(lines):
            if "PHIS_STATUS:ERROR" in line:
                return line.split("|", 1)[-1].strip()[:180]
        for line in reversed(lines):
            if any(word in line.lower() for word in ("traceback", "error", "non disponibile", "fallito")):
                return line.strip()[:180]
        return "Apri il registro per vedere gli ultimi dettagli."

    # -- azioni varie ------------------------------------------------------
    def open_folder(self) -> None:
        try:
            os.startfile(str(config.ROOT))
        except OSError as exc:
            self._emit({"type": "notify", "level": "error", "text": str(exc)})

    def open_log(self) -> None:
        config.LOG_DIR.mkdir(parents=True, exist_ok=True)
        self.log_path.touch(exist_ok=True)
        try:
            os.startfile(str(self.log_path))
        except OSError as exc:
            self._emit({"type": "notify", "level": "error", "text": str(exc)})

    def open_guide(self) -> None:
        if not self.functions_path.is_file():
            self._emit({"type": "notify", "level": "error",
                        "text": "FUNZIONI_PROGETTO.md non è presente nella cartella Phis."})
            return
        try:
            os.startfile(str(self.functions_path))
        except OSError as exc:
            self._emit({"type": "notify", "level": "error", "text": str(exc)})

    def lock_pc(self) -> None:
        try:
            import tools
            detail = tools.lock_computer()
            self._emit_status("lock", "Blocco richiesto", detail, "amber")
        except Exception as exc:
            self._emit_status("lock_error", "Blocco non riuscito", str(exc), "red")


def _set_window_icon(title: str, ico_path: Path) -> None:
    """Imposta l'icona Phis sulla finestra WebView2 via Win32 (best effort)."""
    import ctypes
    from ctypes import wintypes

    user32 = ctypes.windll.user32
    user32.FindWindowW.restype = wintypes.HWND
    user32.FindWindowW.argtypes = [wintypes.LPCWSTR, wintypes.LPCWSTR]
    user32.LoadImageW.restype = wintypes.HANDLE
    user32.LoadImageW.argtypes = [wintypes.HINSTANCE, wintypes.LPCWSTR,
                                  wintypes.UINT, ctypes.c_int, ctypes.c_int,
                                  wintypes.UINT]
    user32.SendMessageW.restype = wintypes.LPARAM
    user32.SendMessageW.argtypes = [wintypes.HWND, wintypes.UINT,
                                    wintypes.WPARAM, wintypes.LPARAM]
    IMAGE_ICON = 1
    LR_LOADFROMFILE = 0x00000010
    WM_SETICON = 0x0080
    deadline = time.monotonic() + 20
    hwnd = None
    while time.monotonic() < deadline:
        hwnd = user32.FindWindowW(None, title)
        if hwnd:
            break
        time.sleep(0.25)
    if not hwnd or not ico_path.is_file():
        return
    for size, icon_kind in ((16, 0), (32, 1), (48, 1)):
        icon = user32.LoadImageW(None, str(ico_path), IMAGE_ICON, size, size,
                                LR_LOADFROMFILE)
        if icon:
            user32.SendMessageW(hwnd, WM_SETICON, icon_kind, icon)


_HOTKEY_MODS = {
    "ctrl": 0x0002, "control": 0x0002,
    "alt": 0x0001,
    "shift": 0x0004,
    "win": 0x0008, "windows": 0x0008,
}
_HOTKEY_VKS = {"space": 0x20}
_HOTKEY_MOD_LABELS = [(0x0002, "Ctrl"), (0x0001, "Alt"), (0x0004, "Shift"), (0x0008, "Win")]


def _hotkey_vk_name(vk: int) -> str:
    if vk == 0x20:
        return "Spazio"
    if 0x41 <= vk <= 0x5A:
        return chr(vk)
    if 0x30 <= vk <= 0x39:
        return chr(vk)
    if 0x70 <= vk <= 0x87:
        return f"F{vk - 0x6F}"
    return f"0x{vk:02X}"


def _parse_hotkey(combo: str):
    """'ctrl+shift+space' -> (modifiers, vk, label) o None se non valido."""
    tokens = [t for t in str(combo or "").lower().replace(" ", "").split("+") if t]
    if len(tokens) < 2:
        return None
    mods = 0
    vk = None
    for token in tokens:
        if token in _HOTKEY_MODS:
            mods |= _HOTKEY_MODS[token]
        elif token in _HOTKEY_VKS:
            vk = _HOTKEY_VKS[token]
        elif len(token) == 1 and (token.isalpha() or token.isdigit()):
            vk = ord(token.upper()) if token.isalpha() else ord(token)
        elif token.startswith("f") and token[1:].isdigit() and 1 <= int(token[1:]) <= 24:
            vk = 0x6F + int(token[1:])
        else:
            return None
    if vk is None or mods == 0:
        return None
    parts = [label for bit, label in _HOTKEY_MOD_LABELS if mods & bit]
    parts.append(_hotkey_vk_name(vk))
    return mods, vk, " + ".join(parts)


class _GlobalHotkey:
    """RegisterHotKey + GetMessageW su thread dedicato; supporta cambio a runtime.

    set(combo_str) registra la nuova combinazione: il thread deregistra la
    vecchia (UnregisterHotKey) e prova la nuova, riportando l'esito via
    report() (log) e status() (evento UI).
    """
    _WM_HOTKEY = 0x0312
    _WM_RECONFIG = 0x8000  # WM_APP: sveglia il message loop per ri-registrare

    def __init__(self, callback, report, status) -> None:
        self._callback = callback
        self._report = report
        self._status = status
        self._pending = None
        self._wake = threading.Event()
        self._lock = threading.Lock()
        self._tid = 0
        self._thread = threading.Thread(target=self._run,
                                        name="phis-global-hotkey", daemon=True)
        self._thread.start()

    def set(self, combo: str) -> bool:
        parsed = _parse_hotkey(combo)
        if parsed is None:
            return False
        with self._lock:
            self._pending = (parsed[0], parsed[1], parsed[2], str(combo).strip().lower())
        self._wake.set()
        if self._tid:
            try:
                import ctypes
                ctypes.windll.user32.PostThreadMessageW(self._tid, self._WM_RECONFIG, 0, 0)
            except Exception:
                pass
        return True

    def _run(self) -> None:
        import ctypes
        from ctypes import wintypes
        user32 = ctypes.WinDLL("user32", use_last_error=True)
        kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
        self._tid = kernel32.GetCurrentThreadId()
        current = None
        try:
            while True:
                # attendi una combo in pending
                while True:
                    with self._lock:
                        combo = self._pending
                        self._pending = None
                    if combo is not None:
                        break
                    self._wake.wait()
                    self._wake.clear()
                mods, vk, label, norm = combo
                if current is not None:
                    try:
                        user32.UnregisterHotKey(None, 1)
                    except Exception:
                        pass
                    current = None
                try:
                    if user32.RegisterHotKey(None, 1, mods, vk):
                        current = (mods, vk, label, norm)
                        self._report(f"[HOTKEY] Registrata {label}")
                        self._status(True, label, norm, "")
                    else:
                        err = ctypes.get_last_error()
                        self._report(f"[HOTKEY] Errore {err} su {label}")
                        self._status(False, label, norm, f"Errore {err}")
                except Exception as exc:
                    self._report(f"[HOTKEY] Eccezione su {label}: {exc}")
                    self._status(False, label, norm, str(exc)[:120])
                # message loop fino a WM_RECONFIG o uscita
                msg = wintypes.MSG()
                while True:
                    result = user32.GetMessageW(ctypes.byref(msg), None, 0, 0)
                    if result <= 0:
                        if current is not None:
                            try:
                                user32.UnregisterHotKey(None, 1)
                            except Exception:
                                pass
                        return
                    if msg.message == self._WM_RECONFIG:
                        break
                    if msg.message == self._WM_HOTKEY:
                        try:
                            self._callback()
                        except Exception:
                            pass
        except Exception:
            return


def _start_tray_icon(api: "Api") -> None:
    """Icona System Tray (pystray) con menu Apri / Mini-Phis / Esci."""
    try:
        import pystray
        from PIL import Image
    except Exception:
        return
    try:
        image = Image.open(ICON_ICO)
        image.load()
    except Exception:
        try:
            image = Image.open(config.ROOT / "assets" / "phis_icon.png")
        except Exception:
            return

    def on_open(icon, item):
        api.show_main()

    def on_mini(icon, item):
        api.toggle_mini()

    def on_quit(icon, item):
        api.quit_app()

    try:
        menu = pystray.Menu(
            pystray.MenuItem("Apri Phis", on_open, default=True),
            pystray.MenuItem("Mini-Phis", on_mini),
            pystray.Menu.SEPARATOR,
            pystray.MenuItem("Esci definitivamente", on_quit),
        )
        icon = pystray.Icon("Phis", image, config.ASSISTANT_NAME, menu)
    except Exception as exc:
        api._emit_log(f"[System tray] Icona non disponibile: {exc}\n")
        return
    api._tray_icon = icon

    def run_icon() -> None:
        try:
            icon.run()
        except Exception as exc:
            api._emit_log(f"[System tray] Avvio non riuscito: {exc}\n")
        finally:
            if api._tray_icon is icon:
                api._tray_icon = None

    threading.Thread(target=run_icon, name="phis-tray", daemon=True).start()


def main() -> None:
    import webview

    try:
        import ctypes
        ctypes.windll.shell32.SetCurrentProcessExplicitAppUserModelID(APP_ID)
    except Exception:
        pass

    holder: dict = {}

    def get_window():
        return holder.get("window")

    api = Api(get_window)
    api._holder = holder

    def _hotkey_status(ok: bool, label: str, norm: str, error: str) -> None:
        api._hotkey_state = {"type": "hotkey_status", "ok": ok, "combo": label,
                             "hotkey": norm, "error": error}
        api._emit(api._hotkey_state)

    api._hotkey = _GlobalHotkey(
        api._mini_hotkey_event.set,
        lambda msg: api._emit_log(msg + "\n"),
        _hotkey_status,
    )
    api._hotkey.set(str(config.USER_SETTINGS.get("mini_hotkey")
                        or "ctrl+shift+space"))
    _start_tray_icon(api)
    window = webview.create_window(
        f"{config.ASSISTANT_NAME} · Assistente locale",
        str(INDEX_HTML),
        js_api=api,
        width=1240, height=800, min_size=(940, 620),
        background_color="#0b1220",
        text_select=True,
    )
    holder["window"] = window
    window.events.closing += lambda: api.on_main_closing()
    title = f"{config.ASSISTANT_NAME} · Assistente locale"
    threading.Thread(target=_set_window_icon, args=(title, ICON_ICO),
                     name="phis-web-icon", daemon=True).start()
    webview.start()
    api._poll_stop.set()
    if api.process and api.process.poll() is None:
        try:
            api.process.wait(timeout=12)
        except subprocess.TimeoutExpired:
            try:
                api.process.terminate()
            except OSError:
                pass


if __name__ == "__main__":
    main()
