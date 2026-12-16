# -*- coding: utf-8 -*-
"""aitell.py - AI 티 방지 모듈 (노트북 두 개가 함께 쓴다)

구성
  1. 규칙(R1~R9, 색감)과 기준값(CFG)           ... 기준값은 다니가 정한다
  2. 린터: HTML/계획의 AI 티 점검
  3. Penpot 방식 보드 트리 + 플렉스 레이아웃 계산 + SVG 출력
  4. 패턴 빌더: 계획(JSON) -> 보드 트리 (작은 모델은 배치만 고른다)
  5. 계획 검증, 프롬프트 조립, JSON 추출
"""
import re, json, random, unicodedata, colorsys
from xml.sax.saxutils import escape

# ---------------------------------------------------------------- 1. 규칙
RULES = {
    "R1": "모서리 둥근 사각형 카드를 전부 똑같이 쓰지 않는다. 카드 모양을 섞거나 줄인다.",
    "R2": "군말을 넣지 않는다. '~를 위해', '~하고' 같은 불필요한 말과 설명 문구를 뺀다. 문구는 짧게.",
    "R3": "모바일(390px) 화면을 따로 설계한다. 가로로 넘치거나 잘리면 안 된다.",
    "R4": "구역을 위쪽 선으로 나눠 나열하지 않는다. 여백, 배경 면, 크기 차로 구분한다.",
    "R5": "Claude/OpenAI 계열처럼 보이는 폰트(시스템 기본, Inter, Georgia 등)를 쓰지 않는다. 정해 둔 폰트 목록에서만 고른다.",
    "R6": "분류 라벨의 색과 글씨체를 본문과 같은 방식으로 흔하게 꾸미지 않는다. 라벨은 목록에서 정한 색과 서체만 쓴다.",
    "R7": "그라데이션을 쓰지 않는다. 단색이 기본이다.",
    "R8": "이모티콘을 쓰지 않는다. 필요하면 단순한 도형 아이콘만 쓴다.",
    "R9": "카드를 둥근 사각형으로 만들고 그 위에 설명 문구를 붙이는 구성을 반복하지 않는다.",
    "COLOR": "연갈색(베이지) 계열, 보라, 형광 초록, 블랙+형광 조합, 그라데이션 색감을 쓰지 않는다.",
}

# 아래 숫자와 목록은 임시값이다. 다니가 직접 바꾼다.
CFG = dict(
    max_gradients=0,
    max_emoji=0,
    max_rounded=4,            # 8px 이상 둥근 모서리 선언 최대 개수
    same_radius_share=0.6,    # 같은 radius 값이 이 비율을 넘으면 R1
    min_radius_decls=5,
    max_border_lines=2,       # 위/아래 선(border-top/bottom, hr) 최대 개수
    max_fillers=1,
    max_sections=8,
    max_title=30,             # 제목 글자 수 상한
    max_body=70,              # 본문 글자 수 상한
    filler_patterns=[r"[을를] 위해", r"위한\s", r"하고\s", r"하며\s", r"더욱", r"쉽고 빠르"],
    block_fonts=["inter", "system-ui", "-apple-system", "blinkmacsystemfont", "segoe ui", "roboto",
                 "arial", "helvetica", "georgia", "times new roman", "times", "sf pro", "söhne",
                 "styrene", "tiempos", "ui-sans-serif", "ui-serif"],
    allow_fonts=["Pretendard", "IBM Plex Sans KR", "Gothic A1", "Noto Serif KR",
                 "Nanum Myeongjo", "Gowun Dodum", "Black Han Sans", "Do Hyeon"],
)

# 임시 팔레트 (색감 린터를 통과하는 것만 넣었다). 실제 디자이너 팔레트로 교체한다.
PALETTES = {
    "ink_red":   dict(bg="#F2F2F0", surface="#E2E2DE", fg="#111111", muted="#6B6B66", accent="#D6381C"),
    "navy_gold": dict(bg="#0F1B2D", surface="#1A2A42", fg="#F2F2F2", muted="#9AA7BA", accent="#F2B705"),
    "cobalt":    dict(bg="#FFFFFF", surface="#EEF0F5", fg="#0A0A0A", muted="#5F6573", accent="#1F3FFF"),
    "graphite":  dict(bg="#1A1A1A", surface="#262626", fg="#EDEDED", muted="#9A9A9A", accent="#FF6A00"),
    "paper_blue": dict(bg="#FAFAFA", surface="#E8EEF5", fg="#1B1B1B", muted="#5E6670", accent="#0057B8"),
    "rose_gray": dict(bg="#EFEFEF", surface="#DDDDDD", fg="#161616", muted="#666666", accent="#C2185B"),
    "teal_coral": dict(bg="#F7F9F9", surface="#DCE9E9", fg="#0C1F1F", muted="#527070", accent="#E8553D"),
}

SHAPE_LANGUAGES = {
    "sharp":        dict(surface=0, control=0),
    "pill_controls": dict(surface=0, control=999),
    "soft_one":     dict(surface=6, control=6),
}
SEPARATORS = ["band", "space", "numbered"]

# ---------------------------------------------------------------- 2. 린터
_HEX = re.compile(r"#(?:[0-9a-fA-F]{6}|[0-9a-fA-F]{3})\b")
_EMOJI = re.compile("[\U0001F300-\U0001FAFF☀-➿⭐⬆↔-↪✅❌✨]")


def hex_to_hsl(h):
    h = h.lstrip("#")
    if len(h) == 3:
        h = "".join(c * 2 for c in h)
    r, g, b = (int(h[i:i + 2], 16) / 255 for i in (0, 2, 4))
    hh, l, s = colorsys.rgb_to_hls(r, g, b)
    return hh * 360, s, l


def color_flags(hexcolor):
    """AI 느낌이 나는 색이면 이유를 돌려준다."""
    try:
        h, s, l = hex_to_hsl(hexcolor)
    except Exception:
        return None
    if 250 <= h <= 310 and s > 0.30 and 0.15 < l < 0.9:
        return "보라 계열"
    if 20 <= h <= 48 and 0.12 <= s <= 0.65 and 0.55 <= l <= 0.93:
        return "연갈색/베이지 계열"
    if 85 <= h <= 160 and s > 0.7 and l > 0.45:
        return "형광 초록 계열"
    return None


def count_fillers(text):
    return sum(len(re.findall(p, text)) for p in CFG["filler_patterns"])


def lint_html(html):
    """HTML 문자열을 정적으로 점검한다. [{rule, msg}] 를 돌려준다."""
    v = []
    # R1: 둥근 모서리
    radii = [r.strip().split()[0] for r in re.findall(r"border-radius\s*:\s*([^;}\"']+)", html, flags=re.I)]
    if radii:
        top = max(set(radii), key=radii.count)
        share = radii.count(top) / len(radii)
        if len(radii) >= CFG["min_radius_decls"] and share > CFG["same_radius_share"]:
            v.append(dict(rule="R1", msg=f"border-radius {top} 가 {len(radii)}개 중 {share:.0%}를 차지한다"))
        big = 0
        for r in radii:
            m = re.match(r"([\d.]+)(px|rem|em|%)?", r)
            if m:
                n = float(m.group(1))
                unit = m.group(2) or "px"
                px = n * 16 if unit in ("rem", "em") else n
                if (unit == "%" and n >= 20) or (unit != "%" and px >= 8):
                    big += 1
        if big > CFG["max_rounded"]:
            v.append(dict(rule="R1", msg=f"8px 이상 둥근 모서리가 {big}개다 (최대 {CFG['max_rounded']})"))
    # R2: 군말
    body = re.sub(r"<(script|style)[\s\S]*?</\1>", " ", html, flags=re.I)
    body = re.sub(r"<[^>]+>", " ", body)
    n = count_fillers(body)
    if n > CFG["max_fillers"]:
        v.append(dict(rule="R2", msg=f"군말 패턴이 {n}번 나온다"))
    # R3 (정적): viewport, 미디어쿼리
    if "viewport" not in html.lower():
        v.append(dict(rule="R3", msg="viewport 메타 태그가 없다"))
    if "@media" not in html and "clamp(" not in html and "auto-fit" not in html and "auto-fill" not in html:
        v.append(dict(rule="R3", msg="모바일 대응(@media, clamp, auto-fit)이 보이지 않는다"))
    # R4: 선
    lines = len(re.findall(r"border-(top|bottom)\s*:\s*[^;]*\d+px", html, flags=re.I)) + len(re.findall(r"<hr\b", html, flags=re.I))
    if lines > CFG["max_border_lines"]:
        v.append(dict(rule="R4", msg=f"위/아래 선이 {lines}개다 (최대 {CFG['max_border_lines']})"))
    # R5: 폰트
    fams = []
    for decl in re.findall(r"font-family\s*:\s*([^;}\"]+)", html, flags=re.I):
        fams += [f.strip().strip("'\"").lower() for f in decl.split(",")]
    bad = sorted({f for f in fams if f in CFG["block_fonts"]})
    if bad:
        v.append(dict(rule="R5", msg="금지 폰트가 쓰였다: " + ", ".join(bad)))
    allowed = [f.lower() for f in CFG["allow_fonts"]]
    if fams and not any(f in allowed for f in fams):
        v.append(dict(rule="R5", msg="허용 폰트 목록의 폰트가 하나도 쓰이지 않았다"))
    # R7: 그라데이션
    g = len(re.findall(r"gradient\s*\(", html, flags=re.I))
    if g > CFG["max_gradients"]:
        v.append(dict(rule="R7", msg=f"그라데이션이 {g}개다 (최대 {CFG['max_gradients']})"))
    # R8: 이모티콘
    e = len(_EMOJI.findall(body))
    if e > CFG["max_emoji"]:
        v.append(dict(rule="R8", msg=f"이모티콘이 {e}개다 (최대 {CFG['max_emoji']})"))
    # 색감
    seen = {}
    for c in set(x.lower() for x in _HEX.findall(html)):
        why = color_flags(c)
        if why:
            seen[c] = why
    if seen:
        v.append(dict(rule="COLOR", msg="; ".join(f"{c} ({w})" for c, w in sorted(seen.items()))))
    return v


def check_responsive(html, widths=(390, 1440), shot_dir=None):
    """playwright 로 가로 넘침을 확인하고 스크린샷을 남긴다. 실패하면 점검을 건너뛴다."""
    v, shots = [], []
    try:
        from playwright.sync_api import sync_playwright
        with sync_playwright() as p:
            b = p.chromium.launch()
            for w in widths:
                pg = b.new_page(viewport=dict(width=w, height=900))
                pg.set_content(html, wait_until="load")
                sw = pg.evaluate("document.documentElement.scrollWidth")
                if sw > w + 1:
                    v.append(dict(rule="R3", msg=f"{w}px 화면에서 가로로 {sw - w}px 넘친다"))
                if shot_dir:
                    path = f"{shot_dir}/shot_{w}.png"
                    pg.screenshot(path=path, full_page=True)
                    shots.append(path)
                pg.close()
            b.close()
    except Exception as ex:  # 설치 안 됨 등
        return [], [], f"화면 점검 건너뜀: {ex}"
    return v, shots, None


# ---------------------------------------------------------------- 3. 보드 트리와 레이아웃
def _cw(ch, size):
    if ch == " ":
        return size * 0.32
    if unicodedata.east_asian_width(ch) in ("W", "F"):
        return size * 1.0
    if ch.isupper() or ch.isdigit():
        return size * 0.62
    return size * 0.54


def text_width(s, size, weight=400):
    w = sum(_cw(c, size) for c in s)
    return w * (1.06 if weight >= 600 else 1.0)


def wrap_text(s, size, weight, maxw):
    maxw = max(maxw, size)
    lines = []
    for para in str(s).split("\n"):
        toks = []
        for tok in re.findall(r"\S+\s*", para):
            if text_width(tok.rstrip(), size, weight) > maxw:
                buf = ""
                for ch in tok:
                    if buf and text_width(buf + ch, size, weight) > maxw:
                        toks.append(buf)
                        buf = ch
                    else:
                        buf += ch
                toks.append(buf)
            else:
                toks.append(tok)
        cur = ""
        for tok in toks:
            if cur and text_width((cur + tok).rstrip(), size, weight) > maxw:
                lines.append(cur.rstrip())
                cur = tok
            else:
                cur += tok
        lines.append(cur.rstrip())
    return lines or [""]


def _pad(n):
    p = (n.get("flex") or {}).get("pad", 0)
    if isinstance(p, (int, float)):
        return [p] * 4
    if len(p) == 2:
        return [p[0], p[1], p[0], p[1]]
    return list(p)  # 위, 오른, 아래, 왼


def natural_w(n, avail):
    t = n["type"]
    if t == "text":
        size, wt = n.get("size", 16), n.get("weight", 400)
        w = max((text_width(p, size, wt) for p in str(n["chars"]).split("\n")), default=0)
        return min(w, avail)
    if t in ("rect", "ellipse"):
        return n["w"] if isinstance(n.get("w"), (int, float)) else 0
    if isinstance(n.get("w"), (int, float)):
        return n["w"]
    f = n.get("flex") or {}
    pt, pr, pb, pl = _pad(n)
    kids = n.get("children", [])
    if not kids:
        return pl + pr
    inner = max(avail - pl - pr, 0)
    ws = [natural_w(k, inner) for k in kids]
    gap = f.get("gap", 0)
    if f.get("dir", "column") == "row":
        w = sum(ws) + gap * (len(ws) - 1)
    else:
        w = max(ws)
    return min(w + pl + pr, avail)


def _shift(n, dx, dy):
    b = n["_box"]
    n["_box"] = (b[0] + dx, b[1] + dy, b[2], b[3])
    for k in n.get("children", []):
        _shift(k, dx, dy)


def place(n, x, y, w, h_over=None):
    """노드를 (x,y)에 폭 w로 놓고 높이를 돌려준다."""
    t = n["type"]
    if t == "text":
        size, wt = n.get("size", 16), n.get("weight", 400)
        lines = wrap_text(n["chars"], size, wt, w)
        n["_lines"] = lines
        h = len(lines) * size * n.get("lh", 1.3)
        n["_box"] = (x, y, w, h)
        return h
    if t in ("rect", "ellipse"):
        h = n.get("h", 0)
        if not isinstance(h, (int, float)):
            h = h_over or 0
        n["_box"] = (x, y, w, h)
        return h
    f = n.get("flex") or {}
    d = f.get("dir", "column")
    gap = f.get("gap", 0)
    ai = f.get("alignItems", "start")
    jc = f.get("justifyContent", "start")
    pt, pr, pb, pl = _pad(n)
    inner_w = max(w - pl - pr, 0)
    kids = n.get("children", [])
    fixed_h = n["h"] if isinstance(n.get("h"), (int, float)) else h_over
    if d == "column":
        cy = y + pt
        for k in kids:
            kw = k.get("w", "fill")
            cw = inner_w if (kw == "fill" or (ai == "stretch" and kw == "auto")) else (kw if isinstance(kw, (int, float)) else natural_w(k, inner_w))
            kh = place(k, x + pl, cy, cw)
            if ai == "center":
                _shift(k, (inner_w - cw) / 2, 0)
            elif ai == "end":
                _shift(k, inner_w - cw, 0)
            cy += kh + gap
        content_h = (cy - gap - y - pt) if kids else 0
        h = fixed_h if fixed_h is not None else content_h + pt + pb
        free = h - pt - pb - content_h
        if fixed_h is not None and free > 0 and kids:
            if jc == "center":
                for k in kids:
                    _shift(k, 0, free / 2)
            elif jc == "end":
                for k in kids:
                    _shift(k, 0, free)
            elif jc == "space-between" and len(kids) > 1:
                for i, k in enumerate(kids):
                    _shift(k, 0, free * i / (len(kids) - 1))
        n["_box"] = (x, y, w, h)
        return h
    # row
    ws = []
    nfill, used = 0, 0
    for k in kids:
        kw = k.get("w", "auto")
        if kw == "fill":
            nfill += 1
            ws.append(None)
        elif isinstance(kw, (int, float)):
            ws.append(kw)
            used += kw
        else:
            cw = natural_w(k, inner_w)
            ws.append(cw)
            used += cw
    rest = inner_w - used - gap * max(len(kids) - 1, 0)
    share = max(rest / nfill, 0) if nfill else 0
    ws = [share if c is None else c for c in ws]
    cx = x + pl
    if nfill == 0 and kids:
        total = sum(ws) + gap * (len(kids) - 1)
        free = inner_w - total
        if jc == "center":
            cx += free / 2
        elif jc == "end":
            cx += free
    gap_eff = gap
    if jc == "space-between" and nfill == 0 and len(kids) > 1:
        gap_eff = (inner_w - sum(ws)) / (len(kids) - 1)
    hs = []
    px = cx
    for k, cw in zip(kids, ws):
        hs.append(place(k, px, y + pt, cw))
        px += cw + gap_eff
    maxh = max(hs) if hs else 0
    h = fixed_h if fixed_h is not None else maxh + pt + pb
    avail_h = h - pt - pb
    px = cx
    for k, cw, kh in zip(kids, ws, hs):
        if ai == "stretch" and k["type"] == "board":
            place(k, px, y + pt, cw, h_over=avail_h)
        elif ai == "center":
            _shift(k, 0, (avail_h - kh) / 2)
        elif ai == "end":
            _shift(k, 0, avail_h - kh)
        px += cw + gap_eff
    n["_box"] = (x, y, w, h)
    return h


def layout(root, x=0, y=0):
    w = root["w"] if isinstance(root.get("w"), (int, float)) else 1440
    place(root, x, y, w)
    return root


def _clean(n):
    """_ 로 시작하는 계산 필드를 빼고 Penpot 방식 JSON으로 바꾼다."""
    out = {k: v for k, v in n.items() if not k.startswith("_") and k != "children"}
    if "_box" in n:
        x, y, w, h = n["_box"]
        out.update(x=round(x, 1), y=round(y, 1), width=round(w, 1), height=round(h, 1))
    if n.get("children"):
        out["children"] = [_clean(c) for c in n["children"]]
    return out


def to_penpot_json(root):
    return _clean(root)


_FALLBACK = "Noto Sans CJK KR, Noto Sans KR, sans-serif"


def to_svg(root, fonts=None):
    b = root["_box"]
    W, H = b[2], b[3]
    out = [f'<svg xmlns="http://www.w3.org/2000/svg" width="{W:.0f}" height="{H:.0f}" viewBox="0 0 {W:.0f} {H:.0f}">']

    def walk(n):
        x, y, w, h = n["_box"]
        t = n["type"]
        if t == "text":
            size, wt = n.get("size", 16), n.get("weight", 400)
            lh = size * n.get("lh", 1.3)
            fam = escape(n.get("font", "sans-serif"))
            al = n.get("align", "left")
            anchor = {"left": "start", "center": "middle", "right": "end"}[al]
            tx = {"left": x, "center": x + w / 2, "right": x + w}[al]
            for i, ln in enumerate(n["_lines"]):
                by = y + i * lh + lh / 2 + size * 0.35
                out.append(f'<text x="{tx:.1f}" y="{by:.1f}" font-family="{fam}, {_FALLBACK}" font-size="{size}" '
                           f'font-weight="{wt}" fill="{n.get("color", "#000")}" text-anchor="{anchor}">{escape(ln)}</text>')
            return
        fill = n.get("fill")
        stroke = n.get("stroke")
        attrs = f'fill="{fill}"' if fill else 'fill="none"'
        if stroke:
            attrs += f' stroke="{stroke["color"]}" stroke-width="{stroke.get("width", 1)}"'
        if t == "ellipse":
            out.append(f'<ellipse cx="{x + w / 2:.1f}" cy="{y + h / 2:.1f}" rx="{w / 2:.1f}" ry="{h / 2:.1f}" {attrs}/>')
        elif fill or stroke:
            r = min(n.get("radius", 0), h / 2, w / 2)
            out.append(f'<rect x="{x:.1f}" y="{y:.1f}" width="{w:.1f}" height="{h:.1f}" rx="{r:.1f}" {attrs}/>')
        for k in n.get("children", []):
            walk(k)

    walk(root)
    out.append("</svg>")
    return "\n".join(out)


# ---------------------------------------------------------------- 4. 패턴 빌더
PATTERNS = {
    "hero_split":  "왼쪽 글, 오른쪽 이미지 자리. copy: title, body, cta, kicker(선택)",
    "hero_text":   "큰 제목만. copy: title, body, cta",
    "list_rows":   "번호가 붙은 행 목록(카드 없음). copy: heading(선택), items=[{title, body}] 2~5개",
    "grid":        "열 배치. copy: heading(선택), cols(2~4), variant(block|open|outlined), items=[{title, body}] 2~6개",
    "stat_strip":  "큰 숫자 줄. copy: heading(선택), items=[{value, label}] 2~4개",
    "table_rows":  "표. copy: heading(선택), head=[열 이름], rows=[[셀]] 2~6행",
    "quote":       "인용문 하나. copy: text, author",
    "cta_band":    "행동 유도 띠. copy: title, cta",
    "footer":      "맨 아래. copy: columns=[{title, links=[글]}] 2~4개, note(선택)",
}


def _lum(hexcolor):
    h = hexcolor.lstrip("#")
    if len(h) == 3:
        h = "".join(c * 2 for c in h)
    rgb = [int(h[i:i + 2], 16) / 255 for i in (0, 2, 4)]
    rgb = [c / 12.92 if c <= 0.03928 else ((c + 0.055) / 1.055) ** 2.4 for c in rgb]
    return 0.2126 * rgb[0] + 0.7152 * rgb[1] + 0.0722 * rgb[2]


class DS:
    def __init__(self, direction, mobile):
        self.mobile = mobile
        pal = direction.get("palette") or PALETTES["ink_red"]
        base = PALETTES["ink_red"]
        self.pal = {k: pal.get(k, base[k]) for k in base}
        f = direction.get("fonts") or {}
        self.head = f.get("head", CFG["allow_fonts"][0])
        self.body = f.get("body", CFG["allow_fonts"][0])
        self.shape = SHAPE_LANGUAGES.get(direction.get("shape_language"), SHAPE_LANGUAGES["sharp"])
        self.sep = direction.get("separator", "band")
        m = mobile
        self.s = dict(h1=36 if m else 64, h2=26 if m else 40, h3=18 if m else 22,
                      body=16 if m else 18, small=13 if m else 14, big=40 if m else 64)
        self.sec_pad = [48, 20, 48, 20] if m else [96, 80, 96, 80]
        self.gap = 24 if m else 40

    def c(self, k):
        return self.pal[k]

    def on(self, bg):
        return "#FFFFFF" if _lum(bg) < 0.35 else "#111111"

    def rad(self, kind):
        return self.shape[kind]


def T(ds, chars, size, weight=400, color="fg", font="body", w="fill", align="left", lh=1.3, name=None, raw=None):
    return dict(type="text", name=name or "text", chars=chars, size=size, weight=weight,
                color=raw or ds.c(color), font=ds.head if font == "head" else ds.body,
                w=w, align=align, lh=lh)


def box(ds, children, d="column", gap=0, pad=0, fill=None, radius=0, stroke=None, w="fill", h="auto",
        ai="start", jc="start", name="board"):
    n = dict(type="board", name=name, w=w, h=h, flex=dict(dir=d, gap=gap, pad=pad, alignItems=ai, justifyContent=jc),
             children=children)
    if fill:
        n["fill"] = fill
    if radius:
        n["radius"] = radius
    if stroke:
        n["stroke"] = stroke
    return n


def button(ds, label, bg=None, name="button"):
    bg = bg or ds.c("accent")
    return box(ds, [T(ds, label, ds.s["body"] - 2, 700, raw=ds.on(bg), w="auto")], d="row",
               pad=[14, 28, 14, 28], fill=bg, radius=ds.rad("control"), w="auto", name=name)


def _heading(ds, copy):
    return [T(ds, copy["heading"], ds.s["h2"], 700, font="head", lh=1.2, name="heading")] if copy.get("heading") else []


def _p_hero_split(ds, c):
    left = [T(ds, c["kicker"], ds.s["small"], 700, color="accent", name="kicker")] if c.get("kicker") else []
    left += [T(ds, c["title"], ds.s["h1"], 800, font="head", lh=1.12, name="title"),
             T(ds, c["body"], ds.s["body"], 400, color="muted", name="body"),
             button(ds, c["cta"])]
    textcol = box(ds, left, gap=ds.gap // 2 + 8, name="text")
    image = dict(type="rect", name="image", w="fill", h=240 if ds.mobile else 440, fill=ds.c("accent"),
                 radius=ds.rad("surface"))
    if ds.mobile:
        return [textcol, image]
    return [box(ds, [textcol, image], d="row", gap=64, ai="center", name="hero")]


def _p_hero_text(ds, c):
    return [T(ds, c["title"], ds.s["big"] + (0 if ds.mobile else 16), 800, font="head", lh=1.08, name="title"),
            T(ds, c["body"], ds.s["h3"], 400, color="muted", name="body"),
            button(ds, c["cta"])]


def _p_list_rows(ds, c):
    rows = []
    for i, it in enumerate(c["items"], 1):
        num = T(ds, f"{i:02d}", ds.s["h2"], 800, color="accent", font="head", w=64 if ds.mobile else 120, name="no")
        title = T(ds, it["title"], ds.s["h3"], 700, name="title")
        body = T(ds, it["body"], ds.s["body"], 400, color="muted", name="body")
        if ds.mobile:
            rows.append(box(ds, [box(ds, [num, box(ds, [title, body], gap=6, name="text")], d="row", gap=12, name="row")], name="item"))
        else:
            rows.append(box(ds, [num, box(ds, [title], w="fill", name="t"), box(ds, [body], w="fill", name="b")],
                            d="row", gap=32, pad=[20, 0, 20, 0], name="row"))
    return _heading(ds, c) + [box(ds, rows, gap=8 if not ds.mobile else 20, name="rows")]


def _p_grid(ds, c):
    cols = 1 if ds.mobile else max(2, min(int(c.get("cols", 3)), 4))
    variant = c.get("variant", "block")
    cards = []
    for it in c["items"]:
        kids = [T(ds, it["title"], ds.s["h3"], 700, name="title"), T(ds, it["body"], ds.s["body"], 400, color="muted", name="body")]
        if variant == "block":
            cards.append(box(ds, kids, gap=10, pad=28, fill=ds.c("surface"), radius=ds.rad("surface"), name="card"))
        elif variant == "outlined":
            cards.append(box(ds, kids, gap=10, pad=28, radius=ds.rad("surface"), stroke=dict(color=ds.c("fg"), width=1.5), name="card"))
        else:
            cards.append(box(ds, kids, gap=10, pad=0, name="card"))
    rows = []
    for i in range(0, len(cards), cols):
        chunk = cards[i:i + cols]
        while len(chunk) < cols:
            chunk.append(box(ds, [], name="spacer"))
        rows.append(box(ds, chunk, d="row", gap=24, ai="stretch", name="row"))
    return _heading(ds, c) + [box(ds, rows, gap=24, name="grid")]


def _p_stat_strip(ds, c):
    cells = [box(ds, [T(ds, it["value"], ds.s["big"], 800, font="head", color="accent", lh=1.05, name="value"),
                      T(ds, it["label"], ds.s["small"], 400, color="muted", name="label")], gap=6, name="stat")
             for it in c["items"]]
    if ds.mobile:
        return _heading(ds, c) + [box(ds, cells, gap=24, name="stats")]
    return _heading(ds, c) + [box(ds, cells, d="row", gap=32, name="stats")]


def _p_table_rows(ds, c):
    head = c["head"]
    n = len(head)
    sz = ds.s["small"] if ds.mobile else ds.s["body"] - 2

    def row(cells, bold=False, fill=None, name="row"):
        return box(ds, [box(ds, [T(ds, str(x), sz, 700 if bold else 400, color="fg" if not bold else "muted", name="cell")], name="c", w="fill") for x in cells],
                   d="row", gap=12 if ds.mobile else 24, pad=[14, 16, 14, 16], fill=fill, name=name)
    rows = [row(head, bold=True, name="head")]
    for i, r in enumerate(c["rows"]):
        r = list(r)[:n] + [""] * max(0, n - len(r))
        rows.append(row(r, fill=ds.c("surface") if i % 2 == 0 else None))
    return _heading(ds, c) + [box(ds, rows, gap=0, radius=ds.rad("surface"), name="table")]


def _p_quote(ds, c):
    return [T(ds, c["text"], ds.s["h2"] + (0 if ds.mobile else 4), 600, font="head", lh=1.3, name="quote"),
            T(ds, c["author"], ds.s["small"], 700, color="muted", name="author")]


def _p_cta_band(ds, c):
    col = ds.on(ds.c("accent"))
    return [T(ds, c["title"], ds.s["h2"], 800, font="head", raw=col, lh=1.15, name="title"),
            button(ds, c["cta"], bg=ds.c("fg") if _lum(ds.c("fg")) < 0.5 else ds.c("bg"))]


def _p_footer(ds, c):
    cols = []
    for col in c["columns"]:
        kids = [T(ds, col["title"], ds.s["small"], 700, name="title")]
        kids += [T(ds, l, ds.s["small"], 400, color="muted", name="link") for l in col.get("links", [])]
        cols.append(box(ds, kids, gap=8, name="col"))
    out = [box(ds, cols, d="column" if ds.mobile else "row", gap=24 if ds.mobile else 48, name="cols")]
    if c.get("note"):
        out.append(T(ds, c["note"], ds.s["small"], 400, color="muted", name="note"))
    return out


_BUILDERS = dict(hero_split=_p_hero_split, hero_text=_p_hero_text, list_rows=_p_list_rows, grid=_p_grid,
                 stat_strip=_p_stat_strip, table_rows=_p_table_rows, quote=_p_quote, cta_band=_p_cta_band,
                 footer=_p_footer)


def build_design(plan, mobile=False):
    """계획(JSON) -> 보드 트리. 모델은 패턴과 글만 고르고, 좌표는 여기서 계산한다."""
    ds = DS(plan["direction"], mobile)
    width = 390 if mobile else 1440
    secs = []
    for i, s in enumerate(plan["sections"]):
        kids = _BUILDERS[s["pattern"]](ds, s["copy"])
        fill = None
        if ds.sep == "band":
            fill = ds.c("surface") if i % 2 == 1 else None
        if s["pattern"] == "cta_band":
            fill = ds.c("accent")
        if ds.sep == "numbered" and s["pattern"] not in ("footer", "cta_band", "hero_split", "hero_text"):
            kids = [T(ds, f"{i + 1:02d}", ds.s["small"], 700, color="muted", name="no")] + kids
        secs.append(box(ds, kids, gap=ds.gap, pad=ds.sec_pad, fill=fill, name=f"section-{i + 1}-{s['pattern']}"))
    root = box(ds, secs, w=width, fill=ds.c("bg"), name="page-mobile" if mobile else "page-desktop")
    return layout(root)


# ---------------------------------------------------------------- 5. 계획 검증과 프롬프트
EXAMPLE_PLAN = {
    "notes": "- 동네 자전거 수리점. 믿음직하고 빠른 느낌.\n- 각진 면과 큰 글자. 선 대신 배경 면으로 구역을 나눈다.",
    "direction": {
        "mood": "단단하고 직설적",
        "palette": PALETTES["cobalt"],
        "fonts": {"head": "Black Han Sans", "body": "Pretendard"},
        "shape_language": "pill_controls",
        "separator": "band",
    },
    "sections": [
        {"pattern": "hero_split", "copy": {"title": "자전거, 오늘 맡기면 내일 탄다", "body": "펑크부터 변속까지 당일 접수.", "cta": "수리 접수"}},
        {"pattern": "stat_strip", "copy": {"items": [{"value": "24h", "label": "평균 수리 시간"}, {"value": "12년", "label": "운영"}, {"value": "3만+", "label": "수리 건수"}]}},
        {"pattern": "list_rows", "copy": {"heading": "수리 순서", "items": [
            {"title": "접수", "body": "증상을 말하면 견적을 바로 알려준다."},
            {"title": "수리", "body": "부품을 갈고 변속을 맞춘다."},
            {"title": "인도", "body": "시운전 후 돌려준다."}]}},
        {"pattern": "grid", "copy": {"heading": "가격", "cols": 3, "variant": "outlined", "items": [
            {"title": "펑크", "body": "8,000원"}, {"title": "체인 교체", "body": "15,000원"}, {"title": "종합 점검", "body": "30,000원"}]}},
        {"pattern": "cta_band", "copy": {"title": "지금 접수하세요", "cta": "전화하기"}},
        {"pattern": "footer", "copy": {"columns": [{"title": "위치", "links": ["서울 마포구", "09:00-19:00"]}, {"title": "연락", "links": ["02-000-0000"]}], "note": "일요일 휴무"}},
    ],
    "extra_instructions": "본문 글꼴은 Pretendard, 제목은 Black Han Sans.",
}

_REQ = dict(
    hero_split=["title", "body", "cta"], hero_text=["title", "body", "cta"], quote=["text", "author"],
    cta_band=["title", "cta"])


def _strings(o):
    if isinstance(o, str):
        yield o
    elif isinstance(o, dict):
        for v in o.values():
            yield from _strings(v)
    elif isinstance(o, (list, tuple)):
        for v in o:
            yield from _strings(v)


def validate_plan(plan):
    """계획이 규칙과 모양을 지키는지 본다. 문제 문장 목록을 돌려준다(비어 있으면 통과)."""
    e = []
    if not isinstance(plan, dict):
        return ["계획이 JSON 객체가 아니다"]
    d = plan.get("direction")
    if not isinstance(d, dict):
        e.append("direction 이 없다")
        d = {}
    pal = d.get("palette")
    if not isinstance(pal, dict) or not all(isinstance(pal.get(k), str) and _HEX.fullmatch(pal.get(k, "")) for k in PALETTES["ink_red"]):
        e.append("palette 에 bg, surface, fg, muted, accent 가 #RRGGBB 로 모두 있어야 한다")
    else:
        for k, c in pal.items():
            why = color_flags(c)
            if why:
                e.append(f"COLOR: palette.{k} {c} 는 {why}이다")
    f = d.get("fonts") or {}
    for k in ("head", "body"):
        if f.get(k) not in CFG["allow_fonts"]:
            e.append(f"R5: fonts.{k} 는 허용 목록 {CFG['allow_fonts']} 중에서 골라야 한다")
    if d.get("shape_language") not in SHAPE_LANGUAGES:
        e.append(f"R1: shape_language 는 {list(SHAPE_LANGUAGES)} 중 하나")
    if d.get("separator") not in SEPARATORS:
        e.append(f"R4: separator 는 {SEPARATORS} 중 하나")
    secs = plan.get("sections")
    if not isinstance(secs, list) or not (3 <= len(secs) <= CFG["max_sections"]):
        e.append(f"sections 는 3~{CFG['max_sections']}개여야 한다")
        secs = secs if isinstance(secs, list) else []
    for i, s in enumerate(secs):
        if not isinstance(s, dict) or s.get("pattern") not in PATTERNS:
            e.append(f"sections[{i}].pattern 은 {list(PATTERNS)} 중 하나")
            continue
        p, c = s["pattern"], s.get("copy")
        if not isinstance(c, dict):
            e.append(f"sections[{i}].copy 가 없다")
            continue
        if i == 0 and not p.startswith("hero"):
            e.append("첫 구역은 hero_split 또는 hero_text")
        for k in _REQ.get(p, []):
            if not c.get(k):
                e.append(f"sections[{i}] {p}: copy.{k} 가 없다")
        if p in ("list_rows", "grid"):
            its = c.get("items")
            if not isinstance(its, list) or len(its) < 2 or not all(isinstance(x, dict) and x.get("title") and x.get("body") for x in its):
                e.append(f"sections[{i}] {p}: items 는 title, body 가 있는 2개 이상")
        if p == "stat_strip":
            its = c.get("items")
            if not isinstance(its, list) or len(its) < 2 or not all(isinstance(x, dict) and x.get("value") and x.get("label") for x in its):
                e.append(f"sections[{i}] stat_strip: items 는 value, label 이 있는 2개 이상")
        if p == "table_rows":
            if not isinstance(c.get("head"), list) or not isinstance(c.get("rows"), list) or len(c.get("rows", [])) < 2:
                e.append(f"sections[{i}] table_rows: head 와 rows(2행 이상)가 필요하다")
        if p == "footer":
            cols = c.get("columns")
            if not isinstance(cols, list) or len(cols) < 2 or not all(isinstance(x, dict) and x.get("title") for x in cols):
                e.append(f"sections[{i}] footer: columns 는 title 이 있는 2개 이상")
        t = c.get("title") or c.get("text") or ""
        if isinstance(t, str) and len(t) > CFG["max_title"] + (30 if p == "quote" else 0):
            e.append(f"R2: sections[{i}] 제목이 {len(t)}자다 (최대 {CFG['max_title']})")
        b = c.get("body")
        if isinstance(b, str) and len(b) > CFG["max_body"]:
            e.append(f"R2: sections[{i}] 본문이 {len(b)}자다 (최대 {CFG['max_body']})")
    allstr = " ".join(_strings(secs))
    if count_fillers(allstr) > CFG["max_fillers"]:
        e.append("R2: 군말 패턴('~를 위해', '~하고' 등)이 너무 많다")
    if _EMOJI.search(allstr):
        e.append("R8: 이모티콘이 들어 있다")
    if "gradient" in json.dumps(plan, ensure_ascii=False).lower() or "그라데이션" in allstr:
        e.append("R7: 그라데이션을 쓰지 않는다")
    return e


def extract_json(text):
    """모델 출력에서 JSON 하나를 꺼낸다. 못 찾으면 None."""
    text = re.sub(r"<think>[\s\S]*?</think>", "", text)
    m = re.search(r"```(?:json)?\s*([\s\S]*?)```", text)
    cand = m.group(1) if m else text
    a, b = cand.find("{"), cand.rfind("}")
    if a < 0 or b <= a:
        return None
    try:
        return json.loads(cand[a:b + 1])
    except Exception:
        return None


def planner_system():
    """작은 모델에 넣는 지침. 규칙과 패턴, 출력 모양을 담는다."""
    rules = "\n".join(f"- {k}: {v}" for k, v in RULES.items())
    pats = "\n".join(f"- {k}: {v}" for k, v in PATTERNS.items())
    return (
        "너는 웹 디자인 계획자다. 사용자의 요청을 보고 디자인 계획을 JSON 하나로만 출력한다. 설명, 코드 블록, 생각 과정은 쓰지 않는다.\n"
        "너는 좌표를 정하지 않는다. 방향과 구역 패턴과 글만 고른다. 배치 계산은 프로그램이 한다.\n\n"
        f"[지켜야 할 규칙]\n{rules}\n\n"
        f"[구역 패턴]\n{pats}\n\n"
        f"[고를 수 있는 값]\n- fonts.head, fonts.body: {CFG['allow_fonts']}\n"
        f"- direction.shape_language: {list(SHAPE_LANGUAGES)}\n- direction.separator: {SEPARATORS}\n"
        f"- palette: bg, surface, fg, muted, accent 를 #RRGGBB 로. 예시 팔레트: {json.dumps(PALETTES['cobalt'])}\n"
        f"- 구역은 3~{CFG['max_sections']}개. 첫 구역은 hero. 제목은 {CFG['max_title']}자 이하, 본문은 {CFG['max_body']}자 이하.\n"
        "- 요청 주제에 맞게 고른다. 같은 구성을 반복하지 않는다.\n\n"
        "[출력 모양 예시]\n" + json.dumps(EXAMPLE_PLAN, ensure_ascii=False)
    )


def frontier_prompt(brief, plan, design_json=None):
    """프론티어 모델에 보낼 프롬프트를 조립한다."""
    rules = "\n".join(f"- {k}: {v}" for k, v in RULES.items())
    d = plan["direction"]
    secs = json.dumps(plan["sections"], ensure_ascii=False, indent=1)
    p = (
        "아래 디자인 계획대로 단일 HTML 파일(CSS 포함, 외부 JS 없음)을 만들어라. 코드만 ```html 블록 하나로 출력한다.\n\n"
        f"## 요청\n{brief}\n\n## 노트\n{plan.get('notes', '')}\n\n"
        f"## 방향\n- 분위기: {d.get('mood', '')}\n- 팔레트: {json.dumps(d['palette'])}\n- 폰트: {json.dumps(d['fonts'], ensure_ascii=False)}"
        f" (웹폰트로 불러온다)\n- 모양: {d['shape_language']} (sharp=모서리 0, pill_controls=버튼만 둥근 알약, soft_one=6px 하나)\n"
        f"- 구역 구분: {d['separator']}\n\n## 구역과 글 (글은 바꾸지 말고 더 붙이지도 않는다)\n{secs}\n\n"
        f"## 지킬 규칙\n{rules}\n\n"
        "## 구현 조건\n- 데스크톱 1440px, 모바일 390px 둘 다 깨지지 않게. 모바일은 열을 한 줄로 쌓는다.\n"
        "- 위에 적힌 팔레트 색만 쓴다. 그라데이션, 이모티콘, 구역 위쪽 선을 쓰지 않는다.\n"
        "- 같은 모서리 값을 모든 카드에 반복하지 않는다.\n"
    )
    if plan.get("extra_instructions"):
        p += f"- 추가: {plan['extra_instructions']}\n"
    if design_json:
        p += "\n## 참고: 레이아웃 계산 결과(Penpot 보드 트리, 일부)\n```json\n" + design_json[:6000] + "\n```\n"
    return p


def fix_prompt(violations):
    lines = "\n".join(f"- {v['rule']}: {v['msg']}" for v in violations)
    return ("방금 만든 HTML을 점검했더니 아래 문제가 있다. 이 문제만 고쳐서 전체 HTML을 다시 ```html 블록 하나로 출력한다. "
            f"다른 부분은 바꾸지 않는다.\n{lines}")


def extract_html(text):
    m = re.search(r"```html\s*([\s\S]*?)```", text)
    if m:
        return m.group(1).strip()
    a = text.lower().find("<!doctype")
    return text[a:].strip() if a >= 0 else text.strip()


def random_constraints(rng=None):
    """학습 데이터가 한 스타일로 몰리지 않도록 샘플마다 뼈대를 무작위로 정한다."""
    rng = rng or random
    pal = rng.choice(list(PALETTES))
    heads = rng.sample(CFG["allow_fonts"], 2)
    return dict(palette_name=pal, palette=PALETTES[pal], head=heads[0], body=heads[1],
                shape_language=rng.choice(list(SHAPE_LANGUAGES)), separator=rng.choice(SEPARATORS),
                hero=rng.choice(["hero_split", "hero_text"]),
                n_sections=rng.randint(4, 7))


# ---------------------------------------------------------------- 6. 프론티어 모델 호출 (기본: Gemini)
def _post_retry(url, headers, body, tries=4):
    import requests, time
    last = None
    for i in range(tries):
        r = requests.post(url, headers=headers, json=body, timeout=240)
        if r.status_code in (429, 500, 502, 503, 504):
            last = f"{r.status_code} {r.text[:200]}"
            time.sleep(4 * (i + 1))
            continue
        if r.status_code >= 400:
            raise RuntimeError(f"{r.status_code} {r.text[:600]}")
        return r.json()
    raise RuntimeError("요청이 계속 실패했다: " + str(last))


def list_gemini_models(key):
    """키로 쓸 수 있는 flash 계열 모델 이름을 돌려준다."""
    import requests
    r = requests.get("https://generativelanguage.googleapis.com/v1beta/models?pageSize=200",
                     headers={"x-goog-api-key": key}, timeout=30)
    r.raise_for_status()
    out = []
    for m in r.json().get("models", []):
        if "generateContent" in m.get("supportedGenerationMethods", []) and "flash" in m["name"]:
            out.append(m["name"].split("/")[-1])
    return sorted(out)


def pick_gemini_model(key, preferred):
    """실제로 호출이 되는 모델을 고른다. 목록에 있어도 새 사용자에겐 막힌 모델이 있다."""
    cands = [preferred, "gemini-4-hydrogen", "gemini-4-neon", "gemini-4-carbon", "gemini-3.5-flash-lite", "gemini-3.1-flash-lite", "gemini-3.5-flash", "gemini-3-flash-preview", "gemini-flash-lite-latest", "gemini-flash-latest"]
    tried = []
    for m in dict.fromkeys(cands):
        try:
            call_frontier([dict(role="user", content="ok 라고만 답해")], "gemini", m, key, max_tokens=200)
            if tried:
                print("막힌 모델:", tried)
            print("쓸 모델:", m)
            return m
        except Exception as ex:
            tried.append((m, str(ex)[:120].replace("\n", " ")))
    raise RuntimeError("쓸 수 있는 Gemini 모델이 없다: " + str(tried))


def call_frontier(messages, provider, model, key, max_tokens=8000, system=None, json_mode=False):
    """provider: 'gemini'(기본), 'anthropic', 'openai'. messages: [{role, content}]"""
    if provider == "gemini":
        contents = [dict(role="user" if m["role"] == "user" else "model", parts=[dict(text=m["content"])]) for m in messages]
        gc = dict(maxOutputTokens=max_tokens)
        if json_mode:
            gc["responseMimeType"] = "application/json"
        think = None
        if "2.5" in model and "pro" not in model:
            think = dict(thinkingBudget=0)       # 생각 토큰이 출력 한도를 먹지 않게
        elif "gemini-3" in model or "gemini-4" in model:
            think = dict(thinkingLevel="low")
            gc["maxOutputTokens"] = max_tokens + 2000   # 생각 토큰 여유
        url = f"https://generativelanguage.googleapis.com/v1beta/models/{model}:generateContent"
        hd = {"x-goog-api-key": key, "Content-Type": "application/json"}
        body = dict(contents=contents, generationConfig=dict(gc))
        if system:
            body["systemInstruction"] = dict(parts=[dict(text=system)])
        if think:
            body["generationConfig"]["thinkingConfig"] = think
        try:
            data = _post_retry(url, hd, body)
        except RuntimeError as ex:
            if think and str(ex).startswith("400") and "think" in str(ex).lower():
                body["generationConfig"] = dict(gc)      # 생각 설정을 받지 않는 모델이면 빼고 다시
                data = _post_retry(url, hd, body)
            else:
                raise
        cands = data.get("candidates") or []
        if not cands:
            raise RuntimeError("Gemini 응답이 비었다: " + json.dumps(data.get("promptFeedback", data), ensure_ascii=False)[:300])
        return "".join(p.get("text", "") for p in cands[0].get("content", {}).get("parts", []))
    if provider == "anthropic":
        import anthropic
        kw = dict(model=model, max_tokens=max_tokens, messages=messages)
        if system:
            kw["system"] = system
        r = anthropic.Anthropic(api_key=key).messages.create(**kw)
        return "".join(b.text for b in r.content if getattr(b, "type", "") == "text")
    from openai import OpenAI
    msgs = ([{"role": "system", "content": system}] if system else []) + messages
    r = OpenAI(api_key=key).chat.completions.create(model=model, messages=msgs, max_completion_tokens=max_tokens)
    return r.choices[0].message.content


# ---------------------------------------------------------------- 7. Firebase (Realtime Database REST)
def fb_url(base, path, auth=None):
    u = base.rstrip("/") + "/" + path.strip("/") + ".json"
    return u + (f"?auth={auth}" if auth else "")


def fb_put(base, path, data, auth=None):
    import requests
    r = requests.put(fb_url(base, path, auth), json=data, timeout=20)
    r.raise_for_status()
    return r.json()


def fb_post(base, path, data, auth=None):
    import requests
    r = requests.post(fb_url(base, path, auth), json=data, timeout=20)
    r.raise_for_status()
    return r.json().get("name")


def fb_get(base, path, auth=None):
    import requests
    r = requests.get(fb_url(base, path, auth), timeout=20)
    r.raise_for_status()
    return r.json()


def constraint_errors(plan, c):
    """학습 데이터가 정해 준 뼈대를 따랐는지 본다."""
    e = []
    d = plan.get("direction", {})
    if d.get("palette") != c["palette"]:
        e.append("palette 를 지정한 값 그대로 쓰지 않았다")
    f = d.get("fonts", {})
    if f.get("head") != c["head"] or f.get("body") != c["body"]:
        e.append("fonts 를 지정한 값으로 쓰지 않았다")
    if d.get("shape_language") != c["shape_language"]:
        e.append("shape_language 가 다르다")
    if d.get("separator") != c["separator"]:
        e.append("separator 가 다르다")
    secs = plan.get("sections") or []
    if not secs or secs[0].get("pattern") != c["hero"]:
        e.append("첫 구역 패턴이 다르다")
    if len(secs) != c["n_sections"]:
        e.append(f"구역 수가 {c['n_sections']}개가 아니다")
    return e


CATEGORIES = ["주식 시세", "금융 앱", "뉴스", "교육", "쇼핑몰", "음식 배달", "레스토랑", "여행 예약", "부동산",
              "병원 예약", "피트니스", "음악 스트리밍", "영화 스트리밍", "SaaS 소개", "개발자 문서", "포트폴리오",
              "블로그", "채용", "스마트홈", "날씨", "캘린더", "메신저", "소셜 피드", "게임 스토어", "비영리 단체",
              "박물관", "자동차", "AI 챗봇", "관리자 대시보드"]
TONES = ["차분한", "직설적인", "실험적인", "정보 중심의", "감성적인", "전문적인", "단단한", "가벼운"]


def make_briefs(n, seed=0):
    rng = random.Random(seed)
    out = []
    for _ in range(n):
        out.append(f"{rng.choice(TONES)} 느낌의 {rng.choice(CATEGORIES)} 웹페이지")
    return out
