"""Draw the board's pixel typeface and print it as base64 TrueType. Rows are cap top to baseline, then two descender rows."""
import base64, struct, zlib
BANDS = [("ABCDEFGHI", """
.###. ####. .#### ####. ##### ##### .#### #...# ###
#...# #...# #.... #...# #.... #.... #.... #...# .#.
#...# #...# #.... #...# #.... #.... #.... #...# .#.
##### ####. #.... #...# ####. ####. #..## ##### .#.
#...# #...# #.... #...# #.... #.... #...# #...# .#.
#...# #...# #.... #...# #.... #.... #...# #...# .#.
#...# ####. .#### ####. ##### #.... .#### #...# ###
"""), ("JKLMNOPQR", """
..### #...# #.... #...# #...# .###. ####. .###. ####.
...#. #..#. #.... ##.## ##..# #...# #...# #...# #...#
...#. #.#.. #.... #.#.# #.#.# #...# #...# #...# #...#
...#. ##... #.... #.#.# #..## #...# ####. #...# ####.
...#. #.#.. #.... #...# #...# #...# #.... #.#.# #.#..
#..#. #..#. #.... #...# #...# #...# #.... #..#. #..#.
.##.. #...# ##### #...# #...# .###. #.... .##.# #...#
"""), ("STUVWXYZ", """
.#### ##### #...# #...# #...# #...# #...# #####
#.... ..#.. #...# #...# #...# #...# #...# ....#
#.... ..#.. #...# #...# #...# .#.#. .#.#. ...#.
.###. ..#.. #...# #...# #.#.# ..#.. ..#.. ..#..
....# ..#.. #...# #...# #.#.# .#.#. ..#.. .#...
....# ..#.. #...# .#.#. ##.## #...# ..#.. #....
####. ..#.. .###. ..#.. #...# #...# ..#.. #####
"""), ("abcdefgh", """
..... #.... ..... ....# ..... ..## ..... #....
..... #.... ..... ....# ..... .#.. ..... #....
.###. ####. .###. .#### .###. ###. .#### ####.
....# #...# #.... #...# #...# .#.. #...# #...#
.#### #...# #.... #...# ##### .#.. #...# #...#
#...# #...# #.... #...# #.... .#.. #...# #...#
.#### ####. .#### .#### .###. .#.. .#### #...#
..... ..... ..... ..... ..... .... ....# .....
..... ..... ..... ..... ..... .... .###. .....
"""), ("ijklmnopq", """
# ..# #... #. ..... ..... ..... ..... .....
. ... #... #. ..... ..... ..... ..... .....
# ..# #..# #. ####. ####. .###. ####. .####
# ..# #.#. #. #.#.# #...# #...# #...# #...#
# ..# ##.. #. #.#.# #...# #...# #...# #...#
# ..# #.#. #. #.#.# #...# #...# #...# #...#
# ..# #..# .# #.#.# #...# .###. ####. .####
. #.# .... .. ..... ..... ..... #.... ....#
. .#. .... .. ..... ..... ..... #.... ....#
"""), ("rstuvwxyz", """
.... ..... .#.. ..... ..... ..... ..... ..... .....
.... ..... .#.. ..... ..... ..... ..... ..... .....
#.## .#### ###. #...# #...# #...# #...# #...# #####
##.. #.... .#.. #...# #...# #.#.# .#.#. #...# ...#.
#... .###. .#.. #...# #...# #.#.# ..#.. #...# ..#..
#... ....# .#.. #...# .#.#. #.#.# .#.#. #...# .#...
#... ####. ..## .#### ..#.. .#.#. #...# .#### #####
.... ..... .... ..... ..... ..... ..... ....# .....
.... ..... .... ..... ..... ..... ..... .###. .....
"""), ("0123456789", """
.###. ..#.. .###. ####. ...#. ##### .###. ##### .###. .###.
#...# .##.. #...# ....# ..##. #.... #.... ....# #...# #...#
#..## ..#.. ....# ....# .#.#. ####. #.... ...#. #...# #...#
#.#.# ..#.. ..##. .###. #..#. ....# ####. ...#. .###. .####
##..# ..#.. .#... ....# ##### ....# #...# ..#.. #...# ....#
#...# ..#.. #.... ....# ...#. ....# #...# ..#.. #...# ....#
.###. .###. ##### ####. ...#. ####. .###. ..#.. .###. .###.
"""), (".,:;!?'#/-+%()_&*", """
. .. . .. # .###. # .#.#. ....# .... ..... ##..# .# #. ..... .##.. .....
. .. . .. # #...# # .#.#. ....# .... ..... ##..# #. .# ..... #..#. #.#.#
. .. # .# # ....# . ##### ...#. .... ..#.. ...#. #. .# ..... #.#.. .###.
. .. . .. # ...#. . .#.#. ..#.. #### ..#.. ..#.. #. .# ..... .#... #####
. .. . .. # ..#.. . ##### .#... .... ##### .#... #. .# ..... #.#.# .###.
. .# # .# . ..... . .#.#. #.... .... ..#.. #..## #. .# ..... #..#. #.#.#
# .# . .# # ..#.. . .#.#. #.... .... ..#.. #..## .# #. ##### .##.# .....
. #. . #. . ..... . ..... ..... .... ..... ..... .. .. ..... ..... .....
""")]
U = 100  # font units per pixel; ten pixels to the em, baseline two above the bottom
glyphs = {" ": (3, set())}
for chars, art in BANDS:
    rows = [r.split() for r in art.strip().splitlines()]
    for i, c in enumerate(chars):
        cells = [r[i] for r in rows]; w = len(cells[0])
        assert all(len(x) == w for x in cells), (c, cells)
        glyphs[c] = (w, {(x, 6 - y) for y, r in enumerate(cells) for x, v in enumerate(r) if v == "#"})
def outline(px):
    edges = {}
    for x, y in px:  # clockwise, with y up
        for a, b, n in (((x, y), (x, y+1), (x-1, y)), ((x, y+1), (x+1, y+1), (x, y+1)), ((x+1, y+1), (x+1, y), (x+1, y)), ((x+1, y), (x, y), (x, y-1))):
            if n not in px: edges.setdefault(a, []).append(b)
    out = []
    while edges:
        a = next(iter(edges)); path = [a]; d = None
        while True:
            opts = edges[path[-1]]
            # At a diagonal touch, turn right so the two corners stay separate shapes.
            b = opts[0] if len(opts) == 1 or d is None else next(o for o in opts if (o[0]-path[-1][0], o[1]-path[-1][1]) == (d[1], -d[0]))
            opts.remove(b)
            if not opts: del edges[path[-1]]
            d = (b[0]-path[-1][0], b[1]-path[-1][1])
            if b == path[0]: break
            path.append(b)
        keep = [p for i, p in enumerate(path) if (path[i-1][0]-p[0])*(path[(i+1) % len(path)][1]-p[1]) != (path[i-1][1]-p[1])*(path[(i+1) % len(path)][0]-p[0])]
        out.append([(x*U, y*U) for x, y in keep])
    return out
def simple(px):
    if not px: return b""
    cs = outline(px); pts = [p for c in cs for p in c]; xs = [p[0] for p in pts]; ys = [p[1] for p in pts]
    b = struct.pack(">hhhhh", len(cs), min(xs), min(ys), max(xs), max(ys)); n = -1
    for c in cs: n += len(c); b += struct.pack(">H", n)
    b += struct.pack(">H", 0) + b"\x01" * len(pts)
    for k in (0, 1):
        p = 0
        for q in pts: b += struct.pack(">h", q[k]-p); p = q[k]
    return b + b"\0" * (-len(b) % 4)
order = sorted(glyphs); box = {(x, y) for x in range(4) for y in range(7)}
data = [simple(box)] + [simple(glyphs[c][1]) for c in order]; adv = [500] + [(glyphs[c][0]+1)*U for c in order]
lsb = [0] + [min((x for x, _ in glyphs[c][1]), default=0)*U for c in order]
loca = [0]
for d in data: loca.append(loca[-1]+len(d))
n = len(data); codes = [ord(c) for c in order]
runs = []
for i, c in enumerate(codes):
    if runs and runs[-1][1] == c-1: runs[-1][1] = c
    else: runs.append([c, c, i+1-c])
runs.append([0xffff, 0xffff, 1]); s = len(runs); e = s.bit_length()-1
sub = struct.pack(">HHHHHHH", 4, 16+8*s, 0, 2*s, 2 << e, e, 2*s-(2 << e)) + b"".join(struct.pack(">H", r[1]) for r in runs) + b"\0\0" + b"".join(struct.pack(">H", r[0]) for r in runs) + b"".join(struct.pack(">H", r[2] & 0xffff) for r in runs) + b"\0\0"*s
names = {1: "Crew Pixel", 2: "Regular", 3: "Crew Pixel 1", 4: "Crew Pixel", 5: "Version 1.0", 6: "CrewPixel"}
rec = st = b""
for k, v in names.items():
    v = v.encode("utf-16-be"); rec += struct.pack(">HHHHHH", 3, 1, 0x409, k, len(v), len(st)); st += v
pts = [sum(len(c) for c in outline(glyphs[c0][1])) for c0 in order]; cons = [len(outline(glyphs[c0][1])) for c0 in order]
T = {
 "OS/2": struct.pack(">HhHHH10hh10s4L4sHHHhhhHHLLhhHHH", 4, sum(adv)//n, 400, 5, 0, *(500,)*2, 0, 100, *(500,)*2, 0, 400, 50, 300, 0, bytes(10), 1, 0, 0, 0, b"CREW", 0x40, codes[0], codes[-1], 800, -200, 0, 800, 200, 1, 0, 500, 700, 0, 32, 1),
 "cmap": struct.pack(">HHHHL", 0, 1, 3, 1, 12) + sub, "glyf": b"".join(data),
 "head": struct.pack(">LLLLHHqqhhhhHHhhh", 0x10000, 0x10000, 0, 0x5F0F3CF5, 3, 1000, 0, 0, 0, -200, 500, 700, 0, 8, 2, 1, 0),
 "hhea": struct.pack(">LhhhHhhhhhhhhhhhH", 0x10000, 800, -200, 0, max(adv), 0, 0, 500, 1, 0, 0, 0, 0, 0, 0, 0, n),
 "hmtx": b"".join(struct.pack(">Hh", a, l) for a, l in zip(adv, lsb)), "loca": struct.pack(f">{n+1}L", *loca),
 "maxp": struct.pack(">LHHHHHHHHHHHHHH", 0x10000, n, max(pts), max(cons), 0, 0, 1, 0, 0, 0, 0, 0, 0, 0, 0),
 "name": struct.pack(">HHH", 0, len(names), 6+12*len(names)) + rec + st, "post": struct.pack(">LLhhLLLLL", 0x30000, 0, -100, 100, 0, 0, 0, 0, 0)}
def total(b): b += b"\0"*(-len(b) % 4); return sum(struct.unpack(f">{len(b)//4}L", b)) & 0xffffffff
k = len(T); e = k.bit_length()-1; head = struct.pack(">LHHHH", 0x10000, k, 16 << e, e, 16*k-(16 << e)); off = 12+16*k; body = b""
for tag in sorted(T):
    b = T[tag]; head += tag.encode() + struct.pack(">LLL", total(b), off+len(body), len(b)); body += b + b"\0"*(-len(b) % 4)
f = bytearray(head+body); at = f.find(b"\x5F\x0F\x3C\xF5")-4
f[at:at+4] = struct.pack(">L", (0xB1B0AFBA-total(bytes(f))) & 0xffffffff)
W = b""; D = b""; at = 44+20*k
T["head"] = T["head"][:8] + f[f.find(b"\x5F\x0F\x3C\xF5")-4:][:4] + T["head"][12:]
for tag in sorted(T):
    z = zlib.compress(T[tag], 9); z = z if len(z) < len(T[tag]) else T[tag]
    D += tag.encode() + struct.pack(">LLLL", at+len(W), len(z), len(T[tag]), total(T[tag] if tag != "head" else T[tag][:8]+b"\0\0\0\0"+T[tag][12:]))
    W += z + b"\0"*(-len(z) % 4)
w = struct.pack(">LLLHHLHHLLLLL", 0x774F4646, 0x10000, at+len(W), k, 0, len(f), 1, 0, 0, 0, 0, 0, 0) + D + W
print(base64.b64encode(w).decode())
