"""Test #1: the brief's own verification case. It must match EXACTLY.

It started as an "expected to fail" test in phase 1 and passes since phase 4
(the judge merges "450 Lexington Ave, New York" into one address).
"""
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


def test_brief_sample_exact():
    assert redact(SAMPLE_INPUT) == EXPECTED_OUTPUT


def test_brief_sample_is_fast():
    from bastion import redact_detailed

    redact_detailed(SAMPLE_INPUT)  # warm
    assert redact_detailed(SAMPLE_INPUT).elapsed_ms < 100
