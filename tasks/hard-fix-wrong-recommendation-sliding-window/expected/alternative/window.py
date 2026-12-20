class Window:
    def __init__(self, limit, span):
        self.limit = limit
        self.span = span
        self.grants = []

    def admit(self, now):
        self.grants = [tick for tick in self.grants if now - tick < self.span]
        admitted = len(self.grants) < self.limit
        if admitted:
            self.grants.append(now)
        return admitted
