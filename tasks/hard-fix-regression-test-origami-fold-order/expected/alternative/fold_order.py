from collections import defaultdict
from heapq import heapify, heappop, heappush


def _positions(steps):
    return {name: index for index, name in enumerate(steps)}


def sequence(steps):
    positions = _positions(steps)
    pending = {name: set(needs) for name, needs in steps.items()}
    dependants = defaultdict(list)
    for name, needs in pending.items():
        for need in needs:
            dependants[need].append(name)
    ready = [(positions[name], name) for name, needs in pending.items() if not needs]
    heapify(ready)
    result = []
    while ready:
        _, name = heappop(ready)
        result.append(name)
        for next_step in dependants[name]:
            pending[next_step].remove(name)
            if not pending[next_step]:
                heappush(ready, (positions[next_step], next_step))
    if len(result) != len(steps):
        raise ValueError("folding steps contain a cycle")
    return result
