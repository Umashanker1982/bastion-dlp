"""Entry point of the downloadable Bastion app (built by scripts/build_app.py).

    Bastion                       open the desktop app
    Bastion --self-test [FILE]    check the bundled app works, without opening a window:
                                  arm the Offline Guard, prove it blocks the network, redact the
                                  brief's sample and compare it with the expected output.
                                  Exit code 0 = all good. FILE (optional) receives a short report,
                                  because a windowed app on Windows has no console to print to.
"""
from __future__ import annotations

import sys
import time

EXPECTED = (
    "During yesterday's sync at [ADDRESS], [NAME] and [NAME] confirmed that [CLIENT_NAME] signed "
    "the contract for [COMPANY_INFO]. The engineering team in [ADDRESS] will migrate the "
    "[COMPANY_INFO] database before handing over access to [NAME]."
)


def self_test(report_path: str | None) -> int:
    from bastion import __version__, guard

    lines = [f"Bastion {__version__} self-test ({sys.platform})"]
    ok = True
    try:
        guard.arm(guard.default_log_path())
        checks = guard.self_test()
        blocked = all(c.blocked for c in checks)
        lines.append(f"Offline Guard: {'all network attempts blocked' if blocked else 'NOT BLOCKED'}")
        ok &= blocked

        t = time.perf_counter()
        from bastion.cli import SAMPLE
        from bastion.engine import default_engine

        engine = default_engine()
        lines.append(f"Ready in {time.perf_counter() - t:.1f} s; model: {engine.detector_names}")
        out = engine.run(SAMPLE).text
        match = out == EXPECTED
        lines.append(f"Brief sample: {'exact match' if match else 'MISMATCH: ' + out}")
        ok &= match

        import io

        import docx

        from bastion.documents import read_document, redact_docx

        d = docx.Document()  # needs python-docx's bundled template
        d.add_paragraph("Rahul Sharma moved to Hyderabad.")
        buf = io.BytesIO()
        d.save(buf)
        data, _ = redact_docx(buf.getvalue(), engine)
        word_ok = "Rahul" not in read_document("x.docx", data).text
        lines.append(f"Word file: {'redacted' if word_ok else 'NOT REDACTED'}")
        ok &= word_ok

        import importlib

        toolkit = {"win32": "webview.platforms.winforms", "darwin": "webview.platforms.cocoa"}.get(
            sys.platform, "webview.platforms.qt")
        importlib.import_module(toolkit)  # the window's code and native libraries are bundled
        lines.append(f"Window toolkit: {toolkit.rsplit('.', 1)[1]} loads")

        from bastion import vault

        v = vault.availability()  # this computer may have no PIN; the support code must be bundled
        bundled = "not installed" not in v.detail
        lines.append(f"Vault Lock ({v.method}): {'available' if v.available else v.detail}")
        ok &= bundled
    except Exception as exc:  # report, never crash silently
        import traceback

        lines.append("ERROR: " + "".join(traceback.format_exception(exc)))
        ok = False
    lines.append("RESULT: " + ("PASS" if ok else "FAIL"))
    text = "\n".join(lines) + "\n"
    if report_path:
        with open(report_path, "w", encoding="utf-8") as f:
            f.write(text)
    elif sys.stdout:
        print(text, end="")
    return 0 if ok else 1


def main() -> int:
    args = sys.argv[1:]
    if args and args[0] == "--self-test":
        return self_test(args[1] if len(args) > 1 else None)
    if sys.platform.startswith("linux"):
        import os

        os.environ.setdefault("PYWEBVIEW_GUI", "qt")  # the bundle ships Qt, not GTK
    from bastion.app.main import main as app_main

    return app_main(args)


if __name__ == "__main__":
    sys.exit(main())
