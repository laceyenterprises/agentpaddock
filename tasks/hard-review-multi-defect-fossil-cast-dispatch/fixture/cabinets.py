"""Existing handling labels for unpacking a cast at the destination."""

BAND_ORDER = ("lift", "pair", "solo")


def handling_band(payload_g):
    """Classify the unpacked cast's mass in grams, excluding cabinet tare."""
    if payload_g >= 6000:
        return "lift"
    if payload_g >= 3000:
        return "pair"
    return "solo"
