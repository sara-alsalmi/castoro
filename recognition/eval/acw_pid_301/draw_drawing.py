"""One new test P&ID in the OPEN100 drawing style (symbols, line weights, grid frame, title column).
New content: an auxiliary cooling water transfer system. Plant data are test inputs for the agent."""
import sys
from pathlib import Path
from PIL import Image, ImageDraw, ImageFont
import matplotlib

FONTS = Path(matplotlib.__file__).parent / "mpl-data" / "fonts" / "ttf"
F = lambda s: ImageFont.truetype(str(FONTS / "DejaVuSans.ttf"), s)
W, H = 2990, 1990
INK = 0
THICK, THIN = 5, 2

im = Image.new("L", (W, H), 255)
d = ImageDraw.Draw(im)


def line(pts, w=THICK):
    d.line(pts, fill=INK, width=w, joint="curve")


def text(x, y, s, size=17, anchor="la"):
    d.text((x, y), s, fill=INK, font=F(size), anchor=anchor)


def arrow(x, y, direction, size=14):
    dx, dy = {"r": (1, 0), "l": (-1, 0), "u": (0, -1), "d": (0, 1)}[direction]
    px, py = -dy, dx
    tip = (x + dx * size / 2, y + dy * size / 2)
    a = (x - dx * size / 2 + px * size / 2.6, y - dy * size / 2 + py * size / 2.6)
    b = (x - dx * size / 2 - px * size / 2.6, y - dy * size / 2 - py * size / 2.6)
    d.polygon([tip, a, b], fill=INK)


def gate_valve(x, y, vertical=False, s=13):
    if vertical:
        d.polygon([(x - s, y - s), (x + s, y - s), (x, y)], outline=INK, fill=255, width=2)
        d.polygon([(x - s, y + s), (x + s, y + s), (x, y)], outline=INK, fill=255, width=2)
    else:
        d.polygon([(x - s, y - s), (x - s, y + s), (x, y)], outline=INK, fill=255, width=2)
        d.polygon([(x + s, y - s), (x + s, y + s), (x, y)], outline=INK, fill=255, width=2)


def check_valve(x, y, s=13):
    d.rectangle([x - s, y - s, x + s, y + s], fill=255)
    line([(x - s, y - s), (x - s, y + s)], 2)
    line([(x + s, y - s), (x + s, y + s)], 2)
    line([(x - s, y + s), (x + s, y - s)], 2)
    d.polygon([(x + s, y - s), (x + s - 9, y - s + 2), (x + s - 3, y - s + 8)], fill=INK)


def control_valve(x, y, s=13):
    gate_valve(x, y, s=s)
    line([(x, y), (x, y - 30)], 2)
    d.chord([x - 13, y - 44, x + 13, y - 18], 180, 360, outline=INK, width=2)
    line([(x - 13, y - 31), (x + 13, y - 31)], 2)


def bubble(x, y, letters, number, r=33):
    d.ellipse([x - r, y - r, x + r, y + r], outline=INK, fill=255, width=2)
    text(x, y - 3, letters, 15, "ms")
    text(x, y + 3, number, 15, "mt")


def tap(x0, y0, x1, y1):
    line([(x0, y0), (x1, y1)], THIN)


def pump(cx, cy, r=38):
    """OPEN100-like centrifugal pump: volute circle, eye, tangent discharge at the top right, base."""
    d.ellipse([cx - r, cy - r, cx + r, cy + r], outline=INK, fill=255, width=3)
    d.ellipse([cx - 8, cy - 8, cx + 8, cy + 8], outline=INK, width=2)
    line([(cx, cy - r), (cx + r + 14, cy - r)], 3)
    line([(cx + r + 14, cy - r), (cx + r + 14, cy - r + 22)], 3)
    line([(cx + r * 0.75, cy - r + 22), (cx + r + 14, cy - r + 22)], 3)
    line([(cx - 26, cy + 28), (cx - 36, cy + r + 14)], 3)
    line([(cx + 26, cy + 28), (cx + 36, cy + r + 14)], 3)
    line([(cx - 44, cy + r + 14), (cx + 44, cy + r + 14)], 3)


def vessel(x0, y0, x1, y1, head=60):
    """Vertical tank with elliptical heads (y0..y1 is the straight shell)."""
    line([(x0, y0), (x0, y1)], 3)
    line([(x1, y0), (x1, y1)], 3)
    d.arc([x0, y0 - head, x1, y0 + head], 180, 360, fill=INK, width=3)
    d.arc([x0, y1 - head, x1, y1 + head], 0, 180, fill=INK, width=3)
    line([(x0, y0), (x1, y0)], 1)
    line([(x0, y1), (x1, y1)], 1)


def flange(x, y, vertical=True):
    if vertical:
        line([(x - 9, y), (x + 9, y)], 2)
    else:
        line([(x, y - 9), (x, y + 9)], 2)


def offpage(x, y, w, h, lines, point="r"):
    if point == "r":
        d.polygon([(x, y), (x + w, y), (x + w + 22, y + h / 2), (x + w, y + h), (x, y + h)], outline=INK, fill=255, width=2)
    else:
        d.polygon([(x, y + h / 2), (x + 22, y), (x + w + 22, y), (x + w + 22, y + h), (x + 22, y + h)], outline=INK, fill=255, width=2)
    for i, s in enumerate(lines):
        text(x + (w + 22) / 2, y + 8 + i * 22, s, 15, "mt")


def underlined(x, y, s, size=30):
    text(x, y, s, size, "mt")
    bb = d.textbbox((x, y), s, font=F(size), anchor="mt")
    line([(bb[0], bb[3] + 5), (bb[2], bb[3] + 5)], 2)


# ---------------------------------------------------------------- frame, grid, title column
d.rectangle([12, 12, W - 13, H - 13], outline=INK, width=2)
d.rectangle([45, 45, W - 46, H - 46], outline=INK, width=4)
for i in range(10):
    x = 45 + (W - 91) * (i + 0.5) / 10
    text(x, 29, str(10 - i), 20, "mm"); text(x, H - 29, str(10 - i), 20, "mm")
    if i: line([(45 + (W - 91) * i / 10, 12), (45 + (W - 91) * i / 10, 45)], 2); line([(45 + (W - 91) * i / 10, H - 45), (45 + (W - 91) * i / 10, H - 12)], 2)
for i, ch in enumerate("FEDCBA"):
    y = 45 + (H - 91) * (i + 0.5) / 6
    text(29, y, ch, 20, "mm"); text(W - 29, y, ch, 20, "mm")
    if i: line([(12, 45 + (H - 91) * i / 6), (45, 45 + (H - 91) * i / 6)], 2); line([(W - 45, 45 + (H - 91) * i / 6), (W - 12, 45 + (H - 91) * i / 6)], 2)
COL = 2560                                     # title / notes column, full height like OPEN100
line([(COL, 45), (COL, H - 46)], 4)
text(COL + 20, 70, "DESIGN DATA", 20)
notes = [
    "FLUID: AUX COOLING WATER, 30 °C",
    "DESIGN: 10 BARG / 40 °C",
    "PUMP CURVE (M3/H : M):",
    "   0:40  30:37  60:32  75:28",
    "NPSHR (M3/H : M):",
    "   30:2.2  60:3.0  75:3.8",
    "PUMP MIN. FLOW: 15 M3/H",
    "PUMP CENTRELINE: EL 0.0 M",
    "",
    "LINE LENGTHS:",
    "  ACW-301100: 15 M",
    "  ACW-301101: 6 M",
    "  ACW-301102/103: 4 M EACH",
    "  ACW-301105: 45 M",
    "  ACW-301104: 30 M",
    "",
    "INSTRUMENT RANGES:",
    "  PIT 301210/301211: 0-6 BARG",
    "  FT 301230: 0-100 M3/H",
    "  LIT 301205: 0-4 M",
    "",
    "FCV 301240: CV 45, FAIL CLOSED",
    "HV 301250: 2\" GATE, NORMALLY OPEN",
]
for i, s in enumerate(notes):
    text(COL + 20, 110 + i * 27, s, 17)
line([(COL, 1560), (W - 46, 1560)], 3)
for i, (k, v) in enumerate([("PROJECT", "CASTORO TEST PLANT"), ("TITLE", "AUX COOLING WATER TRANSFER"),
                            ("", "P&ID 301"), ("DRAWING", "ACW-PID-301"), ("SHEET", "1 OF 1   REV A")]):
    y = 1580 + i * 72
    text(COL + 15, y, k, 14)
    text(COL + 20, y + 22, v, 21)
    if i: line([(COL, y - 8), (W - 46, y - 8)], 2)

# ---------------------------------------------------------------- make-up inlet and tank
offpage(110, 300, 210, 56, ["ACW PID 300", "MAKE-UP WATER"], "r")
TX0, TX1, TY0, TY1 = 420, 640, 470, 900
TCX = (TX0 + TX1) // 2
line([(342, 328), (TCX, 328), (TCX, TY0 - 60)])
arrow(430, 328, "r")
flange(TCX, TY0 - 64)
text(170, 278, '8"-ACW-301100-PVC-PN10', 17)
vessel(TX0, TY0, TX1, TY1)
underlined(TCX, 640, "ACW-TK-301", 30)
# level instrument on the tank side
for yy in (560, 820):
    line([(TX1, yy), (TX1 + 50, yy)], THIN); flange(TX1 + 25, yy, vertical=False)
line([(TX1 + 50, 560), (TX1 + 50, 820)], THIN)
tap(TX1 + 50, 690, TX1 + 92, 690)
bubble(TX1 + 125, 690, "LIT", "301205")

# ---------------------------------------------------------------- suction side
SY = 1180
line([(TCX, TY1 + 60), (TCX, SY), (900, SY)])
flange(TCX, TY1 + 66)
gate_valve(TCX, 1060, vertical=True)
arrow(760, SY, "r")
text(560, SY + 14, '8"-ACW-301101-PVC-PN10', 17)
PA, PB, PX = 1000, 1360, 1150
line([(900, PA), (900, PB)])
for py in (PA, PB):
    line([(900, py), (PX - 9, py)])
    gate_valve(1010, py)
    arrow(PX - 26, py, "r")
    pump(PX, py)
underlined(PX, PA + 70, "ACW-PU-301A", 30)
underlined(PX, PB + 70, "ACW-PU-301B", 30)

# ---------------------------------------------------------------- discharge side
HX = 1700
for py, tag, ln in ((PA, "301210", "ACW-301102"), (PB, "301211", "ACW-301103")):
    dy = py - 38
    line([(PX + 52, dy), (HX, dy)])
    tap(1270, dy, 1270, dy - 60)
    bubble(1270, dy - 93, "PIT", tag)
    check_valve(1370, dy)
    gate_valve(1470, dy)
    arrow(1600, dy, "r")
    text(1250, dy + 14, f'6"-{ln}-PVC-PN10', 17)
OY = (PA + PB) // 2 - 38
line([(HX, PA - 38), (HX, PB - 38)])
line([(HX, OY), (2390, OY)])
arrow(1780, OY, "r")
# flow element + transmitter
line([(1850, OY - 12), (1850, OY + 12)], 2); line([(1858, OY - 12), (1858, OY + 12)], 2)
tap(1854, OY, 1854, OY - 64)
bubble(1854, OY - 97, "FT", "301230")
# control valve
control_valve(2120, OY)
tap(2120, OY - 44, 2120, OY - 74)
bubble(2120, OY - 107, "FCV", "301240")
arrow(2300, OY, "r")
text(1900, OY + 14, '6"-ACW-301105-PVC-PN10', 17)
offpage(2390, OY - 28, 130, 56, ["ACW PID 310", "TO HX-310"], "r")

# ---------------------------------------------------------------- recirculation back to the tank
RX, RY, NX = 1960, 380, 590          # returns through a second nozzle on the tank top
line([(RX, OY), (RX, RY), (NX, RY), (NX, 428)], 3)
flange(NX, 424)
gate_valve(1320, RY)
text(1320, RY + 18, "HV 301250", 16, "mt")
arrow(1650, RY, "l")
arrow(RX, 900, "u")
text(1420, RY - 28, '2"-ACW-301104-SS316-PN16', 17)

# ---------------------------------------------------------------- equipment list at the bottom (OPEN100 layout)
for x, tag, rows in ((120, "ACW-TK-301", ["SERVICE: AUX COOLING WATER TANK", "CAPACITY: 40 M3, ATMOSPHERIC",
                                          "LEVELS: LLL 0.6 M  NLL 2.4 M  HLL 3.2 M", "BOTTOM EL: +0.5 M"]),
                     (820, "ACW-PU-301A/B", ["SERVICE: AUX COOLING WATER PUMPS", "CAPACITY: 60 M3/H",
                                             "HEAD: 32 M", "MOTOR: 11 KW, 1 DUTY + 1 STANDBY"])):
    text(x, 1700, tag, 24)
    bb = d.textbbox((x, 1700), tag, font=F(24))
    line([(bb[0], bb[3] + 4), (bb[2], bb[3] + 4)], 2)
    for i, s in enumerate(rows):
        text(x, 1742 + i * 26, s, 16)

im.save(sys.argv[1])
print("saved", sys.argv[1], im.size)
