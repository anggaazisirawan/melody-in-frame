#!/usr/bin/env python3
"""Your Melody — a SYMPHONY Prelude presentation card.

Writes one 1024x1024 PNG to $MAKEFUN_OUTPUT_DIR/entry.png (default /output).

The card is drawn from scratch with the standard library: a midnight-navy field,
a gold hairline frame, a Didot masthead, the Melody No. line, and the entrant's
eight derived notes engraved on a five-line staff (G clef, filled note heads,
stems, flags and beams) with the note names letter-spaced beneath them.

Type is drawn from atlas.bin, a coverage-map atlas of the glyphs this card uses,
baked once from the site's own typefaces so the entry needs no font at run time.
Everything else — the gradient, the glow, the frame, the staff, the note heads,
stems, flags and beams — is computed here with analytic antialiasing.
"""
import json
import os
import struct
import sys
import zlib
from array import array

# --------------------------------------------------------------------------
# The melody. SYMPHONY's public recipe derives it from the address itself:
# keccak-256 of the twenty address bytes gives h; note i is SCALE[h[i] % 10],
# and it lasts 0.5 beat when h[8+i] is even, 1 beat when it is odd.
# --------------------------------------------------------------------------
ADDRESS = "0x1B73E26Db91f8a7F667FE22A26fc1912dcD39814"
NOTES = ["A5", "A5", "D5", "D5", "D4", "A5", "D4", "E4"]
BEATS = [0.5, 1.0, 0.5, 0.5, 1.0, 0.5, 1.0, 1.0]

# A Prelude Pass number is minted by the site when the address registers, so an
# unregistered address has none. The card says that in the site's own terms
# rather than inventing a number.
MELODY_NO = None
NO_CAPTION = "ASSIGNED ON PRELUDE REGISTRATION"

# --- palette, from the site's stylesheet ------------------------------------
BG_TOP = (6, 10, 26)
BG_MID = (10, 17, 40)
BG_LOW = (5, 8, 20)
CARD = (13, 24, 57)
LINE = (44, 60, 112)
FRAME2 = (58, 76, 130)
RULE = (52, 70, 126)
STAFF = (104, 122, 172)
GOLD = (212, 175, 55)
GOLD2 = (240, 212, 122)
TEXT = (238, 241, 255)
MUTED = (154, 167, 205)

# treble staff: the bottom line (E4) is step 0, one step is half a line gap
POS = {"C4": -2, "D4": -1, "E4": 0, "F4": 1, "G4": 2, "A4": 3, "B4": 4,
       "C5": 5, "D5": 6, "E5": 7, "F5": 8, "G5": 9, "A5": 10}

W = H = 1024


# --------------------------------------------------------------------------
# the atlas
# --------------------------------------------------------------------------
class Atlas:
    def __init__(self, path):
        with open(path, "rb") as fh:
            raw = zlib.decompress(fh.read())
        if raw[:5] != b"MFGA1":
            raise ValueError("not an atlas: %s" % path)
        n = struct.unpack(">I", raw[5:9])[0]
        self.styles = json.loads(raw[9:9 + n].decode())["styles"]
        self.blob = raw[9 + n:]

    def glyph(self, style, ch):
        meta = self.styles[style]
        g = meta["glyphs"].get(ch) or meta["glyphs"][" "]
        adv, left, top, w, h, off = g
        return adv, left, top, w, h, self.blob[off:off + w * h]

    def length(self, style, text, tracking=0.0):
        total = 0.0
        for i, ch in enumerate(text):
            total += self.glyph(style, ch)[0]
            if i + 1 < len(text):
                total += tracking
        return total


# --------------------------------------------------------------------------
# canvas: coverage-blended drawing over an interleaved float RGB buffer
# --------------------------------------------------------------------------
class Canvas:
    def __init__(self, w, h):
        self.w, self.h = w, h
        self.buf = array("f", bytes(4 * 3 * w * h))

    def put(self, i, rgb, a):
        if a <= 0.0:
            return
        buf = self.buf
        if a >= 1.0:
            buf[i], buf[i + 1], buf[i + 2] = rgb[0], rgb[1], rgb[2]
            return
        b = 1.0 - a
        buf[i] = buf[i] * b + rgb[0] * a
        buf[i + 1] = buf[i + 1] * b + rgb[1] * a
        buf[i + 2] = buf[i + 2] * b + rgb[2] * a

    # -- field -----------------------------------------------------------
    def background(self, gx, gy, gr, glow_rgb, glow_strength):
        w, h, buf = self.w, self.h, self.buf
        gr = float(gr)
        for y in range(h):
            t = y / (h - 1.0)
            if t < 0.55:
                k = t / 0.55
                row = [BG_TOP[c] + (BG_MID[c] - BG_TOP[c]) * k for c in range(3)]
            else:
                k = (t - 0.55) / 0.45
                row = [BG_MID[c] + (BG_LOW[c] - BG_MID[c]) * k for c in range(3)]
            base = y * w * 3
            dyy = (y - gy) / gr
            for x in range(w):
                dx = (x - gx) / gr
                d2 = dx * dx + dyy * dyy
                i = base + x * 3
                if d2 < 1.0:
                    f = 1.0 - d2
                    g = glow_strength * f * f
                    buf[i] = row[0] + glow_rgb[0] * g
                    buf[i + 1] = row[1] + glow_rgb[1] * g
                    buf[i + 2] = row[2] + glow_rgb[2] * g
                else:
                    buf[i], buf[i + 1], buf[i + 2] = row[0], row[1], row[2]

    # -- shapes ----------------------------------------------------------
    def rect(self, x0, y0, x1, y1, rgb, width=0.0, radius=0.0):
        """A rounded rectangle: filled when width is 0, else stroked."""
        w, h = self.w, self.h
        x0, y0, x1, y1 = float(x0), float(y0), float(x1), float(y1)
        r = min(radius, (x1 - x0) / 2.0, (y1 - y0) / 2.0)
        cx, cy = (x0 + x1) / 2.0, (y0 + y1) / 2.0
        hx, hy = (x1 - x0) / 2.0 - r, (y1 - y0) / 2.0 - r
        half = width / 2.0
        for y in range(max(0, int(y0) - 2), min(h, int(y1) + 3)):
            for x in range(max(0, int(x0) - 2), min(w, int(x1) + 3)):
                qx = abs(x + 0.5 - cx) - hx
                qy = abs(y + 0.5 - cy) - hy
                ax, ay = max(qx, 0.0), max(qy, 0.0)
                d = (ax * ax + ay * ay) ** 0.5 + min(max(qx, qy), 0.0) - r
                a = 0.5 - (abs(d) - half) if width else 0.5 - d
                if a > 0.0:
                    self.put((y * w + x) * 3, rgb, 1.0 if a > 1.0 else a)

    def hline(self, x0, x1, y, rgb, width=1.0):
        w, h = self.w, self.h
        x0, x1 = int(round(min(x0, x1))), int(round(max(x0, x1)))
        top, bot = y - width / 2.0, y + width / 2.0
        for yy in range(max(0, int(top)), min(h, int(bot) + 1)):
            cov = min(bot, yy + 1.0) - max(top, yy)
            if cov <= 0.0:
                continue
            cov = min(1.0, cov)
            base = yy * w * 3
            for x in range(max(0, x0), min(w, x1 + 1)):
                self.put(base + x * 3, rgb, cov)

    def vline(self, x, y0, y1, rgb, width=1.0):
        w, h = self.w, self.h
        y0, y1 = int(round(min(y0, y1))), int(round(max(y0, y1)))
        left, right = x - width / 2.0, x + width / 2.0
        for xx in range(max(0, int(left)), min(w, int(right) + 1)):
            cov = min(right, xx + 1.0) - max(left, xx)
            if cov <= 0.0:
                continue
            cov = min(1.0, cov)
            for y in range(max(0, y0), min(h, y1 + 1)):
                self.put((y * w + xx) * 3, rgb, cov)

    def ellipse(self, cx, cy, rx, ry, rgb):
        w, h = self.w, self.h
        scale = 1.0 / min(rx, ry)
        for y in range(max(0, int(cy - ry) - 1), min(h, int(cy + ry) + 2)):
            dy = (y + 0.5 - cy) / ry
            for x in range(max(0, int(cx - rx) - 1), min(w, int(cx + rx) + 2)):
                dx = (x + 0.5 - cx) / rx
                d = (1.0 - (dx * dx + dy * dy) ** 0.5) / scale
                a = 0.5 + d
                if a > 0.0:
                    self.put((y * w + x) * 3, rgb, 1.0 if a > 1.0 else a)

    def poly(self, pts, rgb, samples=4):
        """Fill a polygon by scanline, sampling sub-rows for smooth edges."""
        w, h = self.w, self.h
        ys = [p[1] for p in pts]
        y0, y1 = max(0, int(min(ys)) - 1), min(h, int(max(ys)) + 2)
        m = len(pts)
        for y in range(y0, y1):
            row = {}
            for s in range(samples):
                sy = y + (s + 0.5) / samples
                cross = []
                for i in range(m):
                    ax, ay = pts[i]
                    bx, by = pts[(i + 1) % m]
                    if (ay <= sy < by) or (by <= sy < ay):
                        cross.append(ax + (sy - ay) * (bx - ax) / (by - ay))
                cross.sort()
                for i in range(0, len(cross) - 1, 2):
                    a, b = cross[i], cross[i + 1]
                    if b <= a:
                        continue
                    ia, ib = int(a), int(b)
                    if ia == ib:
                        row[ia] = row.get(ia, 0.0) + (b - a) / samples
                        continue
                    row[ia] = row.get(ia, 0.0) + (ia + 1 - a) / samples
                    for xx in range(ia + 1, ib):
                        row[xx] = row.get(xx, 0.0) + 1.0 / samples
                    row[ib] = row.get(ib, 0.0) + (b - ib) / samples
            base = y * w * 3
            for xx, cov in row.items():
                if 0 <= xx < w:
                    self.put(base + xx * 3, rgb, min(1.0, cov))

    def stroke(self, path, r0, r1, rgb, steps=24):
        """A tapered brush stroke: ellipses stamped along a polyline."""
        segs = len(path) - 1
        for i in range(steps + 1):
            t = i / float(steps)
            pos = t * segs
            k = min(int(pos), segs - 1)
            f = pos - k
            x = path[k][0] + (path[k + 1][0] - path[k][0]) * f
            y = path[k][1] + (path[k + 1][1] - path[k][1]) * f
            r = r0 + (r1 - r0) * t
            self.ellipse(x, y, r, r, rgb)

    # -- type ------------------------------------------------------------
    def text(self, atlas, style, x, y, text, rgb, tracking=0.0, center=True):
        if center:
            x -= atlas.length(style, text, tracking) / 2.0
        w, h = self.w, self.h
        pen = x
        for ch in text:
            adv, left, top, gw, gh, alpha = atlas.glyph(style, ch)
            gx, gy = int(round(pen + left)), int(round(y + top))
            for j in range(gh):
                yy = gy + j
                if yy < 0 or yy >= h:
                    continue
                src = j * gw
                base = yy * w * 3
                for i in range(gw):
                    a = alpha[src + i]
                    if not a:
                        continue
                    xx = gx + i
                    if 0 <= xx < w:
                        self.put(base + xx * 3, rgb, a / 255.0)
            pen += adv + tracking

    # -- output ----------------------------------------------------------
    def png(self, path):
        w, h, buf = self.w, self.h, self.buf
        rows = []
        prev = bytearray(w * 3)
        for y in range(h):
            base = y * w * 3
            line = bytearray(int(v + 0.5) for v in buf[base:base + w * 3])
            if y == 0:
                rows.append(b"\x00" + bytes(line))
            else:
                # the "Up" filter keeps the smooth gradient small
                rows.append(b"\x02" + bytes(bytearray(
                    (line[i] - prev[i]) & 0xFF for i in range(w * 3))))
            prev = line
        raw = b"".join(rows)

        def chunk(tag, data):
            body = tag + data
            return (struct.pack(">I", len(data)) + body
                    + struct.pack(">I", zlib.crc32(body) & 0xFFFFFFFF))

        png = (b"\x89PNG\r\n\x1a\n"
               + chunk(b"IHDR", struct.pack(">IIBBBBB", w, h, 8, 2, 0, 0, 0))
               + chunk(b"IDAT", zlib.compress(raw, 9))
               + chunk(b"IEND", b""))
        with open(path, "wb") as fh:
            fh.write(png)
        return len(png)


# --------------------------------------------------------------------------
# the card
# --------------------------------------------------------------------------
def flag(c, sx, tip_y, up):
    """The hook of a single eighth note, drawn as a tapered stroke."""
    d = 1.0 if up else -1.0
    path = [(sx, tip_y),
            (sx + 4.0, tip_y + 2.0 * d),
            (sx + 8.5, tip_y + 6.5 * d),
            (sx + 9.0, tip_y + 12.0 * d),
            (sx + 6.5, tip_y + 17.5 * d)]
    c.stroke(path, 3.1, 1.5, GOLD2, steps=26)


def draw(atlas):
    c = Canvas(W, H)
    c.background(W / 2.0, H * 0.47, W * 0.40, (22, 40, 88), 0.60)

    # frame
    c.rect(34, 34, W - 34, H - 34, LINE, width=1.2)
    c.rect(43, 43, W - 43, H - 43, FRAME2, width=0.8)

    # masthead
    c.text(atlas, "word", W / 2.0, 112, "SYMPHONY", GOLD, tracking=13)
    for dx in (-26, 0, 26):
        cx = W / 2.0 + dx
        c.poly([(cx, 131.9), (cx + 2.1, 134), (cx, 136.1), (cx - 2.1, 134)], GOLD)
    c.text(atlas, "kick", W / 2.0, 178, "PRELUDE   \u00b7   RHAPSODY  No. 1",
           MUTED, tracking=6.5)

    # card
    c.rect(92, 214, W - 92, H - 206, CARD, width=1.1, radius=16)

    # title and the gold rule under it
    c.text(atlas, "title", W / 2.0, 306, "Your Melody", TEXT, tracking=2)
    c.hline(W / 2.0 - 64, W / 2.0 + 64, 336, RULE, width=0.9)

    # Melody No.
    c.text(atlas, "nolab", W / 2.0, 372, "MELODY  No.", MUTED, tracking=8)
    if MELODY_NO:
        c.text(atlas, "num", W / 2.0, 436, str(MELODY_NO), GOLD2, tracking=4)
    else:
        c.text(atlas, "num", W / 2.0, 436, "\u2014", GOLD2, tracking=4)
        c.text(atlas, "tiny", W / 2.0, 468, NO_CAPTION, MUTED, tracking=5)

    # ---- staff ---------------------------------------------------------
    left, right = 236, 788
    gap = 26
    step = gap / 2.0
    top = 512.0
    bottom = top + 4 * gap
    for i in range(5):
        c.hline(left, right, top + i * gap, STAFF, width=1.15)

    c.text(atlas, "clef", left - 46, bottom + 3, "\U0001D11E", GOLD2, center=False)

    n = len(NOTES)
    head_rx, head_ry = 9.6, 7.1
    stem_h = 3.35 * gap
    x_first, x_last = left + 58, right - 26
    slot = (x_last - x_first) / (n - 1)

    xs, ys, ups, stem_x = [], [], [], []
    for i, name in enumerate(NOTES):
        p = POS[name]
        y = bottom - p * step
        xs.append(x_first + i * slot)
        ys.append(y)
        ups.append(p < 4)
        if p <= -2:                          # ledger lines under the staff
            for s in range(-2, p - 1, -2):
                c.hline(xs[i] - 17, xs[i] + 17, bottom - s * step, STAFF, width=1.15)
        if p >= 10:                          # ledger lines over the staff
            for s in range(10, p + 1, 2):
                c.hline(xs[i] - 17, xs[i] + 17, bottom - s * step, STAFF, width=1.15)

    # notes of half a beat are beamed in runs; the others take a stem and a flag
    runs, cur = [], []
    for i, b in enumerate(BEATS):
        if abs(b - 0.5) < 1e-9:
            cur.append(i)
        else:
            if len(cur) >= 2:
                runs.append(cur)
            cur = []
    if len(cur) >= 2:
        runs.append(cur)
    beamed = set(i for r in runs for i in r)

    for i in range(n):
        cx, cy, up = xs[i], ys[i], ups[i]
        c.ellipse(cx, cy, head_rx, head_ry, GOLD2)
        sx = cx + (head_rx - 1.6 if up else -head_rx + 1.6)
        stem_x.append(sx)
        tip = cy - stem_h if up else cy + stem_h
        if i in beamed:
            continue
        c.vline(sx, cy, tip, GOLD2, width=2.6)
        if abs(BEATS[i] - 0.5) < 1e-9:
            flag(c, sx, tip, up)

    for run in runs:
        up = ups[run[0]]
        off = -6.4 if up else 6.4
        y_a = ys[run[0]] - stem_h if up else ys[run[0]] + stem_h
        y_b = ys[run[-1]] - stem_h if up else ys[run[-1]] + stem_h
        for i in run:
            c.vline(stem_x[i], ys[i], y_a, GOLD2, width=2.6)
        c.poly([(stem_x[run[0]] - 1.6, y_a), (stem_x[run[-1]] + 1.6, y_b),
                (stem_x[run[-1]] + 1.6, y_b + off),
                (stem_x[run[0]] - 1.6, y_a + off)], GOLD2)

    # ---- note names ----------------------------------------------------
    c.text(atlas, "lab", W / 2.0, 692, "NOTES  OF  THE  PRELUDE", MUTED, tracking=4)
    for i, name in enumerate(NOTES):
        c.text(atlas, "note", xs[i], 732, name, GOLD2, tracking=0.6)

    # footer: whose melody this is
    short = ADDRESS[:6] + "\u2026" + ADDRESS[-4:]
    c.text(atlas, "foot", W / 2.0, 860, "PRELUDE  PASS   \u00b7   " + short,
           MUTED, tracking=5)
    return c


def main():
    here = os.path.dirname(os.path.abspath(__file__))
    out_dir = os.environ.get("MAKEFUN_OUTPUT_DIR") or "/output"
    try:
        os.makedirs(out_dir, exist_ok=True)
    except OSError:
        pass
    atlas = Atlas(os.path.join(here, "atlas.bin"))
    size = draw(atlas).png(os.path.join(out_dir, "entry.png"))
    print("entry.png %d bytes -> %s %dx%d" % (size, out_dir, W, H))


if __name__ == "__main__":
    sys.exit(main())
