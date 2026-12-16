"""Check first launch without downloading models or starting QEMU."""

import unittest
from unittest.mock import patch

from open_skydive import cli, server


class LauncherTests(unittest.TestCase):
    def setUp(self):
        self.enterContext(patch.object(cli, "check_host"))
        self.enterContext(patch("builtins.print"))
        self.ready = self.enterContext(patch.object(cli.setup, "desktop_installed"))
        self.install = self.enterContext(patch.object(cli.setup, "install"))
        self.launch = self.enterContext(patch.object(server, "main"))
        self.terminal = self.enterContext(patch("sys.stdin.isatty", return_value=True))

    def test_installed_desktop_starts_without_installing(self):
        self.ready.return_value = True
        cli.main([])
        self.install.assert_not_called()
        self.launch.assert_called_once_with(["--open"])

    def test_empty_answer_cancels_first_launch(self):
        self.ready.return_value = False
        with patch("builtins.input", return_value=""):
            cli.main([])
        self.install.assert_not_called()
        self.launch.assert_not_called()

    def test_closed_terminal_cancels_first_launch(self):
        self.ready.return_value = False
        with patch("builtins.input", side_effect=EOFError):
            cli.main([])
        self.install.assert_not_called()
        self.launch.assert_not_called()

    def test_first_launch_installs_then_starts(self):
        self.ready.return_value = False
        with patch("builtins.input", return_value="y"):
            cli.main(["--no-browser"])
        self.install.assert_called_once()
        options = self.install.call_args.args[0]
        self.assertFalse(options.tests_only or options.extra_quants)
        self.assertEqual(options.backend, "cuda" if cli.WINDOWS else "cpu")
        self.launch.assert_called_once_with([])

    def test_noninteractive_launch_does_not_download(self):
        self.ready.return_value = False
        self.terminal.return_value = False
        with self.assertRaisesRegex(SystemExit, "open-skydive setup"):
            cli.main([])
        self.install.assert_not_called()
        self.launch.assert_not_called()

    def test_explicit_setup_forwards_options_without_launching(self):
        cli.main(["setup", "--extra-quants", "--backend", "cuda"])
        self.assertTrue(self.install.call_args.args[0].extra_quants)
        self.assertEqual(self.install.call_args.args[0].backend, "cuda")
        self.launch.assert_not_called()


class CheckpointTests(unittest.TestCase):
    def test_default_installs_only_the_ready_made_pair(self):
        with patch.object(cli.setup, "download") as download:
            cli.setup.install_weights(False)
        self.assertCountEqual(
            [c.args[0] for c in download.call_args_list],
            ["mmproj-Mage-VL-Cowork-BF16.gguf", "Mage-VL-Cowork-Q5_K_M.gguf"],
        )
        for call in download.call_args_list:
            name, url, size, digest = call.args
            self.assertTrue(url.endswith("/" + name))
            self.assertGreater(size, 0)
            self.assertRegex(digest, r"^[0-9a-f]{64}$")

    def test_all_optional_profiles_are_available_in_the_dashboard(self):
        with patch.object(cli.setup, "download") as download:
            cli.setup.install_weights(True)
        installed = [call.args[0] for call in download.call_args_list]
        with patch.object(server, "weights") as weights:
            weights.return_value.is_file.return_value = True
            profiles = server.Session(False).models
        self.assertCountEqual(profiles, ["Q4", "Q5", "Q6", "Q8"])
        page = (server.ROOT / "index.html").read_text(encoding="utf8")
        for profile in profiles:
            self.assertIn(server.weights(profile).name, installed)
            self.assertIn(f'data-quant="{profile}"', page)
