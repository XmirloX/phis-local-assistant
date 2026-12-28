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
        self.assertEqual(tools._powershell_level("Get-Process -Id 123"), 1)
        self.assertEqual(tools._powershell_level("Get-Service -Name Spooler"), 1)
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


class TestSensitiveAppsAndTerminalTyping(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.tmp_dir = Path(self._tmp.name)

    def tearDown(self):
        self._tmp.cleanup()

    def _make_fake_lnk(self, name: str, embedded_target: str) -> Path:
        lnk = self.tmp_dir / name
        lnk.write_bytes(b"\x4c\x00\x00\x00" + embedded_target.encode("utf-16-le") + b"\x00\x00")
        return lnk

    def test_sensitive_apps_require_confirmation(self):
        sensitive_aliases = {
            "cmd": "cmd.exe",
            "prompt dei comandi": "cmd.exe",
            "terminale": "wt.exe",
            "windows terminal": "wt.exe",
            "powershell": "powershell.exe",
            "pwsh": "pwsh.exe",
            "git bash": "git-bash.exe",
            "wsl": "wsl.exe",
            "regedit": "regedit.exe",
            "registro di sistema": "regedit.exe",
        }
        launched = []
        with mock.patch.dict(config.APP_ALIASES, sensitive_aliases, clear=False), \
             mock.patch.object(tools, "is_owner_account", return_value=True), \
             mock.patch.object(
                 tools, "_launch_resolution",
                 side_effect=lambda res: (launched.append(res), (True, f"Avviata: {res['label']}"))[1],
             ):
            for app_name in sensitive_aliases:
                with self.subTest(app=app_name):
                    # Senza conferma: non lancia.
                    res = tools.open_app(app_name)
                    self.assertFalse(res["ok"])
                    self.assertEqual(res["error_kind"], "confirmation_required")
                    # Via dispatch_tool con rifiuto: non lancia.
                    prompts = []
                    out = tools.dispatch_tool(
                        "open_application", {"name": app_name},
                        lambda lvl, msg: (prompts.append((lvl, msg)), False)[1],
                    )
                    self.assertIn("annullata", out.lower())
                    self.assertTrue(prompts and prompts[0][0] == 2)
                    self.assertEqual(launched, [])
                    # Via dispatch_tool con conferma: lancia.
                    out_ok = tools.dispatch_tool(
                        "open_application", {"name": app_name},
                        lambda _lvl, _msg: True,
                    )
                    self.assertIn("Avviata", out_ok)
                    self.assertEqual(len(launched), 1)
                    launched.clear()

    def test_innocent_alias_and_lnk_pointing_to_sensitive_exe_require_confirmation(self):
        fake_lnk_cmd = self._make_fake_lnk("Lavoro.lnk", r"C:\Windows\System32\cmd.exe")
        fake_lnk_ps = self._make_fake_lnk("Note.lnk", r"C:\Windows\System32\WindowsPowerShell\v1.0\powershell.exe")
        fake_lnk_git = self._make_fake_lnk("Progetti.lnk", r"C:\Program Files\Git\git-bash.exe")
        fake_lnk_wt = self._make_fake_lnk("Console.lnk", r"C:\Users\demo\AppData\Local\wt.exe")
        fake_lnk_wsl = self._make_fake_lnk("Linux.lnk", r"C:\Windows\System32\wsl.exe")
        fake_lnk_reg = self._make_fake_lnk("Strumento.lnk", r"C:\Windows\regedit.exe")
        shortcuts = [
            ("lavoro", "Lavoro", fake_lnk_cmd),
            ("note", "Note", fake_lnk_ps),
            ("progetti", "Progetti", fake_lnk_git),
            ("console", "Console", fake_lnk_wt),
            ("linux", "Linux", fake_lnk_wsl),
            ("strumento", "Strumento", fake_lnk_reg),
        ]
        launched = []
        with mock.patch.dict(config.APP_ALIASES, {"innocuo": "cmd.exe"}, clear=False), \
             mock.patch.object(tools, "_start_menu_index", return_value=shortcuts), \
             mock.patch.object(tools, "is_owner_account", return_value=True), \
             mock.patch.object(
                 tools, "_launch_resolution",
                 side_effect=lambda res: (launched.append(res), (True, f"Avviata: {res['label']}"))[1],
             ):
            # Alias con nome innocuo che punta a cmd.exe.
            res = tools.open_app("innocuo")
            self.assertFalse(res["ok"])
            self.assertEqual(res["error_kind"], "confirmation_required")
            # Collegamenti .lnk con nome innocuo che puntano a shell/regedit.
            for req in ("lavoro", "note", "progetti", "console", "linux", "strumento"):
                with self.subTest(lnk=req):
                    res = tools.open_app(req)
                    self.assertFalse(res["ok"])
                    self.assertEqual(res["error_kind"], "confirmation_required")
            self.assertEqual(launched, [])

    def test_normal_apps_still_launch_without_confirmation(self):
        fake_lnk_ok = self._make_fake_lnk("Spotify.lnk", r"C:\Users\demo\AppData\Roaming\Spotify\Spotify.exe")
        launched = []
        with mock.patch.object(tools, "_start_menu_index", return_value=[("spotify", "Spotify", fake_lnk_ok)]), \
             mock.patch.object(tools, "is_owner_account", return_value=True), \
             mock.patch.object(
                 tools, "_launch_resolution",
                 side_effect=lambda res: (launched.append(res), (True, f"Avviata: {res['label']}"))[1],
             ):
            for name in ("calcolatrice", "blocco note", "esplora file", "spotify"):
                with self.subTest(app=name):
                    prompts = []
                    out = tools.dispatch_tool(
                        "open_application", {"name": name},
                        lambda lvl, msg: (prompts.append((lvl, msg)), False)[1],
                    )
                    self.assertIn("Avviata", out)
                    self.assertEqual(prompts, [])

    def test_type_text_blocked_in_terminal_processes_even_with_innocent_title(self):
        terminals = (
            "cmd.exe",
            "powershell.exe",
            "pwsh.exe",
            "WindowsTerminal.exe",
            "wt.exe",
            "bash.exe",
            "git-bash.exe",
            "mintty.exe",
            "conhost.exe",
            "wsl.exe",
        )
        for proc in terminals:
            with self.subTest(proc=proc):
                with mock.patch.object(
                    tools, "active_window_info",
                    return_value=(101, "Documento senza titolo - Blocco note", proc, 999),
                ), mock.patch.object(tools, "is_owner_account", return_value=True), \
                   mock.patch.object(tools, "_send_unicode_text") as send_mock:
                    with self.assertRaises(tools.ToolError) as ctx:
                        tools.type_text("echo test")
                    self.assertEqual(ctx.exception.code, "PERMISSION_DENIED")
                    send_mock.assert_not_called()

                    result = tools.dispatch_tool_structured(
                        "type_text", {"text": "echo test"}, lambda _lvl, _msg: True
                    )
                    self.assertFalse(result.ok)
                    self.assertEqual(result.error_code, "PERMISSION_DENIED")
                    send_mock.assert_not_called()

    def test_type_text_blocks_switch_to_terminal_or_pid_change_during_confirm(self):
        # L'utente conferma mentre la finestra cambia da notepad.exe a cmd.exe.
        seq_term = [
            (10, "Note", "notepad.exe", 111),
            (20, "Note", "cmd.exe", 222),
        ]
        with mock.patch.object(tools, "active_window_info", side_effect=seq_term), \
             mock.patch.object(tools, "is_owner_account", return_value=True), \
             mock.patch.object(tools, "_send_unicode_text") as send_mock:
            result = tools.dispatch_tool_structured(
                "type_text", {"text": "ciao"}, lambda _lvl, _msg: True
            )
            self.assertFalse(result.ok)
            self.assertEqual(result.error_code, "PERMISSION_DENIED")
            send_mock.assert_not_called()

        # Stesso titolo ma HWND/PID diversi dopo conferma -> annullato.
        seq_pid = [
            (10, "Blocco note", "notepad.exe", 111),
            (11, "Blocco note", "notepad.exe", 333),
        ]
        with mock.patch.object(tools, "active_window_info", side_effect=seq_pid), \
             mock.patch.object(tools, "is_owner_account", return_value=True), \
             mock.patch.object(tools, "_send_unicode_text") as send_mock:
            out = tools.dispatch_tool("type_text", {"text": "ciao"}, lambda _lvl, _msg: True)
            self.assertIn("annullata", out.lower())
            send_mock.assert_not_called()

        # Finestra normale stabile (notepad.exe) -> consentito dopo conferma.
        with mock.patch.object(
            tools, "active_window_info",
            return_value=(10, "Blocco note", "notepad.exe", 111),
        ), mock.patch.object(tools, "is_owner_account", return_value=True), \
           mock.patch.object(tools, "_send_unicode_text") as send_mock:
            out = tools.dispatch_tool("type_text", {"text": "ciao"}, lambda _lvl, _msg: True)
            self.assertIn("inserito", out.lower())
            send_mock.assert_called_once_with("ciao")


if __name__ == "__main__":
    unittest.main()
