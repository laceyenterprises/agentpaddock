def celsius(sample):
    value = sample.get("value")
    if value is None:
        return None
    if sample.get("unit") == "F":
        return (value - 32) * 5 / 9
    if sample.get("unit") == "C":
        return value
    return None
