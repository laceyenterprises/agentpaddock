def compose(text, width):
    rows = []
    for line in text.replace("\r\n", "\n").split("\n"):
        rows.extend(wrap(line, width))
    return rows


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
