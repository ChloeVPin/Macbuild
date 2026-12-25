import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

PROJECT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(PROJECT / "src"))
import releases as r


class ReleaseTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.tmp = tempfile.TemporaryDirectory()
        cls.addClassCleanup(cls.tmp.cleanup)
        base = Path(cls.tmp.name)
        cls.source = base / "src"
        shutil.copytree(PROJECT / "src", cls.source)
        key = base / ".config/macbuild/release.pem"
        key.parent.mkdir(parents=True)
        subprocess.run(["/usr/bin/openssl", "genrsa", "-out", key, "2048"],
                       check=True, capture_output=True)
        subprocess.run(["/usr/bin/openssl", "rsa", "-in", key, "-pubout",
                        "-out", cls.source / "release.pub"], check=True, capture_output=True)
        installer = (PROJECT / "install.sh").read_bytes()
        (base / "install.sh").write_bytes(installer.replace(
            (PROJECT / "src/release.pub").read_bytes(), (cls.source / "release.pub").read_bytes()))
        shutil.copy(PROJECT / "package-release.py", base)
        subprocess.run([sys.executable, base / "package-release.py"],
                       env=dict(os.environ, HOME=str(base)), capture_output=True, check=True)
        cls.manifest = (base / "dist/latest.json").read_text()
        cls.payload = (base / "dist/Macbuild.zip").read_bytes()

    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name).resolve()
        self.old = self.root / "cli-versions/0.1.0.old"
        shutil.copytree(self.source, self.old)
        (self.old / "version").write_text("0.1.0\n")
        self.pointer = self.root / "cli-current"
        self.pointer.write_text(self.old.name + "\n")
        context = patch.multiple(r, ROOT=self.root, HERE=self.old, STATE=self.root / "releases.json",
                                 CLI_VERSION="0.1.0")
        context.start()
        self.addCleanup(context.stop)

    def test_background_upgrade(self):
        with patch.object(r, "fetch", side_effect=[self.manifest, self.payload]) as fetch, \
                patch.object(r, "discover", side_effect=ValueError("Apple offline")), \
                patch.object(r, "clt_updates", return_value=[]), patch.object(r, "clt_version", return_value=None), \
                patch.dict(os.environ, MACBUILD_NO_AUTO_UPDATE="0"):
            state = r.refresh(scan=True, auto=True)
        version = json.loads(self.manifest)["version"]
        self.assertEqual(state["cli"]["installed"], version)
        self.assertEqual(fetch.call_args.args[0], f"{r.CHANNEL}/download/v{version}/Macbuild.zip")
        path = self.root / "cli-versions" / self.pointer.read_text().strip() / "macbuild"
        self.assertEqual(subprocess.check_output([path, "--version"], text=True).strip(), f"Macbuild {version}")
        self.assertTrue((self.old / "macbuild").exists())

    def test_opt_out(self):
        with patch.object(r, "fetch", return_value=self.manifest), \
                patch.object(r, "discover", return_value={}), patch.object(r, "clt_updates", return_value=[]), \
                patch.object(r, "clt_version", return_value=None), patch.dict(os.environ, MACBUILD_NO_AUTO_UPDATE="1"):
            self.assertEqual(r.refresh(scan=True, auto=True)["cli"]["status"], "available")
        self.assertEqual(self.pointer.read_text().strip(), self.old.name)

    def test_bad_manifest(self):
        for text in ["not JSON", self.manifest.replace('"sha256": "', '"sha256": "1'),
                     json.dumps(dict(json.loads(self.manifest), version="9.9.9"))]:
            with patch.object(r, "fetch", return_value=text):
                self.assertEqual(r.cli_release()["status"], "unverified")

    def test_corrupt_zip(self):
        with patch.object(r, "fetch", side_effect=[self.manifest, self.payload + b"corrupt"]):
            with self.assertRaisesRegex(ValueError, "signed manifest"):
                r.self_update()
        self.assertEqual(self.pointer.read_text().strip(), self.old.name)

    def test_no_downgrade(self):
        with patch.object(r, "fetch", return_value=self.manifest), patch.object(r, "CLI_VERSION", "999.0.0"):
            self.assertEqual(r.cli_release()["status"], "current")

    def test_stale_process(self):
        self.pointer.write_text("1.2.3.new\n")
        with patch.object(r, "fetch", return_value=self.manifest):
            with self.assertRaisesRegex(ValueError, "installation changed"):
                r.self_update()
        self.assertEqual(self.pointer.read_text(), "1.2.3.new\n")


if __name__ == "__main__":
    unittest.main()
