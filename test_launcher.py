import unittest
from unittest.mock import patch
from witchup_vault import launcher as app


class LauncherTest(unittest.TestCase):
    @patch.object(app.subprocess, "run")
    @patch.object(app, "winreg")
    @patch.object(app, "CLI")
    def test_registration(self, cli, registry, process):
        cli.is_file.return_value = False
        self.assertIn("witchup.exe", app.register())
        cli.is_file.return_value = True
        registry.QueryValue.return_value = "other"
        self.assertIn("其他", app.register())
        registry.OpenKey.side_effect = FileNotFoundError
        self.assertEqual(app.status(), app.MISSING)
        process.assert_not_called()
        process.side_effect = OSError
        self.assertEqual(app.register(), app.MISSING)
        registry.OpenKey.side_effect = [FileNotFoundError(), unittest.mock.MagicMock()]
        registry.QueryValue.return_value = f'"{cli}" open-uri "%1"'
        process.side_effect = None
        self.assertEqual(app.register(), app.READY)
        self.assertEqual(process.call_args.args[0], [str(cli), "register-uri"])
