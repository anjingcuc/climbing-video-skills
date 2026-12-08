"""Caption helpers migrated from the 2026-12-01 pose-analysis tutorial renderer.

The whole-film tutorial composition belongs to the pose-analysis entry; the
explain-render analysis branch reuses its escaping and term-highlighting seam.
"""
import html


def caption_html(text, terms):
    """Escape caption text and wrap non-overlapping dictionary term hits."""
    spans = sorted((int(term["off"]), int(term["off"]) + len(term["term"]))
                   for term in terms)
    out, pos = [], 0
    for start, end in spans:
        if start < pos or end > len(text):
            continue
        out.append(html.escape(text[pos:start]))
        out.append('<span class="term">%s</span>' % html.escape(text[start:end]))
        pos = end
    out.append(html.escape(text[pos:]))
    return "".join(out)
