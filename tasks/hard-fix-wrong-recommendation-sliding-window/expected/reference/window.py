from collections import deque


class Window:
    def __init__(self, limit, span):
        self.limit = limit
        self.span = span
        self.accepted = deque()

    def admit(self, now):
        cutoff = now - self.span
        while self.accepted and self.accepted[0] <= cutoff:
            self.accepted.popleft()
        if len(self.accepted) >= self.limit:
            return False
        self.accepted.append(now)
        return True
