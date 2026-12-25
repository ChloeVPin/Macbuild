"""Build the installer and sign the release manifest for a stable GitHub release."""
import base64
import hashlib
import json
from pathlib import Path
import re
import subprocess
import tempfile
import zipfile

base = Path(__file__).resolve().parent
src = base / "src"
dist = base / "dist"
dist.mkdir(exist_ok=True)
installer = (base / "install.sh").read_bytes()
if (src / "release.pub").read_bytes() not in installer:
    raise ValueError("Installer verification key mismatch")
key = Path.home() / ".config/macbuild/release.pem"
version = (src / "version").read_text().strip()
if not re.fullmatch(r"[0-9]{1,3}\.[0-9]{1,3}\.[0-9]{1,3}", version):
    raise ValueError("Invalid stable version")
files = ["install.command", "macbuild", "version", "channel", "release.pub",
         "run.py", "releases.py", "import_tools.py", "Probe.icon/icon.json",
         "Probe.icon/Assets/Pane.svg", "Probe.icon/Assets/Drop.svg"]
with tempfile.TemporaryDirectory(dir=dist) as tmp:
    archive = Path(tmp) / "Macbuild.zip"
    with zipfile.ZipFile(archive, "w") as output:
        for name in files:
            entry = zipfile.ZipInfo("Macbuild/" + name)
            entry.create_system = 3
            entry.external_attr = (0o100755 if name in ("macbuild", "install.command") else 0o100644) << 16
            output.writestr(entry, (src / name).read_bytes(), compress_type=zipfile.ZIP_DEFLATED)
    digest = hashlib.sha256(archive.read_bytes()).hexdigest()
    message = f"Macbuild {version}\n{digest}\n".encode()
    signature = subprocess.check_output(["/usr/bin/openssl", "dgst", "-sha256", "-sign", key], input=message)
    sig = Path(tmp) / "signature"
    sig.write_bytes(signature)
    subprocess.run(["/usr/bin/openssl", "dgst", "-sha256", "-verify", src / "release.pub",
                    "-signature", sig], input=message, check=True)
    manifest = dict(version=version, sha256=digest, signature=base64.b64encode(signature).decode("ascii"))
    path = Path(tmp) / "latest.json"
    path.write_text(json.dumps(manifest, indent=2) + "\n")
    script = Path(tmp) / "install.sh"
    script.write_bytes(installer)
    script.chmod(0o755)
    script.replace(dist / script.name)
    archive.replace(dist / archive.name)
    path.replace(dist / path.name)
print(f"Macbuild v{version}  {digest}")
