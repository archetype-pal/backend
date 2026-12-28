"""Turn a stored text fragment into markup that the TEI P5 schema accepts, for the download only."""

import re

# An <lb> may start with the project's own mark for the line end: signs up to the first space, letter
# or element. A Tironian et is a word, and a bracket opens an editor's reading, so neither is a mark.
_LB = re.compile(r"<lb\b([^>/]*)>\s*([^\w\s<&\u204a(\[{]*)(?:\s*(?=</lb>))?(.*?)</lb>", re.DOTALL)
_HYPHEN = re.compile("[-=\u00ac\u00ad\u2010\u2011\u2e17]")
# The formatting that legacy HTML left on elements TEI does have.
_HTML_ATTRIBUTE = re.compile(r"""\s(?:style|align|class)=(?:"[^"]*"|'[^']*')""")

# Other anchors, such as the footnote marks of pasted Word text, lead nowhere outside their page.
_WEB_LINK = re.compile(r"""<a\b[^>]*\shref=["'](https?://[^"']*)["'][^>]*(?<!/)>(.*?)</a>""", re.DOTALL)


def _empty_line_break(match: re.Match[str]) -> str:
    attributes, mark, words = match.groups()
    broken = ' break="no"' if _HYPHEN.search(mark) and " break=" not in attributes else ""
    return f"<lb{attributes}{broken}/>{words}"


def to_valid_p5(fragment: str) -> str:
    """Changes no word: the line-end mark goes, and leftover HTML gets its TEI name.

    A mark with a hyphen in it breaks a word in two, which TEI writes `break="no"`.
    """
    fragment = _LB.sub(_empty_line_break, fragment)
    fragment = re.sub(r"<br\s*(?:/>|>\s*</br>|>)", "<lb/>", fragment)
    fragment = re.sub(r"<em\b[^>]*>", '<hi rend="italic">', fragment).replace("</em>", "</hi>")
    fragment = _WEB_LINK.sub(r'<ref target="\1">\2</ref>', fragment)
    fragment = re.sub(r"</?(?:span|a)\b[^>]*>", "", fragment)
    return re.sub(r"<p\b[^>]*>", lambda m: _HTML_ATTRIBUTE.sub("", m[0]), fragment)
