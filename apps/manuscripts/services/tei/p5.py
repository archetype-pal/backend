"""Turn a stored text fragment into markup that the TEI P5 schema accepts, for the download only."""

import re

# What an <lb> holds before its first letter or element is the project's own mark for the line end.
_LB = re.compile(r"<lb\b([^>/]*)>([^\w<&]*)(.*?)</lb>", re.DOTALL)
_HYPHEN = re.compile("[-\u2010\u2011\u2e17]")
# The formatting that legacy HTML left on elements TEI does have.
_HTML_ATTRIBUTE = re.compile(r"""\s(?:style|align|class)=(?:"[^"]*"|'[^']*')""")


def _empty_line_break(match: re.Match[str]) -> str:
    attributes, mark, words = match.groups()
    broken = ' break="no"' if _HYPHEN.search(mark) else ""
    space = " " if words and mark[-1:].isspace() else ""
    return f"<lb{attributes}{broken}/>{space}{words}"


def to_valid_p5(fragment: str) -> str:
    """Changes no word: the line-end mark goes, and leftover HTML gets its TEI name.

    A mark with a hyphen in it breaks a word in two, which TEI writes `break="no"`.
    """
    fragment = _LB.sub(_empty_line_break, fragment)
    fragment = re.sub(r"<br\s*(?:/>|>\s*</br>|>)", "<lb/>", fragment)
    fragment = re.sub(r"<em\b[^>]*>", '<hi rend="italic">', fragment).replace("</em>", "</hi>")
    fragment = re.sub(r"</?span\b[^>]*>", "", fragment)
    return re.sub(r"<p\b[^>]*>", lambda m: _HTML_ATTRIBUTE.sub("", m[0]), fragment)
