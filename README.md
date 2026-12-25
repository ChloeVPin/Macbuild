<img src="assets/icon.svg" alt="Macbuild" width="64">

# Macbuild

Build macOS apps and compile layered Liquid Glass icons from the terminal, with an existing Xcode installation or a toolchain imported from Apple's signed download.

## Install

[Download Macbuild for macOS](https://github.com/ChloeVPin/Macbuild/releases/latest/download/Macbuild.zip), unzip it, and run `install.command` in the Macbuild folder. The shell installer is not Apple-notarized. If macOS prompts you to install Command Line Tools, finish that step and run `macbuild setup`.

Macbuild checks GitHub on use once a day and installs signed releases automatically. Set `MACBUILD_NO_AUTO_UPDATE=1` to check without installing. Apple toolchain updates stay manual through `macbuild update`.

## Usage

```sh
macbuild --version
```

```
Macbuild 0.3.0
```

[Releases](https://github.com/ChloeVPin/Macbuild/releases) · [Apple downloads](https://developer.apple.com/xcode/resources/) · [Xcode compatibility](https://developer.apple.com/support/xcode/)
