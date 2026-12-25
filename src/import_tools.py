"""Stage an Apple-signed toolset locally and promote it only after validation."""
from pathlib import Path
import os
import plistlib
import re
import subprocess
import tempfile
import sys
import json

def run(*args, **kwargs):
    subprocess.run(list(map(str, args)), check=True, **kwargs)


def stage_components(src, folder, build):
    dst = folder / ("actool-" + build) / "Contents"

    def copy(path):
        target = dst / path
        if not target.exists() and not target.is_symlink():
            target.parent.mkdir(parents=True, exist_ok=True)
            run("/usr/bin/ditto", src / path, target)

    for name in ["Info.plist", "version.plist", "Developer/Platforms/MacOSX.platform/Info.plist",
                 "Developer/Platforms/MacOSX.platform/version.plist",
                 "Developer/Platforms/MacOSX.platform/PlatformBasicInfo.plist",
                 "Developer/usr/bin/copypng", "Developer/usr/bin/pngcrush"]:
        if (src / name).is_file():
            copy(name)
    sdk = dst / "Developer/Platforms/MacOSX.platform/Developer/SDKs"
    sdk.parent.mkdir(parents=True, exist_ok=True)
    sdk.symlink_to("/Library/Developer/CommandLineTools/SDKs")
    run("/usr/bin/ditto", src / "Applications/Icon Composer.app", folder / "Icon Composer.app")
    (dst / "Applications").mkdir(exist_ok=True)
    (dst / "Applications/Icon Composer.app").symlink_to("../../../Icon Composer.app")
    pending = ["Developer/usr/bin/actool", "Developer/usr/bin/ibtoold", "Developer/usr/bin/ictool",
               "Developer/Library/Xcode/Agents/AssetCatalogAgent-AssetRuntime",
               "PlugIns/IDEInterfaceBuilderCocoaIntegration.framework",
               "PlugIns/IBBuildSupport.ideplugin", "PlugIns/IBCocoaBuildSupport.ideplugin"]
    seen = set()
    for path in pending:
        name = path.split(".framework/")[0] + ".framework" if ".framework/" in path else path
        if name in seen:
            continue
        seen.add(name)
        copy(name)
        if name.endswith(".framework"):
            path = name + "/" + Path(name).stem
        binary = src / path
        if not binary.is_file():
            continue
        output = subprocess.check_output(["/usr/bin/otool", "-L", str(binary)], text=True)
        for line in output.splitlines()[1:]:
            load = line.strip().split(" (compatibility")[0]
            if not load.startswith("@") or "/" not in load:
                continue
            part = load.split("/", 1)[1]
            dirs = ["", "Frameworks", "SharedFrameworks", "PlugIns", "SystemFrameworks",
                    "Developer/Library/Frameworks", "Developer/Toolchains/XcodeDefault.xctoolchain/usr/lib"]
            if "AssetRuntime" in path:
                dirs[:0] = ["Frameworks/AssetRuntime", "SharedFrameworks/AssetRuntime"]
            if load.startswith("@loader_path/"):
                dirs.insert(0, str(binary.resolve().parent.relative_to(src)))
            for base in dirs:
                target = Path(os.path.normpath(src / base / part))
                if target.is_file() and src in target.parents:
                    pending.append(str(target.relative_to(src)))
                    break
    return dst


def probe(dst, tmp):
    out = tmp / "probe"
    out.mkdir()
    dev = dst / "Developer"
    env = dict(os.environ, DEVELOPER_DIR=str(dev), PATH=str(dev / "usr/bin") + ":" + os.environ["PATH"])
    env.pop("SDKROOT", None)
    run(dev / "usr/bin/ibtoold", "--persona", "actool", "--sending-client-environment",
        Path(__file__).parent / "Probe.icon", "--compile", out, "--app-icon", "Probe",
        "--target-device", "mac", "--platform", "macosx", "--minimum-deployment-target", "26.0",
        "--development-region", "en", "--enable-on-demand-resources", "NO",
        "--include-all-app-icons", "--output-partial-info-plist", tmp / "probe.plist",
        "--output-format", "human-readable-text", env=env)
    assets = json.loads(subprocess.check_output(["/usr/bin/assetutil", "--info", str(out / "Assets.car")]))
    appearances = {row.get("Appearance") for row in assets if row.get("Name") == "Probe"
                   and row.get("AssetType") == "IconImageStack" and row.get("LayerCount", 0) >= 3}
    if not {"NSAppearanceNameAqua", "NSAppearanceNameDarkAqua", "ISAppearanceTintable"} <= appearances:
        raise ValueError("The new compiler failed the layered icon test.")


def validate(app, data, release):
    version, build = release.metadata(app)
    if release.ver(version) != release.ver(data["target"]) or (data["build"] and data["build"] != build):
        raise ValueError(f"Expected stable {data['target']} {data['build']}, got {version} {build}.")
    if not data["build"] and (not build[-1].isdigit() or re.search("beta|preview|rc[0-9]*[.]app", app.name, re.I)):
        raise ValueError("This release cannot be confirmed as stable.")
    requirement = ('identifier "com.apple.dt.Xcode" and (anchor apple or anchor apple generic and '
                   '(certificate leaf[field.1.2.840.113635.100.6.1.9] exists or '
                   '(certificate 1[field.1.2.840.113635.100.6.2.6] exists and certificate leaf[subject.OU] = "59GAB85EFG" and certificate leaf[field.1.2.840.113635.100.6.1.13] exists)))')
    run("/usr/bin/codesign", "--verify", "--strict", "-R=" + requirement, app)
    with (app / "Contents/Info.plist").open("rb") as f:
        info = plistlib.load(f)
    if info["CFBundleIdentifier"] != "com.apple.dt.Xcode" or release.ver(info["LSMinimumSystemVersion"]) > release.ver(data["macos"]):
        raise ValueError("Incompatible Xcode application.")
    return build


def install(source, data, release):
    if not Path("/Library/Developer/CommandLineTools/usr/bin/clang").is_file():
        raise ValueError("Standalone import requires Command Line Tools. Run xcode-select --install.")
    root = release.ROOT
    source = source.expanduser().resolve(strict=True)
    if not data.get("target") or data.get("error"):
        raise ValueError("No confirmed compatible release.")
    with tempfile.TemporaryDirectory(dir=root, prefix=".staging-") as stage:
        tmp = Path(stage)
        if source.suffix.lower() == ".xip" and source.is_file():
            print("Expanding Apple’s signed archive in a private staging directory…", flush=True)
            run("/usr/bin/xip", "--expand", source, cwd=tmp)
            apps = list(tmp.glob("*.app"))
            if len(apps) != 1:
                raise ValueError("Expected one Xcode application in the archive.")
            source = apps[0]
        if source.suffix != ".app" or not source.is_dir():
            raise ValueError("Provide a signed Xcode.app or Xcode .xip from Apple.")
        print("Verifying Xcode and preparing a standalone build…", flush=True)
        build = validate(source, data, release)
        versions = root / "versions"
        versions.mkdir(exist_ok=True)
        target = versions / build
        if target.exists():
            raise ValueError(f"Toolset {build} already exists. No files were overwritten.")
        folder = tmp / "tools"
        dst = stage_components(source / "Contents", folder, build)
        probe(dst, tmp)
        archive = folder / "on-demand"
        archive.mkdir()
        image = archive / ("Tools-" + build + ".dmg")
        print("Creating and checking the on-demand disk image…", flush=True)
        run("/usr/bin/hdiutil", "create", "-quiet", "-srcfolder", source, "-fs", "APFS", "-format", "ULFO",
            "-volname", "Developer Tools " + build, "-nospotlight", image)
        run("/usr/bin/hdiutil", "verify", "-quiet", image)
        env = dict(os.environ, MACBUILD_TOOLS=str(folder), MACBUILD_BUILD=build, MACBUILD_NATIVE="")
        run("/usr/bin/python3", "-I", Path(__file__).parent / "run.py", "/bin/bash", "-ec",
            'test "$(xcodebuild -version | tail -1)" = "Build version $MACBUILD_BUILD"', env=env)
        if any((archive / "mounted").glob("*.app")):
            raise ValueError("Staged image is busy. Update stopped.")
        folder.rename(target)
        release.atomic(root / "active", build + "\n")
        print(f"Activated Xcode tools {build}. Existing installations are unchanged.")
