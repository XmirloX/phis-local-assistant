import re
import shutil
import subprocess
import unittest
from pathlib import Path


class UninstallAuditTests(unittest.TestCase):
    @unittest.skipUnless(shutil.which("powershell.exe"), "PowerShell non disponibile")
    def test_only_known_managed_tag_is_removable(self):
        source = (Path(__file__).resolve().parents[1] / "uninstall.ps1").read_text(encoding="utf-8-sig")
        match = re.search(r"function Test-PhisManagedName\b.*?\n}", source, re.S)
        self.assertIsNotNone(match)
        script = match.group() + "\n@('phis-uncensored','phis-uncensored:latest','llama3.2:latest','other') | ForEach-Object { Test-PhisManagedName $_ }"
        result = subprocess.run(["powershell.exe", "-NoProfile", "-NonInteractive", "-Command", script],
                                capture_output=True, text=True, timeout=15, check=True)
        self.assertEqual(result.stdout.split(), ["True", "True", "False", "False"])
