"""Reflow BabelDOC glyphs only for a verified end-page portrait collision."""
from pathlib import Path
import re
from .vendor.reference_skip import _biography_start


# One positioned glyph per text object in BabelDOC 0.7.1's generated stream.
_GLYPH = re.compile(
    rb"\bBT\s*/[^\s]+ [0-9.]+ Tf ([0-9.]+) ([0-9.]+) TD "
    rb"(?=(?:<[0-9a-fA-F]+>|\((?:\\.|[^\\()]){1,10}\))Tj ET Q)"
)


def _key(x,y):
    return round(x,2),round(y,2)


def _moves(chars,face,column):
    """Wrap at word boundaries alongside the portrait, then use the full column."""
    text = "".join(c["c"] for c in chars)
    if not re.search(r"[\u3400-\u9fff]",text) or len(text)!=len(chars):
        return {}
    widths = [c["bbox"][2]-c["bbox"][0] for c in chars]
    if min(widths)<=0 or max(widths)>20:
        return {}
    height = max(c["bbox"][3]-c["bbox"][1] for c in chars)
    ascent = max(c["origin"][1]-c["bbox"][1] for c in chars)
    y = max(chars[0]["origin"][1],face.y0+ascent)
    def left():
        return face.x1+7 if y-ascent<face.y1+2 else column.x0+1
    x = left()
    moves = {}
    for group in re.finditer(r"(?:[A-Za-z0-9]+(?:[.-][A-Za-z0-9]+)*|.)[，。；、：！？]*",text):
        length = sum(widths[group.start():group.end()])
        if x+length>column.x1:
            y+=height+1
            x=left()
        if x+length>column.x1 or y+height-ascent>column.y1+1:
            return {}
        for n in range(group.start(),group.end()):
            moves[_key(*chars[n]["origin"])]=(x,y)
            x+=widths[n]
    return moves if len(moves)==len(chars) else {}


def _plain(page):
    return re.sub(r"\s+","",page.get_text())


def _repair_page(src,page):
    import pymupdf as fitz
    if page.rotation or src.rotation or page.rect!=src.rect or page.mediabox!=page.cropbox:
        return False
    refs=page.get_contents()
    if len(refs)!=1:
        return False
    portraits=[fitz.Rect(im["bbox"]) for im in src.get_image_info()
               if 38<=im["width"] and im["height"]>im["width"]]
    portraits=[r for r in portraits if 38<=r.width<page.rect.width*.2 and 1.08<r.height/r.width<1.8]
    if not portraits:
        return False
    moves={}
    for face in portraits:
        blocks=[b for b in src.get_text("blocks") if abs(b[1]-face.y0)<8 and
                b[0]<face.x1+20 and face.x1+95<b[2]<page.rect.width*.52 and _biography_start(b[4])]
        if len(blocks)!=1:
            continue
        b=blocks[0]
        col=fitz.Rect(min(b[0],face.x0),b[1],b[2],b[3])
        if any((fitz.Rect(w[:4])&face).get_area()>8 for w in src.get_text("words")):
            continue
        if not any((fitz.Rect(w[:4])&face).get_area()>18 for w in page.get_text("words")):
            continue
        raw=page.get_text("rawdict",flags=fitz.TEXTFLAGS_RAWDICT&~fitz.TEXT_PRESERVE_IMAGES)
        chars=[c for block in raw["blocks"] for line in block.get("lines",())
               for span in line["spans"] for c in span["chars"]
               if fitz.Point(c["origin"]) in col and not c.get("synthetic")]
        name=b[4].split(".")[0].replace(" ","")
        if not name or not "".join(c["c"] for c in chars).replace(" ","").startswith(name):
            continue
        moves.update(_moves(chars,face,col))
    if not moves:
        return False
    # Only replace coordinates of exactly matched text objects. Keep image
    # data, font resources, character codes, annotations and links intact.
    stream=page.parent.xref_stream(refs[0])
    count=0
    def reposition(m):
        nonlocal count
        pos=_key(float(m[1]),page.rect.height-float(m[2]))
        if pos not in moves:
            return m[0]
        x,y=moves[pos]
        count+=1
        return m[0][:m.start(1)-m.start()]+f"{x:.5f} {page.rect.height-y:.5f} TD ".encode()
    corrected=_GLYPH.sub(reposition,stream)
    if count!=len(moves):
        return False
    page.parent.update_stream(refs[0],corrected)
    return True


def reflow_portraits(source: Path, translated: Path, candidate: Path) -> Path:
    """Use a separate candidate; on any uncertainty keep the original output."""
    import pymupdf as fitz
    if candidate.exists():
        return translated
    try:
        changed={}
        with fitz.open(source) as src,fitz.open(translated) as out:
            if len(src)!=len(out):
                return translated
            pages=len(out)
            for i in range(max(0,pages-2),pages):
                text=_plain(out[i])
                if _repair_page(src[i],out[i]):
                    changed[i]=text
            if not changed:
                return translated
            out.save(candidate,deflate=True)
        with fitz.open(candidate) as check:
            if len(check)!=pages or any(_plain(check[i])!=t for i,t in changed.items()):
                return translated
        return candidate
    except Exception:
        return translated
