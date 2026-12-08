"""The julefest ticket: a QR code and the PDF ticket attached to the confirmation e-mail.

Since the evening of 2026-12-08 a sign-up is a free ticket, and people need it to get in (Alexander).
The QR code holds SITE/billett#<token>; the door scans it with a phone camera and billett.html checks
it with the Lambda (POST /sjekk), which checks the person in.

Standard library only, like the rest of the Lambda: the QR encoder is written here (ISO/IEC 18004,
byte mode, after Project Nayuki's reference implementation), and the PDF is written by hand with the
standard Helvetica fonts, so nothing has to be installed or embedded. The title at the top of the
ticket is ticket-head.jpg beside this file (render-ticket-head.py makes it).
"""
import pathlib
import struct
import unicodedata
import zlib

# ---------- QR code ----------

# error-correction codewords per block, and blocks, for versions 1 to 40
_ECC_PER_BLOCK = {
    "L": (7, 10, 15, 20, 26, 18, 20, 24, 30, 18, 20, 24, 26, 30, 22, 24, 28, 30, 28, 28, 28, 28, 30, 30, 26, 28, 30, 30, 30, 30, 30, 30, 30, 30, 30, 30, 30, 30, 30, 30),
    "M": (10, 16, 26, 18, 24, 16, 18, 22, 22, 26, 30, 22, 22, 24, 24, 28, 28, 26, 26, 26, 26, 28, 28, 28, 28, 28, 28, 28, 28, 28, 28, 28, 28, 28, 28, 28, 28, 28, 28, 28),
    "Q": (13, 22, 18, 26, 18, 24, 18, 22, 20, 24, 28, 26, 24, 20, 30, 24, 28, 28, 26, 30, 28, 30, 30, 30, 30, 28, 30, 30, 30, 30, 30, 30, 30, 30, 30, 30, 30, 30, 30, 30),
    "H": (17, 28, 22, 16, 22, 28, 26, 26, 24, 28, 24, 28, 22, 24, 24, 30, 28, 28, 26, 28, 30, 24, 30, 30, 30, 30, 30, 30, 30, 30, 30, 30, 30, 30, 30, 30, 30, 30, 30, 30),
}
_BLOCKS = {
    "L": (1, 1, 1, 1, 1, 2, 2, 2, 2, 4, 4, 4, 4, 4, 6, 6, 6, 6, 7, 8, 8, 9, 9, 10, 12, 12, 12, 13, 14, 15, 16, 17, 18, 19, 19, 20, 21, 22, 24, 25),
    "M": (1, 1, 1, 2, 2, 4, 4, 4, 5, 5, 5, 8, 9, 9, 10, 10, 11, 13, 14, 16, 17, 17, 18, 20, 21, 23, 25, 26, 28, 29, 31, 33, 35, 37, 38, 40, 43, 45, 47, 49),
    "Q": (1, 1, 2, 2, 4, 4, 6, 6, 8, 8, 8, 10, 12, 16, 12, 17, 16, 18, 21, 20, 23, 23, 25, 27, 29, 34, 34, 35, 38, 40, 43, 45, 48, 51, 53, 56, 59, 62, 65, 68),
    "H": (1, 1, 2, 4, 4, 4, 5, 6, 8, 8, 11, 11, 16, 16, 18, 16, 19, 21, 25, 25, 25, 34, 30, 32, 35, 37, 40, 42, 45, 48, 51, 54, 57, 60, 63, 66, 70, 74, 77, 81),
}
_FORMAT_BITS = {"L": 1, "M": 0, "Q": 3, "H": 2}
_MASKS = (
    lambda x, y: (x + y) % 2 == 0,
    lambda x, y: y % 2 == 0,
    lambda x, y: x % 3 == 0,
    lambda x, y: (x + y) % 3 == 0,
    lambda x, y: (x // 3 + y // 2) % 2 == 0,
    lambda x, y: x * y % 2 + x * y % 3 == 0,
    lambda x, y: (x * y % 2 + x * y % 3) % 2 == 0,
    lambda x, y: ((x + y) % 2 + x * y % 3) % 2 == 0,
)


def _raw_modules(ver):
    n = (16 * ver + 128) * ver + 64
    if ver >= 2:
        a = ver // 7 + 2
        n -= (25 * a - 10) * a - 55
        if ver >= 7:
            n -= 36
    return n


def _data_codewords(ver, ecl):
    return _raw_modules(ver) // 8 - _ECC_PER_BLOCK[ecl][ver - 1] * _BLOCKS[ecl][ver - 1]


def _gf_mul(x, y):
    z = 0
    for i in reversed(range(8)):
        z = (z << 1) ^ ((z >> 7) * 0x11D)
        z ^= ((y >> i) & 1) * x
    return z


def _rs_divisor(degree):
    r = [0] * (degree - 1) + [1]
    root = 1
    for _ in range(degree):
        for j in range(degree):
            r[j] = _gf_mul(r[j], root)
            if j + 1 < degree:
                r[j] ^= r[j + 1]
        root = _gf_mul(root, 2)
    return r


def _rs_remainder(data, div):
    r = [0] * len(div)
    for b in data:
        f = b ^ r.pop(0)
        r.append(0)
        for i, c in enumerate(div):
            r[i] ^= _gf_mul(c, f)
    return r


def _penalty(m):
    n = len(m)
    score = 0
    for line in m + [list(col) for col in zip(*m)]:
        run = 1
        for a, b in zip(line, line[1:]):
            if a == b:
                run += 1
            else:
                if run >= 5:
                    score += run - 2
                run = 1
        if run >= 5:
            score += run - 2
        s = "0000" + "".join("1" if v else "0" for v in line) + "0000"   # the quiet zone is light
        for pat in ("10111010000", "00001011101"):
            at = s.find(pat)
            while at != -1:
                score += 40
                at = s.find(pat, at + 1)
    for y in range(n - 1):
        for x in range(n - 1):
            if m[y][x] == m[y][x + 1] == m[y + 1][x] == m[y + 1][x + 1]:
                score += 3
    dark, total = sum(map(sum, m)), n * n
    return score + ((abs(dark * 20 - total * 10) + total - 1) // total - 1) * 10


def qr(text, ecl="M"):
    """The QR code for text (UTF-8, byte mode, the smallest version that holds it) as rows of
    booleans, True for dark, without the quiet zone."""
    data = text.encode("utf-8")
    for ver in range(1, 41):
        cap = _data_codewords(ver, ecl) * 8
        if 4 + (8 if ver < 10 else 16) + 8 * len(data) <= cap:
            break
    else:
        raise ValueError("too long for a QR code")

    bits = []

    def put(val, n):
        bits.extend((val >> i) & 1 for i in reversed(range(n)))

    put(0b0100, 4)
    put(len(data), 8 if ver < 10 else 16)
    for b in data:
        put(b, 8)
    put(0, min(4, cap - len(bits)))
    put(0, -len(bits) % 8)
    pad = 0xEC
    while len(bits) < cap:
        put(pad, 8)
        pad ^= 0xEC ^ 0x11
    words = [int("".join(map(str, bits[i:i + 8])), 2) for i in range(0, cap, 8)]

    nblocks, ecclen = _BLOCKS[ecl][ver - 1], _ECC_PER_BLOCK[ecl][ver - 1]
    raw = _raw_modules(ver) // 8
    nshort, shortlen = nblocks - raw % nblocks, raw // nblocks
    div = _rs_divisor(ecclen)
    blocks, k = [], 0
    for i in range(nblocks):
        n = shortlen - ecclen + (0 if i < nshort else 1)
        dat = words[k:k + n]
        k += n
        ecc = _rs_remainder(dat, div)
        if i < nshort:
            dat = dat + [0]
        blocks.append(dat + ecc)
    stream = [blk[i] for i in range(len(blocks[0])) for j, blk in enumerate(blocks)
              if i != shortlen - ecclen or j >= nshort]

    size = ver * 4 + 17
    mod = [[False] * size for _ in range(size)]
    fn = [[False] * size for _ in range(size)]

    def setf(x, y, dark):
        mod[y][x] = dark
        fn[y][x] = True

    for i in range(size):
        setf(6, i, i % 2 == 0)
        setf(i, 6, i % 2 == 0)
    for cx, cy in ((3, 3), (size - 4, 3), (3, size - 4)):
        for dy in range(-4, 5):
            for dx in range(-4, 5):
                x, y = cx + dx, cy + dy
                if 0 <= x < size and 0 <= y < size:
                    setf(x, y, max(abs(dx), abs(dy)) not in (2, 4))
    if ver > 1:
        a = ver // 7 + 2
        step = (ver * 8 + a * 3 + 5) // (a * 4 - 4) * 2
        pos = sorted([size - 7 - i * step for i in range(a - 1)] + [6])
        last = len(pos) - 1
        for i, px in enumerate(pos):
            for j, py in enumerate(pos):
                if (i, j) in ((0, 0), (0, last), (last, 0)):
                    continue
                for dy in range(-2, 3):
                    for dx in range(-2, 3):
                        setf(px + dx, py + dy, max(abs(dx), abs(dy)) != 1)

    def draw_format(mask):
        d = _FORMAT_BITS[ecl] << 3 | mask
        rem = d
        for _ in range(10):
            rem = (rem << 1) ^ ((rem >> 9) * 0x537)
        fb = (d << 10 | rem) ^ 0x5412

        def bit(i):
            return (fb >> i) & 1 == 1

        for i in range(6):
            setf(8, i, bit(i))
        setf(8, 7, bit(6))
        setf(8, 8, bit(7))
        setf(7, 8, bit(8))
        for i in range(9, 15):
            setf(14 - i, 8, bit(i))
        for i in range(8):
            setf(size - 1 - i, 8, bit(i))
        for i in range(8, 15):
            setf(8, size - 15 + i, bit(i))
        setf(8, size - 8, True)

    draw_format(0)
    if ver >= 7:
        rem = ver
        for _ in range(12):
            rem = (rem << 1) ^ ((rem >> 11) * 0x1F25)
        vb = ver << 12 | rem
        for i in range(18):
            dark = (vb >> i) & 1 == 1
            p, q = size - 11 + i % 3, i // 3
            setf(p, q, dark)
            setf(q, p, dark)

    i, total, right = 0, len(stream) * 8, size - 1
    while right >= 1:
        if right == 6:
            right = 5
        for vert in range(size):
            for j in range(2):
                x = right - j
                y = size - 1 - vert if ((right + 1) & 2) == 0 else vert
                if not fn[y][x] and i < total:
                    mod[y][x] = (stream[i >> 3] >> (7 - (i & 7))) & 1 == 1
                    i += 1
        right -= 2

    def apply(mask):
        f = _MASKS[mask]
        for y in range(size):
            for x in range(size):
                if not fn[y][x] and f(x, y):
                    mod[y][x] = not mod[y][x]

    best, best_score = 0, None
    for mask in range(8):
        apply(mask)
        draw_format(mask)
        s = _penalty(mod)
        if best_score is None or s < best_score:
            best, best_score = mask, s
        apply(mask)
    apply(best)
    draw_format(best)
    return mod


def svg_path(m):
    """Path data for the dark modules, one unit per module: for <svg viewBox="0 0 n n">."""
    out = []
    for y, row in enumerate(m):
        x = 0
        while x < len(row):
            if row[x]:
                s = x
                while x < len(row) and row[x]:
                    x += 1
                out.append(f"M{s} {y}h{x - s}v1h{s - x}z")
            else:
                x += 1
    return "".join(out)


def png(m, scale=10, border=4):
    """A greyscale PNG of the code, scale px per module, with a light border of border modules."""
    n = len(m) + 2 * border
    rows = []
    for y in range(n):
        my = y - border
        px = bytearray()
        for x in range(n):
            mx = x - border
            dark = 0 <= my < len(m) and 0 <= mx < len(m) and m[my][mx]
            px += (b"\x00" if dark else b"\xff") * scale
        rows.append((b"\x00" + bytes(px)) * scale)

    def chunk(kind, data):
        return struct.pack(">I", len(data)) + kind + data + struct.pack(">I", zlib.crc32(kind + data) & 0xFFFFFFFF)

    w = n * scale
    return (b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", struct.pack(">IIBBBBB", w, w, 8, 0, 0, 0, 0))
            + chunk(b"IDAT", zlib.compress(b"".join(rows), 9)) + chunk(b"IEND", b""))


# ---------- the PDF ticket ----------

# Helvetica and Helvetica-Bold advance widths (1/1000 em) for WinAnsi codes 32 to 255, to centre text
_WIDTHS = {
    "R": (278,278,355,556,556,889,667,191,333,333,389,584,278,333,278,278,556,556,556,556,556,556,556,556,556,556,278,278,584,584,584,556,1015,667,667,722,722,667,611,778,722,278,500,667,556,833,722,778,667,778,722,667,611,722,667,944,667,667,611,278,278,278,469,556,333,556,556,500,556,556,278,556,556,222,222,500,222,833,556,556,556,556,333,500,278,556,500,722,500,500,500,334,260,334,584,634,744,0,222,556,333,1000,556,556,333,1000,667,333,1000,0,611,0,0,222,222,333,333,350,556,1000,333,1000,500,333,944,0,500,667,278,333,556,556,556,556,260,556,333,737,370,556,584,0,737,333,400,549,333,333,333,576,537,278,333,333,365,556,834,834,834,611,667,667,667,667,667,667,1000,722,667,667,667,667,278,278,278,278,722,722,778,778,778,778,778,584,778,722,722,722,722,667,667,611,556,556,556,556,556,556,889,500,556,556,556,556,278,278,278,278,556,556,556,556,556,556,556,549,611,556,556,556,556,500,556,500),
    "B": (278,333,474,556,556,889,722,238,333,333,389,584,278,333,278,278,556,556,556,556,556,556,556,556,556,556,333,333,584,584,584,611,975,722,722,722,722,667,611,778,722,278,556,722,611,833,722,778,667,778,722,667,611,722,667,944,667,667,611,333,278,333,584,556,333,556,611,556,611,556,333,611,611,278,278,556,278,889,611,611,611,611,389,556,333,611,556,778,556,556,500,389,280,389,584,722,744,0,278,556,500,1000,556,556,333,1000,667,333,1000,0,611,0,0,278,278,500,500,350,556,1000,333,1000,556,333,944,0,500,667,278,333,556,556,556,556,280,556,333,737,370,556,584,0,737,333,400,549,333,333,333,576,556,278,333,333,365,556,834,834,834,611,722,722,722,722,722,722,1000,722,667,667,667,667,278,278,278,278,722,722,778,778,778,778,778,584,778,722,722,722,722,667,667,611,556,556,556,556,556,556,889,556,556,556,556,556,278,278,278,278,611,611,611,611,611,611,611,549,611,611,611,611,611,556,611,556),
}

PAGE_BG = (0x09, 0x09, 0x0B)
CARD = (0x14, 0x14, 0x18)      # ticket-head.jpg is drawn on this colour
EDGE = (0x2A, 0x2A, 0x32)
WHITE = (0xFF, 0xFF, 0xFF)
GREY = (0x8E, 0x8E, 0x97)
SOFT = (0xB4, 0xB4, 0xBD)
ICE = (0xA9, 0xC6, 0xEE)
DASH = (0x3A, 0x3A, 0x44)
INK = (0x09, 0x09, 0x0B)

_HEAD = pathlib.Path(__file__).resolve().parent / "ticket-head.jpg"


def _n(v):
    return ("%.2f" % v).rstrip("0").rstrip(".")


def _rgb(c, stroke=False):
    return " ".join(_n(v / 255) for v in c) + (" RG" if stroke else " rg")


def _enc(text):
    """text as WinAnsi bytes; what WinAnsi lacks becomes its plain letter, or ?"""
    out = bytearray()
    for ch in text:
        try:
            out += ch.encode("cp1252")
        except UnicodeEncodeError:
            out += unicodedata.normalize("NFKD", ch).encode("ascii", "ignore") or b"?"
    return bytes(out)


def _width(raw, bold, size, spacing=0.0):
    w = _WIDTHS["B" if bold else "R"]
    return sum(w[b - 32] if b >= 32 else 0 for b in raw) * size / 1000 + spacing * max(len(raw) - 1, 0)


def _rrect(x, y, w, h, r):
    k = 0.5523 * r
    p = [(x + r, y, "m"), (x + w - r, y, "l"), (x + w - r + k, y, x + w, y + r - k, x + w, y + r, "c"),
         (x + w, y + h - r, "l"), (x + w, y + h - r + k, x + w - r + k, y + h, x + w - r, y + h, "c"),
         (x + r, y + h, "l"), (x + r - k, y + h, x, y + h - r + k, x, y + h - r, "c"),
         (x, y + r, "l"), (x, y + r - k, x + r - k, y, x + r, y, "c")]
    return " ".join(" ".join(_n(v) for v in seg[:-1]) + " " + seg[-1] for seg in p) + " h"


def _circle(cx, cy, r):
    k = 0.5523 * r
    return (f"{_n(cx + r)} {_n(cy)} m {_n(cx + r)} {_n(cy + k)} {_n(cx + k)} {_n(cy + r)} {_n(cx)} {_n(cy + r)} c "
            f"{_n(cx - k)} {_n(cy + r)} {_n(cx - r)} {_n(cy + k)} {_n(cx - r)} {_n(cy)} c "
            f"{_n(cx - r)} {_n(cy - k)} {_n(cx - k)} {_n(cy - r)} {_n(cx)} {_n(cy - r)} c "
            f"{_n(cx + k)} {_n(cy - r)} {_n(cx + r)} {_n(cy - k)} {_n(cx + r)} {_n(cy)} c h")


def _half(cx, cy, r, d):
    """The half circle bulging to the side d (1 right, -1 left), as an open path."""
    k = 0.5523 * r
    return (f"{_n(cx)} {_n(cy - r)} m {_n(cx + d * k)} {_n(cy - r)} {_n(cx + d * r)} {_n(cy - k)} {_n(cx + d * r)} {_n(cy)} c "
            f"{_n(cx + d * r)} {_n(cy + k)} {_n(cx + d * k)} {_n(cy + r)} {_n(cx)} {_n(cy + r)} c")


def _sparkle(cx, cy, s):
    """The four-point sparkle from the page (its SVG path, 24 units), s points across."""
    pts = [(12, 0), (12.6, 7, 17, 11.4, 24, 12), (17, 12.6, 12.6, 17, 12, 24),
           (11.4, 17, 7, 12.6, 0, 12), (7, 11.4, 11.4, 7, 12, 0)]
    f = s / 24

    def xy(px, py):
        return f"{_n(cx + (px - 12) * f)} {_n(cy - (py - 12) * f)}"

    out = [xy(*pts[0]) + " m"]
    for seg in pts[1:]:
        out.append(" ".join(xy(seg[i], seg[i + 1]) for i in (0, 2, 4)) + " c")
    return " ".join(out) + " h f"


def _jpeg_size(b):
    i = 2
    while i + 9 < len(b):
        if b[i] != 0xFF:
            i += 1
            continue
        marker = b[i + 1]
        if marker in (0xC0, 0xC1, 0xC2):
            h, w = struct.unpack(">HH", b[i + 5:i + 9])
            return w, h
        if marker == 0xFF:
            i += 1
            continue
        i += 2 + struct.unpack(">H", b[i + 2:i + 4])[0]
    raise ValueError("no JPEG size")


def pdf(*, code, name, group, phone, number, event, tagline, when, dress, label, need):
    """The ticket as a one-page PDF (340 x 680 pt): the title, the event, a QR code of code, and
    the person."""
    W, H = 340, 680
    head = _HEAD.read_bytes()
    hw, hh = _jpeg_size(head)
    c = []                      # content stream, in points from the bottom left

    def text(t, top, size, color, bold=False, spacing=0.0, fit=None):
        raw = _enc(t)
        if fit:
            while size > 8 and _width(raw, bold, size, spacing) > fit:
                size -= 0.5
        x = (W - _width(raw, bold, size, spacing)) / 2
        esc = raw.replace(b"\\", b"\\\\").replace(b"(", b"\\(").replace(b")", b"\\)")
        c.append(f"BT /{'F2' if bold else 'F1'} {_n(size)} Tf {_rgb(color)} {_n(spacing)} Tc "
                 f"{_n(x)} {_n(H - top)} Td (".encode() + esc + b") Tj ET")

    cx, cy, cw, ch, cr = 16, 16, W - 32, H - 32, 20
    c.append(f"{_rgb(PAGE_BG)} 0 0 {W} {H} re f".encode())
    c.append(f"{_rgb(CARD)} {_rrect(cx, cy, cw, ch, cr)} f".encode())
    c.append(f"{_rgb(EDGE, True)} 0.8 w {_rrect(cx, cy, cw, ch, cr)} S".encode())

    # the title, with the page's sparkles around it
    iw = 252
    ih = iw * hh / hw
    top = 44
    c.append(f"q {_n(iw)} 0 0 {_n(ih)} {_n((W - iw) / 2)} {_n(H - top - ih)} cm /Im1 Do Q".encode())
    c.append(f"{_rgb(WHITE)}".encode())
    for sx, sy, ss in ((52, 50, 11), (292, 62, 14), (300, 150, 9), (44, 146, 8)):
        c.append(_sparkle(sx, H - sy, ss).encode())

    t = top + ih
    text(tagline.upper(), t + 26, 7.5, GREY, spacing=1.2, fit=cw - 40)
    text(when, t + 50, 12.5, WHITE, bold=True, fit=cw - 40)
    text(dress, t + 67, 10, SOFT, fit=cw - 40)

    # the tear line, with a notch in each side
    py = H - (t + 92)
    c.append(f"{_rgb(PAGE_BG)} {_circle(cx, py, 11)} f {_circle(cx + cw, py, 11)} f".encode())
    c.append(f"{_rgb(EDGE, True)} 0.8 w {_half(cx, py, 11, 1)} S {_half(cx + cw, py, 11, -1)} S".encode())
    c.append(f"{_rgb(DASH, True)} 1.2 w [3 4] 0 d {_n(cx + 22)} {_n(py)} m {_n(cx + cw - 22)} {_n(py)} l S [] 0 d".encode())

    t += 92
    text(label, t + 32, 9, ICE, bold=True, spacing=2.4)

    # the QR code on a white square
    m = qr(code)
    qs, pad = 196, 14
    qx, qtop = (W - qs) / 2, t + 46
    c.append(f"{_rgb(WHITE)} {_rrect(qx, H - qtop - qs, qs, qs, 14)} f".encode())
    u = (qs - 2 * pad) / len(m)
    runs = []
    for y, row in enumerate(m):
        x = 0
        while x < len(row):
            if row[x]:
                s = x
                while x < len(row) and row[x]:
                    x += 1
                runs.append(f"{_n(qx + pad + s * u)} {_n(H - qtop - pad - (y + 1) * u)} {_n((x - s) * u + 0.02)} {_n(u + 0.02)} re")
            else:
                x += 1
    c.append((f"{_rgb(INK)} " + " ".join(runs) + " f").encode())

    t = qtop + qs
    text(number, t + 24, 9.5, GREY, bold=True, spacing=1.6)
    text(name, t + 58, 21, WHITE, bold=True, fit=cw - 36)
    text(group, t + 82, 14, ICE, bold=True, fit=cw - 36)
    text(phone, t + 101, 10.5, GREY)
    text(need, H - cy - 26, 9.5, SOFT, fit=cw - 36)

    stream = zlib.compress(b"\n".join(c), 9)
    objs = [
        b"<< /Type /Catalog /Pages 2 0 R >>",
        b"<< /Type /Pages /Kids [3 0 R] /Count 1 >>",
        (f"<< /Type /Page /Parent 2 0 R /MediaBox [0 0 {W} {H}] /Contents 4 0 R "
         "/Resources << /Font << /F1 5 0 R /F2 6 0 R >> /XObject << /Im1 7 0 R >> >> >>").encode(),
        b"<< /Length %d /Filter /FlateDecode >>\nstream\n" % len(stream) + stream + b"\nendstream",
        b"<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica /Encoding /WinAnsiEncoding >>",
        b"<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica-Bold /Encoding /WinAnsiEncoding >>",
        (b"<< /Type /XObject /Subtype /Image /Width %d /Height %d /ColorSpace /DeviceRGB "
         b"/BitsPerComponent 8 /Filter /DCTDecode /Length %d >>\nstream\n" % (hw, hh, len(head)) + head + b"\nendstream"),
        b"<< /Title (" + _enc(f"{event}, billett").replace(b"(", b"\\(").replace(b")", b"\\)")
        + b") /Author (Frostline) /Creator (frostlinenorge.no) >>",
    ]
    out = bytearray(b"%PDF-1.4\n%\xe2\xe3\xcf\xd3\n")
    offsets = []
    for i, body in enumerate(objs, 1):
        offsets.append(len(out))
        out += b"%d 0 obj\n" % i + body + b"\nendobj\n"
    xref = len(out)
    out += b"xref\n0 %d\n0000000000 65535 f \n" % (len(objs) + 1)
    out += b"".join(b"%010d 00000 n \n" % o for o in offsets)
    out += b"trailer\n<< /Size %d /Root 1 0 R /Info %d 0 R >>\nstartxref\n%d\n%%%%EOF\n" % (len(objs) + 1, len(objs), xref)
    return bytes(out)
