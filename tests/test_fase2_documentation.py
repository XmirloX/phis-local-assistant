import unittest
from pathlib import Path

import config


ROOT = Path(__file__).resolve().parent.parent


class DocumentationTests(unittest.TestCase):
    def test_policy_documents_default_context_and_batch_behavior(self):
        policy = (ROOT / "SECURITY_POLICY.md").read_text(encoding="utf-8-sig")
        self.assertIn(f"contesto predefinito {config._DEFAULT_USER_SETTINGS['ollama_num_ctx']}", policy)
        self.assertIn("shell=False", policy)

    def test_status_records_phase_two_limits(self):
        status = (ROOT / "STATO.md").read_text(encoding="utf-8-sig")
        self.assertIn("Fase 2 — Blocco 1", status)
        self.assertIn("B14", status)
