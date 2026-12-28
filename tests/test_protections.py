# -*- coding: utf-8 -*-
"""Test delle protezioni di sola lettura, percorsi bloccati e whitelist PowerShell."""
from __future__ import annotations

import os
import subprocess
import tempfile
import unittest
from pathlib import Path
from unittest import mock

import config
import memory_store
import tools
import tuning


class TestProjectProtections(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        base = Path(self._tmp.name)
        self.docs_dir = base / "Documents"
        self.project_root = self.docs_dir / "phis-local"
        self.project_root.mkdir(parents=True)
        (self.project_root / "ui").mkdir()
        (self.project_root / "public.txt").write_text("ok", encoding="utf-8")
        (self.project_root / ".git").mkdir()
        (self.project_root / ".git" / "config").write_text("[core]", encoding="utf-8")
        (self.project_root / "data").mkdir()
        (self.project_root / "data" / "events.jsonl").write_text("privato\n", encoding="utf-8")
        (self.project_root / "logs").mkdir()
        (self.project_root / "logs" / "phis.log").write_text("log\n", encoding="utf-8")
        (self.project_root / ".env").write_text("SECRET=1", encoding="utf-8")
        (self.project_root / ".env.local").write_text("SECRET=2", encoding="utf-8")
        (self.project_root / "cert.pem").write_text("KEY", encoding="utf-8")
        (self.project_root / "priv.key").write_text("KEY", encoding="utf-8")
        (self.project_root / "secrets.json").write_text("{}", encoding="utf-8")
        (self.project_root / "tokens.json").write_text("{}", encoding="utf-8")
        (self.project_root / "credentials.json").write_text("{}", encoding="utf-8")
        (self.project_root / "credentials.prod.json").write_text("{}", encoding="utf-8")
        (self.docs_dir / "nota.txt").write_text("utente", encoding="utf-8")

        self._patches = [
            mock.patch.object(config, "ROOT", self.project_root),
            mock.patch.object(config, "READ_ONLY_ROOTS", (self.project_root,)),
            mock.patch.object(config, "ALLOWED_READ_ROOTS", (self.project_root, self.docs_dir)),
            mock.patch.object(config, "ALLOWED_WRITE_ROOTS", (self.project_root, self.docs_dir)),
        ]
        for p in self._patches:
            p.start()

    def tearDown(self):
        for p in reversed(self._patches):
            p.stop()
        self._tmp.cleanup()

    # --- Sola lettura su ROOT (anche dentro Documents) ---

    def test_write_inside_project_blocked_even_inside_documents(self):
        with self.assertRaises(tools.ToolError):
            tools.write_text_file(str(self.project_root / "nuovo.txt"), "x")
        with self.assertRaises(tools.ToolError):
            tools.write_text_file(str(self.docs_dir / "phis-local" / "nuovo.txt"), "x")

    def test_replace_inside_project_blocked(self):
        with self.assertRaises(tools.ToolError):
            tools.replace_in_file(str(self.project_root / "public.txt"), "ok", "bad")

    def test_delete_inside_project_blocked_even_if_destructive_enabled(self):
        with mock.patch.object(config, "ALLOW_DESTRUCTIVE", True):
            with self.assertRaises(tools.ToolError):
                tools.delete_path(str(self.project_root / "public.txt"))
            with self.assertRaises(tools.ToolError):
                tools.delete_path(str(self.project_root / "ui"))

    def test_write_outside_project_in_documents_still_allowed(self):
        target = self.docs_dir / "appunto.txt"
        result = tools.write_text_file(str(target), "ciao")
        self.assertIn("File scritto", result)
        self.assertEqual(target.read_text(encoding="utf-8"), "ciao")

    def test_read_normal_project_file_allowed(self):
        self.assertIn("ok", tools.read_text_file(str(self.project_root / "public.txt")))
        self.assertIn("ok", tools.read_file_range(str(self.project_root / "public.txt")))

    # --- Percorsi bloccati in lettura ed elenco ---

    def test_blocked_paths_cannot_be_read_or_listed(self):
        blocked_files = (
            self.project_root / ".git" / "config",
            self.project_root / "data" / "events.jsonl",
            self.project_root / "logs" / "phis.log",
            self.project_root / ".env",
            self.project_root / ".env.local",
            self.project_root / "cert.pem",
            self.project_root / "priv.key",
            self.project_root / "secrets.json",
            self.project_root / "tokens.json",
            self.project_root / "credentials.json",
            self.project_root / "credentials.prod.json",
        )
        for path in blocked_files:
            with self.subTest(path=path.name):
                with self.assertRaises(tools.ToolError):
                    tools.read_text_file(str(path))
                with self.assertRaises(tools.ToolError):
                    tools.read_file_range(str(path))
                with self.assertRaises(tools.ToolError):
                    tools.write_text_file(str(path), "x")
        for blocked_dir in (".git", "data", "logs"):
            with self.subTest(dir=blocked_dir):
                with self.assertRaises(tools.ToolError):
                    tools.list_dir(str(self.project_root / blocked_dir))

    def test_list_dir_and_search_hide_blocked_entries(self):
        listing = tools.list_dir(str(self.project_root))
        self.assertIn("public.txt", listing)
        for hidden in (".git", "data", "logs", ".env", "cert.pem", "priv.key", "secrets.json", "tokens.json", "credentials.json"):
            self.assertNotIn(hidden, listing)

        found = tools.search_local_files("events")
        self.assertNotIn("events.jsonl", found)
        found_env = tools.search_local_files(".env")
        self.assertNotIn(".env", found_env)
        found_key = tools.search_local_files("priv")
        self.assertNotIn("priv.key", found_key)

    # --- Traversal ".." e maiuscole/minuscole ---

    def test_traversal_dotdot_blocked(self):
        traversal_write = self.docs_dir / ".." / "Documents" / "phis-local" / "evil.txt"
        with self.assertRaises(tools.ToolError):
            tools.write_text_file(str(traversal_write), "x")
        traversal_read = self.project_root / "ui" / ".." / "data" / "events.jsonl"
        with self.assertRaises(tools.ToolError):
            tools.read_text_file(str(traversal_read))
        traversal_git = self.project_root / "ui" / ".." / ".git" / "config"
        with self.assertRaises(tools.ToolError):
            tools.read_text_file(str(traversal_git))
        traversal_env = self.project_root / "ui" / ".." / ".env"
        with self.assertRaises(tools.ToolError):
            tools.read_text_file(str(traversal_env))

    def test_case_insensitive_blocking(self):
        variants = (
            self.project_root / ".GIT" / "CONFIG",
            self.project_root / "DATA" / "EVENTS.JSONL",
            self.project_root / "LOGS" / "PHIS.LOG",
            self.project_root / ".ENV",
            self.project_root / "Secrets.JSON",
            self.project_root / "PRIV.KEY",
        )
        for path in variants:
            with self.subTest(path=str(path)):
                with self.assertRaises(tools.ToolError):
                    tools.read_text_file(str(path))
        mixed_write = self.docs_dir / "PHIS-LOCAL" / "public.txt"
        with self.assertRaises(tools.ToolError):
            tools.replace_in_file(str(mixed_write), "ok", "bad")

    # --- Symlink ---

    def test_symlink_cannot_bypass_protections(self):
        link_to_env = self.docs_dir / "innocuo.txt"
        link_to_proj = self.docs_dir / "link_proj.txt"
        try:
            os.symlink(self.project_root / ".env", link_to_env)
            os.symlink(self.project_root / "public.txt", link_to_proj)
        except (OSError, NotImplementedError) as exc:
            # Verifica fallback con mock di Path.resolve se mancano i privilegi symlink su Windows.
            target_env = self.project_root / ".env"
            target_pub = self.project_root / "public.txt"
            orig_resolve = Path.resolve

            def fake_resolve(self_path, strict=False):
                if self_path.name == "innocuo.txt":
                    return target_env
                if self_path.name == "link_proj.txt":
                    return target_pub
                return orig_resolve(self_path, strict=strict)

            with mock.patch.object(Path, "resolve", fake_resolve):
                with self.assertRaises(tools.ToolError):
                    tools.read_text_file(str(link_to_env))
                with self.assertRaises(tools.ToolError):
                    tools.write_text_file(str(link_to_proj), "bad")
            return
        with self.assertRaises(tools.ToolError):
            tools.read_text_file(str(link_to_env))
        with self.assertRaises(tools.ToolError):
            tools.write_text_file(str(link_to_proj), "bad")

    # --- Moduli interni continuano a scrivere ---

    def test_internal_modules_still_write_normally(self):
        data_dir = self.project_root / "data"
        settings_path = self.project_root / "settings.json"
        tuning_path = self.project_root / "tuning.json"
        with mock.patch.object(memory_store, "DATA_DIR", data_dir), \
             mock.patch.dict(memory_store._PROFILE_CACHE, {"stamp": None, "facts": []}), \
             mock.patch.object(config, "SETTINGS_PATH", settings_path), \
             mock.patch.object(tuning, "TUNING_PATH", tuning_path):
            saved = memory_store.add_fact("preferisce risposte brevi", "preferenza")
            self.assertIsNotNone(saved)
            self.assertTrue((data_dir / "profile.json").exists())
            config.save_user_settings({"response_mode": "quality"})
            self.assertTrue(settings_path.exists())
            state = tuning.load_state()
            tuning.save_state(state)
            self.assertTrue(tuning_path.exists())

    # --- PowerShell whitelist, alias e argomenti bloccati ---

    def test_powershell_allows_read_only_whitelist(self):
        self.assertEqual(tools._powershell_level("Get-Date"), 1)
        self.assertEqual(tools._powershell_level("Get-Process -Name python"), 1)
        self.assertEqual(tools._powershell_level("Get-Service Spooler"), 1)
        self.assertEqual(tools._powershell_level("Get-NetAdapter"), 1)
        with mock.patch.object(subprocess, "run") as run_mock:
            run_mock.return_value = subprocess.CompletedProcess([], 0, stdout="ok", stderr="")
            out = tools.run_powershell("Get-Date")
            self.assertIn("Exit code: 0", out)
            run_mock.assert_called_once()

    def test_powershell_blocks_aliases_and_non_whitelist(self):
        blocked = (
            "del public.txt",
            "rm -Force public.txt",
            "sc public.txt hacked",
            "ri public.txt",
            "cat .env",
            "gc data\\events.jsonl",
            "type logs\\phis.log",
            "ls",
            "dir",
            "gci",
            "ni evil.txt",
            "ac public.txt x",
            "Remove-Item public.txt",
            "Set-Content public.txt bad",
            "Get-Content .env",
            "Get-ChildItem .git",
            "Start-Process notepad",
            "Get-Process; rm public.txt",
            "Get-Process -OutFile out.txt",
            "Get-Process -Path .env",
            "Get-Command .env",
            "Get-Command .GIT\\config",
            "Get-Command data\\events.jsonl",
            "Get-Command logs\\phis.log",
            "Get-Command ..\\phis-local\\public.txt",
            "Get-Command secrets.json",
            "Get-Command cert.pem",
            "Get-Command priv.key",
        )
        for cmd in blocked:
            with self.subTest(cmd=cmd):
                with self.assertRaises(tools.ToolError):
                    tools._powershell_level(cmd)
                result = tools.dispatch_tool_structured(
                    "run_powershell", {"command": cmd}, lambda _lvl, _msg: True
                )
                self.assertFalse(result.ok, f"Comando non bloccato: {cmd}")
                self.assertEqual(result.error_code, "PERMISSION_DENIED")


if __name__ == "__main__":
    unittest.main()
