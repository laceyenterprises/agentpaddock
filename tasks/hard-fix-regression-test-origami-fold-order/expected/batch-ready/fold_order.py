def sequence(steps):
    result = []
    remaining = dict(steps)
    while remaining:
        ready = [
            name
            for name, needs in remaining.items()
            if all(need in result for need in needs)
        ]
        if not ready:
            raise ValueError("folding steps contain a cycle")
        result.extend(ready)
        for name in ready:
            del remaining[name]
    return result
