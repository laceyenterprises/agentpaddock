from rollout import decide


def uses_new_palette(layers, bucket):
    """Evaluate precedence-ordered rollout rules, defaulting to off.

    Known modes are on, off and percentage. Percentage grants buckets
    below percent, which defaults to 100 for older percentage rules.
    Buckets are integers from 0 through 99, and configured percentages
    are integers from 0 through 100. A missing, null, or unfamiliar mode
    means this layer has no decision and must return None. An explicit
    False is authoritative, including a zero-percent rollout.
    """
    for rule in layers:
        result = decide(rule, bucket)
        if result is not None:
            return result
    return False
