def sequence(steps):
    return sorted(steps, key=lambda name: bool(steps[name]))
