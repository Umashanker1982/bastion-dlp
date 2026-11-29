"""Pattern detector: what it must catch, and what it must leave alone."""
import pytest

from bastion.detectors.patterns import PatternDetector
from bastion.engine import Engine
from bastion.types import Label

DETECTOR = PatternDetector()
ENGINE = Engine([DETECTOR])


def found(text: str) -> list[tuple[str, Label]]:
    """(text, label) of every span the engine keeps, in order."""
    return [(text[s.start:s.end], s.label) for s in ENGINE.run(text).spans]


# --------------------------------------------------------------------------- should be found

POSITIVE = [
    # US addresses
    ("Meet at 450 Lexington Ave tomorrow.", "450 Lexington Ave", Label.ADDRESS),
    ("Ship to 742 Evergreen Terrace, Austin, TX 78701 today.", "742 Evergreen Terrace, Austin, TX 78701", Label.ADDRESS),
    ("Office: 1600 Amphitheatre Parkway, Mountain View, CA.", "1600 Amphitheatre Parkway, Mountain View, CA", Label.ADDRESS),
    ("He lives at 221B Baker Street.", "221B Baker Street", Label.ADDRESS),
    ("Visit 10 W 5th Ave, Suite 300 for the audit.", "10 W 5th Ave, Suite 300", Label.ADDRESS),
    ("Our branch is at 12 MG Road in the city.", "12 MG Road", Label.ADDRESS),
    # Indian addresses
    ("Deliver to Plot 42, Jubilee Hills, Hyderabad by Monday.", "Plot 42, Jubilee Hills, Hyderabad", Label.ADDRESS),
    ("Address: Flat No. 7B, Sai Residency, Kondapur, Hyderabad - 500084.", "Flat No. 7B, Sai Residency, Kondapur, Hyderabad - 500084", Label.ADDRESS),
    ("H.No. 3-4-512, Narayanguda, Hyderabad is the old office.", "H.No. 3-4-512, Narayanguda, Hyderabad", Label.ADDRESS),
    # Buildings
    ("The team moved to Prestige Tech Park last year.", "Prestige Tech Park", Label.ADDRESS),
    ("Servers are in Cyber Towers, floor 4.", "Cyber Towers", Label.ADDRESS),
    # Organisations
    ("Acme Global Corp signed the contract.", "Acme Global Corp", Label.CLIENT_NAME),
    ("We invoiced Zentrix Technologies Pvt Ltd in March.", "Zentrix Technologies Pvt Ltd", Label.CLIENT_NAME),
    ("Johnson & Johnson Inc. is a vendor.", "Johnson & Johnson Inc.", Label.CLIENT_NAME),
    ("The Northwind Traders LLC renewal is due.", "Northwind Traders LLC", Label.CLIENT_NAME),
    # Projects and code names
    ("Budget for Project Chronos was approved.", "Project Chronos", Label.COMPANY_INFO),
    ("Operation Bluebird starts in May.", "Operation Bluebird", Label.COMPANY_INFO),
    ("We will migrate the Titan v2 database.", "Titan v2", Label.COMPANY_INFO),
    ("See the Titan v2 Architecture doc.", "Titan v2 Architecture", Label.COMPANY_INFO),
    ("Phoenix 3.1 ships next quarter.", "Phoenix 3.1", Label.COMPANY_INFO),
    # Servers and internal links
    ("Restart prod-db-07 after midnight.", "prod-db-07", Label.COMPANY_INFO),
    ("Logs are on srv-mum-12 and api-gw-2.", "srv-mum-12", Label.COMPANY_INFO),
    ("Docs: https://wiki.internal/chronos/plan", "https://wiki.internal/chronos/plan", Label.COMPANY_INFO),
    ("Use jira.acme.corp for tickets.", "jira.acme.corp", Label.COMPANY_INFO),
    # Contact details and handles
    ("Mail rahul.s@acmecorp.com today.", "rahul.s@acmecorp.com", Label.SENSITIVE_INFO),
    ("Ping @rahul_s on Slack.", "@rahul_s", Label.SENSITIVE_INFO),
    ("Call +91 98765 43210 now.", "+91 98765 43210", Label.SENSITIVE_INFO),
    ("Call (512) 555-0142 now.", "(512) 555-0142", Label.SENSITIVE_INFO),
    ("Call 512-555-0142 now.", "512-555-0142", Label.SENSITIVE_INFO),
    ("Her mobile is 98765 43210.", "98765 43210", Label.SENSITIVE_INFO),
    # Dates of birth (only with a birth clue)
    ("He was born on 12 March 1990 in Pune.", "12 March 1990", Label.DOB),
    ("DOB: 03/12/1990", "03/12/1990", Label.DOB),
    ("Date of birth is 1990-03-12.", "1990-03-12", Label.DOB),
    ("Her birthday is March 12th, 1987.", "March 12th, 1987", Label.DOB),
    ("She was born in 1987.", "1987", Label.DOB),
    # Money: pay is personal, deal values are company information
    ("She accepted $145,000 base salary.", "$145,000", Label.SENSITIVE_INFO),
    ("His new comp is $210K per year.", "$210K per year", Label.SENSITIVE_INFO),
    ("Her CTC is 18 LPA from April.", "18 LPA", Label.SENSITIVE_INFO),
    ("The hike is Rs. 2,50,000 per annum.", "Rs. 2,50,000 per annum", Label.SENSITIVE_INFO),
    ("Contractors get $85/hour here.", "$85/hour", Label.SENSITIVE_INFO),
    ("The $1.2 million contract is signed.", "$1.2 million", Label.COMPANY_INFO),
    ("Q3 revenue was USD 4.5M overall.", "USD 4.5M", Label.COMPANY_INFO),
    ("The invoice for €48,500 was paid.", "€48,500", Label.COMPANY_INFO),
    # ID numbers
    ("Her SSN is 123-45-6789 on file.", "123-45-6789", Label.SENSITIVE_INFO),
    ("Card 4111 1111 1111 1111 was charged.", "4111 1111 1111 1111", Label.SENSITIVE_INFO),
    ("Account number 004512349871 is closed.", "004512349871", Label.SENSITIVE_INFO),
    ("PAN: ABCPK1234F for the TDS form.", "ABCPK1234F", Label.SENSITIVE_INFO),
    ("Aadhaar 2345 6789 0124 is linked.", "2345 6789 0124", Label.SENSITIVE_INFO),
]


@pytest.mark.parametrize("text,expected,label", POSITIVE, ids=[p[1] for p in POSITIVE])
def test_finds(text, expected, label):
    assert (expected, label) in found(text)


# --------------------------------------------------------------------------- traps: must NOT be redacted

NEGATIVE = [
    "The Project Manager will join the call.",          # a job, not a project
    "Project management is a skill.",                   # lower case
    "We upgraded to Python 3.12 and Windows 11.",       # public products
    "Read Chapter 3.2 and Section 4.1.",                # document structure
    "Version 2.0 is out.",                              # generic word
    "The meeting is on 12 March 1990.",                 # a date without a birth clue
    "In 2024 sales grew 15%.",                          # a year and a percentage
    "Our order number is 4521 and invoice 88213.",      # short numbers
    "Email us at the front desk.",                      # the word email
    "Run the e-mail check on covid-19 data.",           # hyphenated words, no server word
    "The 3 Main points are clear.",                     # number + capital word, no street type
    "Send it @ 5pm.",                                   # a lone @
    "Our Systems team fixed it.",                       # weak suffix with only stopwords before
    "The Data Center team met.",                        # generic building phrase
    "Ask the Sales Group for numbers.",                 # internal department, not a client
    "Finance Systems will close the books.",            # internal department
    "We grabbed coffee for $5 and parking was $12.",    # money without a pay or business word
    "The order number is 123-456-7890.",                # a reference number, not a phone
    "Ticket #512-555-0142 is resolved.",                # a reference number, not a phone
    "Card 4111 1111 1111 1112 failed.",                 # fails the Luhn checksum: not a real card
    "The SSN field format is 000-12-3456.",             # impossible SSN (000 area)
    "The room seats 1200 people.",                      # a plain number
    "Reference 2345 6789 0123 is closed.",              # Aadhaar shape, fails the Verhoeff checksum
]


@pytest.mark.parametrize("text", NEGATIVE)
def test_leaves_alone(text):
    assert found(text) == [], found(text)


# --------------------------------------------------------------------------- the brief's sample, pattern part

SAMPLE = (
    "During yesterday's sync at 450 Lexington Ave, New York, Rahul Sharma and Emily Carter "
    "confirmed that Acme Global Corp signed the contract for Project Chronos. The engineering "
    "team in Hyderabad will migrate the Titan v2 database before handing over access to Priyadarshini."
)


def test_brief_sample_pattern_part():
    """Patterns find the 4 shaped items; names and cities come from phase 3."""
    assert found(SAMPLE) == [
        ("450 Lexington Ave", Label.ADDRESS),
        ("Acme Global Corp", Label.CLIENT_NAME),
        ("Project Chronos", Label.COMPANY_INFO),
        ("Titan v2", Label.COMPANY_INFO),
    ]


def test_every_span_explains_itself():
    for span in ENGINE.run(SAMPLE).spans:
        assert span.reason and span.source.startswith("pattern.")
        assert 0 < span.confidence <= 1
