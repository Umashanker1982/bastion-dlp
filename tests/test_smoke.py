"""Basic checks that hold from phase 1 onwards."""
import pytest

from bastion import __version__, redact
from bastion.redact import redact_detailed


def test_version():
    assert __version__ == "0.12.0"


def test_returns_text_unchanged_when_nothing_sensitive():
    assert redact("The weather is nice today.") == "The weather is nice today."


def test_empty_text():
    assert redact("") == ""


def test_rejects_non_text():
    with pytest.raises(TypeError):
        redact(None)  # type: ignore[arg-type]


def test_reports_time():
    assert redact_detailed("hello").elapsed_ms >= 0
