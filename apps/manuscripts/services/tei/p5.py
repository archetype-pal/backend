"""Turn a stored charter fragment into markup that the TEI P5 schema accepts, for the download only."""

import re

_LB = re.compile(r"<lb\b([^>/]*)>\s*(-?)\s*\|?(.*?)</lb>", re.DOTALL)
# The formatting that legacy HTML left on elements TEI does have.
_HTML_ATTRIBUTE = re.compile(r"""\s(?:style|align|class)=(?:"[^"]*"|'[^']*')""")


def to_valid_p5(fragment: str) -> str:
    """Changes no word: the line-end mark goes, and leftover HTML gets its TEI name.

    A mark that starts with a hyphen (`-|`) breaks a word in two, which TEI writes `break="no"`.
    """
    fragment = _LB.sub(lambda m: f"<lb{m[1]}{' break="no"' if m[2] else ''}/>{m[3]}", fragment)
    fragment = re.sub(r"<br\s*(?:/>|>\s*</br>|>)", "<lb/>", fragment)
    fragment = re.sub(r"<em\b[^>]*>", '<hi rend="italic">', fragment).replace("</em>", "</hi>")
    fragment = re.sub(r"</?span\b[^>]*>", "", fragment)
    return re.sub(r"<p\b[^>]*>", lambda m: _HTML_ATTRIBUTE.sub("", m[0]), fragment)
