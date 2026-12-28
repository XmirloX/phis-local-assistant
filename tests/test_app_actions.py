# -*- coding: utf-8 -*-
"""Test del catalogo azioni deterministiche (app_actions)."""
from __future__ import annotations

import io
import json
import unittest
from contextlib import redirect_stdout
from pathlib import Path
from unittest import mock

import app_actions
import config


class MatchIntentTests(unittest.TestCase):
    def test_settings_pages(self):
        cases = {
            "apri impostazioni wifi": ("settings.open_page", "wifi"),
            "apri impostazioni audio": ("settings.open_page", "audio"),
            "apri impostazioni aggiornamenti": ("settings.open_page", "aggiornamenti"),
            "impostazioni del bluetooth": ("settings.open_page", "bluetooth"),
            "apri pagina delle impostazioni privacy": ("settings.open_page", "privacy"),
        }
        for text, (action, page) in cases.items():
            with self.subTest(text=text):
                match = app_actions.match_intent(text)
                self.assertIsNotNone(match)
                self.assertEqual(match[0], action)
                self.assertEqual(match[1]["page"], page)

    def test_settings_root_not_matched(self):
        # "apri impostazioni" da solo resta alla vecchia via open_app.
        self.assertIsNone(app_actions.match_intent("apri impostazioni"))

    def test_browser_actions(self):
        cases = {
            "apri chrome": ("browser.open", "chrome"),
            "cerca ricette su brave": ("browser.search", "brave"),
            "brave cerca il meteo": ("browser.search", "brave"),
            "apri brave e cerca sconti amazon": ("browser.search", "brave"),
            "nuova scheda in chrome": ("browser.new_tab", "chrome"),
            "finestra privata": ("browser.incognito", ""),
            "finestra anonima in edge": ("browser.incognito", "edge"),
            "apri youtube in chrome": ("browser.open_url", "chrome"),
        }
        for text, (action, browser) in cases.items():
            with self.subTest(text=text):
                match = app_actions.match_intent(text)
                self.assertIsNotNone(match)
                self.assertEqual(match[0], action)
                self.assertEqual(match[1].get("browser"), browser)

    def test_spotify(self):
        match = app_actions.match_intent("cerca Queen su Spotify")
        self.assertEqual(match[0], "spotify.search")
        self.assertEqual(match[1]["query"], "Queen")
        self.assertFalse(match[1]["play_intent"])
        match = app_actions.match_intent("riproduci Shape of You su spotify")
        self.assertTrue(match[1]["play_intent"])
        self.assertEqual(app_actions.match_intent("apri spotify")[0], "spotify.open")

    def test_media_phrases(self):
        cases = {
            "metti in pausa": "media.play_pause",
            "avanti": "media.next",
            "indietro": "media.prev",
            "alza il volume": "media.vol_up",
            "abbassa volume": "media.vol_down",
            "muto": "media.mute",
            "metti in pausa la musica": "media.play_pause",
        }
        for text, action in cases.items():
            with self.subTest(text=text):
                match = app_actions.match_intent(text)
                self.assertIsNotNone(match)
                self.assertEqual(match[0], action)
        # Non deve catturare frasi ambigue.
        self.assertIsNone(app_actions.match_intent("vai avanti con il progetto"))
        self.assertIsNone(app_actions.match_intent("che ore sono"))

    def test_vscode(self):
        self.assertEqual(app_actions.match_intent("apri vscode")[0], "vscode.open")
        self.assertEqual(
            app_actions.match_intent("apri visual studio code")[0], "vscode.open")
        self.assertEqual(
            app_actions.match_intent("apri nuova finestra in vscode")[0],
            "vscode.new_window")
        match = app_actions.match_intent("apri la cartella outputs in vscode")
        self.assertEqual(match[0], "vscode.open_target")
        self.assertEqual(match[1]["target"], "outputs")
        # Progetto configurato in app_actions.json.
        match = app_actions.match_intent("apri il progetto phis in vscode")
        self.assertEqual(match[0], "vscode.open_target")
        self.assertEqual(match[1]["target"], "phis")
        # Senza "vscode" non deve rubare il comando.
        self.assertIsNone(app_actions.match_intent("apri cartella documenti"))

    def test_discord_teams(self):
        self.assertEqual(app_actions.match_intent("apri discord")[0], "discord.open")
        self.assertEqual(app_actions.match_intent("avvia discord")[0], "discord.open")
        self.assertEqual(app_actions.match_intent("apri teams")[0], "teams.open")
        self.assertEqual(app_actions.match_intent("apri ms teams")[0], "teams.open")

    def test_teams_meeting_url(self):
        url = "https://teams.microsoft.com/l/meetup-join/19%3aabc"
        match = app_actions.match_intent(f"unisciti alla riunione {url}")
        self.assertEqual(match[0], "teams.meeting")
        self.assertEqual(match[1]["url"], url)

    def test_non_catalog_commands_pass_through(self):
        for text in ("che ore sono", "apri youtube", "apri calcolatrice",
                     "cerca il meteo", "5 per 3"):
            with self.subTest(text=text):
                self.assertIsNone(app_actions.match_intent(text))


class ExecuteTests(unittest.TestCase):
    def _run(self, action, params=None, transcript="test"):
        buf = io.StringIO()
        with redirect_stdout(buf):
            result = app_actions.execute(action, params, transcript=transcript)
        return result, buf.getvalue()

    def test_unknown_action_is_honest(self):
        result, log = self._run("no.such.action")
        self.assertFalse(result["ok"])
        self.assertEqual(result["errore"], "Azione non riconosciuta.")
        self.assertIn("PHIS_APP_REQUEST", log)
        self.assertIn('"action": "no.such.action"', log)

    def test_settings_page_opens_uri(self):
        with mock.patch.object(app_actions.os, "startfile") as startfile:
            result, _ = self._run(
                "settings.open_page", {"page": "wifi"}, "apri impostazioni wifi")
        self.assertTrue(result["ok"], result)
        startfile.assert_called_once_with("ms-settings:network-wifi")

    def test_settings_unknown_page_honest(self):
        with mock.patch.object(app_actions.os, "startfile") as startfile:
            result, _ = self._run("settings.open_page", {"page": "olulaio"})
        self.assertFalse(result["ok"])
        self.assertIn("olulaio", result["errore"])
        startfile.assert_not_called()

    def test_spotify_search_uri(self):
        with mock.patch.object(app_actions.os, "startfile") as startfile:
            result, _ = self._run(
                "spotify.search", {"query": "Queen", "play_intent": False},
                "cerca Queen su Spotify")
        self.assertTrue(result["ok"], result)
        uri = startfile.call_args[0][0]
        self.assertTrue(uri.startswith("spotify:search:"))
        self.assertIn("Queen", uri)

    def test_spotify_play_intent_is_honest(self):
        with mock.patch.object(app_actions.os, "startfile"):
            result, _ = self._run(
                "spotify.search", {"query": "Shape of You", "play_intent": True})
        self.assertTrue(result["ok"])
        self.assertIn("Non posso avviare un brano specifico", result["messaggio"])

    def test_media_keys_send_vk(self):
        sent = []

        def fake_keybd(vk, scan, flags, extra):
            sent.append((vk, flags))

        with mock.patch.object(app_actions.ctypes.windll.user32,
                               "keybd_event", side_effect=fake_keybd):
            result, _ = self._run("media.next", {}, "avanti")
        self.assertTrue(result["ok"], result)
        self.assertEqual(sent, [(0xB0, 0), (0xB0, 2)])
        self.assertEqual(result["messaggio"], "Brano successivo.")

    def test_media_vol_down(self):
        sent = []
        with mock.patch.object(app_actions.ctypes.windll.user32,
                               "keybd_event",
                               side_effect=lambda *a: sent.append(a[0])):
            result, _ = self._run("media.vol_down", {}, "abbassa volume")
        self.assertTrue(result["ok"])
        self.assertEqual(sent, [0xAE, 0xAE])

    def test_browser_search_launches_exe(self):
        with mock.patch.object(app_actions, "_browser_exe",
                               return_value=("C:\\brave.exe", "Brave")), \
             mock.patch.object(app_actions, "_reuse_browser_window",
                               return_value=None), \
             mock.patch.object(app_actions, "_popen_cli") as popen:
            result, _ = self._run(
                "browser.search", {"browser": "brave", "query": "ricette"},
                "cerca ricette su brave")
        self.assertTrue(result["ok"], result)
        args = popen.call_args[0]
        self.assertEqual(args[0], "C:\\brave.exe")
        self.assertIn("search.brave.com", args[1][0])
        self.assertIn("ricette", args[1][0])

    def test_browser_search_reuses_window(self):
        with mock.patch.object(app_actions, "_browser_exe",
                               return_value=("C:\\brave.exe", "Brave")), \
             mock.patch.object(app_actions, "_reuse_browser_window",
                               return_value="Ricette - Brave"), \
             mock.patch.object(app_actions, "_popen_cli") as popen:
            result, _ = self._run(
                "browser.search", {"browser": "brave", "query": "ricette"})
        self.assertTrue(result["ok"])
        self.assertIn("già aperta", result["messaggio"])
        popen.assert_not_called()

    def test_browser_search_missing_exe_honest(self):
        with mock.patch.object(app_actions, "_browser_exe",
                               return_value=(None, "Firefox")), \
             mock.patch.object(app_actions, "_reuse_browser_window",
                               return_value=None):
            result, _ = self._run(
                "browser.search", {"browser": "firefox", "query": "x"})
        self.assertFalse(result["ok"])
        self.assertIn("Non trovo il browser", result["errore"])

    def test_browser_incognito_args(self):
        with mock.patch.object(app_actions, "_browser_exe",
                               return_value=("C:\\chrome.exe", "Chrome")), \
             mock.patch.object(app_actions, "_popen_cli") as popen:
            result, _ = self._run(
                "browser.incognito", {"browser": "chrome", "url": ""},
                "finestra privata in chrome")
        self.assertTrue(result["ok"], result)
        self.assertEqual(popen.call_args[0][1], ["--incognito"])

    def test_spotify_open_wraps_open_app(self):
        with mock.patch.object(app_actions.tools, "open_app",
                               return_value={"ok": True, "message": "Avviata applicazione: Spotify."}):
            result, _ = self._run("spotify.open", {}, "apri spotify")
        self.assertTrue(result["ok"])
        self.assertEqual(result["app"], "Spotify")

    def test_discord_open_fallback_uri(self):
        with mock.patch.object(app_actions.tools, "open_app",
                               return_value={"ok": False, "error": "non trovato"}), \
             mock.patch.object(app_actions.os, "startfile") as startfile:
            result, _ = self._run("discord.open", {}, "apri discord")
        self.assertTrue(result["ok"])
        startfile.assert_called_once_with("discord://")

    def test_teams_meeting_opens_url(self):
        url = "https://teams.microsoft.com/l/meetup-join/19%3aabc"
        with mock.patch.object(app_actions.os, "startfile") as startfile:
            result, _ = self._run("teams.meeting", {"url": url})
        self.assertTrue(result["ok"])
        startfile.assert_called_once_with(url)

    def test_vscode_open_target_configured_project(self):
        import tempfile
        with tempfile.TemporaryDirectory() as tmp:
            project_dir = Path(tmp) / "phis-local"
            project_dir.mkdir()
            with mock.patch.dict(app_actions.CATALOG["vscode_projects"],
                                 {"phis": str(project_dir)}, clear=False), \
                 mock.patch.object(app_actions.config, "ALLOWED_READ_ROOTS", (Path(tmp),)), \
                 mock.patch.object(app_actions, "_code_executable",
                                   return_value="C:\\code.cmd"), \
                 mock.patch.object(app_actions, "_popen_cli") as popen:
                result, _ = self._run(
                    "vscode.open_target", {"target": "phis"}, "apri phis in vscode")
        self.assertTrue(result["ok"], result)
        args = popen.call_args[0]
        self.assertEqual(args[0], "C:\\code.cmd")
        self.assertIn("phis-local", args[1][0])

    def test_vscode_open_target_missing_honest(self):
        with mock.patch.object(app_actions, "_code_executable",
                               return_value="C:\\code.cmd"):
            result, _ = self._run(
                "vscode.open_target", {"target": "progetto_inesistente_zzz"})
        self.assertFalse(result["ok"])
        self.assertIn("Non trovo", result["errore"])

    def test_vscode_missing_code_honest(self):
        with mock.patch.object(app_actions, "_code_executable", return_value=None):
            result, _ = self._run("vscode.open", {})
        self.assertFalse(result["ok"])
        self.assertIn("code", result["errore"])

    def test_vscode_new_window_args(self):
        with mock.patch.object(app_actions, "_code_executable",
                               return_value="C:\\code"), \
             mock.patch.object(app_actions, "_popen_cli") as popen:
            result, _ = self._run("vscode.new_window", {})
        self.assertTrue(result["ok"])
        self.assertEqual(popen.call_args[0][1], ["-n"])

    def test_exception_is_caught_honestly(self):
        with mock.patch.dict(app_actions._ACTIONS,
                             {"boom": {"level": 1, "run": lambda p: 1 / 0}}):
            result, _ = self._run("boom", {})
        self.assertFalse(result["ok"])
        self.assertIn("ZeroDivisionError", result["errore"])

    def test_popen_cli_blocks_cmd_bat_injection_chars(self):
        import tempfile
        with tempfile.TemporaryDirectory() as tmp:
            marker = Path(tmp) / "pwned.txt"
            script = Path(tmp) / "echo_arg.cmd"
            script.write_text("@echo off\r\necho %1\r\n", encoding="utf-8")
            payloads = (
                f"safe & echo x > {marker}",
                f"safe | echo x > {marker}",
                f"safe ^& echo x > {marker}",
                "%COMSPEC%",
            )
            for payload in payloads:
                with self.subTest(payload=payload):
                    with mock.patch.object(app_actions.subprocess, "Popen") as popen:
                        with self.assertRaises(ValueError):
                            app_actions._popen_cli(str(script), [payload])
                        popen.assert_not_called()
                    self.assertFalse(marker.exists())

            # Argomento pulito: lanciato senza shell=True.
            with mock.patch.object(app_actions.subprocess, "Popen") as popen:
                app_actions._popen_cli(str(script), ["-n", "C:\\progetti\\demo"])
                popen.assert_called_once()
                self.assertFalse(popen.call_args.kwargs.get("shell", True))
                self.assertIsInstance(popen.call_args.args[0], list)

    def test_popen_cli_real_bat_does_not_create_marker(self):
        import tempfile
        with tempfile.TemporaryDirectory() as tmp:
            marker = Path(tmp) / "injected.txt"
            script = Path(tmp) / "noop.bat"
            script.write_text("@echo off\r\nexit /b 0\r\n", encoding="utf-8")
            for payload in ("a&echo 1", "a|echo 1", "a^b", "%TEMP%"):
                with self.subTest(payload=payload):
                    with self.assertRaises(ValueError):
                        app_actions._popen_cli(str(script), [payload])
            self.assertFalse(marker.exists())


class ConfigLoadTests(unittest.TestCase):
    def test_invalid_json_falls_back_with_warning(self):
        with mock.patch.object(app_actions, "APP_ACTIONS_PATH",
                               Path("app_actions_fantasma_non_esiste.json")):
            loaded = app_actions._load_catalog_config()
        self.assertIn("wifi", loaded["settings_pages"])
        self.assertIn("brave", loaded["search_engines"])
        self.assertIn("play_pause", loaded["media_phrases"])

    def test_malformed_json_warns(self):
        import tempfile
        with tempfile.NamedTemporaryFile(
                "w", suffix=".json", delete=False, encoding="utf-8") as tmp:
            tmp.write("{ non json !!!")
            tmp_path = Path(tmp.name)
        try:
            buf = io.StringIO()
            with mock.patch.object(app_actions, "APP_ACTIONS_PATH", tmp_path), \
                 redirect_stdout(buf):
                loaded = app_actions._load_catalog_config()
            self.assertIn("PHIS_STATUS:WARNING", buf.getvalue())
            self.assertIn("wifi", loaded["settings_pages"])
        finally:
            tmp_path.unlink(missing_ok=True)

    def test_catalog_file_loads(self):
        # Il file di esempio tracciato su Git deve essere valido e senza percorsi personali.
        example_path = config.ROOT / "app_actions.example.json"
        raw = json.loads(example_path.read_text(encoding="utf-8"))
        self.assertIsInstance(raw.get("settings_pages"), dict)
        self.assertIsInstance(raw.get("vscode_projects"), dict)
        self.assertIsInstance(raw.get("media_phrases"), dict)
        for project_path in raw["vscode_projects"].values():
            self.assertNotIn("C:\\Users\\", project_path)


if __name__ == "__main__":
    unittest.main()
