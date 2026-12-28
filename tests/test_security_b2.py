import tempfile
import shutil
import unittest
from pathlib import Path
from unittest import mock

import config
import tools


class ProtectedWriteTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.docs = Path(self.temp.name)
        self.project = self.docs / "work" / "phis"
        self.project.mkdir(parents=True)
        self.patches = mock.patch.multiple(
            config, ROOT=self.project, READ_ONLY_ROOTS=(self.project,),
            ALLOWED_READ_ROOTS=(self.docs,), ALLOWED_WRITE_ROOTS=(self.docs,))
        self.patches.start()
        self.addCleanup(self.patches.stop)

    def test_control_and_code_files_outside_project_are_protected(self):
        for name in ("script.py", "config.json", "SECURITY_POLICY.md",
                     "settings.txt", ".runtime/state.txt", ".git/config"):
            with self.subTest(name=name), self.assertRaises(tools.ToolError):
                tools._within_roots(self.docs / name, (self.docs,), write=True)

    def test_plain_document_remains_writable(self):
        path = self.docs / "appunto.txt"
        self.assertEqual(tools._within_roots(path, (self.docs,), write=True), path)

    def test_deleting_project_ancestor_never_reaches_rmtree(self):
        with mock.patch.object(shutil, "rmtree") as remove:
            with self.assertRaises(tools.ToolError):
                tools.delete_path(str(self.project.parent))
        remove.assert_not_called()
