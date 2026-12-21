def compose(text, width):
    return wrap(" ".join(text.split()), width)


def wrap(line, width):
    rows = []
    current = ""
    for word in line.strip(" ").split(" "):
        if not word:
            continue
        candidate = f"{current} {word}" if current else word
        if len(candidate) > width:
            rows.append(current)
            current = word
        else:
            current = candidate
    rows.append(current)
    return rows
