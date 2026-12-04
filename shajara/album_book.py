"""The class album as a printable book: the class picture and its names,
the teachers with the thanks they were given, every classmate's «then and
now», and the memories. Same fonts as the family book (book.py)."""
from io import BytesIO

from django.utils import timezone
from reportlab.lib import colors
from reportlab.lib.enums import TA_CENTER
from reportlab.lib.pagesizes import A4
from reportlab.lib.styles import ParagraphStyle
from reportlab.lib.units import cm
from reportlab.platypus import Image, KeepTogether, PageBreak, Paragraph, SimpleDocTemplate, Spacer, Table, TableStyle

from .book import book_fonts, book_image, clean

INK = colors.HexColor("#2b2418")
MUTED = colors.HexColor("#7a6a55")
GOLD = colors.HexColor("#b8892a")
PAPER = colors.HexColor("#fbf7ec")


def _styles():
    f = book_fonts()["names"]
    base = dict(fontName=f[0], textColor=INK, leading=15, fontSize=11)
    return {
        "title": ParagraphStyle("t", **{**base, "fontName": f[1], "fontSize": 30, "leading": 36, "alignment": TA_CENTER}),
        "year": ParagraphStyle("y", **{**base, "fontName": f[1], "fontSize": 64, "leading": 70, "alignment": TA_CENTER,
                                         "textColor": GOLD}),
        "sub": ParagraphStyle("s", **{**base, "fontSize": 14, "leading": 20, "alignment": TA_CENTER, "textColor": MUTED}),
        "h": ParagraphStyle("h", **{**base, "fontName": f[1], "fontSize": 20, "leading": 26, "spaceAfter": 10, "textColor": INK}),
        "body": ParagraphStyle("b", **base),
        "italic": ParagraphStyle("i", **{**base, "fontName": f[2], "textColor": INK}),
        "small": ParagraphStyle("sm", **{**base, "fontSize": 9, "leading": 12, "textColor": MUTED}),
        "name": ParagraphStyle("n", **{**base, "fontName": f[1], "fontSize": 10.5, "leading": 13, "alignment": TA_CENTER}),
        "cap": ParagraphStyle("c", **{**base, "fontSize": 8.5, "leading": 11, "alignment": TA_CENTER, "textColor": MUTED}),
    }


def square(field, size, sepia=False):
    """The middle square of a picture, sized for the page; None if it is gone."""
    if not field:
        return None
    try:
        from PIL import Image as PILImage, ImageOps
        with field.open("rb") as fh:
            img = PILImage.open(fh).convert("RGB")
            side = min(img.size)
            left, top = (img.width - side) // 2, (img.height - side) // 2
            img = img.crop((left, top, left + side, top + side))
            img.thumbnail((600, 600))
            if sepia:
                g = ImageOps.grayscale(img)
                img = ImageOps.colorize(g, "#3b2a18", "#f3e6c8")
            buf = BytesIO()
            img.save(buf, format="JPEG", quality=82)
        buf.seek(0)
        return Image(buf, width=size, height=size)
    except Exception:
        return None


def numbered_cover(album, tagged, max_w, max_h):
    """The class picture with a numbered circle on each named face."""
    try:
        from PIL import Image as PILImage, ImageDraw, ImageFont
        with album.cover.open("rb") as fh:
            img = PILImage.open(fh).convert("RGB")
            img.thumbnail((1600, 1600))
        d = ImageDraw.Draw(img)
        r = max(14, img.width // 36)
        try:
            font = ImageFont.truetype(book_fonts_path() or "arial.ttf", int(r * 1.15))
        except OSError:
            font = ImageFont.load_default()
        for i, c in enumerate(tagged, 1):
            x, y = c.face_tag.x * img.width, c.face_tag.y * img.height
            d.ellipse((x - r, y - r, x + r, y + r), fill=(184, 137, 42), outline="white", width=max(2, r // 6))
            d.text((x, y), str(i), fill="white", font=font, anchor="mm")
        buf = BytesIO()
        img.save(buf, format="JPEG", quality=85)
        buf.seek(0)
        k = min(max_w / img.width, max_h / img.height)
        return Image(buf, width=img.width * k, height=img.height * k)
    except Exception:
        return book_image(album.cover, max_w, max_h)


def book_fonts_path():
    """A bold TTF file for the numbers, when the PDF font came from a file."""
    from reportlab.pdfbase import pdfmetrics
    try:
        return pdfmetrics.getFont(book_fonts()["names"][1]).face.filename
    except Exception:
        return None


def _placeholder(size, letter, st):
    t = Table([[Paragraph(clean(letter), st["name"])]], colWidths=[size], rowHeights=[size])
    t.setStyle(TableStyle([("BACKGROUND", (0, 0), (-1, -1), colors.HexColor("#e6dcc6")),
                           ("VALIGN", (0, 0), (-1, -1), "MIDDLE"), ("ALIGN", (0, 0), (-1, -1), "CENTER")]))
    return t


def _person_cell(card, album, st, size):
    then = square(card.then_photo, size, sepia=True) or _placeholder(size, card.name[:1].upper(), st)
    now = square(card.now_photo, size) or _placeholder(size, "?", st)
    pics = Table([[then, now], [Paragraph(str(album.grad_year), st["cap"]), Paragraph("Hozir", st["cap"])]],
                 colWidths=[size + 4, size + 4])
    pics.setStyle(TableStyle([("ALIGN", (0, 0), (-1, -1), "CENTER"), ("LEFTPADDING", (0, 0), (-1, -1), 2),
                              ("RIGHTPADDING", (0, 0), (-1, -1), 2), ("TOPPADDING", (0, 0), (-1, -1), 1),
                              ("BOTTOMPADDING", (0, 0), (-1, -1), 1)]))
    lines = [pics, Spacer(1, 4), Paragraph(clean(card.name), st["name"])]
    extra = " · ".join(x for x in (card.about, card.place or (card.region if card.region != "Boshqa" else "")) if x)
    if extra:
        lines.append(Paragraph(clean(extra), st["cap"]))
    return lines


def _footer(album):
    def draw(canvas, doc):
        canvas.saveState()
        f = book_fonts()["names"]
        canvas.setFont(f[0], 8.5)
        canvas.setFillColor(MUTED)
        canvas.drawCentredString(A4[0] / 2, 1.2 * cm, f"{album.school} · {album.class_name} · {album.grad_year}   —   {doc.page}")
        canvas.restoreState()
    return draw


def _cover_page(canvas, doc):
    canvas.saveState()
    canvas.setFillColor(PAPER)
    canvas.rect(0, 0, A4[0], A4[1], stroke=0, fill=1)
    canvas.setStrokeColor(GOLD)
    canvas.setLineWidth(1.5)
    canvas.rect(1.2 * cm, 1.2 * cm, A4[0] - 2.4 * cm, A4[1] - 2.4 * cm, stroke=1, fill=0)
    canvas.restoreState()


def build_album_book(album):
    st = _styles()
    buf = BytesIO()
    doc = SimpleDocTemplate(buf, pagesize=A4, leftMargin=2 * cm, rightMargin=2 * cm, topMargin=2 * cm, bottomMargin=2 * cm,
                            title=f"{album.title} — {album.subtitle}", author="e-Shajara")
    width = A4[0] - 4 * cm
    cards = list(album.cards.select_related("face_tag").prefetch_related("thanks__author").order_by("name"))
    teachers = [c for c in cards if c.is_teacher]
    classmates = [c for c in cards if not c.is_teacher]
    story = []

    # --- cover
    story += [Spacer(1, 2.5 * cm), Paragraph("SINFDOSHLAR ALBOMI", st["sub"]), Spacer(1, 0.6 * cm),
              Paragraph(str(album.grad_year), st["year"]), Spacer(1, 0.4 * cm),
              Paragraph(clean(album.school), st["title"]), Paragraph(clean(album.class_name) + " sinfi", st["title"]),
              Spacer(1, 0.3 * cm), Paragraph(clean(album.city) if album.city else "", st["sub"]), Spacer(1, 0.8 * cm)]
    if album.cover:
        pic = book_image(album.cover, width, 11 * cm)
        if pic:
            story.append(pic)
    story += [Spacer(1, 0.6 * cm),
              Paragraph(f"{len(classmates)} sinfdosh · {len(teachers)} ustoz · {album.memories.count()} xotira", st["sub"]),
              PageBreak()]

    # --- who is who on the class picture
    tagged = sorted((c for c in cards if hasattr(c, "face_tag")), key=lambda c: (round(c.face_tag.y, 1), c.face_tag.x))
    if album.cover and tagged:
        story.append(Paragraph("Sinf surati", st["h"]))
        pic = numbered_cover(album, tagged, width, 12 * cm)
        if pic:
            story.append(pic)
        story += [Spacer(1, 0.4 * cm),
                  Paragraph(" · ".join(f"<b>{i}</b> {clean(c.name)}" for i, c in enumerate(tagged, 1)), st["body"]),
                  PageBreak()]

    # --- teachers
    if teachers:
        story.append(Paragraph("Ustozlarimiz", st["h"]))
        for t in teachers:
            pic = square(t.then_photo or t.now_photo, 3.2 * cm)
            text = [Paragraph(clean(t.name), st["h"]), Paragraph(clean(t.subject), st["small"])]
            for th in t.thanks.all()[:6]:
                who = th.author.get_full_name() or th.author.username if th.author else ""
                text += [Spacer(1, 4), Paragraph(f"«{clean(th.text)}»", st["italic"]),
                         Paragraph(f"— {clean(who)}", st["small"])]
            row = Table([[pic or "", text]], colWidths=[3.8 * cm, width - 3.8 * cm])
            row.setStyle(TableStyle([("VALIGN", (0, 0), (-1, -1), "TOP"), ("BOTTOMPADDING", (0, 0), (-1, -1), 12)]))
            story.append(KeepTogether(row))
        story.append(PageBreak())

    # --- classmates, then and now, two to a row
    if classmates:
        story.append(Paragraph("Sinfdoshlar: o'shanda va hozir", st["h"]))
        size = 3.6 * cm
        cells = [_person_cell(c, album, st, size) for c in classmates]
        rows = [cells[i:i + 2] + [""] * (2 - len(cells[i:i + 2])) for i in range(0, len(cells), 2)]
        grid = Table(rows, colWidths=[width / 2] * 2)
        grid.setStyle(TableStyle([("VALIGN", (0, 0), (-1, -1), "TOP"), ("ALIGN", (0, 0), (-1, -1), "CENTER"),
                                  ("BOTTOMPADDING", (0, 0), (-1, -1), 16)]))
        story.append(grid)

    # --- memories
    memories = list(album.memories.select_related("author").prefetch_related("tagged"))
    if memories:
        story += [PageBreak(), Paragraph("Esimizda", st["h"])]
        names = {c.user_id: c.name for c in cards if c.user_id}
        for m in reversed(memories):
            block = []
            if m.title:
                block.append(Paragraph(clean(m.title), ParagraphStyle("mt", parent=st["body"], fontName=book_fonts()["names"][1],
                                                                      fontSize=13, leading=17)))
            who = names.get(m.author_id) or (m.author.get_full_name() if m.author else "")
            meta = " · ".join(x for x in (who, m.when) if x)
            if meta:
                block.append(Paragraph(clean(meta), st["small"]))
            block += [Spacer(1, 4), Paragraph(clean(m.text).replace("\n", "<br/>"), st["body"])]
            pic = book_image(m.photo, width, 8 * cm) if m.photo else None
            if pic:
                block += [Spacer(1, 6), pic]
            tags = [t.name for t in m.tagged.all()]
            if tags:
                block.append(Paragraph("Bor edi: " + clean(", ".join(tags)), st["small"]))
            block.append(Spacer(1, 16))
            story.append(KeepTogether(block))

    story += [Spacer(1, 1 * cm),
              Paragraph(f"e-Shajara · Sinfdoshlar albomi · {timezone.localdate():%d.%m.%Y}", st["cap"])]
    doc.build(story, onFirstPage=_cover_page, onLaterPages=_footer(album))
    return buf.getvalue()
