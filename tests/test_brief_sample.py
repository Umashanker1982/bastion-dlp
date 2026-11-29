"""Test #1: the brief's own verification case. It must match EXACTLY.

Marked "expected to fail" until the detectors exist (phase 4). Because xfail is
strict, the moment it starts passing pytest tells us to remove the marker.
"""
import pytest

from bastion import redact

SAMPLE_INPUT = (
    "During yesterday's sync at 450 Lexington Ave, New York, Rahul Sharma and Emily Carter "
    "confirmed that Acme Global Corp signed the contract for Project Chronos. The engineering "
    "team in Hyderabad will migrate the Titan v2 database before handing over access to Priyadarshini."
)
EXPECTED_OUTPUT = (
    "During yesterday's sync at [ADDRESS], [NAME] and [NAME] confirmed that [CLIENT_NAME] "
    "signed the contract for [COMPANY_INFO]. The engineering team in [ADDRESS] will migrate "
    "the [COMPANY_INFO] database before handing over access to [NAME]."
)


@pytest.mark.xfail(reason="Detection is built in phases 2-4", strict=True)
def test_brief_sample_exact():
    assert redact(SAMPLE_INPUT) == EXPECTED_OUTPUT
