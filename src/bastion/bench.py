"""Built-in test pages for the in-app "Redact 100 pages" benchmark.

Realistic corporate and engineering sentences (all names, companies and numbers are
invented), shuffled into pages of 500 words, so every page is different and the
benchmark exercises every detector, not one sentence repeated.
"""
from __future__ import annotations

import random

SENTENCES = (
    "During yesterday's sync at 450 Lexington Ave, New York, Rahul Sharma and Emily Carter confirmed that "
    "Acme Global Corp signed the contract for Project Chronos.",
    "The engineering team in Hyderabad will migrate the Titan v2 database before handing over access to Priyadarshini.",
    "Hi team, Ananya Iyer will lead the Sprint Review tomorrow while Karthik is on leave.",
    "Please loop in Michael Brown from Deloitte before we share the Statement of Work.",
    "Sarah Johnson confirmed the renewal with Northwind Traders LLC last Friday.",
    "Minutes: Vikram Reddy presented the Q3 roadmap; action items are with Neha Gupta.",
    "Can you forward the invoice to priya.menon@zentrix.in by EOD?",
    "Jessica Martinez and David Kim will attend the QBR with Infosys in Bengaluru.",
    "The Steering Committee approved the budget for Project Falcon.",
    "Kindly share the signed NDA with Lakshmi Narayanan at lakshmi.n@acmecorp.com.",
    "Tom Wilson said Goldman Sachs wants a demo before signing.",
    "Please call me on +91 98480 22338 if the bridge call drops.",
    "The Kafka consumer lag on prod-db-07 spiked after the deployment.",
    "We use Docker, Kafka and Slack for the Orion v3 migration.",
    "Aditya Rao raised a P1 Incident; the RCA is due by Friday.",
    "Logs from srv-mum-12 show OOMKilled errors in the payments service.",
    "Mr. Jenkins approved the change request after the Jenkins pipeline went green.",
    "Ship the hardware to 742 Evergreen Terrace, Austin, TX 78701.",
    "The new office is at Plot 42, Jubilee Hills, Hyderabad - 500033.",
    "Venkatesh Iyer was born on 12 March 1990 in Pune.",
    "Jennifer Lopez accepted our offer of $145,000 base salary plus a $20,000 signing bonus.",
    "For payroll, her SSN is 123-45-6789 and her phone is (512) 555-0142.",
    "The $1.2 million contract for Operation Bluebird runs on srv-chi-04.",
    "We invoiced Zentrix Technologies Pvt Ltd for the March sprint.",
    "quick update: michael brown from infosys moved to new york last week.",
    "Our Customer Success team will join the QBR in the Main Conference Room.",
    "The Blue-Green Deployment to Azure Kubernetes Service is planned after the Sprint Review.",
    "Please review the Python code by Monday and update the Jira tickets.",
    "Revenue from Microsoft grew 15% this quarter, so the forecast was revised.",
    "Thanks Priya, her CTC is 18 LPA and the hike is Rs. 2,50,000 per annum.",
)


def pages(count: int = 100, words_per_page: int = 500, seed: int = 7) -> list[str]:
    rng = random.Random(seed)
    out = []
    for _ in range(count):
        words: list[str] = []
        while len(words) < words_per_page:
            words.extend(rng.choice(SENTENCES).split())
        out.append(" ".join(words[:words_per_page]))
    return out
