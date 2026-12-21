from textwrap import TextWrapper


def _lines(text):
    return text.replace("\r\n", "\n").split("\n")


def compose(text, width):
    wrapper = TextWrapper(width=width, break_long_words=False, break_on_hyphens=False)
    return [
        row
        for line in _lines(text)
        for row in (wrapper.wrap(" ".join(line.split())) or [""])
    ]
