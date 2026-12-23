"""Turning a posting's HTML into the plain text a judge reads."""

import re
from collections.abc import Set
from html.parser import HTMLParser

HIDDEN_TAGS = {"script", "style"}
# Whole property names only, so "backface-visibility: hidden" does not count.
HIDDEN_STYLE = re.compile(
    r"(?:^|;)\s*(?:display\s*:\s*none|visibility\s*:\s*hidden)", re.IGNORECASE
)
# Elements that never have an end tag, so they are never left open.
VOID_TAGS = {"area", "br", "col", "embed", "hr", "img", "input", "link", "meta", "source", "wbr"}
# A start tag also ends an open element whose end tag was left out: the tags it ends, and the
# containers it does not reach past.
IMPLIED_END = {
    "li": ({"li"}, {"ul", "ol"}),
    "dt": ({"dt", "dd"}, {"dl"}),
    "dd": ({"dt", "dd"}, {"dl"}),
    "tr": ({"tr"}, {"table"}),
    "td": ({"td", "th"}, {"tr", "table"}),
    "th": ({"td", "th"}, {"tr", "table"}),
}
# Start tags that end an open paragraph, as browsers do.
ENDS_PARAGRAPH = set(
    "address article aside blockquote center dd details dialog dir div dl dt fieldset figcaption "
    "figure footer form h1 h2 h3 h4 h5 h6 header hgroup hr li listing main menu nav ol p pre "
    "search section summary table ul xmp".split()
)
# Elements that start and end a line of the extracted text.
BLOCK_TAGS = ENDS_PARAGRAPH | {"br", "tr"}


class _TextExtractor(HTMLParser):
    def __init__(self) -> None:
        super().__init__()
        self.parts: list[str] = []
        # Open elements, outermost first, each with whether it hides its content.
        self.open: list[tuple[str, bool]] = []

    def _close(self, tags: Set[str], stop: Set[str] = frozenset()) -> None:
        """Close the innermost open element in `tags`, along with everything inside it."""
        for index in range(len(self.open) - 1, -1, -1):
            tag = self.open[index][0]
            if tag in tags:
                del self.open[index:]
                return
            if tag in stop:
                return

    def handle_starttag(self, tag: str, attrs: list) -> None:
        if tag in ENDS_PARAGRAPH:
            self._close({"p"})
        if tag in IMPLIED_END:
            self._close(*IMPLIED_END[tag])
        if tag not in VOID_TAGS:
            values = dict(attrs)
            hides = (
                tag in HIDDEN_TAGS
                or "hidden" in values
                or bool(HIDDEN_STYLE.search(values.get("style") or ""))
            )
            self.open.append((tag, hides))
        if tag in BLOCK_TAGS:
            self.parts.append("\n")

    def handle_endtag(self, tag: str) -> None:
        self._close({tag})
        if tag in BLOCK_TAGS:
            self.parts.append("\n")

    def handle_data(self, data: str) -> None:
        if not any(hides for _, hides in self.open):
            self.parts.append(data)


def html_to_text(content: str) -> str:
    """The text a reader would see, without hidden elements, one line per block."""
    parser = _TextExtractor()
    parser.feed(content)
    parser.close()
    lines = (" ".join(line.split()) for line in "".join(parser.parts).splitlines())
    return "\n".join(line for line in lines if line)
