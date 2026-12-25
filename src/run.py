#!/usr/bin/python3
"""Run a child with the archived developer directory mounted only for its lifetime."""
import fcntl
import os
from pathlib import Path
import plistlib
import subprocess
import sys

root = Path(os.environ["MACBUILD_TOOLS"]) / "on-demand"
image = root / ("Tools-" + os.environ["MACBUILD_BUILD"] + ".dmg")
native = os.environ.get("MACBUILD_NATIVE")
volume = root / "mounted"



def mounted():
    info = subprocess.check_output(["/usr/bin/hdiutil", "info", "-plist"])
    for item in plistlib.loads(info)["images"]:
        if item.get("image-path") == str(image):
            if any(entry.get("mount-point") == str(volume) for entry in item["system-entities"]):
                return True
    if volume.is_symlink() or (volume.exists() and (not volume.is_dir() or any(volume.iterdir()))):
        sys.exit(f"macbuild: mount path occupied by another volume or directory: {volume}")
    return False


def eject():
    if not mounted():
        return True
    return subprocess.run(["/usr/bin/hdiutil", "detach", "-quiet", str(volume)]).returncode == 0


def main(args):
    if not args:
        sys.exit("Usage: macbuild full COMMAND [ARGS...]")
    if native:
        if args == ["--eject"]:
            return 0
        dev = Path(native) / "Contents/Developer"
        env = dict(os.environ, DEVELOPER_DIR=str(dev))
        env.pop("SDKROOT", None)
        env["PATH"] = str(dev / "usr/bin") + ":" + str(dev / "Toolchains/XcodeDefault.xctoolchain/usr/bin") + ":" + env["PATH"]
        os.execvpe(args[0], args, env)
    if not image.is_file():
        sys.exit("macbuild: no full toolchain. Run macbuild update.")
    with (root / "session.lock").open("a") as lock:
        try:
            fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            sys.exit("macbuild: a full toolchain session is active. Use the existing shell or wait for it to finish.")
        if args == ["--eject"]:
            return 0 if eject() else 1
        if not mounted():
            subprocess.run(["/usr/bin/hdiutil", "attach", "-readonly", "-nobrowse",
                            "-quiet", "-mountpoint", str(volume), str(image)], check=True)
        try:
            apps = list(volume.glob("*.app"))
            if not mounted() or len(apps) != 1 or apps[0].is_symlink():
                sys.exit("macbuild: expected one application in the developer volume")
            developer = apps[0] / "Contents/Developer"
            if not (developer / "usr/bin/xcodebuild").is_file():
                sys.exit("macbuild: the developer volume did not mount as expected")
            env = os.environ.copy()
            env["DEVELOPER_DIR"] = str(developer)
            for key in ("SDKROOT", "TOOLCHAINS"):
                env.pop(key, None)
            # Keep third-party build tools on PATH and resolve Apple's tools from this volume.
            env["PATH"] = ":".join([str(developer / "usr/bin"),
                str(developer / "Toolchains/XcodeDefault.xctoolchain/usr/bin"),
                env["PATH"].removeprefix("/Library/Developer/CommandLineTools/usr/bin:")])
            try:
                return subprocess.call(args, env=env)
            except FileNotFoundError as error:
                sys.exit(f"macbuild: command not found: {error.filename}")
            except KeyboardInterrupt:
                return 130
        finally:
            if not eject():
                print("macbuild: the volume is busy. Run macbuild eject when the tool exits.", file=sys.stderr)


if __name__ == "__main__":
    try:
        sys.exit(main(sys.argv[1:]))
    except subprocess.CalledProcessError as error:
        sys.exit(f"macbuild: {error.cmd[1]} failed ({error.returncode})")
