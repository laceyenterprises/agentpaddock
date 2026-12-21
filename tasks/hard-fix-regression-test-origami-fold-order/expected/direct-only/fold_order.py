def sequence(steps):
    result = []
    for name, needs in steps.items():
        for step in [*needs, name]:
            if step not in result:
                result.append(step)
    return result
