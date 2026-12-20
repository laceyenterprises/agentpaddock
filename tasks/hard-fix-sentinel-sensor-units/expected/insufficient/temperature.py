def celsius(sample):
    value = sample.get("value")
    if value is None or not sample.get("unit"):
        return None
    if sample.get("unit") == "F":
        return (value - 32) * 5 / 9
    return value
