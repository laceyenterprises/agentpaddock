def celsius(sample):
    value, unit = sample.get("value"), sample.get("unit")
    if value is None or unit not in ("C", "F"):
        return None
    return value if unit == "C" else (value - 32) * (5 / 9)
