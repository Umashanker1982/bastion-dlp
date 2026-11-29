"""Vault Lock, settings, feedback, health and support (with a fake operating-system check)."""
import json

import pytest

from bastion import feedback, history, metrics, settings, vault
from bastion.app.api import SUPPORT_EMAIL, Api
from bastion.vault import Availability, Result, Vault


class Clock:
    def __init__(self):
        self.t = 1000.0

    def __call__(self):
        return self.t


# ------------------------------------------------------------------ the vault itself

def test_unlock_lasts_for_the_idle_time_then_locks():
    clock = Clock()
    v = Vault(verifier=lambda reason: Result.VERIFIED, clock=clock)
    assert not v.is_unlocked(5)
    assert v.unlock(5) is Result.VERIFIED and v.is_unlocked(5)
    clock.t += 4 * 60
    v.touch(5)                      # activity keeps it open
    clock.t += 4 * 60
    assert v.is_unlocked(5)
    clock.t += 6 * 60               # idle for longer than 5 minutes
    assert not v.is_unlocked(5)


@pytest.mark.parametrize("outcome", [Result.CANCELLED, Result.FAILED, Result.UNAVAILABLE])
def test_anything_but_verified_keeps_it_locked(outcome):
    v = Vault(verifier=lambda reason: outcome)
    assert v.unlock(5) is outcome and not v.is_unlocked(5)


def test_lock_now_and_never_auto_lock():
    v = Vault(verifier=lambda reason: Result.VERIFIED)
    v.unlock(0)
    assert v.is_unlocked(0)
    v.lock()
    assert not v.is_unlocked(0)


def test_verify_owner_fails_closed_when_the_system_cannot_check(monkeypatch):
    monkeypatch.setattr(vault, "availability", lambda: Availability(False, "Windows PIN", "no PIN"))
    assert vault.verify_owner() is Result.UNAVAILABLE


def test_vault_never_receives_a_pin_or_password():
    """The verifier gets only a reason string; nothing secret flows through Bastion."""
    seen = []
    Vault(verifier=lambda reason: seen.append(reason) or Result.VERIFIED).unlock(5)
    assert seen == [vault.REASON]


# ------------------------------------------------------------------ the app enforces it in Python

@pytest.fixture()
def api(tmp_path, monkeypatch):
    monkeypatch.setenv("BASTION_HOME", str(tmp_path))
    metrics.reset()
    a = Api()
    a._vault_availability = Availability(True, "Windows PIN", "")
    a._vault = Vault(verifier=lambda reason: Result.CANCELLED)
    a.start_loading()
    a.redact("warm up")
    return a


def test_history_is_locked_until_the_owner_is_verified(api):
    history.add("[NAME] met [NAME]", action="copied", source="typed", words=3, found=2, counts={}, elapsed_ms=1)
    assert api.history_list()["locked"] is True
    assert api.history_clear()["locked"] is True and history.entries()       # nothing deleted
    assert api.vault_unlock()["result"] == "cancelled"
    api._vault = Vault(verifier=lambda reason: Result.VERIFIED)
    assert api.vault_unlock()["result"] == "verified"
    assert api.history_list()["entries"][0]["redacted"] == "[NAME] met [NAME]"


@pytest.mark.parametrize("changes", [{"vault_enabled": False}, {"lock_minutes": 0}, {"lock_minutes": 30}])
def test_weakening_the_lock_needs_the_owner(api, changes):
    assert api.settings_set(changes)["locked"] is True
    assert settings.load()["vault_enabled"] is True and settings.load()["lock_minutes"] == 5


def test_making_it_stricter_does_not_need_the_owner(api):
    assert api.settings_set({"lock_minutes": 1})["lock_minutes"] == 1
    assert api.settings_set({"theme": "dark"})["theme"] == "dark"


def test_no_protection_claimed_when_the_system_cannot_verify(api):
    api._vault_availability = Availability(False, "Windows PIN", "Set up a Windows Hello PIN first.")
    api._availability = lambda: api._vault_availability
    status = api.vault_status()
    assert status["protecting"] is False and status["unlocked"] is True and "PIN" in status["detail"]


def test_bad_settings_file_falls_back_to_defaults(tmp_path, monkeypatch):
    monkeypatch.setenv("BASTION_HOME", str(tmp_path))
    settings.path().parent.mkdir(parents=True, exist_ok=True)
    settings.path().write_text('{"lock_minutes": 7, "theme": "neon", "vault_enabled": "yes"')
    assert settings.load() == settings.DEFAULTS


# ------------------------------------------------------------------ feedback

@pytest.mark.parametrize("text,expected", [
    ("Rahul Sharma", "Xx Xx"), ("prod-db-07", "x-x-9"), ("rahul.s@acme.com", "x.x@x.x"),
    ("$145,000", "$9,9"), ("IBM", "X"),
])
def test_feedback_keeps_only_the_shape(text, expected):
    assert feedback.shape(text) == expected


def test_reports_never_store_the_text(api):
    api.feedback_report("missed", "NAME", "user", "Priyadarshini Venkataraman")
    api.feedback_report("wrong_label", "CLIENT_NAME", "ner.person", "Salesforce")
    raw = feedback.feedback_path().read_text()
    assert "Priyadarshini" not in raw and "Salesforce" not in raw and '"shape": "Xx Xx"' in raw
    assert api.health()["feedback"]["reports"] == 2


def test_never_redact_applies_at_once_and_can_be_undone(api):
    assert api.redact("Meet Rahul in Hyderabad.")["redacted"] == "Meet [NAME] in [ADDRESS]."
    api.feedback_never_redact("hyderabad")
    assert api.redact("Meet Rahul in Hyderabad.")["redacted"] == "Meet [NAME] in Hyderabad."
    api._vault = Vault(verifier=lambda reason: Result.VERIFIED)
    api.vault_unlock()
    api.feedback_remove_allowed("Hyderabad")
    assert api.redact("Meet Rahul in Hyderabad.")["redacted"] == "Meet [NAME] in [ADDRESS]."


# ------------------------------------------------------------------ health and support

def test_health_counts_redactions(api):
    before = api.health()["redactions"]
    api.redact("Rahul Sharma moved to Pune.")
    h = api.health()
    assert h["redactions"] == before + 1 and h["avg_ms"] > 0 and h["max_ms"] >= h["avg_ms"]


def test_support_report_has_no_user_text_and_names_the_email(api):
    api.redact("Rahul Sharma's salary is $145,000 and his SSN is 123-45-6789.")
    metrics.error("open file: ValueError for Rahul Sharma")    # an error that mentions a name
    info = api.support_info()
    assert info["email"] == SUPPORT_EMAIL == "singamsettishanker@gmail.com"
    report = info["report"]
    for secret in ("Rahul", "Sharma", "145,000", "123-45-6789"):
        assert secret not in report, secret
    assert "Bastion" in report and "redactions" in report and "[NAME]" in report


def test_settings_are_json_and_atomic(api):
    api.settings_set({"theme": "light"})
    assert json.loads(settings.path().read_text())["theme"] == "light"
    assert not list(settings.path().parent.glob("*.tmp"))


def test_p95_is_never_below_the_average_on_small_samples():
    metrics.reset()
    for ms in (6.27, 14.2):
        metrics.record(ms, 10, 1)
    snap = metrics.snapshot()
    assert snap["p95_ms"] == 14.2 and snap["p95_ms"] >= snap["avg_ms"]
