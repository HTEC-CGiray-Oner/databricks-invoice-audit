"""A minimal document writer: A4 pages with text, lines and filled boxes, saved either as a real PDF (text layer,
standard Helvetica fonts, no dependencies) or as a "scanned" PDF (each page rendered to a noisy greyscale image
with Pillow, no text layer), so a parser has to read it with OCR.
Tables are drawn with real grid lines, so a document parser sees them as tables."""
import os
import random

A4 = (595, 842)
FONTS = {"F1": "Helvetica", "F2": "Helvetica-Bold"}


def _esc(text: str) -> str:
    return text.replace("\\", "\\\\").replace("(", "\\(").replace(")", "\\)")


class Pdf:
    def __init__(self, title: str):
        self.title = title
        self.pages: list[list[tuple]] = []
        self.new_page()

    def new_page(self):
        self.pages.append([])
        self.y = A4[1] - 50

    @property
    def ops(self) -> list[tuple]:
        return self.pages[-1]

    # -- primitives (PDF points, origin bottom-left) ------------------------------------------
    def text(self, x: float, y: float, s: str, size: float = 9, bold: bool = False):
        self.ops.append(("text", x, y, s, size, bold))

    def line(self, x1: float, y1: float, x2: float, y2: float, width: float = 0.5):
        self.ops.append(("line", x1, y1, x2, y2, width))

    def rect_fill(self, x: float, y: float, w: float, h: float, grey: float = 0.9):
        self.ops.append(("rect", x, y, w, h, grey))

    # -- flowing helpers ------------------------------------------------------------------
    def ensure(self, height: float):
        if self.y - height < 50:
            self.new_page()

    def para(self, s: str, size: float = 9, bold: bool = False, x: float = 50, gap: float = 4, width: int = 105):
        """Writes a paragraph, wrapping at about `width` characters."""
        words, line, lines = s.split(), "", []
        for word in words:
            if len(line) + len(word) + 1 > width:
                lines.append(line)
                line = word
            else:
                line = f"{line} {word}".strip()
        if line:
            lines.append(line)
        for ln in lines:
            self.ensure(size + 3)
            self.text(x, self.y, ln, size, bold)
            self.y -= size + 3
        self.y -= gap

    def table(self, headers: list[str], rows: list[list[str]], widths: list[float], x: float = 40,
              size: float = 7.5, row_h: float = 13, repeat_header: bool = True):
        """A grid table; breaks across pages and repeats the header row on each page."""
        def header():
            self.rect_fill(x, self.y - row_h + 3, sum(widths), row_h, 0.88)
            self._row(headers, widths, x, size, row_h, bold=True)

        self.ensure(row_h * 3)
        header()
        for r in rows:
            if self.y - row_h < 50:
                self.new_page()
                if repeat_header:
                    header()
            self._row(r, widths, x, size, row_h)
        self.y -= 8

    def _row(self, cells, widths, x, size, row_h, bold=False):
        top, bottom = self.y + 3, self.y - row_h + 3
        cx = x
        for cell, w in zip(cells, widths):
            self.text(cx + 3, self.y - row_h + 7, str(cell), size, bold)
            self.line(cx, top, cx, bottom)
            cx += w
        self.line(cx, top, cx, bottom)
        self.line(x, top, cx, top)
        self.line(x, bottom, cx, bottom)
        self.y -= row_h

    def _with_footer(self):
        n = len(self.pages)
        return [ops + [("text", 500, 25, f"Page {i} of {n}", 7, False)] for i, ops in enumerate(self.pages, 1)]

    # -- output: real PDF -----------------------------------------------------------------
    def save(self, path: str):
        objs: list[bytes] = []

        def add(body: str | bytes) -> int:
            objs.append(body.encode("latin-1") if isinstance(body, str) else body)
            return len(objs)

        def stream_of(ops):
            out = []
            for op in ops:
                if op[0] == "text":
                    _, x, y, s, size, bold = op
                    out.append(f"BT /{'F2' if bold else 'F1'} {size} Tf {x:.1f} {y:.1f} Td ({_esc(s)}) Tj ET")
                elif op[0] == "line":
                    _, x1, y1, x2, y2, w = op
                    out.append(f"{w} w {x1:.1f} {y1:.1f} m {x2:.1f} {y2:.1f} l S")
                else:
                    _, x, y, w, h, g = op
                    out.append(f"{g} g {x:.1f} {y:.1f} {w:.1f} {h:.1f} re f 0 g")
            return "\n".join(out).encode("latin-1")

        catalog = add("")  # placeholders, filled below
        pages_id = add("")
        font_ids = {k: add(f"<< /Type /Font /Subtype /Type1 /BaseFont /{v} /Encoding /WinAnsiEncoding >>")
                    for k, v in FONTS.items()}
        fonts = " ".join(f"/{k} {i} 0 R" for k, i in font_ids.items())
        kids = []
        for ops in self._with_footer():
            stream = stream_of(ops)
            content = add(b"<< /Length %d >>\nstream\n" % len(stream) + stream + b"\nendstream")
            kids.append(add(f"<< /Type /Page /Parent {pages_id} 0 R /MediaBox [0 0 {A4[0]} {A4[1]}] "
                            f"/Resources << /Font << {fonts} >> >> /Contents {content} 0 R >>"))
        objs[catalog - 1] = f"<< /Type /Catalog /Pages {pages_id} 0 R >>".encode()
        objs[pages_id - 1] = (f"<< /Type /Pages /Kids [{' '.join(f'{k} 0 R' for k in kids)}] "
                              f"/Count {len(kids)} >>").encode()
        info = add(f"<< /Title ({_esc(self.title)}) /Producer (synthetic data_gen) >>")

        out = bytearray(b"%PDF-1.4\n")
        offsets = []
        for i, body in enumerate(objs, 1):
            offsets.append(len(out))
            out += b"%d 0 obj\n" % i + body + b"\nendobj\n"
        xref = len(out)
        out += b"xref\n0 %d\n0000000000 65535 f \n" % (len(objs) + 1)
        for off in offsets:
            out += b"%010d 00000 n \n" % off
        out += (b"trailer\n<< /Size %d /Root %d 0 R /Info %d 0 R >>\nstartxref\n%d\n%%%%EOF\n"
                % (len(objs) + 1, catalog, info, xref))
        with open(path, "wb") as f:
            f.write(out)

    # -- output: scanned copy -------------------------------------------------------------
    def save_scan(self, path: str, dpi: int = 150, seed: int = 7, stamp: str | None = None):
        """Renders each page as a greyscale image with scanner noise, a slight skew and an optional rubber stamp,
        and saves the images as an image-only PDF (no text layer)."""
        import numpy as np
        from matplotlib import get_data_path
        from PIL import Image, ImageDraw, ImageFilter, ImageFont

        rnd = random.Random(seed)
        k = dpi / 72
        ttf = os.path.join(get_data_path(), "fonts", "ttf")
        fonts = {}

        def font(size, bold):
            key = (round(size * k), bold)
            if key not in fonts:
                fonts[key] = ImageFont.truetype(os.path.join(ttf, "DejaVuSans-Bold.ttf" if bold else
                                                             "DejaVuSans.ttf"), key[0])
            return fonts[key]

        images = []
        for i, ops in enumerate(self._with_footer()):
            W, H = int(A4[0] * k), int(A4[1] * k)
            img = Image.new("L", (W, H), 255)
            d = ImageDraw.Draw(img)
            for op in ops:
                if op[0] == "rect":
                    _, x, y, w, h, g = op
                    d.rectangle([x * k, (A4[1] - y - h) * k, (x + w) * k, (A4[1] - y) * k], fill=int(255 * g))
            for op in ops:
                if op[0] == "line":
                    _, x1, y1, x2, y2, w = op
                    d.line([x1 * k, (A4[1] - y1) * k, x2 * k, (A4[1] - y2) * k], fill=40, width=max(1, round(w * k)))
                elif op[0] == "text":
                    _, x, y, s, size, bold = op
                    d.text((x * k, (A4[1] - y) * k), s, fill=25, font=font(size * 0.92, bold), anchor="ls")
            if stamp and i == 0:
                st = Image.new("L", (int(260 * k), int(60 * k)), 0)
                sd = ImageDraw.Draw(st)
                sd.rectangle([2, 2, st.width - 3, st.height - 3], outline=255, width=max(2, round(2 * k)))
                sd.text((st.width / 2, st.height / 2), stamp, fill=255, font=font(13, True), anchor="mm")
                st = st.rotate(rnd.uniform(-12, -6), expand=True)
                ink = Image.new("L", st.size, 110)
                img.paste(ink, (int(330 * k), int(70 * k)), st)
            arr = np.asarray(img).astype(np.float32)
            arr += np.random.default_rng(seed + i).normal(0, 14, arr.shape)
            arr = np.clip(arr * rnd.uniform(0.93, 0.98) + 8, 0, 255).astype(np.uint8)
            img = Image.fromarray(arr).filter(ImageFilter.GaussianBlur(0.6))
            img = img.rotate(rnd.uniform(-0.8, 0.8), fillcolor=235, resample=Image.BICUBIC)
            images.append(img)
        images[0].save(path, save_all=True, append_images=images[1:], resolution=dpi)
