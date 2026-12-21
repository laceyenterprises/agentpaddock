def to_steps(mark_um, step_um):
    if mark_um < 0:
        return -to_steps(-mark_um, step_um)
    return (2 * mark_um + step_um) // (2 * step_um)
