"""Exercise the real panel configuration helper without changing this desktop."""

import configparser
import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

HELPER = Path(__file__).resolve().parents[2] / "roles/app/files/stagebox-bluetooth-panel.py"


class BluetoothPanelTests(unittest.TestCase):
    def test_last_duplicate_widget_setting_is_updated_and_repeated_deploy_is_unchanged(self):
        for repeated_section in (False, True):
            with self.subTest(repeated_section=repeated_section), tempfile.TemporaryDirectory() as root:
                root = Path(root)
                defaults = root / "defaults.ini"
                defaults.write_text("[panel]\nwidgets_right=bluetooth default\n")
                config = root / "custom.ini"
                original = (
                    "# keep this comment\n[panel]\nwidgets_right=first clock\n"
                    + ("[panel]\n" if repeated_section else "")
                    + "widgets_right=last bluetooth volume\nlaunchers=terminal\n"
                )
                config.write_text(original)
                command = [sys.executable, str(HELPER), "--config", str(config), "--defaults", str(defaults)]
                self.assertEqual(subprocess.run(command + ["--check"], capture_output=True).returncode, 1)
                self.assertTrue(json.loads(subprocess.check_output(command))["changed"])
                self.assertEqual(config.read_text(), original.replace("last bluetooth volume", "last volume"))
                self.assertEqual(subprocess.run(command + ["--check"], capture_output=True).returncode, 0)
                self.assertFalse(json.loads(subprocess.check_output(command))["changed"])

    def test_defaults_and_custom_widgets_are_preserved_without_package_removal(self):
        with tempfile.TemporaryDirectory() as root:
            root = Path(root)
            defaults = root / "defaults.ini"
            defaults.write_text(
                "[panel]\nwidgets_left=menu clock\nwidgets_right=tray bluetooth netman volume\nlaunchers=terminal\n"
            )
            config = root / "custom/wf-panel-pi.ini"
            command = [sys.executable, str(HELPER), "--config", str(config), "--defaults", str(defaults)]
            self.assertEqual(subprocess.run(command + ["--check"], capture_output=True).returncode, 1)
            result = subprocess.run(command, capture_output=True, text=True, check=True)
            self.assertTrue(json.loads(result.stdout)["changed"])
            parsed = configparser.ConfigParser()
            parsed.read(config)
            self.assertEqual(parsed["panel"]["widgets_right"], "tray netman volume")
            self.assertNotIn("widgets_left", parsed["panel"])  # Keep inheriting unrelated defaults.
            self.assertFalse(json.loads(subprocess.check_output(command))["changed"])
            self.assertEqual(subprocess.run(command + ["--check"], capture_output=True).returncode, 0)
            config.write_text(
                "# preserve comments\n[panel]\nwidgets_right=custom bluetooth clock\nlaunchers=my-app\n"
                "[dock]\nwidgets_left=bluetooth files\nother=value"
            )
            subprocess.run(command, capture_output=True, check=True)
            result = config.read_text()
            self.assertIn("# preserve comments", result)
            self.assertIn("widgets_right=custom clock", result)
            self.assertIn("widgets_left=files", result)
            self.assertIn("launchers=my-app", result)
            self.assertIn("other=value", result)
            self.assertEqual(subprocess.run(command + ["--check"], capture_output=True).returncode, 0)

    def test_missing_packaged_defaults_fail_without_overwriting_custom_configuration(self):
        with tempfile.TemporaryDirectory() as root:
            root = Path(root)
            config = root / "custom.ini"
            original = "[panel]\nwidgets_right=bluetooth custom\n"
            config.write_text(original)
            result = subprocess.run(
                [sys.executable, str(HELPER), "--config", str(config), "--defaults", str(root / "missing.ini")],
                capture_output=True,
            )
            self.assertNotEqual(result.returncode, 0)
            self.assertEqual(config.read_text(), original)
