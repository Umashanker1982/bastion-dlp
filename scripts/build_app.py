"""Build the downloadable Bastion app for this operating system.

    uv sync --group package
    uv run python scripts/build_app.py

Steps:
1. PyInstaller bundles Python, Bastion, the word lists and the spaCy model into one folder
   (packaging/bastion.spec). Nothing is downloaded when the app runs.
2. The built app runs its own self-test (packaging/launcher.py --self-test): the Offline Guard
   blocks the network, the brief's sample comes out exactly, a Word file is redacted and the
   Vault Lock support code is present. The build fails if any check fails.
3. The result is archived in dist/ as
       Bastion-<version>-windows-x64.zip    (Bastion\\Bastion.exe)
       Bastion-<version>-macos-arm64.zip    (Bastion.app)
       Bastion-<version>-linux-x64.tar.gz   (Bastion/Bastion)
   with a SHA-256 checksum file next to it.
"""
from __future__ import annotations

import hashlib
import platform
import shutil
import subprocess
import sys
import tarfile
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))
from bastion import __version__  # noqa: E402

DIST = ROOT / "dist"
BUILD = ROOT / "build"


def target_name() -> str:
    system = {"win32": "windows", "darwin": "macos"}.get(sys.platform, "linux")
    machine = platform.machine().lower()
    arch = {"amd64": "x64", "x86_64": "x64", "arm64": "arm64", "aarch64": "arm64"}.get(machine, machine)
    return f"Bastion-{__version__}-{system}-{arch}"


def executable(app_dir: Path) -> Path:
    if sys.platform == "win32":
        return app_dir / "Bastion" / "Bastion.exe"
    if sys.platform == "darwin":
        return app_dir / "Bastion.app" / "Contents" / "MacOS" / "Bastion"
    return app_dir / "Bastion" / "Bastion"


def build(app_dir: Path) -> None:
    shutil.rmtree(app_dir, ignore_errors=True)
    subprocess.run([sys.executable, "-m", "PyInstaller", "--noconfirm", "--clean",
                    "--distpath", str(app_dir), "--workpath", str(BUILD),
                    str(ROOT / "packaging" / "bastion.spec")], check=True)


def self_test(app_dir: Path) -> None:
    exe = executable(app_dir)
    with tempfile.TemporaryDirectory() as home:
        report = Path(home) / "self-test.txt"
        # BASTION_HOME keeps the test's settings and logs out of the build machine's user folder.
        env = {**__import__("os").environ, "BASTION_HOME": home}
        code = subprocess.run([str(exe), "--self-test", str(report)], env=env, timeout=300).returncode
        text = report.read_text(encoding="utf-8") if report.exists() else "(no report written)\n"
    print(text, end="")
    if code != 0:
        sys.exit(f"Self-test of the built app failed (exit code {code}).")


def archive(app_dir: Path, name: str) -> Path:
    if sys.platform == "win32":
        out = Path(shutil.make_archive(str(DIST / name), "zip", app_dir, "Bastion"))
    elif sys.platform == "darwin":
        out = DIST / f"{name}.zip"  # ditto keeps the app bundle's links and permissions
        subprocess.run(["ditto", "-c", "-k", "--keepParent", str(app_dir / "Bastion.app"), str(out)], check=True)
    else:
        out = DIST / f"{name}.tar.gz"
        with tarfile.open(out, "w:gz") as tar:
            tar.add(app_dir / "Bastion", arcname="Bastion")
    digest = hashlib.sha256(out.read_bytes()).hexdigest()
    (DIST / f"{out.name}.sha256").write_text(f"{digest}  {out.name}\n", encoding="utf-8")
    return out


def main() -> int:
    name = target_name()
    app_dir = DIST / "app"
    DIST.mkdir(exist_ok=True)
    build(app_dir)
    self_test(app_dir)
    out = archive(app_dir, name)
    print(f"Built {out.relative_to(ROOT)} ({out.stat().st_size / 1e6:.0f} MB)")
    return 0


if __name__ == "__main__":
    sys.exit(main())
