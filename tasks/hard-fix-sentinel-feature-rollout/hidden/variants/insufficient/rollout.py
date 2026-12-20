def decide(rule, bucket):
    mode = rule.get("mode")
    if mode is None:
        return None
    if mode == "on":
        return True
    if mode == "off":
        return False
    return bucket < rule.get("percent", 100)
