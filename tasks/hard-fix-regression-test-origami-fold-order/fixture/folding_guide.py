from fold_order import sequence


def pages(steps):
    """Order a guide's pages from its mapping of steps to prerequisites.

    Prerequisites name steps in the same mapping. A step is ready after
    all its prerequisites have been emitted. At each choice, take the
    first ready step in the original mapping order, including a step
    that just became ready. Raise ValueError if any steps form a cycle.
    Leave the input mapping and lists unchanged.
    """
    return sequence(steps)
