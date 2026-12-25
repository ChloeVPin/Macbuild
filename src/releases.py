"""Apple release discovery and local compatibility, using only the macOS toolchain."""
import base64
import io
import zipfile
import datetime
import hashlib
import html
import json
import os
from pathlib import Path
import platform
import plistlib
import re
import subprocess
import sys
import tempfile
import time
import xml.etree.ElementTree as ET

HERE = Path(__file__).resolve().parent
CLI_VERSION = (HERE / "version").read_text().strip()
CHANNEL = (HERE / "channel").read_text().strip()
ROOT = Path.home() / ".local/share/macbuild"
STATE = ROOT / "releases.json"
RSS = "https://developer.apple.com/news/releases/rss/releases.rss"
SUPPORT = "https://developer.apple.com/support/xcode/"
STORE = "https://itunes.apple.com/lookup?id=497799835&country=us"
DOWNLOAD = "https://developer.apple.com/download/all/?q=Xcode"
VERSION = r"[0-9]{1,3}(?:\.[0-9]{1,3}){0,2}"
BUILD = r"[0-9]+[A-Z][0-9]+[a-z]?"


def ver(value):
    if not re.fullmatch(VERSION, value):
        raise ValueError("invalid version")
    parts = tuple(map(int, value.split(".")))
    return parts + (0,) * (3 - len(parts))


def fetch(url, binary=False):
    result = subprocess.run(["/usr/bin/curl", "-q", "-fsSL", "--proto", "=https",
                             "--proto-redir", "=https", "--connect-timeout", "5",
                             "--max-time", "12", "--max-filesize", "4000000", url],
                            capture_output=True, check=True)
    return result.stdout if binary else result.stdout.decode("utf-8")


def cli_release():
    result = {"installed": CLI_VERSION, "status": "unverified"}
    try:
        item = json.loads(fetch(CHANNEL + "/latest/download/latest.json"))
        version, digest = item["version"], item["sha256"]
        if not re.fullmatch(r"[0-9]{1,3}\.[0-9]{1,3}\.[0-9]{1,3}", version):
            raise ValueError("Invalid stable version")
        if not re.fullmatch("[a-f0-9]{64}", digest):
            raise ValueError("Invalid archive hash")
        with tempfile.NamedTemporaryFile() as signature:
            signature.write(base64.b64decode(item["signature"], validate=True))
            signature.flush()
            subprocess.run(["/usr/bin/openssl", "dgst", "-sha256", "-verify", HERE / "release.pub",
                            "-signature", signature.name], input=f"Macbuild {version}\n{digest}\n".encode(),
                           capture_output=True, check=True)
        result.update(status="available" if ver(version) > ver(CLI_VERSION) else "current",
                      latest=version, sha256=digest, url=f"{CHANNEL}/download/v{version}/Macbuild.zip")
    except (KeyError, TypeError, ValueError, OSError, subprocess.SubprocessError):
        pass
    return result


def cli_status(item):
    label = "Macbuild       " + item.get("installed", CLI_VERSION)
    if item.get("status") == "available":
        return f"{label}   {item['latest']} available. Run macbuild self-update."
    if item.get("status") == "current":
        return label + "   Up to date."
    if item.get("status") == "failed":
        return label + "   Automatic update failed. Run macbuild self-update to retry."
    return label + "   Could not verify the latest Macbuild release."


def activate(item):
    version = item["latest"]
    pointer = ROOT / "cli-current"
    versions = ROOT / "cli-versions"
    if (versions / pointer.read_text().strip()).resolve() != HERE:
        raise ValueError("The active installation changed. Retry with the installed macbuild command.")
    if item["status"] != "available" or ver(version) <= ver(CLI_VERSION):
        raise ValueError("Refusing to downgrade or reinstall.")
    payload = fetch(item["url"], binary=True)
    if hashlib.sha256(payload).hexdigest() != item["sha256"]:
        raise ValueError("The ZIP does not match the signed manifest.")
    required = {"install.command", "macbuild", "version", "channel", "release.pub",
                "run.py", "releases.py", "import_tools.py", "Probe.icon/icon.json",
                "Probe.icon/Assets/Pane.svg", "Probe.icon/Assets/Drop.svg"}
    with tempfile.TemporaryDirectory(dir=versions) as tmp:
        folder = Path(tmp) / "stage"
        with zipfile.ZipFile(io.BytesIO(payload)) as archive:
            entries = archive.infolist()
            if (len(entries) != len(required) or {f.filename for f in entries} != {"Macbuild/" + n for n in required}
                    or sum(f.file_size for f in entries) > 8000000):
                raise ValueError("Unexpected release contents.")
            for entry in entries:
                path = folder / entry.filename[len("Macbuild/"):]
                path.parent.mkdir(parents=True, exist_ok=True)
                path.write_bytes(archive.read(entry))
                if path.suffix == ".py":
                    compile(path.read_bytes(), path.name, "exec")
        if ((folder / "version").read_text().strip() != version
                or (folder / "channel").read_text().strip() != CHANNEL
                or (folder / "release.pub").read_bytes() != (HERE / "release.pub").read_bytes()):
            raise ValueError("Update version or signing identity mismatch.")
        command = folder / "macbuild"
        command.chmod(0o755)
        subprocess.run(["/bin/bash", "-n", command], check=True)
        if subprocess.check_output([command, "--version"], text=True, timeout=10).strip() != "Macbuild " + version:
            raise ValueError("New command failed its version check.")
        name = version + "." + item["sha256"][:16]
        if (versions / pointer.read_text().strip()).resolve() != HERE:
            raise ValueError("Another installation is active.")
        folder.rename(versions / name)
        atomic(pointer, name + "\n")
    item.update(installed=version, status="current", previous=CLI_VERSION)


def self_update():
    item = cli_release()
    if item["status"] == "available":
        activate(item)
        state = read_state()
        state["cli"] = item
        atomic(STATE, json.dumps(state))
    print(cli_status(item))
    return 0 if item["status"] == "current" else 2


def stable_builds(text):
    builds = {}
    for item in ET.fromstring(text).findall("./channel/item"):
        match = re.fullmatch(rf"Xcode ({VERSION}) \(({BUILD})\)", item.findtext("title", "").strip())
        if match:
            builds.setdefault(match[1], match[2])
    return builds


def supported(text):
    result = {}
    for row in re.findall(r"<tr\b[^>]*>(.*?)</tr>", text, re.I | re.S):
        cells = [" ".join(html.unescape(re.sub("<[^>]+>", " ", cell)).split())
                 for cell in re.findall(r"<td\b[^>]*>(.*?)</td>", row, re.I | re.S)]
        if len(cells) < 2:
            continue
        release = re.fullmatch(rf"Xcode ({VERSION})", cells[0])
        if not release or not cells[1].startswith("macOS "):
            continue
        limits = re.findall(r"\b\d+(?:\.\d+){0,2}(?:\.x)?\b", cells[1])
        if not limits or len(limits) > 2:
            continue
        if len(limits) == 1 and "or later" not in cells[1]:
            continue
        result[release[1]] = limits
    return result


def compatible(limits, osver):
    if ver(osver) < ver(limits[0]):
        return False
    if len(limits) == 1:
        return True
    maximum = limits[1]
    if maximum.endswith(".x"):
        prefix = tuple(map(int, maximum[:-2].split(".")))
        return ver(osver)[:len(prefix)] <= prefix
    return ver(osver) <= ver(maximum)


def machine():
    # A translated terminal can report x86_64 on Apple silicon.
    if platform.machine() == "arm64":
        return "arm64"
    arm = subprocess.run(["/usr/sbin/sysctl", "-in", "hw.optional.arm64"], capture_output=True)
    return "arm64" if arm.stdout.strip() == b"1" else "x86_64"


def discover(osver, get=fetch, arch=None):
    arch = arch or machine()
    warnings, builds, table = [], {}, {}
    for url, parser, target in [(RSS, stable_builds, builds), (SUPPORT, supported, table)]:
        try:
            target.update(parser(get(url)))
            if not target:
                raise ValueError()
        except (OSError, ValueError, ET.ParseError, subprocess.SubprocessError):
            warnings.append("Unavailable or unrecognized Apple " + ("release feed" if url == RSS else "compatibility table"))
    try:
        store = json.loads(get(STORE))["results"][0]
        if store["bundleId"] != "com.apple.dt.Xcode":
            raise ValueError()
        current, minimum = store["version"], store["minimumOsVersion"]
        ver(current)
        ver(minimum)
        current = next((v for v in builds if ver(v) == ver(current)), current)
        table.setdefault(current, [minimum])
        builds.setdefault(current, "")
    except (OSError, ValueError, KeyError, TypeError, IndexError, subprocess.SubprocessError):
        warnings.append("App Store lookup unavailable")
    if not builds or not table:
        raise ValueError("Could not confirm stable releases and macOS requirements with Apple.")
    latest = max(builds, key=ver)
    table = {next((v for v in builds if ver(v) == ver(key)), key): limits for key, limits in table.items()}
    if latest not in table:
        warnings.append(f"Apple has announced {latest} but its macOS requirements are unconfirmed.")
    # Apple's release feed has a rolling history. Older compatible rows can lack a build number.
    choices = [v for v, limits in table.items() if compatible(limits, osver) and ver(v) <= ver(latest)]
    if arch == "x86_64":
        choices = [v for v in choices if ver(v) < (27, 0, 0)]
    target = max(choices, key=ver) if choices else None
    return dict(latest=latest, arch=arch, target=target, build=builds.get(target, ""),
                minimum=table.get(latest, [None])[0], macos=osver, warnings=warnings)


def metadata(app):
    with (app / "Contents/version.plist").open("rb") as f:
        info = plistlib.load(f)
    version, build = info["CFBundleShortVersionString"], info["ProductBuildVersion"]
    ver(version)
    if not re.fullmatch(BUILD, build):
        raise ValueError("Invalid Xcode build")
    return version, build


def atomic(path, content):
    path.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.NamedTemporaryFile("w", dir=path.parent, delete=False) as f:
        f.write(content)
    os.replace(f.name, path)


def read_state():
    try:
        data = json.loads(STATE.read_text())
        if isinstance(data, dict) and data.get("macos") == platform.mac_ver()[0]:
            return data
    except (ValueError, OSError):
        pass
    return {}


def clt_version():
    try:
        receipt = subprocess.check_output(["/usr/sbin/pkgutil", "--pkg-info-plist",
                                          "com.apple.pkg.CLTools_Executables"], stderr=subprocess.DEVNULL)
        return plistlib.loads(receipt)["pkg-version"]
    except (KeyError, OSError, plistlib.InvalidFileException, subprocess.SubprocessError):
        return None


def clt_updates():
    env = dict(os.environ, LANG="C", LC_ALL="C")
    try:
        proc = subprocess.run(["/usr/sbin/softwareupdate", "--list"], env=env,
                              capture_output=True, text=True, timeout=120, check=True)
        text = proc.stdout + proc.stderr
        if "No new software available" in text or "Label:" in text:
            return [m.strip() for m in re.findall(r"Label:\s*(Command Line Tools[^\n]+)", text, re.I)]
    except (OSError, subprocess.SubprocessError):
        pass
    return None


def refresh(scan=False, auto=False):
    previous = read_state()
    osver = platform.mac_ver()[0]
    try:
        info = discover(osver)
        info["checked"] = int(time.time())
    except ValueError as e:
        info = {**previous, "macos": osver, "error": str(e)}
    info["cli"] = cli_release() if scan else previous.get("cli", {})
    item = info["cli"]
    if auto and item.get("status") == "available" and os.environ.get("MACBUILD_NO_AUTO_UPDATE") != "1":
        try:
            activate(item)
        except (ValueError, OSError, SyntaxError, subprocess.SubprocessError, zipfile.BadZipFile):
            item["status"] = "failed"
    info["clt_version"] = clt_version()
    info["clt"] = previous.get("clt")
    info["clt_checked"] = previous.get("clt_checked", 0)
    if scan:
        info["clt"] = clt_updates()
        info["clt_checked"] = int(time.time())
    info["attempt"] = int(time.time())
    atomic(STATE, json.dumps(info))
    return info


def local():
    path = Path(os.environ["MACBUILD_ASSET_APP"])
    try:
        if not (path / "Contents/Developer/usr/bin/ibtoold").is_file():
            raise ValueError()
        version, build = metadata(path)
        return {"version": version, "build": build, "path": str(path)}
    except (ValueError, KeyError, OSError, plistlib.InvalidFileException):
        return None


def decision(data, active):
    if data.get("error") or not data.get("checked"):
        return "unverified"
    if not 0 <= time.time() - data["checked"] <= 86400:
        return "stale"
    target = data.get("target")
    if not target:
        if data.get("warnings"):
            return "unverified"
        return "incompatible"
    if data.get("latest") != target and not data.get("minimum"):
        return "unverified"
    if not active:
        return "missing"
    if ver(active["version"]) > ver(target):
        return "ahead"
    if ver(active["version"]) < ver(target):
        return "available"
    if not data["build"]:
        return "version-match"
    if active["build"] != data["build"]:
        return "available"
    return "current"


def date(epoch):
    return datetime.datetime.fromtimestamp(epoch).astimezone().strftime("%Y-%m-%d %H:%M %Z") if epoch else "never"


def describe(data, active):
    state = decision(data, active)
    target = data.get("target")
    if data.get("cli"):
        print(cli_status(data["cli"]))
    print("Active tools   " + (f"{active['version']} ({active['build']})   {active['path']}" if active else "No Xcode toolset"))
    print("Apple checked  " + date(data.get("checked")))
    if data.get("latest"):
        print("Latest stable  " + data["latest"])
        print(f"macOS {data['macos']}   " + (f"{target} {data.get('build', '')}" if target else "No confirmed compatible release"))
        if data.get("arch") == "x86_64" and ver(data["latest"]) >= (27, 0, 0):
            print("Xcode 27 and newer require Apple silicon. Choose a Universal archive on Intel.")
        if data.get("minimum") and ver(data["macos"]) < ver(data["minimum"]):
            print(f"Xcode {data['latest']} requires macOS {data['minimum']} or later.")
    actions = {
        "current": "Current stable version and build.",
        "available": "Update available. Run macbuild update.",
        "missing": "Run macbuild update to get Apple’s tools.",
        "ahead": "Installed version is ahead of the confirmed stable release. No downgrade.",
        "unverified": "Update status unknown. Last known results may be stale.",
        "stale": "Last check is stale. Run macbuild updates.",
        "version-match": "Version matches. Apple’s feed lacks a build number for verification.",
        "incompatible": "No compatible stable release confirmed. Check " + SUPPORT,
    }
    print(actions[state])
    for text in data.get("warnings", []):
        print(text)
    if data.get("error"):
        print(data["error"])
    print("Command Line Tools  " + (data.get("clt_version") or "No installation receipt"))
    if data.get("clt_checked"):
        offers = data["clt"]
        print("Software Update  " + date(data["clt_checked"]))
        print("CLT scan unavailable" if offers is None else
              ("Install from System Settings → Software Update: " + ", ".join(offers) if offers else "No Command Line Tools update offered."))


def notice():
    if os.environ.get("MACBUILD_NO_UPDATE_CHECK") == "1":
        return
    data = read_state()
    item = data.get("cli", {})
    if item.get("installed") == CLI_VERSION and item.get("status") in ("available", "unverified", "failed"):
        print(cli_status(item), file=sys.stderr)
    state = decision(data, local())
    if state in ("missing", "available"):
        print(f"macbuild: Xcode {data['target']} {data['build']} is available. Run macbuild update.", file=sys.stderr)
    elif state in ("stale", "unverified") and data:
        hint = ""
        if data.get("target") and decision(dict(data, error=None, checked=time.time()), local()) in ("available", "missing"):
            hint = f" Last check found Xcode {data['target']}."
        print(f"macbuild: latest release unverified.{hint} Run macbuild updates for details.", file=sys.stderr)
    if data.get("clt"):
        print("macbuild: Command Line Tools update offered in System Settings. Recheck with macbuild updates.", file=sys.stderr)
    elapsed = time.time() - data.get("attempt", 0)
    retry = state == "unverified" or data.get("clt") is None or item.get("status") in ("unverified", "failed")
    if elapsed < 0 or elapsed >= (3600 if retry else 86400):
        subprocess.Popen([sys.executable, "-I", __file__, "_daily"], start_new_session=True,
                         cwd=ROOT, stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)


def archives(data):
    folder = Path.home() / "Downloads"
    suffixes = ["", "_Universal"]
    if data.get("arch") == "arm64":
        suffixes.insert(1, "_Apple_silicon")
    return [folder / f"Xcode_{data['target']}{suffix}.xip" for suffix in suffixes]


def download_url(data):
    version = data["target"]
    if ver(version) < (26, 0, 0):
        return DOWNLOAD + "%20" + version
    suffix = ""
    if ver(version) < (27, 0, 0):
        suffix = "_Apple_silicon" if data["arch"] == "arm64" else "_Universal"
    return ("https://developer.apple.com/services-account/download?path=/Developer_Tools/"
            f"Xcode_{version}/Xcode_{version}{suffix}.xip")


def update(data, args, setup=False):
    source = Path(args[0]).expanduser() if args else None
    active = local()
    state = decision(data, active)
    if setup and active and ver(active["version"]) < (26, 0, 0):
        print("Layered icons require Xcode 26 or later. Update Xcode with macbuild update.")
        return 2
    if setup and active:
        describe(data, active)
        return 0
    if setup and data.get("target") and ver(data["target"]) < (26, 0, 0):
        print("No compatible Xcode 26 or newer for layered icons. Check " + SUPPORT)
        return 2
    if not setup:
        describe(data, active)
    if state in ("stale", "unverified", "incompatible", "ahead"):
        if setup:
            describe(data, active)
        return 2
    if not source and state in ("current", "version-match"):
        return 0
    target = data["target"]
    if not source:
        candidates = [Path("/Applications/Xcode.app"), Path.home() / "Applications/Xcode.app"] + archives(data)
        for path in candidates:
            if path.suffix == ".xip" and path.is_file() and not path.is_symlink():
                source = path
                break
            if path.is_dir():
                try:
                    version, build = metadata(path)
                except (ValueError, OSError, KeyError):
                    continue
                if ver(version) == ver(target) and (not data["build"] or build == data["build"]):
                    source = path
                    break
    if not source:
        if os.environ.get("MACBUILD_NATIVE") and (Path(os.environ["MACBUILD_NATIVE"]) / "Contents/_MASReceipt/receipt").is_file() and target == data.get("latest"):
            url = "https://apps.apple.com/app/id497799835"
            print("Update your installed Xcode in the App Store. Macbuild picks it up automatically.")
            print(url)
            if sys.stdout.isatty():
                subprocess.run(["/usr/bin/open", url], check=True)
            return 2
        url = download_url(data)
        print(f"Opening Apple's Xcode {target} download for the full toolchain and layered icons.")
        print("Sign in with Apple if prompted. Save the .xip in Downloads. This is a multi-gigabyte download.")
        print("If the download does not start, use " + DOWNLOAD + "%20" + target)
        if not (sys.stdout.isatty() and sys.stdin.isatty()):
            print("No interactive terminal. Save the archive in Downloads and run macbuild setup to resume.")
            return 2
        subprocess.run(["/usr/bin/open", url], check=True)
        print(f"Waiting for Xcode {target} in Downloads. Ctrl-C stops waiting.")
        deadline = time.monotonic() + 3600
        sizes = {}
        while not source and time.monotonic() < deadline:
            time.sleep(3)
            for path in archives(data):
                if path.is_symlink() or not path.is_file():
                    continue
                current = path.stat().st_size
                if current and current == sizes.get(path):
                    source = path
                    break
                sizes[path] = current
        if not source:
            print("Timed out. Run macbuild update with the downloaded .xip path.")
            return 2
    sys.path.insert(0, str(Path(__file__).resolve().parent))
    from import_tools import install
    install(source, data, sys.modules[__name__])
    return 0


def main(args):
    import fcntl
    ROOT.mkdir(parents=True, exist_ok=True)
    action, *opts = args
    if action == "status":
        data = read_state()
        if data and decision(data, local()) not in ("stale", "unverified"):
            describe(data, local())
            return 0
        if os.environ.get("MACBUILD_NO_UPDATE_CHECK") == "1":
            describe(data, local())
            return 0
        action = "check-on-use"
    if action == "_notice":
        notice()
        return 0
    with (ROOT / "update.lock").open("a") as lock:
        try:
            fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            if action == "_daily":
                return 0
            sys.exit("An update check is already running. Try again shortly.")
        if action == "_daily":
            delta = time.time() - read_state().get("attempt", 0)
            if delta < 0 or delta >= 3600:
                refresh(scan=True, auto=True)
            return 0
        if action == "self-update":
            return self_update()
        if action == "updates" and opts not in ([], ["--json"]):
            sys.exit("Usage: macbuild updates [--json]")
        if action == "update" and len(opts) > 1:
            sys.exit("Usage: macbuild update [Xcode.app | Xcode.xip]")
        data = refresh(scan=action != "download", auto=action == "check-on-use")
        if action == "download":
            describe(data, local())
            if decision(data, local()) in ("unverified", "stale", "incompatible"):
                return 2
            url = DOWNLOAD + "%20" + data["target"]
            print(url)
            subprocess.run(["/usr/bin/open", url], check=True)
            return 0
        if action in ("setup", "update"):
            return update(data, opts, setup=action == "setup")
        active = local()
        if opts == ["--json"]:
            print(json.dumps(dict(data, active=active, status=decision(data, active)), indent=2))
        else:
            describe(data, active)
        return 2 if decision(data, active) == "unverified" else 0


if __name__ == "__main__":
    try:
        sys.exit(main(sys.argv[1:]))
    except KeyboardInterrupt:
        sys.exit(130)
    except (ValueError, KeyError, OSError, SyntaxError, zipfile.BadZipFile, subprocess.SubprocessError, plistlib.InvalidFileException) as err:
        sys.exit(f"macbuild: {err}")
