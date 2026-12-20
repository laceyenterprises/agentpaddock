from window import Window


class RenderQueue:
    """One stream of client requests, ordered by nondecreasing tick.

    For each request at tick t, count previously granted renders with
    grant ticks in (t - span, t]. A denied request starts no work and
    consumes no place in the window. Renders granted in the same tick
    are separate grants. The limit and span are positive integers.
    """

    def __init__(self, limit, span):
        self.window = Window(limit, span)

    def decisions(self, ticks):
        return [self.window.admit(tick) for tick in ticks]
