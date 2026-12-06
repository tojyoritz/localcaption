"""Portable one-file boundaries: extraction lifetime, log location and diagnostics."""
from __future__ import annotations

from contextlib import ExitStack
import json
import os
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import patch

from localcaption import config
from localcaption.storage import LogStore


class PortableTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        self.exe_dir = self.root / "UserDocuments" / "LocalCaption"
        self.exe_dir.mkdir(parents=True)
        self.extract = self.root / "_MEIfirst"
        self.extract.mkdir()
        stack = ExitStack()
        self.addCleanup(stack.close)
        stack.enter_context(patch.object(sys, "frozen", True, create=True))
        stack.enter_context(patch.object(sys, "executable", str(self.exe_dir / "LocalCaption.exe")))
        stack.enter_context(patch.object(sys, "_MEIPASS", str(self.extract), create=True))
        stack.enter_context(patch.dict(os.environ, {"LOCALAPPDATA": str(self.root / "must-not-use")}))
        if "LOCALCAPTION_DATA_DIR" in os.environ:
            previous = os.environ.pop("LOCALCAPTION_DATA_DIR")
            self.addCleanup(os.environ.__setitem__, "LOCALCAPTION_DATA_DIR", previous)

    def test_log_survives_new_onefile_extraction_beside_exe(self):
        self.assertEqual(config.resource_dir(), self.extract)
        self.assertEqual(config.ensure_data_writable(), self.exe_dir)
        store = LogStore()
        session_id = store.new_session("text")
        store.close()
        self.assertEqual(store.path, self.exe_dir / "LocalCaption.logs.sqlite3")
        with patch.object(sys, "_MEIPASS", str(self.root / "_MEIsecond")):
            reopened = LogStore()
            self.addCleanup(reopened.close)
            self.assertEqual(reopened.sessions()[0]["id"], session_id)
        self.assertFalse((self.extract / "LocalCaption.logs.sqlite3").exists())
        self.assertFalse((self.root / "must-not-use").exists())

    def test_bundled_paths_not_serialized_and_rebind_on_next_launch(self):
        first = config.defaults()
        first["font_size"] = 48
        config.save_config(first)
        saved = json.loads(config.settings_path().read_text(encoding="utf-8"))
        self.assertEqual(saved["asr_model"], "")
        self.assertEqual(saved["translation_model"], "")
        self.assertNotIn("_MEI", config.settings_path().read_text(encoding="utf-8"))
        next_extract = self.root / "_MEIsecond"
        with patch.object(sys, "_MEIPASS", str(next_extract)):
            loaded = config.load_config()
        self.assertEqual(loaded["asr_model"], str(next_extract / "models" / "asr"))
        self.assertEqual(loaded["translation_model"], str(next_extract / "models" / "translation"))
        self.assertEqual(loaded["font_size"], 48)

    def test_stale_temp_settings_use_current_bundled_models(self):
        config.settings_path().write_text(json.dumps({
            "asr_model": str(self.root / "_MEIold" / "models" / "asr"),
            "translation_model": str(self.root / "_MEIold" / "models" / "translation"),
        }), encoding="utf-8")
        self.assertEqual(config.load_config(), config.defaults())

    def test_explicit_model_override_preserved(self):
        custom = self.root / "Alternative Japanese model"
        custom.mkdir()
        settings = config.defaults()
        settings["asr_model"] = str(custom)
        config.save_config(settings)
        with patch.object(sys, "_MEIPASS", str(self.root / "_MEIsecond")):
            self.assertEqual(config.load_config()["asr_model"], str(custom))

    def test_writable_override_for_isolated_tests(self):
        override = self.root / "isolated-data"
        with patch.dict(os.environ, {"LOCALCAPTION_DATA_DIR": str(override)}):
            self.assertEqual(config.ensure_data_writable(), override)
            self.assertEqual(config.resource_dir(), self.extract)
            config.save_config(config.defaults())
            self.assertTrue((override / "LocalCaption.settings.json").is_file())

    def test_unwritable_directory_gives_move_instruction(self):
        with patch("localcaption.config.tempfile.NamedTemporaryFile", side_effect=PermissionError("read only")):
            with self.assertRaisesRegex(PermissionError, "移動してから起動"):
                config.ensure_data_writable()

    def test_diagnostic_loader_failure_reported_without_gui_or_microphone(self):
        from app import verify_package
        report_path = self.root / "diagnostic.json"
        with patch("localcaption.engines._dependency", side_effect=RuntimeError("test missing DLL")):
            self.assertEqual(verify_package(str(report_path)), 1)
        report = json.loads(report_path.read_text(encoding="utf-8"))
        self.assertFalse(report["ok"])
        self.assertFalse(report["microphone_tested"])
        self.assertEqual(report["failed_stage"], "loading_runtime")
        self.assertIn("test missing DLL", report["error"])


if __name__ == "__main__":
    unittest.main()
