"""One form for the line breaks of a text. Library only."""


def with_lf_line_breaks(text):
    """The text with LF for each CRLF and each bare CR, as a file has it that is read in text mode."""
    return text.replace('\r\n', '\n').replace('\r', '\n')
