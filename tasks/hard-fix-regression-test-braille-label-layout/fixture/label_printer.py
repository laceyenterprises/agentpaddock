from label_layout import compose


def label_rows(text, width):
    """Return the rows sent to a label embosser before cell encoding.

    Hard breaks are LF or CRLF. Each logical line produces at least one
    row, even for blank lines and a final empty line after a break.
    Within a logical line, runs of ASCII spaces separate words; wrap at
    word boundaries and join words on the same row with one space.
    Text contains only printable ASCII and those line breaks. Word lengths
    do not exceed the positive integer row width.
    """
    return compose(text, width)
