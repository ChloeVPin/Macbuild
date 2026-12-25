import os
from pathlib import Path
import subprocess
import sys
import tempfile
import time
import unittest
from unittest.mock import patch

PROJECT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(PROJECT / "src"))
import releases
import import_tools


class SetupTests(unittest.TestCase):
    def setUp(self):
        home = tempfile.TemporaryDirectory()
        self.addCleanup(home.cleanup)
        self.home = Path(home.name)
        self.data = dict(latest="27.3", target="27.3", build="27C47", checked=time.time(),
                         arch="arm64", macos="27.4")

    def test_no_developer_tools(self):
        # A single simulated polling interval supplies the SDK, compiler and Python.
        script = (PROJECT / "src/macbuild").read_text()
        script = script.replace("/Library/Developer/CommandLineTools", "$HOME/clt")
        script = script.replace("/Applications/Xcode.app", "/Nonexistent/Xcode.app")
        script = script.replace("/usr/bin/xcode-select", '"$HOME/select"')
        script = script.replace("/usr/sbin/pkgutil", "/usr/bin/true")
        script = script.replace("/usr/bin/xcrun", "/usr/bin/false")
        script = script.replace("/usr/bin/python3 -I", "/usr/bin/false -I")
        (self.home / "macbuild").write_text(script)
        (self.home / "select").write_text("""#!/bin/bash
if [[ $1 == --install ]]; then echo requested >>"$HOME/steps"; fi
""")
        (self.home / "sleep").write_text("""#!/bin/bash
echo waited >>"$HOME/steps"
mkdir -p "$HOME/clt/usr/bin" "$HOME/clt/SDKs/MacOSX.sdk"
touch "$HOME/clt/usr/bin/clang" "$HOME/clt/usr/bin/python3"
chmod +x "$HOME/clt/usr/bin/"*
""")
        for name in ("sleep", "select"):
            (self.home / name).chmod(0o755)
        result = subprocess.run(["/bin/bash", self.home / "macbuild", "setup"],
                                env={"HOME": str(self.home), "PATH": f"{self.home}:/usr/bin:/bin"},
                                capture_output=True, text=True, timeout=10)
        self.assertEqual((self.home / "steps").read_text().splitlines(), ["requested", "waited"])
        self.assertIn("No working macOS SDK", result.stderr)
        self.assertNotIn("Macbuild is ready", result.stdout)

    def test_browser_and_import(self):
        file = self.home / "Downloads/Xcode_27.3.xip"
        file.parent.mkdir()
        def download(_):
            file.write_bytes(b"simulation")
        with patch.object(Path, "home", return_value=self.home), \
                patch.object(sys.stdin, "isatty", return_value=True), \
                patch.object(sys.stdout, "isatty", return_value=True), \
                patch.object(releases, "local", return_value=None), \
                patch.object(releases, "metadata", side_effect=OSError), \
                patch.object(import_tools, "install") as install, \
                patch.object(time, "sleep", side_effect=download), \
                patch.object(subprocess, "run") as browser, \
                patch.dict(os.environ, MACBUILD_NATIVE=""), patch("builtins.print"):
            self.assertEqual(releases.update(self.data, [], setup=True), 0)
            browser.assert_called_once_with(["/usr/bin/open", releases.download_url(self.data)], check=True)
            install.assert_called_once_with(file, self.data, releases)

    def test_existing_toolchain_is_reused(self):
        active = dict(version="27.2", build="27B52", path="Xcode.app")
        with patch.object(releases, "local", return_value=active), \
                patch.object(subprocess, "run") as browser, patch("builtins.print"):
            self.assertEqual(releases.update(self.data, [], setup=True), 0)
            browser.assert_not_called()

    def test_architecture_specific_archives(self):
        for arch, suffix in (("x86_64", "_Universal"), ("arm64", "_Apple_silicon")):
            url = releases.download_url(dict(self.data, target="26.6", arch=arch))
            self.assertTrue(url.endswith(f"/Xcode_26.6/Xcode_26.6{suffix}.xip"))
        self.assertTrue(releases.download_url(self.data).endswith("/Xcode_27.3/Xcode_27.3.xip"))
