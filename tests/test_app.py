"""The desktop app's Python side and its page (no window is opened in tests)."""
import re

import pytest

from bastion.app.api import MAX_CHARS, Api, _segments
from bastion.app.main import build_html
from bastion.engine import default_engine

SAMPLE = ("During yesterday's sync at 450 Lexington Ave, New York, Rahul Sharma and Emily Carter "
          "confirmed that Acme Global Corp signed the contract for Project Chronos.")


@pytest.fixture(scope="module")
def api():
    a = Api()
    a.start_loading()
    a.redact("warm up")
    return a


def test_redact_returns_segments_that_rebuild_the_input(api):
    r = api.redact(SAMPLE, 7)
    assert r["request_id"] == 7
    rebuilt = "".join(seg.get("t", seg.get("orig", "")) for seg in r["segments"])
    assert rebuilt == SAMPLE
    redacted = "".join(seg["t"] if "t" in seg else f"[{seg['label']}]" for seg in r["segments"])
    assert redacted == r["redacted"]
    assert r["counts"]["NAME"] == 2 and r["words"] == len(SAMPLE.split())
    assert set(r["timings_ms"]) >= {"patterns", "judge", "apply"}


def test_every_chip_explains_itself(api):
    chips = [s for s in api.redact(SAMPLE)["segments"] if "label" in s]
    assert chips and all(c["reason"] and 0 < c["confidence"] <= 1 and c["source"] for c in chips)


def test_emoji_and_non_latin_text_do_not_shift_labels(api):
    text = "🎉 Thanks Rahul Sharma! नमस्ते from Hyderabad 🙏"
    r = api.redact(text)
    assert "".join(s.get("t", s.get("orig", "")) for s in r["segments"]) == text
    found = [s["orig"] for s in r["segments"] if "label" in s]
    assert "Rahul Sharma" in found and "Hyderabad" in found
    # Known limit (docs, phase 10): the English model may also flag non-Latin words such as
    # the Hindi greeting here. Over-redacting is the safe direction for a privacy tool.


def test_too_long_or_wrong_type_is_refused_politely(api):
    assert "too long" in api.redact("a" * (MAX_CHARS + 1))["error"]
    assert api.redact(None)["error"]  # type: ignore[arg-type]


def test_status_reports_ready_and_guard(api):
    s = api.status()
    assert s["ready"] and s["detectors"] and s["limit_ms"] == 1000.0
    assert set(s) >= {"version", "guard_armed", "guard_blocked", "lists", "ready_ms"}


def test_segments_helper_with_adjacent_spans():
    eng = default_engine()
    text = "Rahul Sharma, Hyderabad"
    segs = _segments(text, eng.run(text).spans)
    assert [s.get("label") for s in segs] == ["NAME", None, "ADDRESS"]


# ------------------------------------------------------------------ the page itself

HTML = build_html()


def test_page_has_strict_content_security_policy():
    csp = re.search(r'http-equiv="Content-Security-Policy"\s+content="([^"]+)"', HTML).group(1)
    for rule in ("default-src 'none'", "connect-src 'none'", "form-action 'none'", "frame-src 'none'",
                 "base-uri 'none'", "img-src data:"):
        assert rule in csp


def test_page_loads_nothing_from_outside():
    """No external scripts, styles, fonts or images: the page is one self-contained file."""
    assert not re.search(r'(src|href)\s*=\s*["\']?(https?:)?//', HTML)
    assert "@import" not in HTML and "url(http" not in HTML
    assert "/*__APP_" not in HTML and "__VERSION__" not in HTML


def test_page_never_inserts_text_as_html():
    """Pasted text must never be able to run as code."""
    js = HTML[HTML.index("<script>"):]
    assert "innerHTML" not in js and "outerHTML" not in js and "insertAdjacentHTML" not in js
    assert "eval(" not in js and "new Function" not in js


def test_hidden_always_wins_in_css():
    """A hidden panel with display:grid would cover the window and block every click."""
    assert "[hidden] { display: none !important; }" in HTML


def test_credit_line_is_shown():
    assert "Developed by <strong>Uma Shanker</strong>" in HTML
