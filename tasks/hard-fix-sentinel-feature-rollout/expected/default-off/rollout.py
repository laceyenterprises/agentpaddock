def decide(rule, bucket):
    mode = rule.get("mode")
    if mode == "on":
        return True
    if mode == "off":
        return False
    if mode != "percentage":
        return False
    return bucket < rule.get("percent", 100)
