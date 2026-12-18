"""«Avlodlar tarixi» in the PDF book: set apart from the rest of the book as
a history volume of its own.

- a leather title page in dark green and gold;
- each chapter opens on a full page: an old photograph over the whole sheet,
  toned to sepia and darkened at the foot, with the chapter's number and
  title on it (chapters without a picture open on a page of their own);
- warmer paper with a double gold rule and corner stars for the text;
- old photographs inside the text in a white mount with caption and source;
- the family's own pictures of each generation as an album page.
"""
from io import BytesIO

from reportlab.lib import colors
from reportlab.lib.enums import TA_CENTER, TA_JUSTIFY
from reportlab.lib.styles import ParagraphStyle
from reportlab.lib.units import cm
from reportlab.lib.utils import ImageReader
from reportlab.platypus import (
    BaseDocTemplate, CondPageBreak, Flowable, Frame, KeepTogether, NextPageTemplate, PageBreak, PageTemplate, Paragraph, Spacer,
    Table, TableStyle,
)

from . import book as B

LEATHER = colors.HexColor("#123524")
LEATHER_DEEP = colors.HexColor("#0b2418")
GOLD = colors.HexColor("#c9a24a")
GOLD_PALE = colors.HexColor("#e7c77a")
CREAM = colors.HexColor("#fbf1d8")
PAPER = colors.HexColor("#f3e8d0")
PAPER_EDGE = colors.HexColor("#e6d6b3")
INK = colors.HexColor("#2e2416")
RED = colors.HexColor("#8a2b1e")
SOFT = colors.HexColor("#6f5b3e")
MOUNT = colors.HexColor("#fffaf0")

PAGE_W, PAGE_H = B.PAGE_W, B.PAGE_H
MARGIN_X, MARGIN_TOP, MARGIN_BOTTOM = 2.5 * cm, 2.7 * cm, 2.5 * cm
TEXT_W = PAGE_W - 2 * MARGIN_X


# ------------------------------------------------------------- pictures --

def sepia(field, box_w=None, box_h=None, longest=1700):
    """The picture as old-photo sepia JPEG bytes and its size; cropped to
    fill box_w × box_h when given (a full page). None if it cannot be read."""
    try:
        from PIL import Image, ImageOps
        with field.open("rb") as fh:
            img = Image.open(fh)
            img.load()
        img = ImageOps.exif_transpose(img).convert("L")
        img = ImageOps.autocontrast(img, cutoff=1)
        if box_w and box_h:
            img = ImageOps.fit(img, (int(longest * box_w / max(box_w, box_h)), int(longest * box_h / max(box_w, box_h))),
                               method=Image.LANCZOS)
        else:
            img.thumbnail((longest, longest))
        img = ImageOps.colorize(img, black="#24180c", white="#f6e9cf", mid="#9a7a52")
        buf = BytesIO()
        img.save(buf, format="JPEG", quality=82)
        buf.seek(0)
        return buf, img.size
    except Exception:
        return None


def picture_field(pic):
    """The stored TarixRasm image for a picture saved in the chapter."""
    from .models import TarixRasm
    row = TarixRasm.objects.filter(pk=(pic or {}).get("id")).first()
    return row.image if row and row.image else None


# ------------------------------------------------------------- flowables --

class Plate(Flowable):
    """A whole page: an old photograph (or the leather of the cover when
    there is none) with the chapter's number and title at the foot."""

    def __init__(self, field=None, kicker="", title="", caption="", lines=(), stats=(), leather=False):
        super().__init__()
        self.field, self.kicker, self.title, self.caption = field, kicker, title, caption
        self.lines, self.stats, self.leather = list(lines), list(stats), leather

    def wrap(self, avail_w, avail_h):
        return avail_w, avail_h - 0.5

    def draw(self):
        c = self.canv
        W, H = PAGE_W, PAGE_H
        f = B.book_fonts()
        r, b, i, bi = f["names"]
        dr, db = f["display"]
        got = sepia(self.field, W, H) if self.field is not None else None
        c.saveState()
        if got:
            buf, _ = got
            c.drawImage(ImageReader(buf), 0, 0, W, H)
            # a dark wash, heavier towards the foot where the title sits
            c.setFillColor(colors.black)
            c.setFillAlpha(0.18)
            c.rect(0, 0, W, H, stroke=0, fill=1)
            steps = 40
            for n in range(steps):
                y = H * 0.55 * n / steps
                c.setFillAlpha(0.03 + 0.02 * (steps - n) / steps * 1.0)
                c.rect(0, 0, W, H * 0.55 - y, stroke=0, fill=1)
            c.setFillAlpha(1)
        else:
            c.setFillColor(LEATHER)
            c.rect(0, 0, W, H, stroke=0, fill=1)
            c.setFillColor(LEATHER_DEEP)
            c.setFillAlpha(0.04)
            for n in range(40):
                c.rect(0, 0, W, H * 0.45 * (40 - n) / 40, stroke=0, fill=1)
            c.setFillAlpha(1)
        # the gold frame
        c.setStrokeColor(GOLD)
        c.setLineWidth(1.4)
        c.rect(1.1 * cm, 1.1 * cm, W - 2.2 * cm, H - 2.2 * cm, stroke=1, fill=0)
        c.setLineWidth(0.5)
        c.rect(1.3 * cm, 1.3 * cm, W - 2.6 * cm, H - 2.6 * cm, stroke=1, fill=0)
        for x, y in ((1.2 * cm, 1.2 * cm), (W - 1.2 * cm, 1.2 * cm), (1.2 * cm, H - 1.2 * cm), (W - 1.2 * cm, H - 1.2 * cm)):
            B.star8(c, x, y, 6, fill=GOLD, stroke=LEATHER_DEEP)

        if self.leather:
            self._cover_text(c, W, H, db, dr, i, r)
        else:
            self._chapter_text(c, W, H, db, i, r)
        c.restoreState()

    def _centered(self, c, text, font, size, y, color, spacing=0):
        c.setFillColor(color)
        c.setFont(font, size)
        text = B.plain(text)
        if spacing:
            width = B.pdfmetrics.stringWidth(text, font, size) + spacing * (len(text) - 1)
            x = (PAGE_W - width) / 2
            # letter by letter: a text object's char spacing (Tc) would stay on for what follows
            for ch in text:
                c.drawString(x, y, ch)
                x += B.pdfmetrics.stringWidth(ch, font, size) + spacing
        else:
            c.drawCentredString(PAGE_W / 2, y, text)

    def _fit(self, text, font, size, width):
        text = B.plain(text)
        while size > 14 and B.pdfmetrics.stringWidth(text, font, size) > width:
            size -= 1
        return size

    def _wrap_title(self, text, font, size, width):
        words, lines, line = B.plain(text).split(), [], ""
        for w in words:
            test = (line + " " + w).strip()
            if B.pdfmetrics.stringWidth(test, font, size) <= width or not line:
                line = test
            else:
                lines.append(line)
                line = w
        if line:
            lines.append(line)
        return lines

    def _chapter_text(self, c, W, H, db, i, r):
        y = 6.2 * cm
        size = 30
        lines = self._wrap_title(self.title, db, size, W - 5 * cm)
        if len(lines) > 2:
            size = 24
            lines = self._wrap_title(self.title, db, size, W - 5 * cm)
        top = y + (len(lines) - 1) * size * 1.18
        if self.kicker:
            self._centered(c, self.kicker.upper(), db, 10, top + size + 6, GOLD_PALE, spacing=3)
        for n, line in enumerate(lines):
            self._centered(c, line, db, size, top - n * size * 1.18, CREAM)
        # a short gold rule with a star
        c.setStrokeColor(GOLD)
        c.setLineWidth(0.8)
        c.line(W / 2 - 3 * cm, y - 0.9 * cm, W / 2 - 0.5 * cm, y - 0.9 * cm)
        c.line(W / 2 + 0.5 * cm, y - 0.9 * cm, W / 2 + 3 * cm, y - 0.9 * cm)
        B.star8(c, W / 2, y - 0.9 * cm, 4, fill=GOLD)
        if self.caption:
            # a dark band at the foot, so the caption reads on any picture
            from reportlab.lib.utils import simpleSplit
            lines = simpleSplit(B.plain(self.caption), i, 10.5, W - 4.4 * cm)[:2]
            band = 0.55 * cm + 0.5 * cm * len(lines)
            c.setFillColor(colors.black)
            c.setFillAlpha(0.6)
            c.rect(1.45 * cm, 1.45 * cm, W - 2.9 * cm, band, stroke=0, fill=1)
            c.setFillAlpha(1)
            c.setFillColor(CREAM)
            c.setFont(i, 10.5)
            for n, line in enumerate(lines):
                c.drawCentredString(W / 2, 1.45 * cm + band - 0.6 * cm - n * 0.5 * cm, line)

    def _cover_text(self, c, W, H, db, dr, i, r):
        self._centered(c, "AVLODLAR TARIXI", db, 11, H - 6.2 * cm, GOLD, spacing=4)
        size = self._fit(self.title, db, 54, W - 5 * cm)
        self._centered(c, self.title, db, size, H / 2 + 2.2 * cm, GOLD_PALE)
        c.setStrokeColor(GOLD)
        c.setLineWidth(0.8)
        y = H / 2 + 0.9 * cm
        c.line(W / 2 - 4 * cm, y, W / 2 - 0.6 * cm, y)
        c.line(W / 2 + 0.6 * cm, y, W / 2 + 4 * cm, y)
        B.star8(c, W / 2, y, 5, fill=GOLD)
        for n, line in enumerate(self.lines):
            self._centered(c, line, i if n else dr, 15 if n == 0 else 11.5, y - 1.3 * cm - n * 0.75 * cm,
                           CREAM if n == 0 else GOLD_PALE)
        if self.stats:
            col = (W - 5 * cm) / len(self.stats)
            base = 5.2 * cm
            c.setStrokeColor(GOLD)
            c.setLineWidth(0.5)
            c.line(2.5 * cm, base + 1.6 * cm, W - 2.5 * cm, base + 1.6 * cm)
            for n, (value, label) in enumerate(self.stats):
                x = 2.5 * cm + col * n + col / 2
                c.setFillColor(GOLD_PALE)
                c.setFont(db, 22)
                c.drawCentredString(x, base + 0.5 * cm, B.plain(value))
                c.setFillColor(CREAM)
                c.setFont(r, 7.5)
                c.drawCentredString(x, base - 0.1 * cm, B.plain(label).upper())
                if n:
                    c.line(2.5 * cm + col * n, base - 0.3 * cm, 2.5 * cm + col * n, base + 1.2 * cm)


class Mounted(Flowable):
    """An old photograph in a white mount with a soft shadow, sepia toned."""

    def __init__(self, field, caption="", source="", max_h=9.5 * cm, tone=True, width=TEXT_W):
        super().__init__()
        self.caption, self.source = caption, source
        self.got = sepia(field) if tone else _plain(field)
        self.width_avail, self.max_h = width, max_h

    def wrap(self, avail_w, avail_h):
        if not self.got:
            return 0, 0
        _, (w, h) = self.got
        inner_w = min(avail_w, self.width_avail) - 1.2 * cm
        k = min(inner_w / w, self.max_h / h)
        self.iw, self.ih = w * k, h * k
        from reportlab.lib.utils import simpleSplit
        f = B.book_fonts()
        r, _, i, _ = f["names"]
        self.cap_lines = simpleSplit(B.plain(self.caption), i, 10.5, self.iw)[:3] if self.caption else []
        self.src_lines = simpleSplit(B.plain(self.source), r, 8, self.iw)[:2] if self.caption and self.source else []
        self.cap_h = (0.5 * cm * len(self.cap_lines) + 0.36 * cm * len(self.src_lines) + 0.3 * cm
                      if self.cap_lines else 0.2 * cm)
        self.w, self.h = self.iw + 0.9 * cm, self.ih + 0.9 * cm + self.cap_h
        self.x0 = (min(avail_w, self.width_avail) - self.w) / 2
        return min(avail_w, self.width_avail), self.h + 0.4 * cm

    def draw(self):
        if not self.got:
            return
        c = self.canv
        f = B.book_fonts()
        r, b, i, bi = f["names"]
        x, y = self.x0, 0.3 * cm
        c.saveState()
        c.setFillColor(colors.Color(0.2, 0.14, 0.06, alpha=0.18))
        c.rect(x + 3, y - 3, self.w, self.h, stroke=0, fill=1)
        c.setFillColor(MOUNT)
        c.setStrokeColor(PAPER_EDGE)
        c.setLineWidth(0.6)
        c.rect(x, y, self.w, self.h, stroke=1, fill=1)
        buf, _ = self.got
        buf.seek(0)
        c.drawImage(ImageReader(buf), x + 0.45 * cm, y + self.cap_h + 0.45 * cm, self.iw, self.ih)
        if self.cap_lines:
            top = y + self.cap_h + 0.1 * cm
            c.setFillColor(INK)
            c.setFont(i, 10.5)
            for n, line in enumerate(self.cap_lines):
                c.drawCentredString(x + self.w / 2, top - 0.5 * cm * (n + 1), line)
            c.setFillColor(SOFT)
            c.setFont(r, 8)
            base = top - 0.5 * cm * len(self.cap_lines)
            for n, line in enumerate(self.src_lines):
                c.drawCentredString(x + self.w / 2, base - 0.36 * cm * (n + 1), line)
        c.restoreState()


def _plain(field):
    """A family picture as it is (only made smaller)."""
    try:
        from PIL import Image, ImageOps
        with field.open("rb") as fh:
            img = Image.open(fh)
            img.load()
        img = ImageOps.exif_transpose(img).convert("RGB")
        img.thumbnail((1200, 1200))
        buf = BytesIO()
        img.save(buf, format="JPEG", quality=82)
        buf.seek(0)
        return buf, img.size
    except Exception:
        return None


# ------------------------------------------------------------ the pages --

def page_templates(doc):
    """Added to the book: «tarix_plate» (a whole page, no margins) and
    «tarix» (the history's own paper)."""
    plate = Frame(0, 0, PAGE_W, PAGE_H, leftPadding=0, rightPadding=0, topPadding=0, bottomPadding=0, id="tplate")
    body = Frame(MARGIN_X, MARGIN_BOTTOM, TEXT_W, PAGE_H - MARGIN_TOP - MARGIN_BOTTOM, id="tbody")
    return [PageTemplate(id="tarix_plate", frames=[plate]),
            PageTemplate(id="tarix", frames=[body], onPage=draw_paper, onPageEnd=draw_foot)]


def draw_paper(c, doc):
    W, H = c._pagesize
    c.saveState()
    c.setFillColor(PAPER)
    c.rect(0, 0, W, H, stroke=0, fill=1)
    # darker edges, as on an old page
    for n in range(10):
        c.setFillColor(PAPER_EDGE)
        c.setFillAlpha(0.06)
        d = n * 0.12 * cm
        c.rect(0, 0, W, 0.9 * cm - d, stroke=0, fill=1)
        c.rect(0, H - 0.9 * cm + d, W, 0.9 * cm - d, stroke=0, fill=1)
        c.rect(0, 0, 0.9 * cm - d, H, stroke=0, fill=1)
        c.rect(W - 0.9 * cm + d, 0, 0.9 * cm - d, H, stroke=0, fill=1)
    c.setFillAlpha(1)
    inset = 1.3 * cm
    c.setStrokeColor(GOLD)
    c.setLineWidth(1)
    c.rect(inset, inset, W - 2 * inset, H - 2 * inset, stroke=1, fill=0)
    c.setLineWidth(0.4)
    c.rect(inset + 3.5, inset + 3.5, W - 2 * inset - 7, H - 2 * inset - 7, stroke=1, fill=0)
    for x, y in ((inset, inset), (W - inset, inset), (inset, H - inset), (W - inset, H - inset)):
        B.star8(c, x, y, 5.5, fill=GOLD, stroke=PAPER)
    c.restoreState()


def draw_foot(c, doc):
    W, H = c._pagesize
    f = B.book_fonts()
    r, b, i, bi = f["names"]
    c.saveState()
    c.setFillColor(SOFT)
    c.setFont(i, 8)
    c.drawCentredString(W / 2, H - 1.95 * cm, B.plain(getattr(doc, "tarix_title", "Avlodlar tarixi")))
    c.setFont(r, 9)
    c.drawCentredString(W / 2, 1.75 * cm, f"— {doc.page} —")
    c.restoreState()


def styles():
    f = B.book_fonts()
    r, b, i, bi = f["names"]
    dr, db = f["display"]
    s = {}
    s["body"] = ParagraphStyle("t_body", fontName=r, fontSize=11, leading=16.5, textColor=INK, alignment=TA_JUSTIFY,
                               spaceAfter=7)
    s["open"] = ParagraphStyle("t_open", parent=s["body"], fontName=i, fontSize=12.5, leading=19)
    s["kicker"] = ParagraphStyle("t_kicker", fontName=db, fontSize=9, leading=12, textColor=GOLD,
                                 alignment=TA_CENTER, spaceAfter=6)
    s["h1"] = ParagraphStyle("t_h1", fontName=db, fontSize=24, leading=30, textColor=RED, alignment=TA_CENTER,
                             spaceAfter=6)
    s["h3"] = ParagraphStyle("t_h3", fontName=db, fontSize=10, leading=14, textColor=RED, spaceBefore=10,
                             spaceAfter=4)
    s["person"] = ParagraphStyle("t_person", fontName=i, fontSize=10.5, leading=15.5, textColor=SOFT,
                                 leftIndent=12, borderPadding=(0, 0, 0, 8), spaceAfter=8)
    s["fact_t"] = ParagraphStyle("t_fact_t", fontName=db, fontSize=8.5, leading=11, textColor=RED)
    s["fact_v"] = ParagraphStyle("t_fact_v", fontName=r, fontSize=10, leading=14.5, textColor=INK)
    s["li"] = ParagraphStyle("t_li", parent=s["body"], alignment=0, leftIndent=12, spaceAfter=3)
    s["cell"] = ParagraphStyle("t_cell", fontName=r, fontSize=9, leading=12, textColor=INK)
    s["cell_head"] = ParagraphStyle("t_cell_h", fontName=db, fontSize=8, leading=11, textColor=RED)
    s["small"] = ParagraphStyle("t_small", fontName=i, fontSize=8.5, leading=12, textColor=SOFT,
                                alignment=TA_CENTER)
    s["album"] = ParagraphStyle("t_album", fontName=db, fontSize=11, leading=14, textColor=RED,
                                alignment=TA_CENTER, spaceBefore=8, spaceAfter=6)
    s["m_name"] = ParagraphStyle("t_m_name", fontName=db, fontSize=14, leading=18, textColor=RED, spaceAfter=2)
    s["m_years"] = ParagraphStyle("t_m_years", fontName=i, fontSize=10, leading=13, textColor=SOFT, spaceAfter=2)
    s["m_fact"] = ParagraphStyle("t_m_fact", fontName=r, fontSize=9.5, leading=13, textColor=INK)
    s["m_story_h"] = ParagraphStyle("t_m_story_h", fontName=db, fontSize=9, leading=12, textColor=RED,
                                    spaceBefore=6, spaceAfter=3, leftIndent=14)
    s["m_story"] = ParagraphStyle("t_m_story", parent=s["body"], fontName=i, fontSize=10.5, leading=15.5,
                                  leftIndent=14, rightIndent=8, spaceAfter=4)
    s["m_author"] = ParagraphStyle("t_m_author", fontName=r, fontSize=8.5, leading=11, textColor=SOFT,
                                   alignment=2, spaceAfter=6)
    s["album_cap"] = ParagraphStyle("t_album_cap", fontName=i, fontSize=9.5, leading=12.5, textColor=INK,
                                    alignment=TA_CENTER)
    return s


def dropcap(markup, style):
    """Every chapter's first paragraph opens with a red initial, whatever the
    style of the rest of the book."""
    from reportlab.platypus import ImageAndFlowables
    if len(markup) < 80 or not markup[:1].isalpha():
        return Paragraph(markup, style)
    n = 2 if markup[1:2] in ("ʻ", "ʼ", "‘", "’", "'") else 1
    cap = B.DropCap(markup[:n], style)
    cap.draw = lambda: (cap.canv.setFillColor(RED), cap.canv.setFont(cap.font, cap.size),
                        cap.canv.drawString(0, 1.5, cap.letter))
    return ImageAndFlowables(cap, [Paragraph(markup[n:].lstrip(), style)], imageSide="left", imageLeftPadding=0,
                             imageRightPadding=3, imageTopPadding=0, imageBottomPadding=0)


def album(photos, st):
    """The family's own pictures of a generation, mounted three to a row."""
    cells = []
    for ph, name in photos:
        got = _plain(ph.image)
        if not got:
            continue
        buf, (w, h) = got
        box_w, box_h = TEXT_W / 3 - 0.9 * cm, 4.6 * cm
        k = min(box_w / w, box_h / h)
        img = B.Image(buf, width=w * k, height=h * k)
        note = " · ".join(B.clean(x) for x in (name, ph.when) if x)
        inner = Table([[img], [Paragraph(note, st["album_cap"])]], colWidths=[TEXT_W / 3 - 0.5 * cm])
        inner.setStyle(TableStyle([
            ("BACKGROUND", (0, 0), (-1, -1), MOUNT), ("BOX", (0, 0), (-1, -1), 0.6, PAPER_EDGE),
            ("ALIGN", (0, 0), (-1, -1), "CENTER"), ("VALIGN", (0, 0), (-1, -1), "MIDDLE"),
            ("TOPPADDING", (0, 0), (-1, -1), 6), ("BOTTOMPADDING", (0, 0), (-1, -1), 5),
        ]))
        cells.append(inner)
    if not cells:
        return []
    rows = [cells[n:n + 3] for n in range(0, len(cells), 3)]
    rows[-1] += [""] * (3 - len(rows[-1]))
    grid = Table(rows, colWidths=[TEXT_W / 3] * 3)
    grid.setStyle(TableStyle([("ALIGN", (0, 0), (-1, -1), "CENTER"), ("VALIGN", (0, 0), (-1, -1), "TOP"),
                              ("BOTTOMPADDING", (0, 0), (-1, -1), 10)]))
    return [CondPageBreak(7 * cm), Paragraph("Oila albomidan", st["album"]), grid]


GENERATION_KEYS = ("nasl-boshi", "avlod-")


def portrait(p):
    """The person's own picture: the profile photo, else the first in the album."""
    if p.photo:
        got = _plain(p.photo)
        if got:
            return got, None
    for ph in p.photos.all():
        if getattr(ph, "deleted_at", None):
            continue
        got = _plain(ph.image)
        if got:
            return got, ph.id
    return None, None


def member(p, st, t):
    """One person of a generation: picture, years, what they did, their
    own text and what the family remembers of them."""
    got, photo_id = portrait(p)
    head = [Paragraph(t(p.full_name), st["m_name"])]
    span = B.life_span(p)
    if span:
        head.append(Paragraph(B.clean(span), st["m_years"]))
    facts = [x for x in (p.occupation, p.location) if x]
    if facts:
        head.append(Paragraph(t(" · ".join(facts)), st["m_fact"]))
    if got:
        buf, (w, h) = got
        k = min(3.2 * cm / w, 4.2 * cm / h)
        img = Table([[B.Image(buf, width=w * k, height=h * k)]], colWidths=[w * k + 0.4 * cm])
        img.setStyle(TableStyle([
            ("BACKGROUND", (0, 0), (-1, -1), MOUNT), ("BOX", (0, 0), (-1, -1), 0.6, PAPER_EDGE),
            ("ALIGN", (0, 0), (-1, -1), "CENTER"), ("TOPPADDING", (0, 0), (-1, -1), 4),
            ("BOTTOMPADDING", (0, 0), (-1, -1), 4), ("LEFTPADDING", (0, 0), (-1, -1), 2),
            ("RIGHTPADDING", (0, 0), (-1, -1), 2),
        ]))
        top = Table([[img, head]], colWidths=[3.9 * cm, TEXT_W - 3.9 * cm])
        top.setStyle(TableStyle([("VALIGN", (0, 0), (-1, -1), "MIDDLE"), ("LEFTPADDING", (0, 0), (-1, -1), 0)]))
        out = [CondPageBreak(5.5 * cm), KeepTogether(top)]
    else:
        out = [CondPageBreak(3 * cm), KeepTogether(head)]
    for par in (p.bio or "").split("\n"):
        if par.strip():
            out.append(Paragraph(t(par), st["body"]))
    for s in p.stories.select_related("author").order_by("created_at"):
        title = " · ".join(t(x) for x in (s.title, s.when) if x)
        if title:
            out.append(Paragraph(title, st["m_story_h"]))
        for par in s.text.split("\n"):
            if par.strip():
                out.append(Paragraph(t(par), st["m_story"]))
        if s.author:
            who = s.author.get_full_name() or s.author.username
            out.append(Paragraph("— " + t(who), st["m_author"]))
    if len(out) > 2:            # a person with words of their own gets a rule after them
        out += [Spacer(1, 4), B.Ornament(2.5 * cm, color=GOLD), Spacer(1, 6)]
    else:
        out.append(Spacer(1, 10))
    return out, photo_id


def members(section, people, st, t, used_photos):
    """«Bu avlod vakillari»: every person of a generation chapter at length."""
    ids = [pid for pid in section.get("people") or [] if pid in people]
    if not ids:
        return []
    out = [CondPageBreak(6 * cm), Spacer(1, 6), Paragraph("BU AVLOD VAKILLARI", st["kicker"]),
           B.Ornament(3 * cm, color=GOLD), Spacer(1, 8)]
    for pid in ids:
        part, photo_id = member(people[pid], st, t)
        if photo_id:
            used_photos.add(photo_id)
        out += part
    return out


def contents_page(st):
    from reportlab.platypus.tableofcontents import TableOfContents
    toc = TableOfContents(dotsMinLevel=0)
    toc.levelStyles = [ParagraphStyle("t_toc", parent=st["body"], alignment=0, fontSize=11.5, leading=20,
                                      spaceAfter=2)]
    return [Spacer(1, 2 * cm), Paragraph("MUNDARIJA", st["kicker"]), B.Ornament(4 * cm, color=GOLD),
            Spacer(1, 14), toc]


def closing_page(st, t, code, verify_url, tree_url):
    import datetime
    out = [PageBreak(), Spacer(1, 3 * cm), Paragraph("KITOB HAQIDA", st["kicker"]), B.Ornament(4 * cm, color=GOLD),
           Spacer(1, 14),
           Paragraph("Bu kitob e-Shajara platformasida oilangiz shajarasidagi ma’lumotlar, oila a’zolari yozgan "
                     "xotiralar va tarixchilar tekshirgan tarixiy bloklar asosida tuzildi.", st["open"]),
           Spacer(1, 10)]
    if verify_url:
        verify = Table([[B.qr_drawing(verify_url, 3.2 * cm),
                         Paragraph(f"<b>Nusxa kodi: {B.clean(code)}</b><br/>Tuzilgan sana: "
                                   f"{B.long_date(datetime.date.today())}<br/>QR-kodni skanerlab, nusxa haqiqiyligini "
                                   f"tekshirishingiz mumkin.<br/>{B.clean(verify_url)}", st["fact_v"])]],
                       colWidths=[3.8 * cm, TEXT_W - 3.8 * cm])
        verify.setStyle(TableStyle([("VALIGN", (0, 0), (-1, -1), "MIDDLE"), ("LEFTPADDING", (0, 0), (-1, -1), 0)]))
        out += [verify, Spacer(1, 12)]
    if tree_url:
        out.append(Paragraph(f"e-Shajara · {B.clean(tree_url)}", st["small"]))
    return out


class TarixDoc(BaseDocTemplate):
    """The history as a book of its own: no free-book pages before it."""

    def __init__(self, buf, running_head, **kw):
        super().__init__(buf, pagesize=(PAGE_W, PAGE_H), leftMargin=MARGIN_X, rightMargin=MARGIN_X,
                         topMargin=MARGIN_TOP, bottomMargin=MARGIN_BOTTOM, **kw)
        self.tarix_title = running_head
        self.addPageTemplates(page_templates(self))

    def afterFlowable(self, flowable):
        if isinstance(flowable, B.ChapterMark) and flowable.toc:
            self.notify("TOCEntry", (0, B.clean(flowable.title), self.page, flowable.key))
            self.canv.addOutlineEntry(B.plain(flowable.title), flowable.key, level=0, closed=True)


def build(tree, content, *, code="", verify_url="", tree_url=""):
    """The PDF bytes of the «Avlodlar tarixi» volume alone."""
    people = B.Lineage(tree.root_person).people
    with B._BUILD_LOCK:
        B.use_theme("classic")
        story = chapter(content, people=people, standalone=True)
        st = styles()
        story += closing_page(st, lambda x: B.clean(B.typo(x)), code, verify_url, tree_url)
        family = content.get("family") or content.get("title", "") or tree.name
        buf = BytesIO()
        doc = TarixDoc(buf, f"{family} · Avlodlar tarixi", title=B.plain(f"{family} — Avlodlar tarixi"),
                       author="e-Shajara", subject="Avlodlar tarixi", creator="e-Shajara")
        doc.multiBuild(story)
        return buf.getvalue()


def chapter(content, people=None, standalone=False):
    """The flowables of the history volume. `people` maps a person id to the
    Person, for the album pages; without it there is no album. A
    `standalone` volume opens on its cover and has its own contents page
    and every generation's people at length."""
    st = styles()

    def t(text):
        return B.clean(B.typo(text))

    family = content.get("family") or content.get("title", "")
    stats = [(v, l) for v, l in content.get("stats") or []]
    cover_lines = [content.get("tagline", ""), content.get("subtitle", "")]
    cover = Plate(None, title=family, lines=[x for x in cover_lines if x], stats=stats, leather=True)
    if standalone:
        out = [cover, NextPageTemplate("tarix"), PageBreak()] + contents_page(st) + [PageBreak()]
    else:
        out = [NextPageTemplate("tarix_plate"), PageBreak(), B.ChapterMark("Avlodlar tarixi"), cover,
               NextPageTemplate("tarix"), PageBreak()]

    # the prologue on a page of its own
    opening = content.get("prologue") or {}
    if opening.get("text"):
        out += [Spacer(1, 3 * cm)]
        if opening.get("kicker"):
            out.append(Paragraph(t(opening["kicker"]).upper(), st["kicker"]))
        out.append(B.Ornament(4 * cm, color=GOLD))
        out.append(Spacer(1, 12))
        for n, line in enumerate(opening["text"]):
            if n == 0:
                out.append(dropcap(t(line), st["open"]))
            else:
                out.append(Paragraph(t(line), st["open"]))
        out += [Spacer(1, 10), B.Ornament(3 * cm, color=GOLD)]

    used_photos = set()
    for no, section in enumerate(content["sections"], start=1):
        kicker = f"{B.roman(no)} bob"
        field = picture_field(section.get("image")) if section.get("image") else None
        mark = [B.ChapterMark(f"{B.roman(no)}. {B.typo(section['title'])}")] if standalone else []
        if field is not None:
            cap = section["image"].get("title", "")
            if section["image"].get("source"):
                cap += " · " + section["image"]["source"]
            out += [NextPageTemplate("tarix_plate"), PageBreak()] + mark + [
                    Plate(field, kicker=kicker, title=B.typo(section["title"]), caption=B.typo(cap)),
                    NextPageTemplate("tarix"), PageBreak()]
        else:
            out += [PageBreak()] + mark + [Spacer(1, 1.2 * cm), Paragraph(kicker.upper(), st["kicker"]),
                    Paragraph(t(section["title"]), st["h1"]), B.Ornament(4 * cm, color=GOLD), Spacer(1, 10)]
        first_p = True
        for b in section.get("blocks", []):
            kind = b.get("t")
            if kind == "p":
                out.append(dropcap(t(b["text"]), st["body"]) if first_p else Paragraph(t(b["text"]), st["body"]))
                first_p = False
            elif kind == "h":
                out.append(CondPageBreak(3 * cm))
                out.append(Paragraph(t(b["text"]).upper(), st["h3"]))
            elif kind == "person":
                out.append(Paragraph(t(b["text"]), st["person"]))
            elif kind == "img":
                field_in = picture_field(b)
                if field_in is not None:
                    out.append(Mounted(field_in, B.typo(b.get("title", "")), B.typo(b.get("source", ""))))
            elif kind == "fact":
                box = Table([[[Paragraph("✦ " + t(b["title"]).upper(), st["fact_t"]),
                               Paragraph(t(b["text"]), st["fact_v"])]]], colWidths=[TEXT_W])
                box.setStyle(TableStyle([
                    ("BACKGROUND", (0, 0), (-1, -1), MOUNT), ("BOX", (0, 0), (-1, -1), 0.6, GOLD),
                    ("LEFTPADDING", (0, 0), (-1, -1), 12), ("RIGHTPADDING", (0, 0), (-1, -1), 12),
                    ("TOPPADDING", (0, 0), (-1, -1), 8), ("BOTTOMPADDING", (0, 0), (-1, -1), 9),
                ]))
                out += [Spacer(1, 4), KeepTogether(box), Spacer(1, 8)]
            elif kind == "list":
                out += [Paragraph(t(item), st["li"], bulletText="✦") for item in b.get("items", [])]
                out.append(Spacer(1, 6))
            elif kind == "table":
                head = b.get("head", [])
                rows = [[Paragraph(t(h).upper(), st["cell_head"]) for h in head]]
                rows += [[Paragraph(t(c), st["cell"]) for c in row] for row in b.get("rows", [])]
                if len(head) == 3 and section["key"] == "dunyoda":
                    widths = [1.4 * cm, None, 5.2 * cm]
                elif len(head) == 3 and section["key"] == "zamon":
                    widths = [3.4 * cm, (TEXT_W - 3.4 * cm) / 2, (TEXT_W - 3.4 * cm) / 2]
                else:
                    widths = [None] * len(head)
                table = Table(rows, colWidths=widths, repeatRows=1)
                table.setStyle(TableStyle([
                    ("LINEBELOW", (0, 0), (-1, 0), 0.9, GOLD), ("LINEBELOW", (0, 1), (-1, -1), 0.3, PAPER_EDGE),
                    ("ROWBACKGROUNDS", (0, 1), (-1, -1), [None, colors.Color(1, 0.98, 0.93, alpha=0.6)]),
                    ("TOPPADDING", (0, 0), (-1, -1), 4), ("BOTTOMPADDING", (0, 0), (-1, -1), 4),
                    ("VALIGN", (0, 0), (-1, -1), "TOP"),
                ]))
                out += [table, Spacer(1, 10)]
        if people and standalone and section.get("key", "").startswith(GENERATION_KEYS):
            out += members(section, people, st, t, used_photos)
        if people:
            photos = []
            for pid in section.get("people") or []:
                p = people.get(pid)
                if p is None:
                    continue
                for ph in p.photos.all():
                    if ph.id in used_photos or getattr(ph, "deleted_at", None):
                        continue
                    photos.append((ph, p.first_name))
                    used_photos.add(ph.id)
                    break        # one picture a person: more faces, not more of one face
                if len(photos) >= 6:
                    break
            out += album(photos, st)
    if content.get("note"):
        out += [Spacer(1, 14), B.Ornament(3 * cm, color=GOLD), Paragraph(t(content["note"]), st["small"])]
    if not standalone:
        out += [NextPageTemplate("body")]
    return out
