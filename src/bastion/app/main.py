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


# pywebview uses eval in two places: it builds each Python function's JavaScript stub with
# `new Function(...)`, and it hands results back to the page through `window.evaluate_js`, which
# wraps the script in eval(). Bastion's Content-Security-Policy forbids eval, and some browser
# engines (Qt WebEngine on Linux) enforce that for pywebview's own scripts too, so the app would
# hang at "Loading model". Both are swapped for eval-free equivalents, so the CSP stays strict.
_PYWEBVIEW_STUB = """new Function(
        sanitize_params(params),
        funcBody
      );"""
_EVAL_FREE_STUB = """(function (name) {
        return function () {
          var __id = (Math.random() + '').substring(2);
          var promise = new Promise(function (resolve, reject) {
            window.pywebview._checkValue(name, resolve, reject, __id);
          });
          window.pywebview._jsApiCallback(name, Array.prototype.slice.call(arguments), __id);
          return promise;
        };
      })(funcName);"""


_RESULT_PREFIX = "window.pywebview._returnValuesCallbacks["  # how pywebview returns a result


def remove_eval_from_bridge() -> bool:
    """Patch pywebview's injected script so it needs no eval. Returns True if patched."""
    from webview import util

    original = getattr(util.load_js_files, "__wrapped__", util.load_js_files)
    try:
        sample = open(util.os.path.join(util.get_js_dir(), "api.js"), encoding="utf-8").read()
    except OSError:
        return False
    if _PYWEBVIEW_STUB not in sample:
        return False

    def load_js_files(window, platform):
        code, finish = original(window, platform)
        return code.replace(_PYWEBVIEW_STUB, _EVAL_FREE_STUB), finish

    load_js_files.__wrapped__ = original
    util.load_js_files = load_js_files

    from webview.window import Window

    evaluate = getattr(Window.evaluate_js, "__wrapped__", Window.evaluate_js)

    def evaluate_js(self, script, callback=None):
        if callback is None and script.startswith(_RESULT_PREFIX):
            return self.run_js(script)  # runs the script as-is: no eval() wrapper
        return evaluate(self, script, callback)

    evaluate_js.__wrapped__ = evaluate
    Window.evaluate_js = evaluate_js
    return True


def main(argv: list[str] | None = None) -> int:
    guard.arm(guard.default_log_path())

    try:
        import webview
    except ImportError:
        print("The desktop app needs pywebview: run `uv sync`.", file=sys.stderr)
        return 1

    from bastion.app.api import Api

    remove_eval_from_bridge()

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
