"""Test del tuner controllato (tuning.py).

Copre: rollback automatico quando gli errori peggiorano, freeze, limiti
min/max/step mai superati, storico JSONL e comandi di rollback manuale.
"""
from __future__ import annotations

import json
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

import config  # noqa: E402
import memory_store  # noqa: E402
import tuning  # noqa: E402


def _event(latency: float, error: bool = False, ts: str = "t") -> dict:
    return {
        "ts": ts, "input": "test", "response": "ok", "via": "voice",
        "esito": "error" if error else "ok",
        "metrics": {"first_audio_s": latency, "turn_s": latency + 0.5},
        "signals": ["correzione"] if error else [],
    }


class TuningCase(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        tmp = Path(self._tmp.name)
        self._saved = {
            "DATA_DIR": memory_store.DATA_DIR,
            "TUNING_PATH": tuning.TUNING_PATH,
            "HISTORY_PATH": tuning.HISTORY_PATH,
            "LIMITS_PATH": tuning.LIMITS_PATH,
            "GOLDEN_DIR": tuning.GOLDEN_DIR,
            "SETTINGS_PATH": config.SETTINGS_PATH,
            "USER_SETTINGS": config.USER_SETTINGS,
            "VAD_THRESHOLD": config.VAD_THRESHOLD,
            "INPUT_GAIN": config.INPUT_GAIN,
            "FOLLOWUP_SECONDS": config.FOLLOWUP_SECONDS,
            "WHISPER_MODEL": config.WHISPER_MODEL,
            "OLLAMA_MODEL_NAME": config.OLLAMA_MODEL_NAME,
            "OLLAMA_CONTEXT": config.OLLAMA_CONTEXT,
        }
        self.addCleanup(self._restore)
        memory_store.DATA_DIR = tmp / "data"
        tuning.TUNING_PATH = tmp / "tuning.json"
        tuning.HISTORY_PATH = tmp / "tuning_history.jsonl"
        tuning.GOLDEN_DIR = tmp / "golden"
        tuning.GOLDEN_DIR.mkdir(parents=True, exist_ok=True)
        config.SETTINGS_PATH = tmp / "settings.json"
        config.USER_SETTINGS = dict(config._DEFAULT_USER_SETTINGS)
        tuning._LIMITS_CACHE = None
        tuning._PROFILE_CACHE = None if hasattr(tuning, "_PROFILE_CACHE") else None

    def _restore(self):
        memory_store.DATA_DIR = self._saved["DATA_DIR"]
        tuning.TUNING_PATH = self._saved["TUNING_PATH"]
        tuning.HISTORY_PATH = self._saved["HISTORY_PATH"]
        tuning.GOLDEN_DIR = self._saved["GOLDEN_DIR"]
        config.SETTINGS_PATH = self._saved["SETTINGS_PATH"]
        config.USER_SETTINGS = self._saved["USER_SETTINGS"]
        config.VAD_THRESHOLD = self._saved["VAD_THRESHOLD"]
        config.INPUT_GAIN = self._saved["INPUT_GAIN"]
        config.FOLLOWUP_SECONDS = self._saved["FOLLOWUP_SECONDS"]
        config.WHISPER_MODEL = self._saved["WHISPER_MODEL"]
        config.OLLAMA_MODEL_NAME = self._saved["OLLAMA_MODEL_NAME"]
        config.OLLAMA_CONTEXT = self._saved["OLLAMA_CONTEXT"]
        tuning._LIMITS_CACHE = None

    def _write_state(self, **overrides):
        state = tuning._default_state()
        state.update(overrides)
        tuning.save_state(state)
        return state

    def _seed_events(self, records: list[dict]) -> None:
        for record in records:
            memory_store._write_event(record)

    def _history(self) -> list[dict]:
        path = tuning.HISTORY_PATH
        if not path.exists():
            return []
        return [json.loads(line) for line in
                path.read_text(encoding="utf-8").splitlines() if line.strip()]

    def _last_decision(self) -> dict | None:
        decisions = [r for r in self._history() if r.get("event") == "decision"]
        return decisions[-1] if decisions else None


class TestLimits(TuningCase):
    def test_validate_never_exceeds_bounds(self):
        self.assertTrue(tuning._validate("vad_threshold", 0.20))
        self.assertTrue(tuning._validate("vad_threshold", 0.75))
        self.assertFalse(tuning._validate("vad_threshold", 0.19))
        self.assertFalse(tuning._validate("vad_threshold", 0.76))
        self.assertFalse(tuning._validate("vad_threshold", 0.23))  # fuori griglia
        self.assertTrue(tuning._validate("vad_threshold", 0.25))
        self.assertFalse(tuning._validate("input_gain", 4.0))
        self.assertFalse(tuning._validate("followup_seconds", 120))
        self.assertTrue(tuning._validate("followup_seconds", 60))
        self.assertFalse(tuning._validate("parametro_inesistente", 1))

    def test_grid_stays_within_limits(self):
        for name in tuning.PARAM_ORDER:
            limit = tuning.load_limits()[name]
            for value in tuning._grid_values(name):
                self.assertTrue(tuning._validate(name, value),
                                f"{name}={value} fuori limiti")
                if limit.get("type") == "float":
                    self.assertGreaterEqual(value, limit["min"])
                    self.assertLessEqual(value, limit["max"])

    def test_next_candidate_always_valid(self):
        state = tuning._default_state()
        seen = set()
        for _ in range(30):
            candidate = tuning._next_candidate(state)
            if candidate is None:
                break
            name, value = candidate
            self.assertTrue(tuning._validate(name, value))
            key = (name, str(value))
            self.assertNotIn(key, seen)
            seen.add(key)
            state["param_states"].setdefault(name, {}).setdefault(
                "tried", []).append(value)


class TestExperimentRollback(TuningCase):
    def _setup_measuring(self, param="vad_threshold"):
        """Stato con baseline buona e un esperimento in misura."""
        old = tuning.get_current(param)
        grid = tuning._grid_values(param)
        new = next(v for v in grid if v != old)
        tuning.apply_value(param, old)  # assicura stato pulito
        state = self._write_state(
            min_interactions=4, min_baseline_samples=3,
            baseline_window=20, cooldown_events=0,
            events_since_decision=0,
            param_cursor=tuning.PARAM_ORDER.index(param),
            experiment={
                "param": param, "old_value": old, "new_value": new,
                "phase": "measuring", "collected": 0,
                "baseline": {"latency_median": 1.0, "error_rate": 0.0,
                             "samples": 10},
                "started_utc": "t",
            })
        return state, old, new

    def test_rollback_when_errors_worsen(self):
        """Il parametro peggiora i segnali impliciti: rollback automatico."""
        state, old, new = self._setup_measuring()
        tuning.apply_value("vad_threshold", new)
        self.assertNotEqual(tuning.get_current("vad_threshold"), old)
        # Eventi dell'esperimento: latenza ok ma errori impliciti alti
        recent = [{"latency": 0.9, "error": True} for _ in range(4)]
        tuning._decide(state, recent, chat_fn=None)
        decision = self._last_decision()
        self.assertEqual(decision["decision"], "rollback")
        self.assertIn("errori", decision["reason"])
        # il valore e' tornato a quello precedente
        self.assertEqual(tuning.get_current("vad_threshold"), old)

    def test_rollback_when_latency_not_improved(self):
        state, old, new = self._setup_measuring()
        recent = [{"latency": 1.4, "error": False} for _ in range(4)]
        tuning._decide(state, recent, chat_fn=None)
        decision = self._last_decision()
        self.assertEqual(decision["decision"], "rollback")
        self.assertIn("latenza", decision["reason"])
        self.assertEqual(tuning.get_current("vad_threshold"), old)

    def test_accept_when_both_improve(self):
        state, old, new = self._setup_measuring()
        tuning.apply_value("vad_threshold", new)
        recent = [{"latency": 0.8, "error": False} for _ in range(4)]
        tuning._decide(state, recent, chat_fn=None)
        decision = self._last_decision()
        self.assertEqual(decision["decision"], "accept")
        # il nuovo valore resta applicato
        self.assertEqual(tuning.get_current("vad_threshold"), new)
        state2 = tuning.load_state()
        self.assertIsNone(state2["experiment"])
        self.assertEqual(state2["events_since_decision"], 0)

    def test_golden_failure_forces_rollback(self):
        state, old, new = self._setup_measuring(param="whisper_prompt")
        tuning.apply_value("whisper_prompt", new)
        # golden con una sola richiesta, chat_fn che non la soddisfa
        (tuning.GOLDEN_DIR / "tiny.jsonl").write_text(
            json.dumps({"input": "test", "expect": "impossibile_da_trovare"}) + "\n",
            encoding="utf-8")
        recent = [{"latency": 0.5, "error": False} for _ in range(4)]
        def bad_chat(messages):
            return {"message": {"content": "risposta senza le parole attese"}}
        tuning._decide(state, recent, chat_fn=bad_chat)
        decision = self._last_decision()
        self.assertEqual(decision["decision"], "rollback")
        self.assertIn("golden", decision["reason"])
        self.assertEqual(tuning.get_current("whisper_prompt"), old)

    def test_golden_success_allows_accept(self):
        state, old, new = self._setup_measuring(param="whisper_prompt")
        tuning.apply_value("whisper_prompt", new)
        (tuning.GOLDEN_DIR / "tiny.jsonl").write_text(
            json.dumps({"input": "test", "expect": "ok"}) + "\n",
            encoding="utf-8")
        recent = [{"latency": 0.5, "error": False} for _ in range(4)]
        def good_chat(messages):
            return {"message": {"content": "tutto ok"}}
        tuning._decide(state, recent, chat_fn=good_chat)
        self.assertEqual(self._last_decision()["decision"], "accept")


class TestFreezeAndTick(TuningCase):
    def _seed_baseline_and_config(self):
        self._write_state(
            min_interactions=4, min_baseline_samples=3,
            baseline_window=20, cooldown_events=0,
            events_since_decision=99, param_cursor=0)
        self._seed_events([_event(1.0) for _ in range(10)])

    def test_freeze_blocks_experiments(self):
        self._seed_baseline_and_config()
        state = tuning.load_state()
        state["frozen"] = True
        tuning.save_state(state)
        tuning.tick(chat_fn=None)
        self.assertIsNone(tuning.load_state()["experiment"])
        # nessun experiment_start nello storico
        self.assertFalse(any(r.get("event") == "experiment_start"
                             for r in self._history()))

    def test_tick_starts_single_experiment(self):
        self._seed_baseline_and_config()
        tuning.tick(chat_fn=None)
        state = tuning.load_state()
        self.assertIsNotNone(state["experiment"])
        self.assertEqual(state["experiment"]["phase"], "measuring")
        # un solo parametro alla volta
        starts = [r for r in self._history() if r.get("event") == "experiment_start"]
        self.assertEqual(len(starts), 1)

    def test_tick_collects_and_decides(self):
        self._seed_baseline_and_config()
        tuning.tick(chat_fn=None)
        param = tuning.load_state()["experiment"]["param"]
        # nuove interazioni: l'esperimento peggiora -> rollback al tick
        self._seed_events([_event(2.0, error=True) for _ in range(5)])
        tuning.tick(chat_fn=None)
        decision = self._last_decision()
        self.assertIsNotNone(decision)
        self.assertEqual(decision["decision"], "rollback")
        self.assertEqual(decision["param"], param)

    def test_no_experiment_without_baseline(self):
        self._write_state(
            min_interactions=4, min_baseline_samples=8,
            cooldown_events=0, events_since_decision=99)
        self._seed_events([_event(1.0) for _ in range(3)])  # pochi eventi
        tuning.tick(chat_fn=None)
        self.assertIsNone(tuning.load_state()["experiment"])


class TestManualUndo(TuningCase):
    def test_undo_restores_last_accepted(self):
        # Simula: accept di vad_threshold poi undo manuale
        tuning._history({"event": "decision", "decision": "accept",
                         "param": "vad_threshold", "old": 0.5, "new": 0.55})
        tuning.apply_value("vad_threshold", 0.60)
        text = tuning.undo_last()
        self.assertIn("Ripristinato", text)
        self.assertEqual(tuning.get_current("vad_threshold"), 0.5)
        events = [r.get("event") for r in self._history()]
        self.assertIn("manual_undo", events)

    def test_undo_without_history(self):
        self.assertIn("Nessuna", tuning.undo_last())


class TestStatusAndFreezeFlag(TuningCase):
    def test_freeze_flag_roundtrip(self):
        self.assertFalse(tuning.is_frozen())
        tuning.set_frozen(True)
        self.assertTrue(tuning.is_frozen())
        tuning.set_frozen(False)
        self.assertFalse(tuning.is_frozen())
        ops = [r.get("event") for r in self._history()]
        self.assertEqual(ops, ["freeze", "unfreeze"])

    def test_status_text(self):
        text = tuning.status_text()
        self.assertIn("uning", text)


if __name__ == "__main__":
    unittest.main()
