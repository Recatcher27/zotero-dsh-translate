"""Read the title-to-affiliation region of this PDF, in memory only."""
from difflib import SequenceMatcher
from pathlib import Path
import re
import unicodedata


_END = re.compile(
    r"\b(?:abstract|keywords?|introduction|received|accepted|revised|doi|pii|"
    r"department|university|laborator(?:y|ies)|school|college|institute|hospital|"
    r"academy|faculty|cent(?:er|re)|foundation|corporation|reprint|corresponding)\b"
    r"|a\s*r\s*t\s*i\s*c\s*l\s*e\s+i\s*n\s*f\s*o|a\s*b\s*s\s*t\s*r\s*a\s*c\s*t|@",
    re.I,
)
_PROSE = re.compile(
    r"\b(?:and the|the|this|these|those|of|on|using|with|is|in|by|we|our|showed|"
    r"results?|highlights?|mechanism|properties|analysis|experimental|coatings?|"
    r"alloys?|figure|table|materials?|EBSD|SEM|TEM|XRD|EDS|EDX|strength|effect)\b", re.I
)
_LOWERCASE = frozenset("and de del der van von da di dos du al la le bin".split())
_WORD = re.compile(r"[^\W\d_]+(?:[-‐‑'’][^\W\d_]+)*")
_MASK = re.compile(r"\{v\d+\}")


def _letters(text):
    return "".join(c for c in unicodedata.normalize("NFKC", text).casefold() if c.isalpha())


def _name_key(text):
    # Binder labels may be removable markers in BabelDOC and bare a,b in
    # PyMuPDF. Keep real name initials and remove only isolated lowercase tags.
    text = re.sub(r"(?<![a-zA-Z])[a-z](?![a-zA-Z])", "", _MASK.sub(" ", text))
    return _letters(text)


def _title_end(lines, title):
    needle = _letters(title)
    if len(needle)<15:
        return
    flat = "".join(_letters(t) for _,t in lines)
    start = flat.find(needle)
    if start>=0:
        end = start+len(needle)
    else:
        # The metadata title may omit a composition subscript. Require its
        # entire suffix and a nearly exact match to the rest of the title.
        if len(needle)<38:
            return
        pos = flat.find(needle[-25:])
        if pos<0:
            return
        end = pos+25
        if SequenceMatcher(None, needle, flat[max(0,end-len(needle)):end], autojunk=False).ratio()<.96:
            return
    for i,(_,text) in enumerate(lines):
        end -= len(_letters(text))
        if end<=0:
            return i if end==0 else None


def author_region(lines, title):
    """Only accept a bounded name list, never an entire first-page header."""
    i = _title_end(lines,title)
    if i is None:
        return ""
    start = lines[i][0]
    candidates = []
    for y,text in lines[i+1:i+10]:
        if y<start-.015 or y>min(.57,start+.18):
            break
        if _END.search(text):
            if not candidates:
                return ""
            raw = " ".join(candidates)
            words = [w for w in _WORD.findall(raw) if len(w)>1 and w not in _LOWERCASE]
            if (4<=len(words)<=110 and (re.search(r"[,;|•†*⁎¹²]|\band\b",raw))
                    and all(w[0].isupper() for w in words) and any(w.istitle() for w in words)):
                return _name_key(raw)
            return ""
        if len(text)>800 or _PROSE.search(text) or re.search(r"[?!:=]|\d{4}",text):
            return ""
        candidates.append(text)
    return ""


def read_author_regions(source: Path, title: str):
    if not title or not source.is_file():
        return ()
    # Preproofs may include a cover sheet ahead of the actual paper.
    try:
        import pymupdf
        flags = pymupdf.TEXTFLAGS_DICT & ~pymupdf.TEXT_PRESERVE_IMAGES
        regions = set()
        with pymupdf.open(source) as doc:
            for index in range(min(len(doc),2)):
                page = doc[index]
                if page.rotation:
                    continue
                lines = []
                for block in page.get_text("dict",flags=flags)["blocks"]:
                    for line in block.get("lines",()):
                        y = line["bbox"][1]/page.rect.height
                        text = "".join(s["text"] for s in line["spans"]).strip()
                        if y<.59 and text:
                            lines.append((y,text))
                region = author_region(lines,title)
                if region:
                    regions.add(region)
        return tuple(regions)
    except Exception:
        # Optional context cannot keep the normal translator from running.
        return ()


def in_author_region(text, regions):
    if not regions or len(text)>1800 or _PROSE.search(text) or _END.search(text):
        return False
    if len(_WORD.findall(_MASK.sub(" ",text)))<2:
        return False
    key = _name_key(text)
    return len(key)>=5 and any(key in region for region in regions)
