"""Shared with the read-only agent. Keep the three copies identical."""

import re


def count(value):
    # NRQL sums can be JSON floats. Never round cents.
    if isinstance(value, float) and value.is_integer():
        value = int(value)
    if not re.fullmatch(r"[0-9]{1,15}", str(value)):
        raise ValueError("invalid count")
    return int(value)


def label(value, allowed):
    return value if value in allowed else "unclassified"


CHANNELS = set("google meta instagram bing ai direct referral other unknown".split())
CAMPAIGNS = set("firma_panama registro_panama folios_panama none unknown other".split())
CONVERSIONS = set(
    "created checkout paid submitted issued refunded correction_requested corrected".split()
)

REPORTS = {"conversions": "VentaGO"}


def aggregate(row):
    return dict(
        event=label(row["event"], CONVERSIONS),
        channel=label(row["channel"], CHANNELS),
        campaign=label(row["campaign"], CAMPAIGNS),
        count=count(row["count"]),
        baseCents=count(row["baseCents"]),
        taxCents=count(row["taxCents"]),
    )
