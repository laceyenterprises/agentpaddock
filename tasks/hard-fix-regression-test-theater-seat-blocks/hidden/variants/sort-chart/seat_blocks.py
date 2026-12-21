def block(seats, count):
    run = []
    for row, section, number, free in sorted(seats):
        seat = (row, section, number, free)
        if not free:
            run.clear()
            continue
        if run:
            previous = run[-1]
            if seat[:2] != previous[:2] or number != previous[2] + 1:
                run.clear()
        run.append(seat)
        if len(run) == count:
            return run
    return []
