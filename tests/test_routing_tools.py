"""Test unitari per tool finestre, SCREEN_ROUTER e fast-path 'apri'."""
from __future__ import annotations

import os
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

import screen_context  # noqa: E402
import tools  # noqa: E402


class TestListOpenWindows(unittest.TestCase):
    def test_row_allowed_excludes_phis(self):
        self.assertFalse(
            tools._window_row_allowed("Phis · Assistente locale", "python.exe", 1234))
        self.assertFalse(
            tools._window_row_allowed("qualsiasi", "msedgewebview2.exe", 1234))
        self.assertFalse(
            tools._window_row_allowed("finestra", "notepad.exe", os.getpid()))
        self.assertFalse(
            tools._window_row_allowed("finestra", "notepad.exe", os.getppid()))

    def test_row_allowed_keeps_external(self):
        self.assertTrue(
            tools._window_row_allowed("Brave — Google", "brave.exe", 4321))
        self.assertTrue(
            tools._window_row_allowed("Documenti - Blocco note", "notepad.exe", 4321))

    def test_list_open_windows_runs(self):
        if os.name != "nt":
            self.skipTest("solo Windows")
        result = tools.list_open_windows()
        self.assertIsInstance(result, str)
        self.assertNotIn("Phis · Assistente locale", result)

    def test_tool_registered(self):
        names = {s["function"]["name"] for s in tools.TOOL_SCHEMAS}
        self.assertIn("list_open_windows", names)
        self.assertIn("list_open_windows", tools._HANDLERS)
        import config
        self.assertEqual(config.TOOL_PERMISSION_LEVELS["list_open_windows"], 1)


class TestApplicationIntent(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        import main  # noqa: F401  (importazione pigro: audio/ML)
        cls.main = main

    def test_simple_open_still_fast_path(self):
        self.assertEqual(self.main._application_intent("apri brave"), "brave")
        self.assertEqual(self.main._application_intent("avvia il blocco note"), "blocco note")

    def test_compound_command_bypasses_fast_path(self):
        self.assertIsNone(
            self.main._application_intent("apri brave e dimmi cosa vedi"))
        self.assertIsNone(
            self.main._application_intent("apri brave, poi dimmi il titolo"))
        self.assertIsNone(
            self.main._application_intent("apri notepad e scrivi ciao"))

    def test_google_compound_bypasses(self):
        self.assertIsNone(self.main._google_intent("apri google e dimmi il meteo"))
        self.assertEqual(self.main._google_intent("apri google"), "open")


class TestWakeCommand(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        import main  # noqa: F401
        cls.main = main

    def test_bare_wake_word_gives_empty(self):
        self.assertEqual(self.main._wake_command("Phis"), "")
        self.assertEqual(self.main._wake_command("Ehi Phis"), "")

    def test_command_after_wake(self):
        self.assertEqual(self.main._wake_command("Phis, che ore sono"), "che ore sono")

    def test_wake_at_end_keeps_prefix(self):
        # "Come stai, phis?" non deve diventare un semplice ack
        self.assertEqual(self.main._wake_command("Come stai, phis?"), "Come stai")

    def test_no_wake_word(self):
        self.assertIsNone(self.main._wake_command("che ore sono"))


class TestSanitizeReply(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        import main  # noqa: F401
        cls.main = main

    def test_strips_embedded_tool_call_json(self):
        text = ('Spiacente, ecco la chiamata: {"name": "open_application", '
                '"parameters": {"name": "Gemini"}} spero aiuti')
        out = self.main._sanitize_reply(text)
        self.assertNotIn('"name"', out)
        self.assertIn("Spiacente", out)

    def test_strips_fenced_tool_call(self):
        text = 'Ecco: ```json\n{"name": "type_text", "arguments": {"text": "dimmi"}}\n``` fine'
        out = self.main._sanitize_reply(text)
        self.assertNotIn("type_text", out)
        self.assertIn("fine", out)

    def test_keeps_legit_json(self):
        text = 'Ecco il JSON: {"name": "progetto", "valore": 3} ok?'
        out = self.main._sanitize_reply(text)
        self.assertIn('"name"', out)  # nessuna chiave arguments/parameters

    def test_empty_stays_empty(self):
        self.assertEqual(self.main._sanitize_reply(""), "")
        self.assertEqual(self.main._sanitize_reply('{"name":"x","arguments":{}}'), "")


class TestScreenLookIntent(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        import main  # noqa: F401
        cls.main = main

    def test_screen_questions_match(self):
        for q in ("Riesce a vedere la schermata che ho adesso su Brave.",
                  "Adesso vedi?", "cosa vedi?", "che vedi?",
                  "che sito è aperto su brave?", "che finestra ho aperto?",
                  "riesci a vedere il mio schermo", "leggi lo schermo"):
            self.assertTrue(self.main._screen_look_intent(q), q)

    def test_non_screen_questions_skip(self):
        for q in ("che ore sono", "apri gemini", "dimmi la ricetta",
                  "apri gemini e dimmi cosa vedi", "il tempo è bello"):
            self.assertFalse(self.main._screen_look_intent(q), q)


class TestWhisperHallucinations(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        import main  # noqa: F401
        cls.main = main

    def test_hallucinations_dropped(self):
        for t in ("Sottotitoli a cura di QTSS", "Grazie per la visione",
                  "Sottotitoli creati dalla comunità", "You"):
            self.assertTrue(self.main._is_whisper_hallucination(t), t)

    def test_real_commands_kept(self):
        for t in ("apri il video", "che ore sono", "Phis dimmi la ricetta"):
            self.assertFalse(self.main._is_whisper_hallucination(t), t)


class TestBrowserWindowTerms(unittest.TestCase):
    def test_url_terms(self):
        terms = tools._browser_window_terms("https://gemini.google.com/app")
        self.assertIn("gemini", terms)
        self.assertIn("google", terms)

    def test_query_terms(self):
        terms = tools._browser_window_terms("ricetta carbonara")
        self.assertIn("ricetta", terms)
        self.assertIn("carbonara", terms)

    def test_stopwords_filtered(self):
        terms = tools._browser_window_terms("cerca il sito")
        self.assertNotIn("cerca", terms)
        self.assertNotIn("sito", terms)


class TestOpenUrl(unittest.TestCase):
    def test_tool_registered(self):
        names = {s["function"]["name"] for s in tools.TOOL_SCHEMAS}
        self.assertIn("open_url", names)
        self.assertIn("open_url", tools._HANDLERS)
        import config
        # Livello 2: gli URL proposti dal modello richiedono conferma
        # (una stringa malevola in file/appunti potrebbe virarci dentro).
        self.assertEqual(config.TOOL_PERMISSION_LEVELS["open_url"], 2)

    def test_open_url_builds_search_url(self):
        # non apriamo davvero il browser: verifichiamo solo la costruzione
        # estraendo la logica via un monkeypatch di webbrowser/subprocess
        import tools as t
        opened = []
        orig_open = t.webbrowser.open_new_tab
        t.webbrowser.open_new_tab = lambda url: opened.append(url) or True
        try:
            result = t.open_url("ricetta carbonara", "google")
        finally:
            t.webbrowser.open_new_tab = orig_open
        self.assertTrue(opened and "google.com/search?q=" in opened[0])
        self.assertIn("carbonara", opened[0])


class TestScreenRouterNameFallback(unittest.TestCase):
    def test_query_app_words_filters_stopwords(self):
        words = screen_context._query_app_words("che sito è aperto sul browser brave?")
        self.assertIn("brave", words)
        self.assertNotIn("sito", words)
        self.assertNotIn("browser", words)
        self.assertNotIn("aperto", words)

    def test_query_app_words_generic_query(self):
        words = screen_context._query_app_words("che ore sono")
        self.assertEqual(words, [])


class TestOpenApp(unittest.TestCase):
    """open_app: alias esatti aprono, approssimati solo candidati."""

    def setUp(self):
        self.launched = []
        self._orig_launch = tools._launch_resolution
        tools._launch_resolution = (
            lambda res: (self.launched.append(res), (True, f"OK {res['label']}"))[1])

    def tearDown(self):
        tools._launch_resolution = self._orig_launch

    def test_system_aliases_launch_exact(self):
        cases = {
            "esplora file": ("exe", "explorer.exe"),
            "file explorer": ("exe", "explorer.exe"),
            "calcolatrice": ("exe", "calc.exe"),
            "blocco note": ("exe", "notepad.exe"),
            "gestione attivita": ("exe", "taskmgr.exe"),
            "impostazioni": ("uri", "ms-settings:"),
        }
        for name, (kind, target) in cases.items():
            with self.subTest(name=name):
                result = tools.open_app(name)
                self.assertTrue(result["ok"], result)
                self.assertEqual(result["app"], self.launched[-1]["label"])
                self.assertEqual(self.launched[-1]["kind"], kind)
                self.assertEqual(self.launched[-1]["target"], target)

        # Le app sensibili (es. prompt dei comandi / cmd.exe) richiedono conferma.
        blocked = tools.open_app("prompt dei comandi")
        self.assertFalse(blocked["ok"])
        self.assertEqual(blocked["error_kind"], "confirmation_required")
        confirmed = tools.open_app("prompt dei comandi", confirmed=True)
        self.assertTrue(confirmed["ok"], confirmed)
        self.assertEqual(self.launched[-1]["target"], "cmd.exe")

    def test_normalization_accents_and_articles(self):
        for name in ("Gestione attività", "l'esplora file", "ESPLORA FILE",
                     "il blocco note", "file  explorer"):
            with self.subTest(name=name):
                self.assertTrue(tools.open_app(name)["ok"], name)

    def test_unknown_app_is_honest(self):
        result = tools.open_app("zespry")
        self.assertFalse(result["ok"])
        self.assertEqual(result["error_kind"], "not_found")
        self.assertEqual(result["candidates"], [])
        self.assertIn("zespry", result["error"])
        self.assertEqual(self.launched, [])

    def test_approximate_match_never_launches(self):
        result = tools.open_app("calcolatri")
        self.assertFalse(result["ok"])
        self.assertTrue(result["candidates"])
        self.assertEqual(self.launched, [])
        self.assertEqual(result["candidates"][0]["label"], "Calcolatrice")

    def test_open_application_wrapper(self):
        self.assertIn("Esplora file", tools.open_application("esplora file"))
        with self.assertRaises(tools.ToolError):
            tools.open_application("zespry")
        with self.assertRaises(tools.ToolError) as ctx:
            tools.open_application("calcolatri")
        self.assertIn("Calcolatrice", str(ctx.exception))

    def test_alias_json_loaded(self):
        import config
        self.assertIn("esplora file", config.APP_ALIASES)
        self.assertEqual(config.APP_ALIASES["esplora file"], "explorer.exe")

    def test_alias_target_validation(self):
        import config
        self.assertTrue(config._valid_alias_target("calc.exe"))
        self.assertTrue(config._valid_alias_target("ms-settings:"))
        self.assertTrue(config._valid_alias_target("file:///C:/Windows"))
        self.assertFalse(config._valid_alias_target("https://evil.example"))
        self.assertFalse(config._valid_alias_target("cmd /c calc"))
        self.assertFalse(config._valid_alias_target(42))


class TestJsonSpeechGuard(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        import main  # noqa: F401
        cls.main = main

    def test_complete_tool_call_json_dropped(self):
        guard = self.main._JsonSpeechGuard()
        sentence = '{"name": "list_dir", "parameters": {"path": "C:\\\\x"}}'
        self.assertFalse(guard.allow(sentence))
        self.assertTrue(guard.allow("Ecco la risposta."))

    def test_fragmented_json_dropped_until_balanced(self):
        guard = self.main._JsonSpeechGuard()
        self.assertFalse(guard.allow('{"name": "type_text", "parameters": {"text": "Ciao'))
        self.assertFalse(guard.allow('!"}}'))
        self.assertTrue(guard.allow("Fatto, ho scritto il testo."))

    def test_legit_prose_and_json_kept(self):
        guard = self.main._JsonSpeechGuard()
        self.assertTrue(guard.allow("Ho aperto il file."))
        self.assertTrue(guard.allow('Ecco il JSON: {"name": "progetto", "valore": 3} ok?'))

    def test_is_tool_call_text(self):
        f = self.main._is_tool_call_text
        self.assertTrue(f('{"name": "open_application", "parameters": {"name": "x"}}'))
        self.assertTrue(f('{"name":"list_dir","parameters":{"path":"C:/"}}'))
        self.assertFalse(f('{"name": "progetto", "valore": 3}'))
        self.assertFalse(f("La risposta è 42."))


if __name__ == "__main__":
    unittest.main(verbosity=2)


class TestNewFastPaths(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        import main  # noqa: F401
        cls.main = main
        cls._saved = dict(cls.main.config.USER_SETTINGS)

    @classmethod
    def tearDownClass(cls):
        cls.main.config.USER_SETTINGS.clear()
        cls.main.config.USER_SETTINGS.update(cls._saved)

    def setUp(self):
        self.main.config.USER_SETTINGS.update({
            "fastpath_time": True, "fastpath_calc": True,
            "fastpath_sites": True, "fastpath_search": True,
            "asr_firstword_fix": True,
            "confirm_strict": True, "tool_arg_validation": True,
        })

    def test_time_intent_anchored(self):
        self.assertIsNotNone(self.main._time_intent("che ore sono"))
        self.assertIsNotNone(self.main._time_intent("Che ora è?"))
        self.assertIsNone(self.main._time_intent("dimmi che ore sono a Londra"))
        self.assertIsNone(self.main._time_intent("che ore sono state le 3"))

    def test_calc_intent_safe(self):
        self.assertIn("4", self.main._calc_intent("calcola 2+2") or "")
        self.assertIn("14", self.main._calc_intent("calcola (3+4)*2") or "")
        self.assertIsNone(self.main._calc_intent("calcola 2^3"))
        self.assertIsNone(self.main._calc_intent("calcola il mutuo"))

    def test_site_intent_allowlist(self):
        self.assertEqual(self.main._site_url_for("apri youtube"), "https://www.youtube.com")
        self.assertIsNone(self.main._site_url_for("apri la mia pagina"))
        self.assertIsNone(self.main._site_url_for("apri un sito qualsiasi"))

    def test_search_intent_excludes_files(self):
        import tools as t
        real = t.open_url
        t.open_url = lambda target, engine="auto": f"OPEN({target}|{engine})"
        try:
            self.assertIn("meteo", self.main._search_intent("cerca il meteo di domani") or "")
            self.assertIsNone(self.main._search_intent("cerca il file budget"))
            self.assertIsNone(self.main._search_intent("cerca gemini e apri una chat"))
        finally:
            t.open_url = real

    def test_asr_firstword_fix_unique_only(self):
        self.assertEqual(self.main._fix_asr_first_word("Phis, api il blocco note"),
                         "Phis, apri il blocco note")
        self.assertEqual(self.main._fix_asr_first_word("Phis, abbia google"),
                         "Phis, avvia google")
        # parola lontana da ogni verbo: nessuna correzione
        self.assertEqual(self.main._fix_asr_first_word("Phis, vorrei una cosa"),
                         "Phis, vorrei una cosa")

    def test_confirm_verdict_whitelist(self):
        v = self.main._confirm_speech_verdict
        self.assertEqual(v("sì", {}), "pos")
        self.assertEqual(v("no", {}), "neg")
        self.assertEqual(v("confermo azione", {}), "pos")
        self.assertEqual(v("forse bo", {}), "invalid")
        self.assertEqual(v("apri il file", {}), "invalid")
        self.assertEqual(v("sì", {"asr_no_speech_prob": 0.9}), "invalid")
        self.assertEqual(v("sì", {"asr_avg_logprob": -1.5}), "invalid")


class TestNormalizeToolCall(unittest.TestCase):
    def test_nested_parameters_unwrapped(self):
        name, args = tools.normalize_tool_call(
            "list_dir", {"parameters": {"path": "C:/x"}})
        self.assertEqual(name, "list_dir")
        self.assertEqual(args, {"path": "C:/x"})

    def test_function_envelope_unwrapped(self):
        name, args = tools.normalize_tool_call(
            "list_dir", {"function": {"name": "list_dir",
                                     "arguments": {"path": "C:/x"}}})
        self.assertEqual((name, args), ("list_dir", {"path": "C:/x"}))

    def test_url_to_open_application_redirects(self):
        name, args = tools.normalize_tool_call(
            "open_application", {"name": "https://example.com"})
        self.assertEqual(name, "open_url")
        self.assertEqual(args["target"], "https://example.com")

    def test_read_file_range_start_end(self):
        name, args = tools.normalize_tool_call(
            "read_file_range", {"path": "a.txt", "start": 1, "end": 50})
        self.assertEqual(args["offset"], 1)
        self.assertEqual(args["max_lines"], 50)

    def test_unknown_params_dropped(self):
        name, args = tools.normalize_tool_call(
            "type_text", {"text": "ciao", "bogus_param": 1})
        self.assertEqual(args, {"text": "ciao"})
