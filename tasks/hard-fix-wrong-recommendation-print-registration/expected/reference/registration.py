def to_steps(mark_um, step_um):
    whole, remainder = divmod(abs(mark_um), step_um)
    magnitude = whole + (2 * remainder >= step_um)
    return -magnitude if mark_um < 0 else magnitude
