from registration import to_steps


def command(mark_um, step_um):
    """Translate a signed registration mark into a relative press move.

    Marks are integer micrometers and the step size is a positive integer
    in the same units. Move to the nearest step. At an exact midpoint,
    move away from the origin so mirrored marks produce mirrored moves.
    """
    return {"move_steps": to_steps(mark_um, step_um)}
