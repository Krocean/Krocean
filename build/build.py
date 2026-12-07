#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Draws the pictures of the profile README into assets/.

    python build/build.py             read the numbers from GitHub, then draw
    python build/build.py --offline   draw from build/stats.json as it is

Every letter is drawn as an outline taken from the font in build/fonts, so the
pictures look the same on every computer and need no font installed there.
The only package needed is fonttools.
"""
import json
import math
import os
import sys
import urllib.error
import urllib.request
from pathlib import Path

from fontTools.pens.svgPathPen import SVGPathPen
from fontTools.pens.transformPen import TransformPen
from fontTools.ttLib import TTFont

USER = "Krocean"
REPOS = ["PPHTML-BD", "XLHTML-BD", "ppt-html-100-decks"]
EXAMPLE_DECKS = 118  # 100 by genre + 18 in ppt-html-examples

ROOT = Path(__file__).resolve().parent.parent
FONTS = ROOT / "build" / "fonts"
OUT = ROOT / "assets"
STATS = ROOT / "build" / "stats.json"

SANS = "Pretendard-VF.subset.ttf"
SERIF_ITALIC = "STIXGeneralItalic.ttf"   # only for the two product names in the headline


# ───────────────────────────── numbers ─────────────────────────────

def fetch_stats():
    token = os.environ.get("GH_TOKEN") or os.environ.get("GITHUB_TOKEN")

    def get(url):
        headers = {"Accept": "application/vnd.github+json", "User-Agent": "profile-build"}
        if token:
            headers["Authorization"] = "Bearer " + token
        req = urllib.request.Request("https://api.github.com" + url, headers=headers)
        with urllib.request.urlopen(req, timeout=30) as r:
            return json.load(r)

    repos, page = [], 1
    while True:
        chunk = get(f"/users/{USER}/repos?per_page=100&type=owner&page={page}")
        repos += chunk
        if len(chunk) < 100:
            break
        page += 1
    own = {r["name"]: r for r in repos if not r["fork"]}
    stats = {"stars_total": sum(r["stargazers_count"] for r in own.values()), "repos": {}}
    for name in REPOS:
        try:
            release = get(f"/repos/{USER}/{name}/releases/latest")["tag_name"]
        except urllib.error.HTTPError:
            release = None
        stats["repos"][name] = {"stars": own[name]["stargazers_count"], "release": release}
    return stats


def count(v):
    return f"{v / 1000:.1f}k".replace(".0k", "k") if v >= 1000 else str(v)


# ───────────────────────────── letters ─────────────────────────────

class Kern:
    """Pair kerning read from the font's GPOS table (values of the default weight)."""

    def __init__(self, tt):
        self.lookups = []
        if "GPOS" not in tt:
            return
        t = tt["GPOS"].table
        if not t.FeatureList or not t.LookupList:
            return
        wanted = set()
        for fr in t.FeatureList.FeatureRecord:
            if fr.FeatureTag == "kern":
                wanted.update(fr.Feature.LookupListIndex)
        for i in sorted(wanted):
            lookup = t.LookupList.Lookup[i]
            subs = []
            for st in lookup.SubTable:
                if lookup.LookupType == 9:
                    st = st.ExtSubTable
                if type(st).__name__ != "PairPos":
                    continue
                if st.Format == 1:
                    subs.append((1, {g: k for k, g in enumerate(st.Coverage.glyphs)}, st))
                else:
                    subs.append((2, set(st.Coverage.glyphs), st))
            if subs:
                self.lookups.append(subs)

    def __call__(self, a, b):
        total = 0
        for subs in self.lookups:
            for fmt, cov, st in subs:
                if a not in cov:
                    continue
                if fmt == 1:
                    hit = next((r for r in st.PairSet[cov[a]].PairValueRecord if r.SecondGlyph == b), None)
                    if hit is None:
                        continue
                    total += getattr(hit.Value1, "XAdvance", 0) or 0
                else:
                    c1 = st.ClassDef1.classDefs.get(a, 0)
                    c2 = st.ClassDef2.classDefs.get(b, 0)
                    total += getattr(st.Class1Record[c1].Class2Record[c2].Value1, "XAdvance", 0) or 0
                break
        return total


_files, _faces = {}, {}


class Face:
    def __init__(self, file, weight):
        if file not in _files:
            tt = TTFont(FONTS / file)
            _files[file] = (tt, tt.getBestCmap(), Kern(tt))
        self.tt, self.cmap, self.kern = _files[file]
        self.upm = self.tt["head"].unitsPerEm
        self.glyphs = self.tt.getGlyphSet(location={"wght": weight} if "fvar" in self.tt else None)

    def layout(self, text, tracking=0):
        """tracking is in thousandths of an em. Returns [(glyph, x)], width, in font units."""
        out, x, prev = [], 0, None
        gap = tracking * self.upm / 1000
        for ch in text:
            g = self.cmap.get(ord(ch))
            if g is None:
                raise KeyError(f"the font has no letter {ch!r} (in {text!r})")
            if prev is not None:
                x += self.kern(prev, g)
            out.append((g, x))
            x += self.glyphs[g].width + gap
            prev = g
        return out, (x - gap if out else 0)

    def width(self, text, size, tracking=0):
        return self.layout(text, tracking)[1] * size / self.upm

    def path(self, text, tracking=0):
        placed, width = self.layout(text, tracking)
        pen = SVGPathPen(self.glyphs, ntos=lambda v: str(int(round(v))))
        for g, x in placed:
            self.glyphs[g].draw(TransformPen(pen, (1, 0, 0, 1, x, 0)))
        return pen.getCommands(), width


def sans(weight):
    if weight not in _faces:
        _faces[weight] = Face(SANS, weight)
    return _faces[weight]


def italic():
    if "italic" not in _faces:
        _faces["italic"] = Face(SERIF_ITALIC, 400)
    return _faces["italic"]


def n(v):
    s = f"{v:.2f}".rstrip("0").rstrip(".")
    return "0" if s in ("-0", "") else s


def T(text, f, size, x, y, fill, anchor="start", tracking=0, attrs=""):
    """One run of letters as a single outline. Returns (svg, width in px)."""
    d, w = f.path(text, tracking)
    s = size / f.upm
    wpx = w * s
    if anchor == "middle":
        x -= wpx / 2
    elif anchor == "end":
        x -= wpx
    svg = (f'<path transform="translate({n(x)} {n(y)}) scale({s:.5f} {-s:.5f})" '
           f'fill="{fill}"{attrs} d="{d}"/>')
    return svg, wpx


# ───────────────────────────── shapes ─────────────────────────────

def star(cx, cy, r, fill):
    pts = []
    for i in range(10):
        a = -math.pi / 2 + i * math.pi / 5
        rr = r if i % 2 == 0 else r * 0.44
        pts.append(f"{n(cx + rr * math.cos(a))},{n(cy + rr * math.sin(a))}")
    return f'<polygon points="{" ".join(pts)}" fill="{fill}"/>'


def badge(kind, x, y, s, c):
    """The small square that says which product a row is about."""
    r = n(s * .25)
    if kind == "decks":
        q, g = s * .2, s * .09
        cx, cy = x + s / 2, y + s / 2
        cells = "".join(f'<rect x="{n(cx + dx)}" y="{n(cy + dy)}" width="{n(q)}" height="{n(q)}" rx="{n(q * .22)}" fill="{c.on_accent}"/>'
                        for dx in (-q - g / 2, g / 2) for dy in (-q - g / 2, g / 2))
        return f'<rect x="{n(x)}" y="{n(y)}" width="{s}" height="{s}" rx="{r}" fill="{c.accent}"/>{cells}'
    letter, fill = ("P", c.ppt) if kind == "ppt" else ("X", c.xl)
    return (f'<rect x="{n(x)}" y="{n(y)}" width="{s}" height="{s}" rx="{r}" fill="{fill}"/>'
            + T(letter, sans(800), s * .56, x + s / 2, y + s * .7, "#fff", anchor="middle")[0])


class Theme(dict):
    __getattr__ = dict.__getitem__


# The look follows the product pages of Microsoft 365: one flat, warm tint behind the hero, near-black
# navy letters of a medium weight, a single dark button with 8px corners, and the product shown as a
# window among a few floating cards. The lines of the project rows stay GitHub's own (Primer).
THEMES = {
    "light": Theme(
        hero="#FFEADB", frame="#F1DCCB", bar="#FFFFFF", bar_line="#F3E6DB",
        ink="#0E1726", body="#17253D", muted="#566176", faint="#8A93A3", line="#D1D9E0",
        btn="#091F2C", btn_text="#FFFFFF", tile="#FFFFFF", tile_line="#F3DCCB",
        accent="#091F2C", on_accent="#FFFFFF", ppt="#D24726", xl="#107C41", ok_text="#FFFFFF",
        win="#FFFFFF", win_line="#EBE3DC", win_body="#F7F3EF", win_text="#3B4658", win_muted="#7C8696",
        win_pill="#F3EEE9", card="#FFFFFF", ring="#D8D0C8", xl_tint="#E3F3E8", cell="#D5DDD8",
        shade="#6B2E0A", shadow=".22", shadow2=".16"),
    "dark": Theme(
        hero="#131C2B", frame="#2A3649", bar="#0F1622", bar_line="#232E40",
        ink="#F5F7FA", body="#CDD5E0", muted="#97A3B4", faint="#6B7686", line="#3D444D",
        btn="#FFEADB", btn_text="#0E1726", tile="#1E293A", tile_line="#2F3D54",
        accent="#FFEADB", on_accent="#0E1726", ppt="#F0623D", xl="#3FB97A", ok_text="#0E1726",
        win="#1A2332", win_line="#2E3A4E", win_body="#111925", win_text="#D5DCE6", win_muted="#8792A4",
        win_pill="#243044", card="#1E293A", ring="#44536B", xl_tint="#173326", cell="#33415A",
        shade="#000000", shadow=".5", shadow2=".4"),
}

EASE = "cubic-bezier(.4,0,.2,1)"
REDUCED = ("@media (prefers-reduced-motion:reduce){*{animation:none!important}"
           ".st,.cur,.bA,.rip,.esc,.ty{opacity:0}}")


def svg_doc(w, h, label, css, defs, body):
    style = f"<style>{css}</style>" if css else ""
    dd = f"<defs>{defs}</defs>" if defs else ""
    return (f'<svg xmlns="http://www.w3.org/2000/svg" width="{w}" height="{h}" viewBox="0 0 {w} {h}" '
            f'role="img" aria-label="{label}"><title>{label}</title>{style}{dd}{body}</svg>\n')


def tile(kind, x, y, s, c):
    """A product badge on the small white square the product pages put above their headline."""
    b = round(s * .6)
    return (f'<rect x="{n(x + .5)}" y="{n(y + .5)}" width="{s - 1}" height="{s - 1}" rx="8" fill="{c.tile}" '
            f'stroke="{c.tile_line}"/>' + badge(kind, x + (s - b) / 2, y + (s - b) / 2, b, c))


def chevron_button(x, y, s, c):
    """The small dark square with a chevron that stands before "more" links."""
    cx, cy, a = x + s / 2, y + s / 2, s * .16
    return (f'<rect x="{n(x)}" y="{n(y)}" width="{s}" height="{s}" rx="{n(s * .27)}" fill="{c.btn}"/>'
            f'<path d="M{n(cx - a * .6)} {n(cy - a * 1.25)}l{n(a * 1.25)} {n(a * 1.25)}l{n(-a * 1.25)} {n(a * 1.25)}" '
            f'fill="none" stroke="{c.btn_text}" stroke-width="1.5" stroke-linecap="round" stroke-linejoin="round"/>')


def run(parts, size, x, y, fill, tracking=0):
    """One line set in more than one font. parts: [(text, face, relative size)]. Returns (svg, width)."""
    out, start = [], x
    for text, f, k in parts:
        svg, w = T(text, f, size * k, x, y, fill, tracking=tracking)
        out.append(svg)
        x += w
    return "".join(out), x - start


# ───────────────────────────── hero ─────────────────────────────

D = 16.0                  # seconds of one loop
TY0, TY1 = 0.5, 1.9       # the request is typed
CKT = (2.15, 2.6, 3.05)   # the three steps are ticked
CLICK = 4.2               # the slide show starts
DR0, DR1 = 7.5, 9.5       # the slider is dragged
BACK = 13.4               # Esc: back to the editing view
RESET = 14.3              # the live page is put back as it was, unseen


def frames(name, steps):
    """steps: [(seconds, declarations)] → @keyframes"""
    return f"@keyframes {name}{{" + "".join(f"{t / D * 100:.2f}%{{{decl}}}" for t, decl in steps) + "}"


def loop(cls):
    return f".{cls}{{animation:{cls} {n(D)}s {EASE} infinite}}"


def dragged(name, a, b):
    """a until the slider is dragged, b after it, a again for the next loop."""
    return frames(name, [(0, a), (DR0, a), (DR1, b), (RESET, b), (RESET + .5, a), (D, a)]) + loop(name)


COLLAGE_W, COLLAGE_H = 356, 338


def collage(c, css, defs):
    """What the product does, as the product pages show a product: a request typed to the agent, the
    steps it takes, a worksheet with a page on it, and a PowerPoint window whose slide becomes a live
    web page when the slide show starts. Returns the svg in its own coordinates (356 x 338)."""
    WX, WY, WW, WH, TB = 32, 128, 322, 206, 25    # the window and its title row
    SW, SH = 360, 202                             # the slide is drawn at this size ...
    FULL = WW / SW                                # ... fills the window under the title row in the show
    EX, EY, ES = 62, 29, 250 / SW                 # ... and sits here, smaller, while editing
    CREAM, PEACH, TAN, ORANGE, BROWN = "#FFF3E8", "#FFB98C", "#E7B79B", "#FF7A2E", "#5E2409"
    s = []
    defs.append(f'<filter id="sh" x="-20%" y="-20%" width="140%" height="150%"><feDropShadow dx="0" dy="10" '
                f'stdDeviation="14" flood-color="{c.shade}" flood-opacity="{c.shadow}"/></filter>')
    defs.append(f'<filter id="sh2" x="-20%" y="-40%" width="140%" height="200%"><feDropShadow dx="0" dy="4" '
                f'stdDeviation="6" flood-color="{c.shade}" flood-opacity="{c.shadow2}"/></filter>')
    defs.append('<linearGradient id="ob" x1="0" y1="0" x2="1" y2="1"><stop offset="0" stop-color="#FF9248"/>'
                '<stop offset="1" stop-color="#F2600C"/></linearGradient>')
    defs.append(f'<clipPath id="wc"><rect width="{WW}" height="{WH}" rx="10"/></clipPath>')
    defs.append(f'<clipPath id="sc"><path d="M0 {TB}H{WW}V{WH - 10}a10 10 0 0 1-10 10H10a10 10 0 0 1-10-10Z"/></clipPath>')
    defs.append(f'<clipPath id="lc"><rect width="{SW}" height="{SH}"/></clipPath>')
    defs.append(f'<linearGradient id="bar" x1="0" y1="0" x2="0" y2="1"><stop offset="0" stop-color="#FFC79E"/>'
                f'<stop offset="1" stop-color="{ORANGE}"/></linearGradient>')
    defs.append(f'<linearGradient id="fill" x1="0" y1="0" x2="1" y2="0"><stop offset="0" stop-color="{ORANGE}"/>'
                f'<stop offset="1" stop-color="#FFB068"/></linearGradient>')

    # the block of the product's colour that the cards and the window overlap
    s.append('<rect x="4" y="4" width="200" height="146" rx="16" fill="url(#ob)"/>')

    # the request, typed
    px, py, pw, ph = 26, 24, 206, 30
    ask, af, asize = "움직이는 차트 슬라이드로 만들어 줘", sans(500), 10.5
    ax = px + 31
    aw = af.width(ask, asize)
    s.append(f'<rect x="{px}" y="{py}" width="{pw}" height="{ph}" rx="15" fill="{c.card}" filter="url(#sh2)"/>')
    s.append(f'<rect x="{px + 6}" y="{py + 6}" width="18" height="18" rx="5.5" fill="{c.btn}"/>'
             f'<path d="M{px + 11.2} {py + 11}l3.4 4-3.4 4M{px + 16.2} {py + 19.4}h3.6" fill="none" '
             f'stroke="{c.btn_text}" stroke-width="1.5" stroke-linecap="round" stroke-linejoin="round"/>')
    s.append(T(ask, af, asize, ax, py + 18.9, c.body)[0])
    defs.append(f'<clipPath id="pc"><rect x="{ax - 2}" y="{py + 4}" width="{pw - 31 - 8}" height="{ph - 8}"/></clipPath>')
    s.append(f'<g clip-path="url(#pc)"><g class="ty"><rect x="{ax - 1}" y="{py + 5}" width="{pw}" height="{ph - 10}" '
             f'fill="{c.card}"/><rect class="cr" x="{ax}" y="{py + 8.5}" width="1.3" height="13" fill="{c.ink}"/></g></g>')
    typed = f"transform:translateX({n(aw + 3)}px)"
    css.append(frames("ty", [(0, "transform:translateX(0)"),
                             (TY0, f"transform:translateX(0);animation-timing-function:steps({len(ask)},end)"),
                             (TY1, typed), (14.9, typed), (14.96, "transform:translateX(0)"),
                             (D, "transform:translateX(0)")]))
    css.append(loop("ty") + "@keyframes cr{50%{opacity:0}}.cr{animation:cr 1s steps(1) infinite}")

    # what the agent then does
    kx, ky, kw, kh = 26, 60, 206, 56
    s.append(f'<rect x="{kx}" y="{ky}" width="{kw}" height="{kh}" rx="10" fill="{c.card}" filter="url(#sh2)"/>')
    for i, text in enumerate(("HTML 페이지 작성", ".pptm 파일로 빌드", "슬라이드 쇼 테스트")):
        cy = ky + 13 + i * 15
        s.append(f'<circle cx="{kx + 15}" cy="{cy}" r="4.6" fill="none" stroke="{c.ring}" stroke-width="1.2"/>')
        s.append(f'<g transform="translate({kx + 15} {cy})"><g class="ck{i}"><circle r="5.2" fill="{c.xl}"/>'
                 f'<path d="M-2.3 .1l1.6 1.7 3-3.4" fill="none" stroke="{c.ok_text}" stroke-width="1.3" '
                 f'stroke-linecap="round" stroke-linejoin="round"/></g></g>')
        s.append(T(text, sans(500), 9.5, kx + 27, cy + 3.4, c.body)[0])
        t = CKT[i]
        css.append(frames(f"ck{i}", [(0, "transform:scale(0)"), (t, "transform:scale(0)"),
                                     (t + .22, "transform:scale(1.15)"), (t + .36, "transform:scale(1)"),
                                     (14.9, "transform:scale(1)"), (15.1, "transform:scale(0)"),
                                     (D, "transform:scale(0)")]) + loop(f"ck{i}"))

    # the other product: a worksheet with a page on its cells
    ex, ey, ew, eh = 258, 18, 98, 84
    s.append(f'<rect x="{ex}" y="{ey}" width="{ew}" height="{eh}" rx="8" fill="{c.card}" filter="url(#sh2)"/>')
    s.append(f'<rect x="{ex + 7}" y="{ey + 6}" width="11" height="11" rx="3" fill="{c.xl}"/>'
             + T("X", sans(800), 7.2, ex + 12.5, ey + 14.1, "#fff", anchor="middle")[0])
    s.append(T("매출.xlsm", sans(500), 8, ex + 22, ey + 14.4, c.win_text)[0])
    gx, gy, gw, rh, cwid = ex + 7, ey + 23, ew - 14, 9.4, 21
    s.append(f'<rect x="{gx}" y="{gy}" width="{gw}" height="{rh}" fill="{c.xl_tint}"/>')
    grid = ("".join(f"M{gx} {n(gy + k * rh)}H{gx + gw}" for k in range(7))
            + "".join(f"M{gx + k * cwid} {gy}V{n(gy + 6 * rh)}" for k in range(5)))
    s.append(f'<path d="{grid}" fill="none" stroke="{c.win_line}" stroke-width=".7"/>')
    for col, widths in enumerate(((11, 13, 9, 12, 10), (9, 7, 10, 8, 9))):
        for row, wd in enumerate(widths, start=1):
            s.append(f'<rect x="{gx + col * cwid + 3.5}" y="{n(gy + row * rh + 3.3)}" width="{wd}" height="2.8" '
                     f'rx="1.4" fill="{c.cell}"/>')
    s.append(f'<rect x="{gx + cwid}" y="{n(gy + 2 * rh)}" width="{cwid}" height="{rh}" fill="none" stroke="{c.xl}" '
             f'stroke-width="1.3"/>')
    wx_, wy_ = gx + 2 * cwid + 2, gy + rh + 2.4
    s.append(f'<rect x="{wx_}" y="{n(wy_)}" width="{2 * cwid - 2.5}" height="{n(5 * rh - 4.6)}" rx="4" '
             f'fill="{c.card}" stroke="{c.xl}" stroke-opacity=".55" stroke-width=".9"/>')
    dcx, dcy, dr = wx_ + (2 * cwid - 2.5) / 2, wy_ + (5 * rh - 4.6) / 2, 12
    circ = 2 * math.pi * dr
    s.append(f'<g transform="translate({n(dcx)} {n(dcy)}) rotate(-90)"><circle r="{dr}" fill="none" '
             f'stroke="{c.xl_tint}" stroke-width="5"/><circle class="dn" r="{dr}" fill="none" stroke="{c.xl}" '
             f'stroke-width="5" stroke-linecap="round" stroke-dasharray="{n(circ)}" '
             f'stroke-dashoffset="{n(circ * .2)}"/></g>')
    css.append(dragged("dn", f"stroke-dashoffset:{n(circ * .55)}", f"stroke-dashoffset:{n(circ * .2)}"))

    # ── the window
    w = [f'<rect width="{WW}" height="{WH}" rx="10" fill="{c.win}" filter="url(#sh)"/>']
    w.append(f'<rect x="9" y="5.5" width="14" height="14" rx="3.5" fill="{c.ppt}"/>'
             + T("P", sans(800), 9, 16, 15.8, "#fff", anchor="middle")[0])
    w.append(T("3분기-실적.pptm", sans(500), 9.5, 29, 16.2, c.win_text)[0])
    w.append(f'<rect x="124" y="6.5" width="72" height="12" rx="6" fill="{c.win_pill}"/>'
             f'<circle cx="132.5" cy="12" r="2.3" fill="none" stroke="{c.win_muted}" stroke-width=".9"/>'
             f'<path d="M134.2 13.8l1.9 1.9" stroke="{c.win_muted}" stroke-width=".9" stroke-linecap="round"/>')
    bx, bw = 240, 74
    w.append(f'<g clip-path="url(#wc)"><g transform="translate({bx + bw / 2} 12.5)"><circle class="rip" r="24" '
             f'fill="{c.ppt}"/></g></g>')
    w.append(f'<g class="bA"><rect x="{bx + .5}" y="4.5" width="{bw - 1}" height="16" rx="5" fill="{c.win}" '
             f'stroke="{c.ppt}"/><path d="M{bx + 10} 8.6v7.8l6-3.9z" fill="{c.ppt}"/>'
             + T("슬라이드 쇼", sans(600), 9, bx + 21, 15.7, c.ppt)[0] + '</g>')
    w.append(f'<g class="bB"><rect x="{bx}" y="4" width="{bw}" height="17" rx="5.5" fill="{c.ppt}"/>'
             f'<circle class="pulse" cx="{bx + 13}" cy="12.5" r="2.8" fill="#fff"/>'
             + T("쇼 진행 중", sans(600), 9, bx + 21, 15.7, "#fff")[0] + '</g>')
    w.append(f'<g transform="translate(222 12.5)"><g class="esc"><rect x="-13" y="-7.5" width="26" height="15" rx="4" '
             f'fill="{c.win}" stroke="{c.win_muted}"/>'
             + T("Esc", sans(600), 8, 0, 2.9, c.win_muted, anchor="middle")[0] + '</g></g>')
    w.append(f'<path d="M0 {TB - .5}H{WW}" stroke="{c.win_line}"/>')

    # under the title row: the editing view, and the slide
    B = [f'<rect width="{WW}" height="{WH - TB}" fill="{c.win_body}"/>']
    x = 12
    for k, name in enumerate(("파일", "홈", "삽입", "디자인", "전환", "슬라이드 쇼")):
        on = k == 1
        svg, tw = T(name, sans(600 if on else 500), 8, x, 12.6, c.win_text if on else c.win_muted)
        B.append(svg)
        if on:
            B.append(f'<rect x="{n(x)}" y="15.4" width="{n(tw)}" height="1.6" rx=".8" fill="{c.ppt}"/>')
        x += tw + 11
    B.append(f'<path d="M0 19.5H{WW}" stroke="{c.win_line}"/>')
    for k, fill in enumerate((BROWN, "#FFFFFF", "#FFFFFF", "#FFD9C2", "#FFFFFF")):
        y = 28 + k * 30
        B.append(f'<rect x="12" y="{y}" width="40" height="22.5" rx="2" fill="{fill}" stroke="{c.win_line}" '
                 f'stroke-width=".8"/>')
        if k == 0:
            B.append(f'<rect x="16" y="{y + 8}" width="17" height="2.6" rx="1.3" fill="{CREAM}"/>'
                     f'<rect x="16" y="{y + 13}" width="11" height="1.8" rx=".9" fill="{PEACH}"/>')
        elif k == 2:
            B.append(f'<rect x="15.5" y="{y + 4}" width="13" height="2" rx="1" fill="#59636E"/>'
                     f'<rect x="15.5" y="{y + 9}" width="10" height="1.4" rx=".7" fill="#C8CDD3"/>'
                     f'<rect x="15.5" y="{y + 12.5}" width="12" height="1.4" rx=".7" fill="#C8CDD3"/>'
                     + "".join(f'<rect x="{n(33 + j * 3.6)}" y="{n(y + 18 - h)}" width="2.2" height="{h}" fill="#C8CDD3"/>'
                               for j, h in enumerate((5, 7, 6, 9, 8, 11))))
            B.append(f'<rect x="10.3" y="{n(y - 1.7)}" width="43.4" height="25.9" rx="3.2" fill="none" stroke="{c.ppt}" '
                     f'stroke-width="1.3"/>')
        elif k == 3:
            B.append(f'<circle cx="24" cy="{n(y + 11.2)}" r="5" fill="{ORANGE}"/>'
                     f'<rect x="33" y="{y + 8}" width="14" height="2" rx="1" fill="{BROWN}"/>'
                     f'<rect x="33" y="{n(y + 12.5)}" width="10" height="1.6" rx=".8" fill="#C98A66"/>')
        else:
            B.append(f'<rect x="15.5" y="{y + 4}" width="15" height="2" rx="1" fill="#59636E"/>'
                     + "".join(f'<rect x="15.5" y="{n(y + 9 + j * 3.6)}" width="{wd}" height="1.4" rx=".7" fill="#C8CDD3"/>'
                               for j, wd in enumerate((28, 24, 30))))

    # the live page (underneath)
    L = [f'<rect width="{SW}" height="{SH}" fill="{BROWN}"/>', '<circle cx="338" cy="-36" r="150" fill="#6C2B0C"/>']

    kpi = sans(700)
    ksize, kbase, lh = 54, 96, 64
    cw = max(kpi.width(d, ksize) for d in "0123456789")
    tens, ones = "6789", "234567"            # 62 → 97
    in1 = [T("3분기 실적", sans(600), 10, 24, 36, PEACH, tracking=30)[0]]
    in1.append(f'<clipPath id="dc"><rect x="18" y="{kbase - 46}" width="{n(cw * 2 + 8)}" height="52"/></clipPath>')
    strips = []
    for k, (seq, cls) in enumerate(((tens, "d10"), (ones, "d1"))):
        col = "".join(
            T(d, kpi, ksize, 22 + cw * k + cw / 2, kbase - (len(seq) - 1 - i) * lh, CREAM, anchor="middle")[0]
            for i, d in enumerate(seq))
        strips.append(f'<g class="{cls}">{col}</g>')
        up = (len(seq) - 1) * lh
        css.append(dragged(cls, f"transform:translateY({up}px)", "transform:translateY(0)"))
    in1.append(f'<g clip-path="url(#dc)">{"".join(strips)}</g>')
    in1.append(T("%", sans(600), 26, 22 + cw * 2 + 4, kbase, CREAM, attrs=' fill-opacity=".72"')[0])
    in1.append(T("목표 달성률", sans(500), 10.5, 24, 116, TAN)[0])
    bdx = 22 + cw * 2 + 4 + 58
    in1.append(f'<g transform="translate({n(bdx)} 66)"><g class="bd"><rect x="-27" y="-9" width="54" height="18" '
               f'rx="5" fill="#FFE1C9"/>' + T("목표 달성", sans(700), 9.5, 0, 3.4, BROWN, anchor="middle")[0]
               + '</g></g>')
    L.append(f'<g class="in1">{"".join(in1)}</g>')

    tx, tw_, ty = 24, 140, 152
    f0, f1 = .36, .86
    in2 = [T("신규 계약", sans(600), 9.5, tx, ty - 11, TAN)[0],
           f'<rect x="{tx}" y="{ty - 2}" width="{tw_}" height="4" rx="2" fill="#fff" fill-opacity=".18"/>',
           f'<g transform="translate({tx} 0)"><rect class="fl" y="{ty - 2}" width="{n(tw_ * f1)}" height="4" rx="2" '
           f'fill="url(#fill)"/></g>',
           f'<g class="kn"><circle cx="{n(tx + tw_ * f1)}" cy="{ty}" r="7.5" fill="{CREAM}"/>'
           f'<circle cx="{n(tx + tw_ * f1)}" cy="{ty}" r="3" fill="{ORANGE}"/></g>',
           T("값을 바꾸면 차트가 바로 따라옵니다", sans(500), 9, tx, ty + 23, "#D9A283")[0]]
    L.append(f'<g class="in2">{"".join(in2)}</g>')
    dx = tw_ * (f1 - f0)
    css.append(dragged("kn", f"transform:translateX({n(-dx)}px)", "transform:translateX(0)"))
    css.append(dragged("fl", f"transform:scaleX({n(f0 / f1)})", "transform:scaleX(1)"))

    h0 = [.34, .46, .40, .55, .50, .62]
    h1 = [.52, .66, .60, .80, .86, 1.0]
    base, top, bw_, gap, bx0 = 168, 96, 13, 7.4, 210
    target = base - top * .78
    in3 = ['<rect x="196.5" y="22.5" width="143" height="161" rx="8" fill="#fff" fill-opacity=".07" '
           'stroke="#fff" stroke-opacity=".16"/>',
           T("월별 실적", sans(600), 9.5, 210, 45, "#FFE1C9")[0],
           f'<path d="M206 {n(target)}H330" stroke="#fff" stroke-opacity=".5" stroke-dasharray="3 3"/>',
           T("목표", sans(600), 8.5, 210, target - 4.5, "#FFE1C9")[0]]
    for i in range(6):
        x = bx0 + i * (bw_ + gap)
        in3.append(f'<g transform="translate({n(x)} {base})"><rect class="b{i}" y="{n(-top * h1[i])}" width="{bw_}" '
                   f'height="{n(top * h1[i])}" rx="2" fill="url(#bar)"/></g>')
        r0, t0 = n(h0[i] / h1[i]), CLICK + 1.1 + i * .07
        css.append(frames(f"b{i}", [(0, "transform:scaleY(0)"), (t0, "transform:scaleY(0)"),
                                    (t0 + .8, f"transform:scaleY({r0})"), (DR0, f"transform:scaleY({r0})"),
                                    (DR1, "transform:scaleY(1)"), (RESET, "transform:scaleY(1)"),
                                    (RESET + .5, "transform:scaleY(0)"), (D, "transform:scaleY(0)")]))
        css.append(loop(f"b{i}"))
    L.append(f'<g class="in3">{"".join(in3)}</g>')
    for i, cls in enumerate(("in1", "in2", "in3")):
        t0 = CLICK + .65 + i * .13
        hid, vis = "opacity:0;transform:translateY(9px)", "opacity:1;transform:translateY(0)"
        css.append(frames(cls, [(0, hid), (t0, hid), (t0 + .6, vis), (RESET, vis), (RESET + .4, hid), (D, hid)]))
        css.append(loop(cls))
    css.append(frames("bd", [(0, "transform:scale(0)"), (DR1 - .15, "transform:scale(0)"),
                             (DR1 + .1, "transform:scale(1.1)"), (DR1 + .28, "transform:scale(1)"),
                             (RESET, "transform:scale(1)"), (RESET + .4, "transform:scale(0)"),
                             (D, "transform:scale(0)")]))
    css.append(loop("bd"))
    css.append("@keyframes pulse{50%{opacity:.35}}.pulse{animation:pulse 1.3s ease-in-out infinite}")

    # the same slide as PowerPoint shows it while editing (on top; fades when the show starts)
    S = [f'<rect width="{SW}" height="{SH}" fill="#FFFFFF"/>',
         T("3분기 실적 보고", sans(700), 17, 24, 44, "#1F2328")[0],
         '<path d="M24 56.5H336" stroke="#D8DCE1"/>']
    for i, text in enumerate(("매출 목표 달성률 62%", "신규 계약 전 분기 대비 증가", "월별 실적은 오른쪽 차트 참조")):
        y = 84 + i * 23
        S.append(f'<circle cx="27" cy="{y - 3.6}" r="1.7" fill="#7B828C"/>')
        S.append(T(text, sans(400), 10.5, 36, y, "#59636E")[0])
    sb, st_top, sx0 = 150, 74, 226
    for i in range(6):
        x = sx0 + i * 18
        S.append(f'<rect x="{x}" y="{n(sb - st_top * h0[i] / .62)}" width="11" height="{n(st_top * h0[i] / .62)}" fill="#C8CDD3"/>')
    S.append(f'<path d="M218 {sb + .5}H338" stroke="#9AA0A8"/>')
    S.append(T("그림 1. 월별 실적", sans(400), 8.5, 278, sb + 16, "#818B98", anchor="middle")[0])
    S.append(T("3", sans(500), 8, 344, 192, "#A3A8B0", anchor="end")[0])
    S.append(f'<rect x=".6" y=".6" width="{SW - 1.2}" height="{SH - 1.2}" fill="none" stroke="#D9D2CB" stroke-width="1.2"/>')

    B.append(f'<g class="zm"><g clip-path="url(#lc)">{"".join(L)}</g><g class="st">{"".join(S)}</g></g>')
    w.append(f'<g clip-path="url(#sc)"><g transform="translate(0 {TB})">{"".join(B)}</g></g>')
    w.append(f'<rect x=".5" y=".5" width="{WW - 1}" height="{WH - 1}" rx="9.5" fill="none" stroke="{c.win_line}"/>')

    edit = f"transform:translate({EX}px,{EY}px) scale({ES:.4f})"
    full = f"transform:scale({FULL:.4f})"
    css.append(f".zm{{{full}}}")
    css.append(frames("zm", [(0, edit), (CLICK + .2, edit), (CLICK + .9, full), (BACK, full), (BACK + .7, edit),
                             (D, edit)]) + loop("zm"))
    shown, gone = "opacity:1", "opacity:0"
    css.append(frames("st", [(0, shown), (CLICK + .2, shown), (CLICK + .7, gone), (BACK + .15, gone),
                             (BACK + .6, shown), (D, shown)]))
    css.append(frames("bA", [(0, shown), (CLICK + .1, shown), (CLICK + .25, gone), (BACK, gone),
                             (BACK + .25, shown), (D, shown)]))
    css.append(frames("bB", [(0, gone), (CLICK + .1, gone), (CLICK + .25, shown), (BACK, shown),
                             (BACK + .25, gone), (D, gone)]))
    css.append(frames("rip", [(0, "opacity:0;transform:scale(.1)"), (CLICK, "opacity:0;transform:scale(.1)"),
                              (CLICK + .04, "opacity:.4;transform:scale(.2)"),
                              (CLICK + .6, "opacity:0;transform:scale(1)"), (D, "opacity:0;transform:scale(1)")]))
    still, down = "transform:translateY(0)", "transform:translateY(1.6px)"
    css.append(frames("esc", [(0, f"opacity:0;{still}"), (BACK - .75, f"opacity:0;{still}"),
                              (BACK - .5, f"opacity:1;{still}"), (BACK - .2, f"opacity:1;{still}"),
                              (BACK - .09, f"opacity:1;{down}"), (BACK + .05, f"opacity:1;{still}"),
                              (BACK + .35, f"opacity:1;{still}"), (BACK + .65, f"opacity:0;{still}"),
                              (D, f"opacity:0;{still}")]))
    css.append(loop("st") + loop("bA") + loop("bB") + loop("rip") + loop("esc"))

    # the pointer
    start = "214px,-28px"
    btn = f"{bx + bw / 2 + 4}px,14px"
    k0 = f"{n((tx + tw_ * f0) * FULL + 2)}px,{n(TB + ty * FULL + 3)}px"
    k1 = f"{n((tx + tw_ * f1) * FULL + 2)}px,{n(TB + ty * FULL + 3)}px"
    rest = f"{n(176 * FULL)}px,{n(TB + 184 * FULL)}px"

    def at(pos, op=1, sc=1):
        return f"opacity:{op};transform:translate({pos}) scale({sc})"

    css.append(frames("cur", [
        (0, at(start, 0)), (3.2, at(start, 0)), (3.5, at(start)),
        (CLICK - .1, at(btn)), (CLICK, at(btn)), (CLICK + .08, at(btn, 1, .84)), (CLICK + .2, at(btn)),
        (CLICK + 1.4, at(btn)), (DR0 - .5, at(k0)), (DR0 - .2, at(k0)), (DR0 - .12, at(k0, 1, .84)),
        (DR0, at(k0, 1, .84)), (DR1, at(k1, 1, .84)), (DR1 + .15, at(k1)), (DR1 + .4, at(k1)),
        (DR1 + 1.2, at(rest)), (12.2, at(rest)), (12.6, at(rest, 0)), (D, at(start, 0))]))
    css.append(loop("cur"))
    w.append('<g class="cur"><path d="M0 0v15.6l4.2-3.7 2.9 6.7 2.7-1.2-2.9-6.5h5.7z" fill="#10151F" stroke="#fff" '
             'stroke-width="1.3" stroke-linejoin="round"/></g>')
    s.append(f'<g transform="translate({WX} {WY})">{"".join(w)}</g>')
    return "".join(s)


def hero(theme, st, phone=False):
    """phone=True draws the tall layout a narrow screen gets: the same parts, stacked."""
    c = THEMES[theme]
    W, x0, fit = (420, 28, 364) if phone else (846, 44, 386)
    css, defs, o = [], [], []

    head, it = sans(500), italic()
    K = 1.13    # the italic has a lower x-height than the sans it stands in
    line1 = (("PowerPoint", it, K), (" 와 ", head, 1), ("Excel", it, K), (" 안에서", head, 1))
    line2 = "웹 페이지가 그대로 동작합니다"
    widest = max(run(line1, 1, 0, 0, "", tracking=-25)[1], head.width(line2, 1, -25))
    size = min(33, fit / widest)

    # the left column, laid out from 0 and then placed
    TILE = 34
    L = [tile("ppt", x0, 0, TILE, c), tile("xl", x0 + TILE + 6, 0, TILE, c),
         f'<path d="M{x0 + 2 * TILE + 17.5} 6V{TILE - 6}" stroke="{c.muted}" stroke-opacity=".45"/>',
         T("Krocean", sans(600), 15.5, x0 + 2 * TILE + 28, TILE / 2 + 5.4, c.ink, tracking=-8)[0]]
    y = TILE + 20 + size
    L.append(run(line1, size, x0, y, c.ink, tracking=-25)[0])
    y += size * 1.24
    L.append(T(line2, head, size, x0, y, c.ink, tracking=-25)[0])
    y += 31
    L.append(T("Claude Code · Codex · Gemini CLI 에 말로 요청하면", sans(450), 14, x0 + .5, y, c.body)[0])
    y += 22
    L.append(T("서버와 애드인 없이 파일 하나로 완성됩니다.", sans(450), 14, x0 + .5, y, c.body)[0])
    y += 22
    bf, label = sans(600), "PPHTML-BD 보기"
    bw = bf.width(label, 13) + 34
    L.append(f'<rect x="{x0}" y="{n(y)}" width="{n(bw)}" height="38" rx="8" fill="{c.btn}"/>')
    L.append(T(label, bf, 13, x0 + 17, y + 23.7, c.btn_text)[0])
    L.append(T("Windows · macOS · .pptm · .xlsm", sans(500), 12.5, x0 + bw + 16, y + 23.4, c.muted)[0])
    block_h = y + 38

    if phone:
        top = 32
        cxy = ((W - COLLAGE_W) / 2 - 2, top + block_h + 24)
        HB = round(cxy[1] + COLLAGE_H + 26)
        rows, cols, row_h = 2, 2, 64
    else:
        HB = 392
        top = round((HB - block_h) / 2)
        cxy = (466, 30)
        rows, cols, row_h = 1, 4, 80
    H = HB + rows * row_h + (4 if phone else 0)

    defs.append(f'<clipPath id="oc"><rect width="{W}" height="{H}" rx="14"/></clipPath>')
    o.append(f'<g clip-path="url(#oc)"><rect width="{W}" height="{H}" fill="{c.bar}"/>'
             f'<rect width="{W}" height="{HB}" fill="{c.hero}"/></g>')
    o.append(f'<g transform="translate(0 {n(top)})">{"".join(L)}</g>')
    o.append(f'<g transform="translate({n(cxy[0])} {n(cxy[1])})">{collage(c, css, defs)}</g>')

    # ── under the hero, a white bar with the figures (where the product pages keep their second menu)
    cells = (("GitHub 스타", count(st["stars_total"])), ("예제 덱", str(EXAMPLE_DECKS)),
             ("최신 릴리스", st["repos"]["PPHTML-BD"]["release"] or "-"), ("라이선스", "MIT"))
    o.append(f'<path d="M0 {HB + .5}H{W}" stroke="{c.bar_line}"/>')
    cw = (W - 2 * x0) / cols
    for i, (label, value) in enumerate(cells):
        col, row = i % cols, i // cols
        x, y0 = x0 + col * cw, HB + row * row_h
        if col:
            o.append(f'<path d="M{n(round(x) + .5)} {y0 + (14 if phone else 22)}V{y0 + row_h - (10 if phone else 20)}" '
                     f'stroke="{c.bar_line}"/>')
            x += 22
        if row and not col:
            o.append(f'<path d="M{x0} {y0 + .5}H{W - x0}" stroke="{c.bar_line}"/>')
        o.append(T(label, sans(500), 11.5, x + .5, y0 + (26 if phone else 33), c.muted)[0])
        o.append(T(value, sans(600), 21, x, y0 + (50 if phone else 59), c.ink, tracking=-12)[0])

    o.append(f'<rect x=".5" y=".5" width="{W - 1}" height="{H - 1}" rx="13.5" fill="none" stroke="{c.frame}"/>')
    label = ("Krocean. PowerPoint 와 Excel 안에서 웹 페이지가 그대로 동작합니다. 에이전트에게 말로 요청하면 "
             "슬라이드가 만들어지고, 슬라이드 쇼를 시작하면 그 슬라이드가 움직이는 웹 페이지로 바뀌는 그림과 주요 수치")
    return svg_doc(W, H, label, "".join(css) + REDUCED, "".join(defs), "".join(o))


# ───────────────────────────── project rows ─────────────────────────────

def pill(text, x, y, c):
    """A small outlined tag; (x, y) is its left edge and the text baseline. Returns (svg, width)."""
    f = sans(600)
    w = f.width(text, 10.5) + 12
    return (f'<rect x="{n(x + .5)}" y="{n(y - 12.5)}" width="{n(w)}" height="17" rx="5" fill="none" stroke="{c.line}"/>'
            + T(text, f, 10.5, x + 6, y - .2, c.muted)[0]), w + 1


def strip(theme, w, kind, name, version, desc, stars, pad_left=0):
    """pad_left: empty room kept inside the picture, so two rows can sit side by side
    in the README with no space character between them (a space would wrap on a phone)."""
    c = THEMES[theme]
    H = 64
    o = [f'<path d="M0 .5H{w}" stroke="{c.line}"/>', badge(kind, 0, 18, 28, c)]
    svg, tw = T(name, sans(700), 16.5, 40, 31, c.ink, tracking=-6)
    o.append(svg)
    if version:
        o.append(pill(version, 40 + tw + 9, 30.5, c)[0])
    o.append(T(desc, sans(500), 12.5, 40.5, 51, c.muted)[0])
    o.append(chevron_button(w - 22, 21.5, 22, c))
    svg, cw = T(count(stars), sans(600), 13, w - 34, 37, c.ink, anchor="end")
    o.append(svg)
    o.append(star(w - 34 - cw - 10, 32.2, 5.6, c.faint))
    body = "".join(o)
    if pad_left:
        body = f'<g transform="translate({n(pad_left)} 0)">{body}</g>'
    return svg_doc(n(w + pad_left), H, f"{name} {version or ''} · {desc} · 별 {stars}개", "", "", body)


def strip_phone(theme, w, kind, name, version, desc, stars, half=False, pad_left=0):
    """The same row for a narrow screen, where the picture is shown at about 0.85 of its size:
    larger letters, fewer parts. half=True is the one that shares the line with another."""
    c = THEMES[theme]
    text = count(stars)
    if half:
        H = 62
        o = [f'<path d="M0 .5H{w}" stroke="{c.line}"/>', badge(kind, 0, 16, 23, c)]
        size = min(14.5, (w - 31) / sans(700).width(name, 1, -6))
        o.append(T(name, sans(700), size, 31, 29, c.ink, tracking=-6)[0])
        o.append(star(36, 44.6, 4.6, c.faint))
        svg, tw = T(text, sans(600), 10.5, 44, 48.2, c.ink)
        o.append(svg)
        if version:
            o.append(T("  ·  " + version, sans(500), 10.5, 44 + tw, 48.2, c.muted)[0])
    else:
        H = 68
        o = [f'<path d="M0 .5H{w}" stroke="{c.line}"/>', badge(kind, 0, 18, 30, c)]
        svg, tw = T(name, sans(700), 18, 42, 33, c.ink, tracking=-6)
        o.append(svg)
        if version:
            o.append(pill(version, 42 + tw + 9, 32.5, c)[0])
        size = min(12.5, (w - 42) / sans(500).width(desc, 1))
        o.append(T(desc, sans(500), size, 42.5, 54, c.muted)[0])
        svg, cw = T(text, sans(600), 13.5, w - 1, 33, c.ink, anchor="end")
        o.append(svg)
        o.append(star(w - 1 - cw - 10, 28.2, 5.8, c.faint))
    body = "".join(o)
    if pad_left:
        body = f'<g transform="translate({n(pad_left)} 0)">{body}</g>'
    return svg_doc(n(w + pad_left), H, f"{name} {version or ''} · {desc} · 별 {stars}개", "", "", body)


# Two pictures side by side: the left one is LEFT % wide, the right one fills the rest and
# keeps the GAP % between them as empty room inside itself (README: width 49.4% and 50.5%).
HALF, LEFT, GAP = 418, 49.4, 1.2
HALF_PHONE = 207


# ───────────────────────────── main ─────────────────────────────

def main():
    if "--offline" in sys.argv:
        stats = json.loads(STATS.read_text(encoding="utf-8"))
    else:
        try:
            stats = fetch_stats()
            STATS.write_text(json.dumps(stats, indent=2, ensure_ascii=False) + "\n", encoding="utf-8", newline="\n")
        except Exception as e:  # keep the last numbers rather than fail the build
            print(f"could not read the numbers from GitHub ({e}); using build/stats.json", file=sys.stderr)
            stats = json.loads(STATS.read_text(encoding="utf-8"))

    r = stats["repos"]
    rows = (  # file, kind, repository, description, shorter description for a phone
        ("ch1", "ppt", "PPHTML-BD", "PowerPoint 슬라이드 쇼 안에서 웹 페이지를 그대로 실행 · Windows · macOS",
         "PowerPoint 슬라이드 쇼 안에서 웹 페이지를 그대로 실행"),
        ("ch2", "xl", "XLHTML-BD", "Excel 시트 위의 HTML, 셀과 양방향 연결", ""),
        ("ch3", "decks", "ppt-html-100-decks", "발표 장르 100가지의 예제 덱", ""),
    )

    OUT.mkdir(exist_ok=True)
    files = {}
    for theme in THEMES:
        files[f"hero-{theme}.svg"] = hero(theme, stats)
        files[f"hero-phone-{theme}.svg"] = hero(theme, stats, phone=True)
        for file, kind, repo, desc, short in rows:
            v, stars = r[repo]["release"], r[repo]["stars"]
            first = file == "ch1"
            right = file == "ch3"
            files[f"{file}-{theme}.svg"] = strip(theme, 846 if first else HALF, kind, repo, v, desc, stars,
                                                 pad_left=HALF * GAP / LEFT if right else 0)
            files[f"{file}-phone-{theme}.svg"] = strip_phone(
                theme, 420 if first else HALF_PHONE, kind, repo, v, short or desc, stars, half=not first,
                pad_left=HALF_PHONE * GAP / LEFT if right else 0)
    for stale in OUT.glob("*.svg"):
        if stale.name not in files:
            stale.unlink()
    for name, text in files.items():
        (OUT / name).write_text(text, encoding="utf-8", newline="\n")
        print(f"{name:22} {len(text.encode('utf-8')) / 1024:6.1f} KB")


if __name__ == "__main__":
    main()
