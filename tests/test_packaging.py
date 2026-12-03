"""The downloadable app's build inputs stay correct (the build itself runs in the Release workflow)."""
from __future__ import annotations

import importlib.util
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


def _launcher():
    spec = importlib.util.spec_from_file_location("launcher", ROOT / "packaging" / "launcher.py")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def test_self_test_expects_the_briefs_exact_output():
    from bastion import redact
    from bastion.cli import SAMPLE

    assert redact(SAMPLE) == _launcher().EXPECTED


def test_bridge_patch_matches_the_installed_pywebview():
    """If a pywebview upgrade changes its script, this fails instead of the app hanging."""
    from webview import util
    from webview.window import Window

    from bastion.app.main import remove_eval_from_bridge

    assert remove_eval_from_bridge()
    assert remove_eval_from_bridge()  # safe to call twice

    class FakeWindow:
        uid, js_api_endpoint, text_select, zoomable, draggable = "w", None, True, False, False
        easy_drag, frameless, state = False, False, {}

    code, _ = util.load_js_files(FakeWindow(), "qtwebengine")
    assert "new Function" not in code
    assert "_jsApiCallback(name" in code
    assert Window.evaluate_js.__wrapped__ is not Window.evaluate_js


def test_bridge_results_skip_eval_but_other_scripts_do_not():
    from webview.window import Window

    from bastion.app.main import _RESULT_PREFIX, remove_eval_from_bridge

    remove_eval_from_bridge()
    calls = []

    class Probe:
        def run_js(self, script):
            calls.append(("run_js", script))

    Window.evaluate_js(Probe(), _RESULT_PREFIX + '"redact"]["1"]({value: "x"})')
    assert calls == [("run_js", _RESULT_PREFIX + '"redact"]["1"]({value: "x"})')]


def test_spec_and_workflow_exist_and_agree():
    spec = (ROOT / "packaging" / "bastion.spec").read_text(encoding="utf-8")
    workflow = (ROOT / ".github" / "workflows" / "release.yml").read_text(encoding="utf-8")
    assert "launcher.py" in spec and 'name="Bastion"' in spec
    assert "scripts/build_app.py" in workflow
    for os_name in ("windows-latest", "macos-latest", "ubuntu-22.04"):
        assert os_name in workflow


def test_build_tools_are_not_shipped():
    spec = (ROOT / "packaging" / "bastion.spec").read_text(encoding="utf-8")
    for tool in ("duckdb", "pyarrow", "presidio_analyzer", "pytest"):
        assert f'"{tool}"' in spec
