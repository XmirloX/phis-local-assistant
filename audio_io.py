# -*- coding: utf-8 -*-
"""Microphone VAD, local faster-whisper transcription, and Piper sentence streaming."""
from __future__ import annotations

import queue
import math
import threading
import time
from collections import deque
from datetime import datetime, timezone
from typing import Any

import config  # sets local model-cache environment before ML libraries are imported
from vad_timing import release_threshold, silence_frame_limit, trailing_frames_to_keep


def list_input_devices() -> list[dict[str, Any]]:
    """Return input devices with a persistent host/name key and display label."""
    import sounddevice as sd

    hosts = sd.query_hostapis()
    devices = sd.query_devices()
    found: list[tuple[int, str, str]] = []
    for index, device in enumerate(devices):
        if int(device.get("max_input_channels", 0)) < 1:
            continue
        host_index = int(device.get("hostapi", -1))
        host = str(hosts[host_index].get("name", "Host audio")) if 0 <= host_index < len(hosts) else "Host audio"
        name = str(device.get("name", f"Dispositivo {index}")).strip()
        found.append((index, host, name))

    totals: dict[tuple[str, str], int] = {}
    for _index, host, name in found:
        totals[(host, name)] = totals.get((host, name), 0) + 1
    ordinals: dict[tuple[str, str], int] = {}
    result: list[dict[str, Any]] = []
    for index, host, name in found:
        identity = (host, name)
        ordinals[identity] = ordinals.get(identity, 0) + 1
        ordinal = ordinals[identity]
        key = f"{host}::{name}"
        label = f"{name} · {host}"
        if totals[identity] > 1:
            key += f"|{ordinal}"
            label += f" [{ordinal}]"
        result.append({"index": index, "key": key, "label": label, "host": host, "name": name})
    return result


def resolve_input_device(device_key: str) -> tuple[int | None, bool]:
    """Resolve a saved device key; return (PortAudio index, found)."""
    if not device_key or device_key == "default":
        return None, True
    devices = list_input_devices()
    for device in devices:
        if device["key"] == device_key:
            return int(device["index"]), True
    base_key = device_key.rsplit("|", 1)[0] if device_key.rsplit("|", 1)[-1].isdigit() else device_key
    for device in devices:
        if device["key"].startswith(base_key + "|"):
            return int(device["index"]), True
    return None, False


def measure_input_level(device_key: str, gain: float, seconds: float = 2.0) -> tuple[float, float, float]:
    """Record a short mic sample in RAM and return RMS, peak, and clipped fraction."""
    import numpy as np
    import sounddevice as sd

    device, found = resolve_input_device(device_key)
    if not found:
        raise RuntimeError("Il microfono selezionato non è disponibile. Aggiorna l'elenco o scegli un altro dispositivo.")
    frames = int(config.SAMPLE_RATE * seconds)
    audio = sd.rec(frames, samplerate=config.SAMPLE_RATE, channels=1, dtype="float32",
                   device=device, blocking=True)
    processed = np.clip(audio.astype(np.float32, copy=False) * float(gain), -1.0, 1.0)
    absolute = np.abs(processed)
    rms = float(np.sqrt(np.mean(np.square(processed))))
    peak = float(np.max(absolute)) if absolute.size else 0.0
    clipped = float(np.mean(absolute >= 0.999)) if absolute.size else 0.0
    del audio, processed, absolute
    return rms, peak, clipped


def get_input_device_snapshot(device_key: str) -> dict[str, Any]:
    """Resolve a selected microphone to a stable identity for a calibration session."""
    import sounddevice as sd

    devices = list_input_devices()
    if not device_key or device_key == "default":
        default = sd.default.device
        index = default[0] if isinstance(default, (tuple, list)) else default
        index = int(index) if index is not None and int(index) >= 0 else None
        if index is None:
            try:
                info = sd.query_devices(kind="input")
                host = "default"
                name = str(info.get("name", "Microfono predefinito"))
            except Exception as exc:
                raise RuntimeError(f"Microfono predefinito non disponibile: {exc}") from exc
        else:
            info = sd.query_devices(index)
            host_index = int(info.get("hostapi", -1))
            hosts = sd.query_hostapis()
            host = str(hosts[host_index].get("name", "Host audio")) if 0 <= host_index < len(hosts) else "Host audio"
            name = str(info.get("name", "Microfono predefinito"))
        return {"requested_key": "default", "key": "default", "index": index,
                "host": host, "name": name}

    match = next((item for item in devices if item["key"] == device_key), None)
    if match is None:
        raise RuntimeError("Il microfono selezionato è stato scollegato o sostituito. Aggiorna l'elenco dei dispositivi.")
    return {"requested_key": device_key, "key": str(match["key"]), "index": int(match["index"]),
            "host": str(match["host"]), "name": str(match["name"])}


def _validate_input_snapshot(snapshot: dict[str, Any]) -> dict[str, Any]:
    current = get_input_device_snapshot(str(snapshot.get("requested_key", "default")))
    if (current.get("key"), current.get("host"), current.get("name")) != (
            snapshot.get("key"), snapshot.get("host"), snapshot.get("name")):
        raise RuntimeError("Il microfono è cambiato durante la calibrazione. Ripeti la procedura sul dispositivo corretto.")
    return current


def capture_input_audio(snapshot: dict[str, Any], seconds: float) -> Any:
    """Capture a mono float32 sample in RAM; never writes microphone data to disk."""
    import numpy as np
    import sounddevice as sd

    current = _validate_input_snapshot(snapshot)
    frames = max(1, int(config.SAMPLE_RATE * float(seconds)))
    try:
        audio = sd.rec(frames, samplerate=config.SAMPLE_RATE, channels=1, dtype="float32",
                       device=current["index"], blocking=True)
    except Exception as exc:
        raise RuntimeError(f"Registrazione non riuscita: microfono scollegato, occupato o non disponibile ({exc}).") from exc
    _validate_input_snapshot(snapshot)
    return np.asarray(audio, dtype=np.float32).reshape(-1).copy()


def analyze_microphone_calibration(noise: Any, speech: Any) -> dict[str, Any]:
    """Estimate safe input gain and Silero VAD threshold using CPU-only inference."""
    import numpy as np
    import torch
    from silero_vad import load_silero_vad

    noise_audio = np.asarray(noise, dtype=np.float32).reshape(-1)
    speech_audio = np.asarray(speech, dtype=np.float32).reshape(-1)
    if noise_audio.size < int(config.SAMPLE_RATE * 0.8) or speech_audio.size < int(config.SAMPLE_RATE * 0.8):
        raise RuntimeError("Campione insufficiente: registra di nuovo rumore e frase per almeno 1 secondo ciascuno.")

    raw_peak = float(np.max(np.abs(speech_audio))) if speech_audio.size else 0.0
    hardware_clip_fraction = float(np.mean(np.abs(speech_audio) >= 0.999)) if speech_audio.size else 0.0
    # Aim for headroom below full scale; never recommend digital amplification
    # that would clip the measured speech peak.
    proposed_gain = 1.0 if raw_peak < 0.001 else min(3.0, 0.82 / raw_peak)
    proposed_gain = max(0.50, min(3.00, proposed_gain))
    if hardware_clip_fraction >= 0.001:
        proposed_gain = min(proposed_gain, 0.75)

    vad = load_silero_vad(onnx=True)
    torch.set_num_threads(1)

    def probabilities(samples: Any) -> list[float]:
        scores: list[float] = []
        vad.reset_states()
        frame_size = 512
        usable = len(samples) - (len(samples) % frame_size)
        for offset in range(0, usable, frame_size):
            frame = np.clip(samples[offset:offset + frame_size] * proposed_gain, -1.0, 1.0)
            with torch.inference_mode():
                score = float(vad(torch.from_numpy(frame.astype(np.float32, copy=False)), config.SAMPLE_RATE).item())
            scores.append(score)
        return scores

    noise_scores = probabilities(noise_audio)
    speech_scores = probabilities(speech_audio)
    if not noise_scores or not speech_scores:
        raise RuntimeError("Impossibile valutare l'audio. Registra campioni più lunghi.")
    noise_p95 = float(np.percentile(noise_scores, 95))
    speech_p20 = float(np.percentile(speech_scores, 20))
    overlap = speech_p20 <= noise_p95 + 0.04
    threshold = max(0.20, min(0.75, (noise_p95 + speech_p20) / 2.0))
    rms_noise = float(np.sqrt(np.mean(np.square(noise_audio))))
    speech_peak_after_gain = min(1.0, raw_peak * proposed_gain)
    return {
        "gain": round(proposed_gain, 2),
        "vad_threshold": round(threshold, 2),
        "noise_rms": rms_noise,
        "noise_probability_p95": noise_p95,
        "speech_probability_p20": speech_p20,
        "speech_peak": raw_peak,
        "speech_peak_after_gain": speech_peak_after_gain,
        "hardware_clipping_fraction": hardware_clip_fraction,
        "overlap": overlap,
        "warning": ("Il microfono ha saturato già in ingresso; abbassa il volume hardware o allontanati." 
                    if hardware_clip_fraction >= 0.001 else
                    "Rumore e voce si sovrappongono: la soglia è indicativa, prova un ambiente più silenzioso." 
                    if overlap else ""),
    }


_ASR_V2_PROMPT = (
    "Assistente vocale {name}. "
    "Comandi: apri, avvia, lancia, chiudi, blocca, cerca, scrivi, "
    "leggi, dimmi, che ore sono, calcola, che tempo fa. "
    "App e siti: blocco note, notepad, calcolatrice, esplora file, "
    "Google, YouTube, Spotify, Brave, Chrome, Gmail, GitHub, Netflix.")
_ASR_V2_HOTWORDS = (
    "{wake}, apri, avvia, lancia, chiudi, blocca, cerca, "
    "scrivi, leggi, dimmi, calcola, blocco note, calcolatrice, "
    "esplora file, Google, YouTube, Spotify, Brave, Chrome, "
    "Gmail, GitHub, Netflix")
_ASR_PROFILE_STOPWORDS = frozenset({
    "che", "con", "per", "una", "uno", "della", "delle", "degli",
    "sono", "questo", "questa", "molto", "anche", "dove", "quando",
    "come", "cosa", "tutto", "tutta", "ogni", "suo", "sua", "mio",
    "mia", "tuo", "tua", "gli", "lei", "lui", "non", "piu", "gia",
    "ancora", "sempre", "mai", "ieri", "oggi", "domani", "sera",
    "mattina", "prefersce", "preferisce", "usa", "usato", "dice",
    "fatto", "cose", "tipo", "vero", "pare", "forse", "circa",
})


def _profile_vocabulary() -> str:
    """Lessico personale dai fatti CONFERMATI della memoria (app, persona,
    vocabolario): solo parole lunghe, mai frasi intere."""
    try:
        import memory_store
        facts = memory_store.list_facts()
    except Exception:
        return ""
    terms: list[str] = []
    seen: set[str] = set()
    for fact in facts:
        if fact.get("stato") != "confermato":
            continue
        categoria = str(fact.get("categoria") or "")
        if categoria not in {"app", "persona", "vocabolario", "preferenza"}:
            continue
        for word in str(fact.get("testo") or "").lower().split():
            clean = "".join(ch for ch in word if ch.isalnum())
            if len(clean) < 4 or clean in _ASR_PROFILE_STOPWORDS or clean in seen:
                continue
            seen.add(clean)
            terms.append(clean)
            if len(terms) >= 15:
                return ", ".join(terms)
    return ", ".join(terms)


def asr_prompt_options() -> tuple[str, str]:
    """(initial_prompt, hotwords) per Whisper.

    Modalita' da settings ``asr_prompt_mode``: "default", "v2" (vocabolario
    comandi) o "profile" (v2 + lessico personale dalla memoria confermata).
    Il vecchio flag ``asr_prompt_v2`` resta come fallback per "default".
    """
    wake_terms = ", ".join(dict.fromkeys((config.ASSISTANT_NAME, *config.WAKE_WORDS)))
    mode = str(config.USER_SETTINGS.get("asr_prompt_mode") or "default")
    if mode == "default" and config.USER_SETTINGS.get("asr_prompt_v2", False):
        mode = "v2"
    if mode in {"v2", "profile"}:
        initial_prompt = _ASR_V2_PROMPT.format(name=config.ASSISTANT_NAME)
        hotwords = _ASR_V2_HOTWORDS.format(wake=wake_terms)
        if mode == "profile":
            vocab = _profile_vocabulary()
            if vocab:
                initial_prompt += f" Nomi e termini noti: {vocab}."
                hotwords += f", {vocab}"
        return initial_prompt, hotwords
    initial_prompt = f"Assistente vocale {config.ASSISTANT_NAME}. {config.ASSISTANT_NAME}, dimmi."
    hotwords = wake_terms
    return initial_prompt, hotwords


class AudioEngine:
    def __init__(self) -> None:
        self.events: queue.Queue[tuple[str, Any]] = queue.Queue()
        self._deferred_events: deque[tuple[str, Any]] = deque()
        self._stop = threading.Event()
        self._muted = threading.Event()
        self._mic_locked = threading.Event()
        self._thread: threading.Thread | None = None
        self._asr_thread: threading.Thread | None = None
        self._asr_queue: queue.Queue[tuple[Any, dict[str, Any]] | None] = queue.Queue(maxsize=4)
        self._stop_watcher_thread: threading.Thread | None = None
        self._startup_ready = threading.Event()
        self._startup_error: str | None = None
        self._speaker_lock = threading.RLock()
        self._speech_state_lock = threading.RLock()
        self._speech_queue: queue.Queue[str | None] | None = None
        self._speech_thread: threading.Thread | None = None
        self._speech_cancel = threading.Event()
        self._speech_done = threading.Event()
        self._speech_done.set()
        self._first_audio_lock = threading.Lock()
        self._turn_first_audio_callback: Any = None
        self._turn_tts_start_callback: Any = None
        self._whisper_lock = threading.Lock()
        self._vad: Any = None
        self._cpu_whisper: Any = None
        self._piper: Any = None
        self._audio_imports: tuple[Any, Any, Any] | None = None

    def _load_audio_stack(self) -> tuple[Any, Any, Any]:
        if self._audio_imports is None:
            import numpy as np
            import sounddevice as sd
            import torch
            torch.set_num_threads(1)
            self._audio_imports = (np, sd, torch)
        return self._audio_imports

    def start(self) -> None:
        if self._thread and self._thread.is_alive():
            return
        if not self._mic_locked.is_set():
            self._load_audio_stack()
        self._stop.clear()
        self._startup_ready.clear()
        self._startup_error = None
        while not self._asr_queue.empty():
            try:
                self._asr_queue.get_nowait()
            except queue.Empty:
                break
        self._asr_thread = threading.Thread(target=self._asr_worker, name="phis-asr", daemon=True)
        self._asr_thread.start()
        self._thread = threading.Thread(target=self._capture_loop, name="phis-audio", daemon=True)
        self._thread.start()
        if not self._mic_locked.is_set() and not self._startup_ready.wait(timeout=30):
            self.stop()
            raise RuntimeError("Avvio audio scaduto: il microfono non è diventato pronto entro 30 secondi.")
        if self._startup_error:
            error = self._startup_error
            self.stop()
            raise RuntimeError(error)
        self._stop_watcher_thread = threading.Thread(
            target=self._watch_stop_request, name="phis-stop-watch", daemon=True
        )
        self._stop_watcher_thread.start()

    def stop(self) -> None:
        self._stop.set()
        self.cancel_speech_stream(wait=False)
        try:
            self._asr_queue.put_nowait(None)
        except queue.Full:
            pass
        if self._thread:
            self._thread.join(timeout=3)
        if self._asr_thread and threading.current_thread() is not self._asr_thread:
            self._asr_thread.join(timeout=3)

    def _watch_stop_request(self) -> None:
        while not self._stop.wait(0.08):
            if config.STOP_FILE.exists():
                self.cancel_speech_stream(wait=False)
                self._stop.set()
                return

    def get_event(self, timeout: float | None = None) -> tuple[str, Any]:
        if self._deferred_events:
            return self._deferred_events.popleft()
        return self.events.get(timeout=timeout)

    def restore_events(self, events: list[tuple[str, Any]]) -> None:
        """Return unrelated events to the main consumer in their original order."""
        self._deferred_events.extendleft(reversed(events))

    def lock_microphone(self) -> None:
        "Permanently disable mic capture until unlock (chat-only mode)."
        self._mic_locked.set()

    def unlock_microphone(self) -> None:
        self._mic_locked.clear()

    def microphone_locked(self) -> bool:
        return self._mic_locked.is_set()

    def wait_for_microphone(self, timeout: float = 30) -> bool:
        return self._startup_ready.wait(timeout) and self._startup_error is None

    def _input_blocked(self) -> bool:
        return self._muted.is_set() or self._mic_locked.is_set()

    def set_turn_first_audio_callback(self, callback: Any = None) -> None:
        """Record the first playback start for the current recognized turn."""
        with self._first_audio_lock:
            self._turn_first_audio_callback = callback

    def set_turn_tts_start_callback(self, callback: Any = None) -> None:
        """Record the start of the first Piper synthesis for the current turn."""
        self._turn_tts_start_callback = callback

    def _notify_turn_tts_start(self) -> None:
        callback = self._turn_tts_start_callback
        self._turn_tts_start_callback = None
        if callback is not None:
            try:
                callback(time.perf_counter())
            except Exception:
                pass

    def _notify_turn_first_audio(self) -> None:
        with self._first_audio_lock:
            callback = self._turn_first_audio_callback
            self._turn_first_audio_callback = None
        if callback is not None:
            try:
                callback(time.perf_counter())
            except Exception:
                pass

    def _get_whisper(self) -> Any:
        if self._cpu_whisper is None:
            with self._whisper_lock:
                if self._cpu_whisper is None:
                    from faster_whisper import WhisperModel
                    self._cpu_whisper = WhisperModel(
                        config.WHISPER_MODEL,
                        device="cpu",
                        compute_type="int8",
                        download_root=str(config.MODELS_DIR / "whisper"),
                        cpu_threads=4,
                    )
        return self._cpu_whisper

    def _get_piper(self) -> Any:
        with self._speaker_lock:
            if self._piper is None:
                from piper_tts import PiperVoice
                if not config.PIPER_MODEL_PATH.is_file():
                    raise RuntimeError(f"Modello Piper non trovato: {config.PIPER_MODEL_PATH}")
                self._piper = PiperVoice.load(str(config.PIPER_MODEL_PATH), use_cuda=False)
            return self._piper

    def warmup_models(self, *, asr: bool = True) -> None:
        """Load CPU speech models in the background so the first turn is faster."""
        if self._mic_locked.is_set():
            return
        loaders = [] if not asr else [("WHISPER_READY", self._get_whisper)]
        loaders.append(("PIPER_READY", self._get_piper))
        for marker, loader in loaders:
            if self._stop.is_set():
                return
            try:
                loader()
                print(f"PHIS_MODEL:{marker} | Motore audio pronto su CPU.", flush=True)
            except Exception as exc:
                print(f"PHIS_MODEL:AUDIO_WARMUP_ERROR | {marker}: {exc}", flush=True)

    def begin_speech_stream(self) -> None:
        """Start a Piper worker and mute capture until its queue is drained."""
        if not self._speech_done.is_set():
            self.cancel_speech_stream(wait=True)
            if not self._speech_done.is_set():
                raise RuntimeError("Il motore vocale precedente non si è ancora arrestato.")
        if self._mic_locked.is_set():
            return
        with self._speech_state_lock:
            speech_queue: queue.Queue[str | None] = queue.Queue()
            cancel_event = threading.Event()
            self._speech_queue = speech_queue
            self._speech_cancel = cancel_event
            self._speech_done.clear()
            self._muted.set()
            self._speech_thread = threading.Thread(
                target=self._speech_worker, args=(speech_queue, cancel_event),
                name="phis-piper-worker", daemon=True
            )
            self._speech_thread.start()

    def queue_speech_sentence(self, sentence: str) -> None:
        sentence = str(sentence).strip()
        speech_queue = self._speech_queue
        if (sentence and speech_queue is not None
                and not self._speech_cancel.is_set()
                and not self._mic_locked.is_set()):
            speech_queue.put(sentence)

    def finish_speech_stream(self) -> None:
        speech_queue = self._speech_queue
        if speech_queue is None:
            return
        if not self._speech_cancel.is_set():
            speech_queue.put(None)
        while not self._speech_done.wait(timeout=0.1):
            if self._stop.is_set() or self._speech_cancel.is_set():
                raise InterruptedError("Riproduzione interrotta.")
        with self._speech_state_lock:
            if self._speech_queue is speech_queue:
                self._speech_queue = None
                self._speech_thread = None

    def cancel_speech_stream(self, *, wait: bool = True) -> None:
        self._speech_cancel.set()
        speech_queue = self._speech_queue
        if speech_queue is not None:
            speech_queue.put(None)
        if self._audio_imports is not None:
            try:
                _np, sd, _torch = self._audio_imports
                sd.stop()
            except Exception:
                pass
        if wait and threading.current_thread() is not self._speech_thread:
            self._speech_done.wait(timeout=5)

    def _speech_worker(self, speech_queue: queue.Queue[str | None], cancel_event: threading.Event) -> None:
        sd = None
        audio_seconds = 0.0
        speaking_reported = False
        tts_reported = False
        try:
            np, sd, _torch = self._load_audio_stack()
            while not cancel_event.is_set() and not self._mic_locked.is_set():
                try:
                    sentence = speech_queue.get(timeout=0.1)
                except queue.Empty:
                    continue
                if sentence is None:
                    break
                if cancel_event.is_set() or self._mic_locked.is_set():
                    break
                sentence_started = time.perf_counter()
                try:
                    piper = self._get_piper()
                    if not tts_reported:
                        tts_reported = True
                        self._notify_turn_tts_start()
                    chunks = piper.synthesize(sentence)
                    for chunk in chunks:
                        if cancel_event.is_set():
                            break
                        if not speaking_reported:
                            print("PHIS_STATUS:SPEAKING | Phis sta parlando; il microfono è in pausa.", flush=True)
                            speaking_reported = True
                        samples = np.frombuffer(chunk.audio_int16_bytes, dtype=np.int16)
                        if cancel_event.is_set():
                            break
                        sd.play(samples, samplerate=chunk.sample_rate, blocking=False)
                        if cancel_event.is_set():
                            sd.stop()
                            break
                        self._notify_turn_first_audio()
                        sd.wait()
                except Exception as exc:
                    if cancel_event.is_set():
                        break
                    print(f"\n[{config.ASSISTANT_NAME}, TTS non disponibile: {config.log_line(exc)}] "
                          f"{config.log_line(sentence)}", flush=True)
                finally:
                    audio_seconds += time.perf_counter() - sentence_started
        except Exception as exc:
            self.events.put(("error", f"Motore vocale non disponibile: {exc}"))
        finally:
            try:
                if sd is not None:
                    sd.stop()
            except Exception:
                pass
            self._muted.clear()
            self._speech_done.set()
            print("PHIS_STATUS:SPEAK_DONE | Microfono riattivato.", flush=True)
            print(f"PHIS_METRIC:TTS seconds={audio_seconds:.2f}", flush=True)

    def speak(self, text: str) -> None:
        """Synthesize a complete prompt on the worker and wait until playback ends."""
        text = str(text).strip()
        if not text:
            return
        self.begin_speech_stream()
        self.queue_speech_sentence(text[:2400])
        self.finish_speech_stream()

    def _transcribe(self, audio: Any) -> tuple[str, dict[str, Any]]:
        whisper = self._get_whisper()
        initial_prompt, hotwords = asr_prompt_options()
        segments, _info = whisper.transcribe(
            audio, language=config.LANGUAGE, beam_size=config.WHISPER_BEAM_SIZE,
            best_of=1, temperature=0, vad_filter=False, condition_on_previous_text=False,
            initial_prompt=initial_prompt, hotwords=hotwords,
        )
        segment_list = list(segments)
        text = " ".join(segment.text.strip() for segment in segment_list).strip()
        stats: dict[str, Any] = {"asr_audio_s": round(len(audio) / config.SAMPLE_RATE, 3)}
        if segment_list:
            stats.update({
                "asr_avg_logprob": round(
                    sum(float(getattr(s, "avg_logprob", 0.0) or 0.0) for s in segment_list)
                    / len(segment_list), 3),
                "asr_no_speech_prob": round(
                    max(float(getattr(s, "no_speech_prob", 0.0) or 0.0) for s in segment_list), 3),
                "asr_compression_ratio": round(
                    max(float(getattr(s, "compression_ratio", 0.0) or 0.0) for s in segment_list), 3),
            })
        return text, stats

    def _asr_worker(self) -> None:
        """Transcribe queued utterances off the PortAudio capture thread."""
        last_error = 0.0
        while not self._stop.is_set():
            try:
                item = self._asr_queue.get(timeout=0.1)
            except queue.Empty:
                continue
            if item is None:
                break
            utterance, timing = item
            if self._stop.is_set() or self._input_blocked():
                continue
            try:
                started_at = time.perf_counter()
                transcript, asr_stats = self._transcribe(utterance)
                asr_finished_at = time.perf_counter()
                asr_seconds = asr_finished_at - started_at
                print(f"PHIS_METRIC:ASR seconds={asr_seconds:.2f}", flush=True)
                if transcript and not self._input_blocked() and not self._stop.is_set():
                    self.events.put(("speech", {
                        "text": transcript,
                        "timing": {
                            **timing,
                            **asr_stats,
                            "asr_s": asr_seconds,
                            "asr_end_perf": asr_finished_at,
                        },
                    }))
            except Exception as exc:
                now = time.monotonic()
                if now - last_error > 15:
                    self.events.put(("error", str(exc)))
                    last_error = now

    def _capture_loop(self) -> None:
        # Chat-only startup must not open the input device until it is enabled.
        while self._mic_locked.is_set():
            if self._stop.wait(0.1):
                return
        if self._stop.is_set():
            return
        np, sd, torch = self._load_audio_stack()
        try:
            from silero_vad import load_silero_vad
            # ONNX avoids relying on torch.jit.load, which is not present in
            # some newer PyTorch builds. ONNX Runtime stays on the CPU here.
            self._vad = load_silero_vad(onnx=True)
        except Exception as exc:
            self._startup_error = f"Silero VAD non disponibile: {exc}"
            self._startup_ready.set()
            self.events.put(("fatal", self._startup_error))
            return

        block = 512  # Silero's streaming input frame at 16 kHz
        preroll_frames = max(1, math.ceil(config.VAD_PRE_ROLL_SECONDS * config.SAMPLE_RATE / block))
        preroll: deque[Any] = deque(maxlen=preroll_frames)
        speech_blocks: list[Any] = []
        active = False
        silent_blocks = 0
        last_voice_perf = 0.0
        last_voice_wall = 0.0
        max_blocks = int(config.VAD_MAX_UTTERANCE_SECONDS * config.SAMPLE_RATE / block)
        last_error = 0.0
        last_overflow_warning = 0.0
        try:
            requested_device = config.INPUT_AUDIO_DEVICE
            try:
                device_index, device_found = resolve_input_device(requested_device)
            except Exception as exc:
                if requested_device == "default":
                    raise
                device_index, device_found = None, False
                print(f"PHIS_AUDIO:DEVICE_ENUMERATION_ERROR | {exc}", flush=True)
            if not device_found:
                print(f"PHIS_AUDIO:DEVICE_FALLBACK | Dispositivo non trovato ({requested_device}); uso il predefinito Windows.", flush=True)
            else:
                print(f"PHIS_AUDIO:DEVICE | {'Microfono predefinito Windows' if device_index is None else requested_device}", flush=True)
            with sd.RawInputStream(samplerate=config.SAMPLE_RATE, blocksize=block, channels=1,
                                   dtype="int16", latency="low", device=device_index) as stream:
                self._startup_ready.set()
                while not self._stop.is_set():
                    raw, overflowed = stream.read(block)
                    if overflowed:
                        # PortAudio can return a valid block after losing earlier samples.
                        # Process it instead of discarding another 32 ms of speech.
                        now = time.monotonic()
                        if now - last_overflow_warning > 15:
                            self.events.put(("error", "Ingresso audio in ritardo: alcuni campioni potrebbero mancare."))
                            last_overflow_warning = now
                    if self._input_blocked():
                        preroll.clear()
                        speech_blocks.clear()
                        active = False
                        silent_blocks = 0
                        self._vad.reset_states()
                        continue
                    samples = np.frombuffer(raw, dtype=np.int16).astype(np.float32) / 32768.0
                    if config.INPUT_GAIN != 1.0:
                        samples = np.clip(samples * config.INPUT_GAIN, -1.0, 1.0)
                    preroll.append(samples)
                    with torch.inference_mode():
                        probability = float(self._vad(torch.from_numpy(samples), config.SAMPLE_RATE).item())
                    threshold = release_threshold(config.VAD_THRESHOLD) if active else config.VAD_THRESHOLD
                    if probability >= threshold:
                        last_voice_perf = time.perf_counter()
                        last_voice_wall = time.time()
                        if not active:
                            active = True
                            self.events.put(("activity", "Voce rilevata"))
                            speech_blocks = list(preroll)
                            silent_blocks = 0
                        else:
                            speech_blocks.append(samples)
                            silent_blocks = 0
                    elif active:
                        speech_blocks.append(samples)
                        silent_blocks += 1
                    silence_limit = silence_frame_limit(config.VAD_SILENCE_SECONDS, config.SAMPLE_RATE, block)
                    if active and (silent_blocks >= silence_limit or len(speech_blocks) >= max_blocks):
                        duration = len(speech_blocks) * block / config.SAMPLE_RATE
                        vad_closed_at = time.perf_counter()
                        vad_wait = max(0.0, vad_closed_at - last_voice_perf) if last_voice_perf else 0.0
                        speech_end_utc = (
                            datetime.fromtimestamp(last_voice_wall, timezone.utc).isoformat(timespec="milliseconds")
                            if last_voice_wall else None
                        )
                        keep = trailing_frames_to_keep(silent_blocks, config.SAMPLE_RATE, block)
                        discard = silent_blocks - keep
                        asr_blocks = speech_blocks[:-discard] if discard else speech_blocks
                        utterance = np.concatenate(asr_blocks) if asr_blocks else np.empty(0, dtype=np.float32)
                        self._vad.reset_states()
                        active = False
                        speech_blocks = []
                        preroll.clear()
                        silent_blocks = 0
                        last_voice_perf = 0.0
                        last_voice_wall = 0.0
                        if duration < config.VAD_MIN_SPEECH_SECONDS or self._input_blocked():
                            continue
                        try:
                            self._asr_queue.put_nowait((
                                utterance,
                                {
                                    "speech_end_perf": vad_closed_at - vad_wait,
                                    "speech_end_utc": speech_end_utc,
                                    "vad_wait_s": vad_wait,
                                },
                            ))
                        except queue.Full:
                            now = time.monotonic()
                            if now - last_error > 15:
                                self.events.put(("error", "Coda trascrizione satura: frase saltata."))
                                last_error = now
        except Exception as exc:
            message = f"Microfono non disponibile: {exc}"
            if not self._startup_ready.is_set():
                self._startup_error = message
                self._startup_ready.set()
            self.events.put(("fatal", message))

