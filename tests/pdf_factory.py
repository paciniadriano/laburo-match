"""Build tiny, valid text PDFs in memory, so tests can make an 11-page CV without a library."""

# A tab in a line becomes this gap, in thousandths of the font size (22 pt at 11 pt): wide like
# the stretched spaces of justified text, which pdfminer's default `char_margin` splits apart.
JUSTIFIED_GAP = 2000


def _show_line(line: str) -> str:
    """A `TJ` operator: in its array, a negative number moves the next glyph to the right."""
    parts = (part.replace("(", "").replace(")", "") for part in line.split("\t"))
    return "[" + f" -{JUSTIFIED_GAP} ".join(f"({part})" for part in parts) + "] TJ"


def make_pdf(pages: list[str], mod_date: str = "", links: tuple[str, ...] = ()) -> bytes:
    """One page per string, each line in Helvetica. Offsets in the xref table are exact.

    `mod_date` ("D:20140206094544") adds an /Info dictionary saying when the PDF was saved.
    `links` puts one clickable area per address on the first page, over no text: what a
    template does when it shows "GitHub" and keeps the address only in the link.
    """
    count = len(pages)
    page_ids = [4 + 2 * i for i in range(count)]
    link_ids = [4 + 2 * count + i for i in range(len(links))]
    annots = f" /Annots [{' '.join(f'{i} 0 R' for i in link_ids)}]" if links else ""
    objects = [
        "<< /Type /Catalog /Pages 2 0 R >>",
        f"<< /Type /Pages /Kids [{' '.join(f'{i} 0 R' for i in page_ids)}] /Count {count} >>",
        "<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica >>",
    ]
    for number, (page_id, text) in enumerate(zip(page_ids, pages, strict=True)):
        lines = "".join(f"{_show_line(line)} 0 -14 Td " for line in text.split("\n"))
        stream = f"BT /F1 11 Tf 50 780 Td {lines}ET"
        objects.append(
            f"<< /Type /Page /Parent 2 0 R /MediaBox [0 0 595 842] "
            f"/Resources << /Font << /F1 3 0 R >> >> /Contents {page_id + 1} 0 R"
            f"{annots if number == 0 else ''} >>"
        )
        objects.append(f"<< /Length {len(stream)} >>\nstream\n{stream}\nendstream")
    for link in links:
        objects.append(
            "<< /Type /Annot /Subtype /Link /Rect [50 760 150 780] /Border [0 0 0] "
            f"/A << /S /URI /URI ({link}) >> >>"
        )
    info = ""
    if mod_date:
        objects.append(f"<< /ModDate ({mod_date}) >>")
        info = f" /Info {len(objects)} 0 R"

    out = bytearray(b"%PDF-1.4\n")
    offsets = []
    for number, body in enumerate(objects, start=1):
        offsets.append(len(out))
        out += f"{number} 0 obj\n{body}\nendobj\n".encode("latin-1")
    xref = len(out)
    out += f"xref\n0 {len(objects) + 1}\n0000000000 65535 f \n".encode()
    out += "".join(f"{offset:010d} 00000 n \n" for offset in offsets).encode()
    trailer = f"<< /Size {len(objects) + 1} /Root 1 0 R{info} >>"
    out += f"trailer\n{trailer}\nstartxref\n{xref}\n%%EOF\n".encode()
    return bytes(out)


CV_PAGE = "\n".join(
    [
        "Experience",
        "Frontend Engineer at Example Studio, 2020 to 2024.",
        "Built a design system in React and TypeScript used by six product teams.",
        "Moved the main dashboard from REST polling to GraphQL subscriptions.",
        "Mentored two junior developers and reviewed most pull requests.",
    ]
)
