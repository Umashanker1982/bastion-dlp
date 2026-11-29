"""Bastion: Offline PII & DLP Scrubber."""

__version__ = "0.11.0"
__author__ = "Umashanker"

from bastion.redact import redact, redact_detailed  # noqa: E402

__all__ = ["redact", "redact_detailed", "__version__"]
