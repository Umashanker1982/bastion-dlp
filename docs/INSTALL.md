# Installing the Bastion app

Bastion is a desktop app for Windows, macOS and Linux. Everything it needs, including the
language model and the word lists, is inside the download. It never goes online, so no
account, licence key or internet connection is needed after downloading.

## Download

Open the [Releases page](https://github.com/Umashanker1982/bastion-dlp/releases/latest) and
download the file for your computer:

| Computer | File | Size |
|---|---|---|
| Windows 10 or 11 (64-bit) | `Bastion-<version>-windows-x64.zip` | 200 to 300 MB |
| Mac with Apple silicon (M1 or later), macOS 11 or later | `Bastion-<version>-macos-arm64.zip` | 200 to 300 MB |
| Linux (64-bit, Ubuntu 22.04 or similar and newer) | `Bastion-<version>-linux-x64.tar.gz` | about 300 MB |

Each file has a `.sha256` file next to it, to check that the download is complete and unchanged.

## Windows

1. Right-click the zip → **Extract All…** → choose a folder, for example `Documents\Bastion`.
2. Open the `Bastion` folder and double-click **Bastion.exe**.
3. The first time, Windows may show **"Windows protected your PC"**, because the app isn't
   signed with a paid code-signing certificate. Click **More info → Run anyway**.

To check the download (PowerShell): `Get-FileHash .\Bastion-<version>-windows-x64.zip` and
compare with the `.sha256` file.

The app window uses Microsoft Edge WebView2, which is part of Windows 10 and 11.

## macOS

1. Double-click the zip. **Bastion.app** appears; drag it to **Applications**.
2. The first time, macOS says the app "cannot be opened because Apple cannot check it",
   because it isn't notarised by Apple. Open **System Settings → Privacy & Security**, scroll
   down and click **Open Anyway** next to Bastion. (On older macOS: right-click the app → **Open**.)

To check the download: `shasum -a 256 Bastion-<version>-macos-arm64.zip`.

## Linux

```bash
tar -xzf Bastion-<version>-linux-x64.tar.gz
./Bastion/Bastion
```

The window uses Qt, which is included. If the app says the Qt "xcb" platform plugin could not
be loaded, install one small system library: `sudo apt install libxcb-cursor0` (Debian, Ubuntu)
or `sudo dnf install xcb-util-cursor` (Fedora).

Vault Lock asks for your account password through polkit (`pkexec`), which desktop Linux
systems include.

## Check that it works

The app checks itself from the command line, without opening a window:

```bash
Bastion --self-test report.txt      # Windows: .\Bastion\Bastion.exe --self-test report.txt
```

`report.txt` then shows that the Offline Guard blocks the network, the brief's sample is
redacted exactly, a Word file is redacted, and Vault Lock is available. The same self-test runs
on every build before it is published.

## Where Bastion keeps its files

Settings, history (redacted text only) and logs stay on your computer, in your user folder:

| System | Folder |
|---|---|
| Windows | `%LOCALAPPDATA%\Bastion` |
| macOS | `~/Library/Application Support/Bastion` |
| Linux | `~/.local/share/bastion` |

To uninstall, delete the app folder (or `Bastion.app`) and, if you like, the folder above.

## Building the app yourself

```bash
uv sync --group package
uv run python scripts/build_app.py      # builds, self-tests and archives into dist/
```

A build makes the app for the system it runs on. The
[Release workflow](../.github/workflows/release.yml) builds all three on GitHub's Windows, macOS
and Linux machines when a version tag is pushed:

```bash
git tag v1.0.0
git push origin v1.0.0
```
