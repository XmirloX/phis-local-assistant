import unittest
from unittest.mock import patch

import tuning


def event(via, route, latency, *, audio=True, screen=False):
    metrics = {"route": route, "turn_s": latency + 1}
    if audio:
        metrics["first_audio_s"] = latency
    return {"via": via, "screen": screen, "metrics": metrics, "esito": "ok"}


class CohortTests(unittest.TestCase):
    def test_summary_separates_routes_and_latency_measures(self):
        voice = tuning._event_summary(event("voice", "llm", 2))
        direct = tuning._event_summary(event("voice", "direct", 2))
        typed = tuning._event_summary(event("typed", "llm", 2, audio=False))
        self.assertNotEqual(voice["cohort"], direct["cohort"])
        self.assertNotEqual(voice["cohort"], typed["cohort"])

    def test_baseline_does_not_mix_unlike_turns(self):
        recent = [tuning._event_summary(event("voice", "llm", 8)) for _ in range(4)]
        recent += [tuning._event_summary(event("typed", "direct", 1, audio=False)) for _ in range(2)]
        baseline = tuning._baseline(recent, {"baseline_window": 20, "min_baseline_samples": 3})
        self.assertEqual(baseline["samples"], 4)
        self.assertEqual(baseline["latency_median"], 8)

    def test_experiment_collects_only_matching_events(self):
        voice = event("voice", "llm", 3)
        cohort = tuning._event_summary(voice)["cohort"]
        state = tuning._default_state()
        state["experiment"] = {"phase": "measuring", "collected": 0}
        state["_comparison"] = {"cohort": cohort, "samples": []}
        events = [voice, event("typed", "llm", 1, audio=False), event("voice", "direct", 1)]
        with patch.object(tuning, "load_state", return_value=state), \
             patch.object(tuning, "save_state"), \
             patch.object(tuning.memory_store, "read_events_since", return_value=(events, 3)):
            tuning.tick()
        self.assertEqual(state["experiment"]["collected"], 1)
        self.assertEqual(len(state["_comparison"]["samples"]), 1)

    def test_invalid_times_are_not_measurements(self):
        for value in (float("nan"), float("inf"), True, -1):
            self.assertIsNone(tuning._event_summary({"metrics": {"turn_s": value}}))


if __name__ == "__main__":
    unittest.main()
