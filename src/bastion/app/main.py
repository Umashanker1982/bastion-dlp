"""Start the Bastion desktop app.

    uv run bastion-app          (or: uv run bastion --app)

Order matters:
1. Arm the Offline Guard before anything else loads.
2. Start loading the lists and the language model in the background.
3. Open the window straight away (it shows "Loading model" until ready).

The page is built from web/ (index.html + app.css + app.js) into ONE HTML string and
given to the window directly, so no web server runs and nothing is fetched. Its
Content-Security-Policy forbids every network request from the page itself, which
covers the window's browser engine (a separate process the Python guard cannot see).
"""
from __future__ import annotations

import sys
from importlib import resources

from bastion import __version__, guard

WEB = resources.files("bastion.app") / "web"


def build_html() -> str:
    page = (WEB / "index.html").read_text(encoding="utf-8")
    css = (WEB / "app.css").read_text(encoding="utf-8")
    js = (WEB / "app.js").read_text(encoding="utf-8")
    return (page.replace("/*__APP_CSS__*/", css)
                .replace("/*__APP_JS__*/", js)
                .replace("__VERSION__", __version__))


def main(argv: list[str] | None = None) -> int:
    guard.arm(guard.default_log_path())

    try:
        import webview
    except ImportError:
        print("The desktop app needs pywebview: run `uv sync`.", file=sys.stderr)
        return 1

    from bastion.app.api import Api

    api = Api()
    api.start_loading()
    api._window = webview.create_window(
        f"Bastion {__version__}",
        html=build_html(),
        js_api=api,
        width=1280,
        height=820,
        min_size=(920, 620),
        background_color="#F5F5F7",
        text_select=True,
    )
    debug = bool(argv and "--debug" in argv) or "--debug" in sys.argv
    webview.start(private_mode=True, debug=debug, http_server=False)
    return 0


if __name__ == "__main__":
    sys.exit(main())
