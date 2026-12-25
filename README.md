<img src="assets/icon.svg" alt="Macbuild" width="64">

# Macbuild

Build macOS apps and compile layered Liquid Glass icons from the terminal, with an existing Xcode installation or a toolchain imported from Apple's signed download.

## Install

```sh
curl -fsSL https://github.com/ChloeVPin/Macbuild/releases/latest/download/install.sh | /bin/bash
```

Keep Terminal open. Macbuild reuses existing tools or waits while you approve Apple's Command Line Tools installer. If prompted, sign in with Apple and save the multi-gigabyte Xcode archive in Downloads. Macbuild imports it locally and tests a native build and layered icon.

If needed, the installer adds `~/.local/bin` to your zsh or Bash profile. Open a new terminal to use `macbuild` by name. Macbuild installs signed releases daily on use. Apple toolchain updates stay manual through `macbuild update`.

## Usage

```sh
macbuild --version
```

```
Macbuild 0.4.1
```

[Installer source](install.sh) · [Releases](https://github.com/ChloeVPin/Macbuild/releases) · [Apple downloads](https://developer.apple.com/xcode/resources/) · [Xcode compatibility](https://developer.apple.com/support/xcode/)
