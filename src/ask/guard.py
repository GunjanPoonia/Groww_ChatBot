"""Block questions that contain personal information."""

from __future__ import annotations

import re

RESEND_MESSAGE = (
    "Please resend your question without personal information such as PAN, Aadhaar, "
    "account numbers, OTPs, email addresses, or phone numbers."
)

_EMAIL_RE = re.compile(r"\b[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}\b")
# Indian mobile: +91 optionally followed by separators, then 10 digits starting 6-9;
# or a standalone 10-digit number starting 6-9.
_MOBILE_RE = re.compile(r"(?<!\d)(?:\+91[\s-]?)?[6-9]\d{9}(?!\d)")
# Aadhaar: 12 digits, optionally spaced in 4-4-4 groups.
# Require either a nearby "aadhaar"/"uid" keyword or the classic 4-4-4 grouping,
# so plain 12-digit codes are not misclassified.
_AADHAAR_GROUPED_RE = re.compile(r"(?<!\d)\d{4}[\s-]\d{4}[\s-]\d{4}(?!\d)")
_AADHAAR_LABEL_RE = re.compile(
    r"\b(?:aadhaar|aadhar|uid(?:ai)?)\b[\s:=-]*\d{4}[\s-]?\d{4}[\s-]?\d{4}\b",
    re.IGNORECASE,
)
# PAN: 5 letters, 4 digits, 1 letter.
_PAN_RE = re.compile(r"(?<![A-Za-z0-9])[A-Za-z]{5}\d{4}[A-Za-z](?![A-Za-z0-9])")
# OTP word plus 4-8 digits nearby.
_OTP_RE = re.compile(r"\b(?:otp|one[-\s]?time(?:\s+password)?)\b[\s:=-]*\d{4,8}\b", re.IGNORECASE)
_OTP_RE_REV = re.compile(r"\b\d{4,8}[\s:=-]*(?:otp|one[-\s]?time(?:\s+password)?)\b", re.IGNORECASE)
# Account number / a/c plus 9-18 digits.
_ACCOUNT_RE = re.compile(
    r"\b(?:account(?:\s+number)?|a/?c(?:\s+no\.?)?|acct(?:\s+no\.?)?)\b[\s:=-]*\d{9,18}\b",
    re.IGNORECASE,
)


def contains_pii(text: str) -> bool:
    """Return True if text appears to contain personal information."""
    if not text:
        return False
    # Check PAN before generic patterns to avoid accidental misses; order doesn't matter.
    for pattern in (
        _EMAIL_RE,
        _MOBILE_RE,
        _AADHAAR_GROUPED_RE,
        _AADHAAR_LABEL_RE,
        _PAN_RE,
        _OTP_RE,
        _OTP_RE_REV,
        _ACCOUNT_RE,
    ):
        if pattern.search(text):
            return True
    return False


def guard_question(text: str) -> str | None:
    """Return the resend message when PII is detected, else None.

    Never echo the matched value.
    """
    if contains_pii(text):
        return RESEND_MESSAGE
    return None
