def compose(text, width):
    return [" ".join(line.split()) for line in text.replace("\r\n", "\n").split("\n")]
