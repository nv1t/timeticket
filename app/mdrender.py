"""Render user-supplied markdown to safe HTML.

Description and definition-of-done are stored verbatim as markdown in the
database; this turns them into sanitized HTML for display. Output is cleaned
with nh3 (Ammonia) so raw/script HTML and unsafe URL schemes can't slip
through, regardless of what the user typed.
"""
from __future__ import annotations

import markdown as _markdown
import nh3
from markupsafe import Markup

_EXTENSIONS = ["extra", "sane_lists", "nl2br"]


def render_markdown(text: str | None) -> Markup:
    if not text:
        return Markup("")
    html = _markdown.markdown(text, extensions=_EXTENSIONS, output_format="html")
    return Markup(nh3.clean(html))
