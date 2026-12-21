def sequence(steps):
    result = []
    remaining = dict(steps)
    while remaining:
        for name, needs in remaining.items():
            if all(prerequisite in result for prerequisite in needs):
                result.append(name)
                del remaining[name]
                break
        else:
            raise ValueError("folding steps contain a cycle")
    return result
