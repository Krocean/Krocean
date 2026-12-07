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
        self.glyphs = self.tt.getGlyphSet(location={"wght": weight})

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


def wave(x0, y, period, amp, length):
    half = period / 2
    d = [f"M{n(x0)} {n(y)}q{n(half / 2)} {n(-2 * amp)} {n(half)} 0"]
    d += [f"t{n(half)} 0"] * (math.ceil(length / half) - 1)
    return "".join(d)


def arrow(cx, cy, size, stroke, width=1.5):
    a = size / 2
    return (f'<path d="M{n(cx - a)} {n(cy)}H{n(cx + a)}M{n(cx + a - a * .72)} {n(cy - a * .72)}'
            f'L{n(cx + a)} {n(cy)}L{n(cx + a - a * .72)} {n(cy + a * .72)}" fill="none" '
            f'stroke="{stroke}" stroke-width="{width}" stroke-linecap="round" stroke-linejoin="round"/>')


def badge(kind, x, y, s, c):
    """The small square that says which product a row is about."""
    r = n(s * .25)
    if kind == "decks":
        q, g = s * .2, s * .09
        cx, cy = x + s / 2, y + s / 2
        cells = "".join(f'<rect x="{n(cx + dx)}" y="{n(cy + dy)}" width="{n(q)}" height="{n(q)}" rx="{n(q * .22)}" fill="#fff"/>'
                        for dx in (-q - g / 2, g / 2) for dy in (-q - g / 2, g / 2))
        return f'<rect x="{n(x)}" y="{n(y)}" width="{s}" height="{s}" rx="{r}" fill="{c.accent}"/>{cells}'
    letter, fill = ("P", c.ppt) if kind == "ppt" else ("X", c.xl)
    return (f'<rect x="{n(x)}" y="{n(y)}" width="{s}" height="{s}" rx="{r}" fill="{fill}"/>'
            + T(letter, sans(800), s * .56, x + s / 2, y + s * .7, "#fff", anchor="middle")[0])


class Theme(dict):
    __getattr__ = dict.__getitem__


# The neutral tones are GitHub's own (Primer), so the pictures sit in the page like part of it.
THEMES = {
    "light": Theme(
        panel="#F6F8FA", panel_line="#D1D9E0", ink="#1F2328", muted="#59636E", faint="#818B98",
        line="#D1D9E0", accent="#1F5FD9", ppt="#D04423", xl="#1F7A4D",
        chrome="#FFFFFF", chrome_line="#D1D9E0", bar_text="#59636E", bar_line="#E6EAEF",
        chip_text="#454C54", on_accent="#FFFFFF", shadow=".10", dots=".16"),
    "dark": Theme(
        panel="#151B23", panel_line="#3D444D", ink="#F0F6FC", muted="#9198A1", faint="#656C76",
        line="#3D444D", accent="#6CA4FF", ppt="#F0623D", xl="#3FB97A",
        chrome="#0D1117", chrome_line="#3D444D", bar_text="#9198A1", bar_line="#262C36",
        chip_text="#C9D1D9", on_accent="#0D1117", shadow=".45", dots=".14"),
}

EASE = "cubic-bezier(.4,0,.2,1)"
REDUCED = "@media (prefers-reduced-motion:reduce){*{animation:none!important}.st,.cur,.bA,.rip,.esc{opacity:0}}"


def svg_doc(w, h, label, css, defs, body):
    style = f"<style>{css}</style>" if css else ""
    dd = f"<defs>{defs}</defs>" if defs else ""
    return (f'<svg xmlns="http://www.w3.org/2000/svg" width="{w}" height="{h}" viewBox="0 0 {w} {h}" '
            f'role="img" aria-label="{label}"><title>{label}</title>{style}{dd}{body}</svg>\n')


# ───────────────────────────── hero ─────────────────────────────

D = 14.0  # seconds of one loop


def frames(name, steps):
    """steps: [(seconds, declarations)] → @keyframes"""
    return f"@keyframes {name}{{" + "".join(f"{t / D * 100:.2f}%{{{decl}}}" for t, decl in steps) + "}"


def loop(cls):
    return f".{cls}{{animation:{cls} {n(D)}s {EASE} infinite}}"


def slide_stage(c, css, defs):
    """A PowerPoint slide that turns into a live web page when the slide show starts.
    Returns the svg of the stage in its own coordinates (360 x 232)."""
    SW, SH, BAR = 360, 202, 30
    BLUE, SKY = "#2F6BFF", "#9DBDFF"
    s = []
    defs.append(f'<filter id="sh" x="-20%" y="-20%" width="140%" height="150%"><feDropShadow dx="0" dy="10" '
                f'stdDeviation="13" flood-color="#000" flood-opacity="{c.shadow}"/></filter>')
    defs.append(f'<clipPath id="sc"><path d="M0 {BAR}H{SW}V{BAR + SH - 9}a9 9 0 0 1-9 9H9a9 9 0 0 1-9-9Z"/></clipPath>')
    defs.append(f'<radialGradient id="g1"><stop offset="0" stop-color="{BLUE}" stop-opacity=".5"/>'
                f'<stop offset="1" stop-color="{BLUE}" stop-opacity="0"/></radialGradient>')
    defs.append('<radialGradient id="g2"><stop offset="0" stop-color="#6D4DFF" stop-opacity=".34"/>'
                '<stop offset="1" stop-color="#6D4DFF" stop-opacity="0"/></radialGradient>')
    defs.append(f'<linearGradient id="bar" x1="0" y1="0" x2="0" y2="1"><stop offset="0" stop-color="{SKY}"/>'
                f'<stop offset="1" stop-color="{BLUE}"/></linearGradient>')
    defs.append(f'<linearGradient id="fill" x1="0" y1="0" x2="1" y2="0"><stop offset="0" stop-color="{BLUE}"/>'
                f'<stop offset="1" stop-color="{SKY}"/></linearGradient>')
    defs.append('<pattern id="pg" width="20" height="20" patternUnits="userSpaceOnUse">'
                '<path d="M20 .5H.5V20" fill="none" stroke="#fff" stroke-opacity=".045"/></pattern>')

    s.append(f'<rect width="{SW}" height="{BAR + SH}" rx="10" fill="{c.chrome}" filter="url(#sh)"/>')

    # the bar above the slide
    s.append(f'<rect x="10" y="7" width="16" height="16" rx="4" fill="{c.ppt}"/>')
    s.append(T("P", sans(800), 10.5, 18, 18.8, "#fff", anchor="middle")[0])
    s.append(T("3분기-실적.pptm", sans(500), 10.5, 33, 18.8, c.bar_text)[0])
    s.append(f'<path d="M0 {BAR - .5}H{SW}" stroke="{c.bar_line}"/>')
    bx, bw = 264, 86
    s.append(f'<g transform="translate({bx + bw / 2} 15)"><circle class="rip" r="26" fill="{c.accent}"/></g>')
    s.append(f'<g class="bA"><rect x="{bx + .5}" y="5.5" width="{bw - 1}" height="19" rx="5.5" fill="{c.chrome}" '
             f'stroke="{c.accent}"/><path d="M{bx + 12} 10.8v8.4l6.6-4.2z" fill="{c.accent}"/>'
             + T("슬라이드 쇼", sans(600), 9.5, bx + 24, 18.4, c.accent)[0] + '</g>')
    s.append(f'<g class="bB"><rect x="{bx}" y="5" width="{bw}" height="20" rx="6" fill="{c.accent}"/>'
             f'<circle class="pulse" cx="{bx + 15}" cy="15" r="3" fill="{c.on_accent}"/>'
             + T("쇼 진행 중", sans(600), 9.5, bx + 24, 18.4, c.on_accent)[0] + '</g>')
    s.append(f'<g transform="translate(236 15)"><g class="esc"><rect x="-15" y="-9" width="30" height="18" rx="4.5" '
             f'fill="{c.chrome}" stroke="{c.bar_text}"/>'
             + T("Esc", sans(600), 9, 0, 3.2, c.bar_text, anchor="middle")[0] + '</g></g>')

    # the live page (underneath)
    L = ['<rect width="360" height="202" fill="#0B1020"/>',
         '<g class="g1"><circle cx="304" cy="0" r="190" fill="url(#g1)"/></g>',
         '<g class="g2"><circle cx="20" cy="226" r="180" fill="url(#g2)"/></g>',
         '<rect width="360" height="202" fill="url(#pg)"/>']

    kpi = sans(700)
    ksize, kbase, lh = 54, 96, 64
    cw = max(kpi.width(d, ksize) for d in "0123456789")
    tens, ones = "6789", "234567"            # 62 → 97
    in1 = [T("3분기 실적", sans(600), 10, 24, 36, SKY, tracking=30)[0]]
    in1.append(f'<clipPath id="dc"><rect x="18" y="{kbase - 46}" width="{n(cw * 2 + 8)}" height="52"/></clipPath>')
    strips = []
    for k, (seq, cls) in enumerate(((tens, "d10"), (ones, "d1"))):
        col = "".join(
            T(d, kpi, ksize, 22 + cw * k + cw / 2, kbase - (len(seq) - 1 - i) * lh, "#fff", anchor="middle")[0]
            for i, d in enumerate(seq))
        strips.append(f'<g class="{cls}">{col}</g>')
        up = (len(seq) - 1) * lh
        css.append(frames(cls, [(0, f"transform:translateY({up}px)"), (5.4, f"transform:translateY({up}px)"),
                                (7.4, "transform:translateY(0)"), (12.7, "transform:translateY(0)"),
                                (13.2, f"transform:translateY({up}px)"), (D, f"transform:translateY({up}px)")]))
        css.append(loop(cls))
    in1.append(f'<g clip-path="url(#dc)">{"".join(strips)}</g>')
    in1.append(T("%", sans(600), 26, 22 + cw * 2 + 4, kbase, "#fff", attrs=' fill-opacity=".72"')[0])
    in1.append(T("목표 달성률", sans(500), 10.5, 24, 116, "#A6B1C6")[0])
    bdx = 22 + cw * 2 + 4 + 58
    in1.append(f'<g transform="translate({n(bdx)} 66)"><g class="bd"><rect x="-27" y="-9" width="54" height="18" '
               f'rx="5" fill="#2BD68F"/>' + T("목표 달성", sans(700), 9.5, 0, 3.4, "#04271A", anchor="middle")[0]
               + '</g></g>')
    L.append(f'<g class="in1">{"".join(in1)}</g>')

    tx, tw_, ty = 24, 140, 152
    f0, f1 = .36, .86
    in2 = [T("신규 계약", sans(600), 9, tx, ty - 11, "#93A3BD")[0],
           f'<rect x="{tx}" y="{ty - 2}" width="{tw_}" height="4" rx="2" fill="#fff" fill-opacity=".16"/>',
           f'<g transform="translate({tx} 0)"><rect class="fl" y="{ty - 2}" width="{n(tw_ * f1)}" height="4" rx="2" '
           f'fill="url(#fill)"/></g>',
           f'<g class="kn"><circle cx="{n(tx + tw_ * f1)}" cy="{ty}" r="7.5" fill="#fff"/>'
           f'<circle cx="{n(tx + tw_ * f1)}" cy="{ty}" r="3" fill="{BLUE}"/></g>',
           T("값을 바꾸면 차트가 즉시 반영됩니다", sans(500), 8.5, tx, ty + 23, "#7D8BA6")[0]]
    L.append(f'<g class="in2">{"".join(in2)}</g>')
    dx = tw_ * (f1 - f0)
    css.append(frames("kn", [(0, f"transform:translateX({n(-dx)}px)"), (5.4, f"transform:translateX({n(-dx)}px)"),
                             (7.4, "transform:translateX(0)"), (12.7, "transform:translateX(0)"),
                             (13.2, f"transform:translateX({n(-dx)}px)"), (D, f"transform:translateX({n(-dx)}px)")]))
    r = n(f0 / f1)
    css.append(frames("fl", [(0, f"transform:scaleX({r})"), (5.4, f"transform:scaleX({r})"),
                             (7.4, "transform:scaleX(1)"), (12.7, "transform:scaleX(1)"),
                             (13.2, f"transform:scaleX({r})"), (D, f"transform:scaleX({r})")]))
    css.append(loop("kn") + loop("fl"))

    h0 = [.34, .46, .40, .55, .50, .62]
    h1 = [.52, .66, .60, .80, .86, 1.0]
    base, top, bw_, gap, bx0 = 168, 96, 13, 7.4, 210
    target = base - top * .78
    in3 = ['<rect x="196.5" y="22.5" width="143" height="161" rx="8" fill="#fff" fill-opacity=".06" '
           'stroke="#fff" stroke-opacity=".14"/>',
           T("월별 실적", sans(600), 9.5, 210, 45, "#CBD4E3")[0],
           f'<path d="M206 {n(target)}H330" stroke="#fff" stroke-opacity=".5" stroke-dasharray="3 3"/>',
           T("목표", sans(600), 8, 210, target - 4.5, "#CBD4E3")[0]]
    for i in range(6):
        x = bx0 + i * (bw_ + gap)
        in3.append(f'<g transform="translate({n(x)} {base})"><rect class="b{i}" y="{n(-top * h1[i])}" width="{bw_}" '
                   f'height="{n(top * h1[i])}" rx="2" fill="url(#bar)"/></g>')
        r0, t0 = n(h0[i] / h1[i]), 3.0 + i * .07
        css.append(frames(f"b{i}", [(0, "transform:scaleY(0)"), (t0, "transform:scaleY(0)"),
                                    (t0 + .8, f"transform:scaleY({r0})"), (5.4, f"transform:scaleY({r0})"),
                                    (7.4, "transform:scaleY(1)"), (12.7, "transform:scaleY(1)"),
                                    (13.2, "transform:scaleY(0)"), (D, "transform:scaleY(0)")]))
        css.append(loop(f"b{i}"))
    L.append(f'<g class="in3">{"".join(in3)}</g>')
    for i, cls in enumerate(("in1", "in2", "in3")):
        t0 = 2.55 + i * .13
        hid, vis = "opacity:0;transform:translateY(9px)", "opacity:1;transform:translateY(0)"
        css.append(frames(cls, [(0, hid), (t0, hid), (t0 + .6, vis), (12.7, vis), (13.1, hid), (D, hid)]))
        css.append(loop(cls))
    css.append(frames("bd", [(0, "transform:scale(0)"), (7.25, "transform:scale(0)"), (7.5, "transform:scale(1.1)"),
                             (7.68, "transform:scale(1)"), (12.7, "transform:scale(1)"), (13.1, "transform:scale(0)"),
                             (D, "transform:scale(0)")]))
    css.append(loop("bd"))
    css.append("@keyframes g1{to{transform:translate(-46px,30px)}}@keyframes g2{to{transform:translate(50px,-26px)}}"
               ".g1{animation:g1 7s ease-in-out infinite alternate}.g2{animation:g2 9s ease-in-out infinite alternate}"
               "@keyframes pulse{50%{opacity:.35}}.pulse{animation:pulse 1.3s ease-in-out infinite}")

    # the same slide as PowerPoint shows it while editing (on top, slides away when the show starts)
    S = ['<rect width="360" height="202" fill="#FFFFFF"/>',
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

    s.append(f'<g clip-path="url(#sc)"><g transform="translate(0 {BAR})">{"".join(L)}<g class="st">{"".join(S)}</g></g></g>')
    s.append(f'<rect x=".5" y=".5" width="{SW - 1}" height="{BAR + SH - 1}" rx="9.5" fill="none" stroke="{c.chrome_line}"/>')
    css.append(frames("st", [(0, "transform:translateY(0)"), (2.25, "transform:translateY(0)"),
                             (2.95, f"transform:translateY(-{SH + 2}px)"), (11.75, f"transform:translateY(-{SH + 2}px)"),
                             (12.45, "transform:translateY(0)"), (D, "transform:translateY(0)")]))
    css.append(loop("st"))
    shown, gone = "opacity:1", "opacity:0"
    css.append(frames("bA", [(0, shown), (2.1, shown), (2.25, gone), (11.75, gone), (12.0, shown), (D, shown)]))
    css.append(frames("bB", [(0, gone), (2.1, gone), (2.25, shown), (11.75, shown), (12.0, gone), (D, gone)]))
    css.append(frames("rip", [(0, "opacity:0;transform:scale(.1)"), (2.0, "opacity:0;transform:scale(.1)"),
                              (2.04, "opacity:.4;transform:scale(.2)"), (2.6, "opacity:0;transform:scale(1)"),
                              (D, "opacity:0;transform:scale(1)")]))
    css.append(frames("esc", [(0, "opacity:0;transform:translateY(0)"), (11.0, "opacity:0;transform:translateY(0)"),
                              (11.25, "opacity:1;transform:translateY(0)"), (11.55, "opacity:1;transform:translateY(0)"),
                              (11.66, "opacity:1;transform:translateY(1.6px)"), (11.8, "opacity:1;transform:translateY(0)"),
                              (12.1, "opacity:1;transform:translateY(0)"), (12.4, "opacity:0;transform:translateY(0)"),
                              (D, "opacity:0;transform:translateY(0)")]))
    css.append(loop("bA") + loop("bB") + loop("rip") + loop("esc"))

    # the pointer
    btn = f"{bx + bw / 2 + 4}px,17px"
    k0, k1 = f"{n(tx + tw_ * f0 + 2)}px,{BAR + ty + 3}px", f"{n(tx + tw_ * f1 + 2)}px,{BAR + ty + 3}px"

    def at(pos, op=1, sc=1):
        return f"opacity:{op};transform:translate({pos}) scale({sc})"

    css.append(frames("cur", [
        (0, at("168px,150px", 0)), (.3, at("168px,150px", 0)), (.6, at("168px,150px")),
        (1.9, at(btn)), (2.0, at(btn)), (2.08, at(btn, 1, .84)), (2.2, at(btn)), (3.5, at(btn)),
        (4.9, at(k0)), (5.25, at(k0)), (5.33, at(k0, 1, .84)), (5.4, at(k0, 1, .84)),
        (7.4, at(k1, 1, .84)), (7.55, at(k1)), (7.8, at(k1)), (8.6, at("176px,214px")),
        (10.5, at("176px,214px")), (10.9, at("176px,214px", 0)), (D, at("168px,150px", 0))]))
    css.append(loop("cur"))
    s.append('<g class="cur"><path d="M0 0v15.6l4.2-3.7 2.9 6.7 2.7-1.2-2.9-6.5h5.7z" fill="#10151F" stroke="#fff" '
             'stroke-width="1.3" stroke-linejoin="round"/></g>')
    return "".join(s)


def hero(theme, st, phone=False):
    """phone=True draws the tall layout a narrow screen gets: the same parts, stacked."""
    c = THEMES[theme]
    STAGE_W, STAGE_H = 360, 232
    W, x0, top, fit = (420, 28, 54, 364) if phone else (846, 40, 62, 366)
    css, defs, o = [], [], []

    # ── who and what
    o.append(f'<path d="{wave(x0, top - 10, 10, 2.4, 20)}{wave(x0, top - 3.5, 10, 2.4, 20)}" fill="none" '
             f'stroke="{c.accent}" stroke-width="2" stroke-linecap="round"/>')
    o.append(T("Krocean", sans(800), 18, x0 + 28, top, c.ink, tracking=-12)[0])
    o.append(T("AI AGENT SKILLS FOR MICROSOFT OFFICE", sans(600), 10.5, x0 + .5, top + 50, c.accent, tracking=120)[0])

    head = sans(700)
    lines = ("PowerPoint 와 Excel 안에서", "웹 페이지가 그대로 동작합니다.")
    size = min(31, fit / max(head.width(t, 1, -16) for t in lines))
    y = top + 90
    o.append(T(lines[0], head, size, x0, y, c.ink, tracking=-16)[0])
    y += size * 1.36
    o.append(T(lines[1], head, size, x0, y, c.ink, tracking=-16)[0])

    o.append(T("Claude Code · Codex · Gemini CLI 에 말로 요청하면", sans(500), 14, x0 + .5, y + 34, c.muted)[0])
    o.append(T("서버와 애드인 없이 파일 하나로 완성됩니다.", sans(500), 14, x0 + .5, y + 55, c.muted)[0])

    cx, cy, chip_f = x0, round(y + 78), sans(600)
    for text in ("Windows", "macOS", ".pptm", ".xlsm"):
        w = chip_f.width(text, 11) + 18
        o.append(f'<rect x="{n(cx + .5)}" y="{cy + .5}" width="{n(w)}" height="23" rx="6" fill="none" stroke="{c.line}"/>')
        o.append(T(text, chip_f, 11, cx + 9, cy + 16, c.chip_text)[0])
        cx += w + 6
    text_bottom = cy + 24

    # ── the slide, and under everything a row of figures
    if phone:
        stage = (x0 + 2, text_bottom + 30)
        band = stage[1] + STAGE_H + 32
        rows, cols, row_h = 2, 2, 64
    else:
        stage = (446, 56)
        band = 344
        rows, cols, row_h = 1, 4, 88
    H = band + rows * row_h + (4 if phone else 0)

    defs.append(f'<pattern id="dots" width="18" height="18" patternUnits="userSpaceOnUse">'
                f'<circle cx="1.5" cy="1.5" r=".9" fill="{c.ink}" fill-opacity="{c.dots}"/></pattern>')
    defs.append('<radialGradient id="fade"><stop offset=".35" stop-color="#fff"/><stop offset="1" stop-color="#000"/>'
                '</radialGradient>')
    mx, my = stage[0] + STAGE_W / 2, stage[1] + STAGE_H / 2
    defs.append(f'<mask id="dm"><circle cx="{n(mx)}" cy="{n(my)}" r="300" fill="url(#fade)"/></mask>')
    defs.append(f'<clipPath id="pc"><rect x=".5" y=".5" width="{W - 1}" height="{band}"/></clipPath>')
    dots = (f'<g clip-path="url(#pc)"><rect x="{n(mx - 300)}" y="{n(my - 300)}" width="600" height="600" '
            f'fill="url(#dots)" mask="url(#dm)"/></g>')

    o.append(f'<g transform="translate({stage[0]} {stage[1]})">{slide_stage(c, css, defs)}</g>')

    cells = (("GitHub 스타", count(st["stars_total"])), ("예제 덱", str(EXAMPLE_DECKS)),
             ("최신 릴리스", st["repos"]["PPHTML-BD"]["release"] or "-"), ("라이선스", "MIT"))
    o.append(f'<path d="M.5 {band + .5}H{W - .5}" stroke="{c.panel_line}"/>')
    cw = (W - 2 * x0) / cols
    for i, (label, value) in enumerate(cells):
        col, row = i % cols, i // cols
        x, y0 = x0 + col * cw, band + row * row_h
        if col:
            o.append(f'<path d="M{n(round(x) + .5)} {y0 + (14 if phone else 24)}V{y0 + row_h - (10 if phone else 22)}" '
                     f'stroke="{c.panel_line}"/>')
            x += 22
        if row and not col:
            o.append(f'<path d="M{x0} {y0 + .5}H{W - x0}" stroke="{c.panel_line}"/>')
        o.append(T(label, sans(500), 11.5, x + .5, y0 + (26 if phone else 37), c.muted)[0])
        o.append(T(value, sans(700), 21, x, y0 + (50 if phone else 64), c.ink, tracking=-10)[0])

    panel = (f'<rect x=".5" y=".5" width="{W - 1}" height="{H - 1}" rx="12" fill="{c.panel}" '
             f'stroke="{c.panel_line}"/>')
    label = ("Krocean. PowerPoint 와 Excel 안에서 웹 페이지가 그대로 동작합니다. 편집 화면의 슬라이드가 "
             "슬라이드 쇼를 시작하면 움직이는 웹 페이지로 바뀌는 그림과 주요 수치")
    return svg_doc(W, H, label, "".join(css) + REDUCED, "".join(defs), panel + dots + "".join(o))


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
    o.append(arrow(w - 8, 32.5, 11, c.faint))
    svg, cw = T(count(stars), sans(600), 13, w - 26, 37, c.ink, anchor="end")
    o.append(svg)
    o.append(star(w - 26 - cw - 10, 32.2, 5.6, c.faint))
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
