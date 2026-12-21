def block(seats, count):
    run = []
    for seat in seats:
        if not seat[3]:
            run.clear()
            continue
        run.append(seat)
        if len(run) == count:
            return run
    return []
