"""Conservative, document-local detection of unheaded bibliography continuations."""
import re

from engine.vendor.reference_skip import (
    HEADING_LABELS, REFERENCE_HEADINGS, _exit_reference, _label, _noise,
    _normalize, _skip_ratio, _text,
)


_NUMBER = re.compile(r"^(?:\[\s*(\d{1,4})\s*\]|\((\d{1,4})\)|(\d{1,4})([.)])(?=\s|$))\s*")
_AUTHOR = re.compile(
    r"^(?:(?:[A-Z]\.\s*){1,4}[A-Z][\w'’\-]+|"
    r"[A-Z][\w'’\-]+,?\s+(?:[A-Z]\.|[A-Z]{1,3}(?=[,; ]|$)|et al\.))"
)
_YEAR = re.compile(r"\b(?:19|20)\d{2}[a-z]?\b")
_SOURCE = re.compile(
    r"(?:10\.\d{4,9}/\S+|\b(?:arxiv|isbn|issn)\b|\bpp?\.\s*\d+\s*[-–—]\s*\d+\b|"
    r"\b\d+\s*\((?:19|20)\d{2}\)\s*\d+|\b(?:19|20)\d{2}[\s,;:]+\d+\s*[:,]\s*\d+)",
    re.I,
)
_PROSE = re.compile(r"\b(?:we|our|this study|reported that|showed that|observed that)\b", re.I)


def _entry(rows, index):
    """Match one numbered author record, allowing one publication-data suffix."""
    text = _text(rows[index])
    m = _NUMBER.match(text)
    if not m:
        return None
    number = int(m[1] or m[2] or m[3])
    style = "[" if m[1] else "(" if m[2] else m[4]
    body = text[m.end():]
    if not number or not _AUTHOR.match(body) or _PROSE.search(body):
        return None
    if _YEAR.search(body) and _SOURCE.search(body):
        return style, number, 1
    if index + 1 < len(rows):
        following = rows[index + 1]
        suffix = _text(following)
        if (len(suffix) <= 140 and not _exit_reference(following, False, False)
                and _label(following) not in HEADING_LABELS and not _NUMBER.match(suffix)
                and re.match(r"^(?:\(?\d|https?://doi\.org/|doi:)", suffix, re.I)
                and not _PROSE.search(suffix) and _YEAR.search(body + " " + suffix)
                and _SOURCE.search(suffix)):
            return style, number, 2
    return None


def additional_reference_ids(pages, already_skipped) -> frozenset[int]:
    """Add only consecutive, individually verified entries. Never mask a whole page."""
    extra, run = set(), []
    previous = None
    blocked = False
    for page in pages[-3:]:
        rows = [p for p in page.pdf_paragraph if not _noise(p)]
        i = 0
        while i < len(rows):
            p = rows[i]
            if _normalize(_text(p)) in REFERENCE_HEADINGS:
                blocked = False
            elif _exit_reference(p, False, False):
                blocked = True
            match = None if blocked or _label(p) in HEADING_LABELS else _entry(rows, i)
            if not match:
                run.clear()
                previous = None
                i += 1
                continue
            style, number, size = match
            if previous != (style, number - 1):
                run.clear()
            previous = (style, number)
            group = [id(r) for r in rows[i:i+size] if getattr(r, "debug_id", None) is not None]
            run.append(group)
            i += size
            if len(run) == 4:
                extra.update(k for part in run for k in part)
            elif len(run) > 4:
                extra.update(group)

    extra.difference_update(already_skipped)
    if not extra:
        return frozenset()
    total = sum(getattr(p, "debug_id", None) is not None and not _noise(p)
                for page in pages for p in page.pdf_paragraph)
    if not total or _skip_ratio(pages, extra.union(already_skipped), total) > .40:
        return frozenset()
    return frozenset(extra)
