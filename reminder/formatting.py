"""Inline formatting shared by headings, instructions and WWID prompts."""
import html
import re

TAG = re.compile(r"<(/?)(b|strong|i|em|u|size|normal)(?:=(\d+))?\s*>|<br\s*/?\s*>", re.I)
PLACEHOLDER = re.compile(r"\{([A-Za-z_]\w*)(?:\|([^{}]+))?\}")


def _text(text, fields):
    # Expand only decoded text runs, so log values cannot introduce formatting.
    text = html.unescape(text)
    if fields is None:
        return text

    def replace(match):
        name, fallback = match.groups()
        value = fields.get(name)
        if value is None or value == "":
            return fallback or match.group()
        return str(value)

    return PLACEHOLDER.sub(replace, text)


def runs(text, size=None, bold=False, fields=None):
    styles = {"bold"} if bold else set()
    stack = []
    start = 0
    for match in TAG.finditer(text):
        if match.start() > start:
            yield _text(text[start:match.start()], fields), size, styles
        close, tag, value = match.groups()
        start = match.end()
        if not tag:
            yield "\n", size, styles
            continue
        tag = tag.lower()
        if close:
            if not stack or stack[-1][0] != tag or value:
                raise ValueError(f"Unmatched formatting tag {match.group()}")
            _, size, styles = stack.pop()
            continue
        stack.append((tag, size, styles))
        if tag == "size":
            if not value or int(value) < 1:
                raise ValueError("Use a positive font size, for example <size=24>Text</size>.")
            size = int(value)
        elif tag == "normal":
            styles = set()
        else:
            style = {"b": "bold", "strong": "bold", "i": "italic", "em": "italic", "u": "underline"}
            styles = styles | {style[tag]}
    if stack:
        raise ValueError(f"Missing closing tag for <{stack[-1][0]}>")
    if start < len(text):
        yield _text(text[start:], fields), size, styles


def plain(text, fields=None):
    return "".join(part for part, _, _ in runs(text, fields=fields))
