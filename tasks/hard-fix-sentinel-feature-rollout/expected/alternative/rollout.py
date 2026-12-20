def decide(rule, bucket):
    match rule.get("mode"):
        case "on":
            return True
        case "off":
            return False
        case "percentage":
            return bucket < rule.get("percent", 100)
        case _:
            return None
