"""输出 ASS。

- 图层按方案顺序从上到下叠在一条字幕里（整块底边对齐），每层用自己的样式。
- 带注音的字幕逐块定位（libass 不支持 ruby）：底字和注音用同一个中心 x，注音一定在底字正上方。
- 台词只在真的会撞上原画面硬字幕（或已放好的说明译文）时才往上让。
- 说明类画面字的译文贴在原文旁边；原文竖排、译文是中文 / 日文的也竖排（一个字一个事件，各自定位）。
"""
import re

from . import fonts


def ts(t):
    cs = int(round(max(0.0, t) * 100))
    h, cs = divmod(cs, 360000)
    m, cs = divmod(cs, 6000)
    s, cs = divmod(cs, 100)
    return f"{h}:{m:02d}:{s:02d}.{cs:02d}"


_PUA = re.compile(r"[\uE000-\uF8FF]+")


def esc(text):
    clean = _PUA.sub("", text or "")
    return clean.replace("{", "｛").replace("}", "｝").replace("\r", "").replace("\\N", "\n").replace("\n", "\\N")


def color(hex_rgb, alpha=0):
    """#RRGGBB → ASS 的 &HAABBGGRR。"""
    h = hex_rgb.lstrip("#")
    if len(h) != 6:
        return hex_rgb  # 已经是 ASS 格式
    r, g, b = h[0:2], h[2:4], h[4:6]
    return f"&H{alpha:02X}{b}{g}{r}".upper()


def style_line(name, st, align=2, margin_v=46):
    # 底色框：BorderStyle 3，框的颜色用 OutlineColour，Outline 是框的留边（这时没有描边）
    box = getattr(st, "box", False)
    edge = color(st.box_color, round((1 - max(0.0, min(1.0, st.box_opacity))) * 255)) if box else color(st.outline_color)
    return (f"Style: {name},{st.font},{st.size:g},{color(st.color)},&H000000FF,{edge},&H80000000,"
            f"{-1 if st.bold else 0},{-1 if st.italic else 0},0,0,100,100,{getattr(st, 'spacing', 0):g},0,"
            f"{3 if box else 1},{st.outline:g},{st.shadow:g},{align},40,40,{margin_v},1")


def header(play_x, play_y, styles: dict, info_styles=()):
    lines = ["[Script Info]", "; 由 NyaSubFusion 生成", "ScriptType: v4.00+", f"PlayResX: {play_x}",
             f"PlayResY: {play_y}", "WrapStyle: 2", "ScaledBorderAndShadow: yes", "YCbCr Matrix: TV.709", "",
             "[V4+ Styles]",
             "Format: Name, Fontname, Fontsize, PrimaryColour, SecondaryColour, OutlineColour, BackColour, Bold, "
             "Italic, Underline, StrikeOut, ScaleX, ScaleY, Spacing, Angle, BorderStyle, Outline, Shadow, "
             "Alignment, MarginL, MarginR, MarginV, Encoding"]
    for name, st in styles.items():
        lines.append(style_line(name, st, align=8 if name in info_styles else 2))
    lines += ["", "[Events]", "Format: Layer, Start, End, Style, Name, MarginL, MarginR, MarginV, Effect, Text"]
    return "\n".join(lines)


def is_vertical(rect, aspect):
    return (rect[3] - rect[1]) > (rect[2] - rect[0]) * aspect * 1.5


def info_pos(rect, vertical, px, py):
    """说明文字的译文放在原文旁边，不盖住原文。返回 (an, x, y)。"""
    x0, y0, x1, y1 = rect
    gap = 10
    if vertical:  # 竖排的人名条一般打在人旁边的空处，人在里侧（靠画面中间）：译文放外侧（靠画面边），外侧太窄才放里侧
        right = (7, int(x1 * px) + gap, int(y0 * py))
        left = (9, int(x0 * px) - gap, int(y0 * py))
        if (x0 + x1) / 2 > 0.5:
            return right if 1 - x1 > 0.18 else left
        return left if x0 > 0.18 else right
    cx = (x0 + x1) / 2
    below = (y0 + y1) / 2 < 0.5
    if cx < 0.33:
        an, x = (7 if below else 1), int(x0 * px)
    elif cx > 0.67:
        an, x = (9 if below else 3), int(x1 * px)
    else:
        an, x = (8 if below else 2), int(cx * px)
    y = int(y1 * py) + gap if below else int(y0 * py) - gap
    return an, x, y


def _info_spot(it, vertical, w, h, px, py, boxes):
    """说明译文放哪：先试贴着原文（near），再试原文的另一侧，最后放画面顶部 / 底部正中。
    选第一个不出画面、也不压住同一时间其他画面字（含已经放好的说明译文）的位置。
    标题卡这种大字常常只识别出一部分框，只看自己的框会压到没识别全的字上。返回 (an, x, y, 左, 上)。
    竖排的：外侧（靠画面边）> 竖条下面 > 里侧（靠画面中间，多半是人）。"""
    x0, y0, x1, y1 = it["rect"]
    first = info_pos(it["rect"], vertical, px, py)
    if vertical:
        # 竖排译文比原竖条矮时，在原竖条高度范围内垂直居中（视觉更对齐）；一样高或更高时贴顶边
        ref_y0, ref_h = y0 * py, (y1 - y0) * py
        by = int(ref_y0 + max(0.0, (ref_h - h) / 2))
        first = (first[0], first[1], by)
        cands = [first, (8, int((x0 + x1) / 2 * px), int(y1 * py) + 10),
                 (7, int(x1 * px) + 10, by), (9, int(x0 * px) - 10, by)]
        # 同侧被同时间、同高度的另一条说明译文占住时（如并排的「作词 / 作曲」两列），沿该侧顺延排在它旁边，不飞到画面顶部正中
        same_band = [b for b in boxes
                     if min(it["end"], b["end"]) - max(it["start"], b["start"]) > 0.2
                     and b["top"] < by + h and b["bottom"] > by]
        left_slides, right_slides = [], []
        lx = int(x0 * px) - 10
        for _ in range(4):
            hit = [b for b in same_band if b["x1"] > lx - w and b["x0"] < lx]
            if not hit:
                break
            lx = int(min(b["x0"] for b in hit)) - 12
            if lx - w >= 8:
                left_slides.append((9, lx, by))
        rx = int(x1 * px) + 10
        for _ in range(4):
            hit = [b for b in same_band if b["x0"] < rx + w and b["x1"] > rx]
            if not hit:
                break
            rx = int(max(b["x1"] for b in hit)) + 12
            if rx + w <= px - 8:
                right_slides.append((7, rx, by))
        cands += (left_slides + right_slides) if (x0 + x1) / 2 > 0.5 else (right_slides + left_slides)
    else:  # 另一侧：原文在下半就放到原文下面，反之放上面
        cands = [first]
        an, x, _ = first
        flip = {1: 7, 2: 8, 3: 9, 7: 1, 8: 2, 9: 3}[an]
        cands.append((flip, x, int(y1 * py) + 10 if flip in (7, 8, 9) else int(y0 * py) - 10))
        # 上下都没地方（上面是标题卡的另一行、下面到画面边了）：放在原文右边 / 左边，和原文一样高
        cy = int((y0 + y1) / 2 * py)
        cands += [(4, int(x1 * px) + 12, cy), (6, int(x0 * px) - 12, cy)]
    cands += [(8, px // 2, 24), (2, px // 2, py - 24)]

    def rect_of(an, x, y):
        bx0 = x if an % 3 == 1 else x - w / 2 if an % 3 == 2 else x - w
        bx0 = max(8, min(px - w - 8, bx0))  # 不出画面左右
        by0 = y - h if an <= 3 else y - h / 2 if an <= 6 else y
        return bx0, by0

    def clear(bx0, by0):
        if by0 < 0 or by0 + h > py:
            return False
        # 不压在自己的原文上（挪进画面时可能被推回到原文上；竖排的框不在 boxes 里）
        if x0 * px < bx0 + w and bx0 < x1 * px and y0 * py < by0 + h and by0 < y1 * py:
            return False
        for b in boxes:
            if min(it["end"], b["end"]) - max(it["start"], b["start"]) <= 0.2:
                continue
            if b["x1"] <= bx0 or b["x0"] >= bx0 + w or b["bottom"] <= by0 or b["top"] >= by0 + h:
                continue
            return False
        return True

    for an, x, y in cands:
        bx0, by0 = rect_of(an, x, y)
        if clear(bx0, by0):
            # 左右被挪进画面时，锚点跟着换算
            x = bx0 if an % 3 == 1 else bx0 + w / 2 if an % 3 == 2 else bx0 + w
            return an, int(x), y, bx0, by0
    an, x, y = first
    bx0, by0 = rect_of(an, x, y)
    return an, int(bx0 if an % 3 == 1 else bx0 + w / 2 if an % 3 == 2 else bx0 + w), y, bx0, by0


# 竖排说明译文：标点换成竖排的写法
_VFORMS = str.maketrans({"（": "︵", "）": "︶", "(": "︵", ")": "︶", "「": "﹁", "」": "﹂", "『": "﹃", "』": "﹄",
                         "“": "﹁", "”": "﹂", "‘": "﹃", "’": "﹄", "【": "︻", "】": "︼", "《": "︽", "》": "︾",
                         "〈": "︿", "〉": "﹀", "…": "︙", "—": "︱", "ー": "︱", "－": "︱", "-": "︱",
                         "～": "︴", "〜": "︴", "：": "︓", ":": "︓"})
VERTICAL_LANGS = ("zh", "ja")   # 能竖排的译文语言
_ROW, _COL = 1.08, 1.25         # 竖排：每个字占的高度、每列占的宽度（字号的倍数）


def _trim_blanks(cells):
    lo, hi = 0, len(cells)
    while lo < hi and not cells[lo]:
        lo += 1
    while hi > lo and not cells[hi - 1]:
        hi -= 1
    return cells[lo:hi]


def _pack_vertical_parts(parts, n, max_rows):
    """把按空格分开的片段放进 n 列（同列内片段之间补一个空格占位），每列不超过 max_rows；
    优先让最高列尽量矮、各列长度尽量均衡。放不下返回 None。"""
    m = len(parts)
    if m < n:
        return None
    lens = [len(p) for p in parts]
    avg = (sum(lens) + m - n) / n
    memo = {}

    def solve(i, k):
        if (i, k) in memo:
            return memo[(i, k)]
        if k == 1:
            h = sum(lens[i:m]) + (m - i - 1)
            res = ((h, (h - avg) ** 2), [parts[i:m]]) if h <= max_rows else None
            memo[(i, k)] = res
            return res
        best = None
        for j in range(i + 1, m - k + 2):
            h = sum(lens[i:j]) + (j - i - 1)
            if h > max_rows:
                break
            sub = solve(j, k - 1)
            if sub is None:
                continue
            cost = (max(h, sub[0][0]), (h - avg) ** 2 + sub[0][1])
            if best is None or cost < best[0]:
                best = (cost, [parts[i:j]] + sub[1])
        memo[(i, k)] = best
        return best

    ans = solve(0, n)
    if ans is None:
        return None
    cols = []
    for group in ans[1]:
        col = []
        for idx, p in enumerate(group):
            if idx:
                col.append("")
            col += p
        cols.append(col)
    return cols


def vertical_columns(text, max_rows):
    """说明译文竖排：按换行分列（“店主\\n杉山淑子” → 两列）；同一行里的空格保留为同列内的竖向间距（“水都 新潟” → 一列，中间空一格），
    只有单列超过 max_rows 放不下时才拆成多列（优先在空格处拆，尽量各列均衡）；
    标点换成竖排的写法，一两位的数字 / 字母放在一格里（纵中横），更长的一个一格。返回 [[每格的字]]，第一列在最右边。"""
    max_rows = max(1, int(max_rows))
    cols = []
    for line in (text or "").replace("\\N", "\n").split("\n"):
        cells = []
        for run in re.findall(r"[ \t　]+|[0-9A-Za-z]+|[^ \t　0-9A-Za-z]", line.strip()):
            if run[0].isspace():
                cells.append("")
            elif run[0].isascii() and run[0].isalnum():
                cells += [run] if len(run) <= 2 else list(run)
            else:
                cells.append(run.translate(_VFORMS))
        cells = _trim_blanks(cells)
        if not cells:
            continue
        if len(cells) <= max_rows:
            cols.append(cells)
            continue
        n = -(-len(cells) // max_rows)  # 放不下时拆成几列，各列尽量均衡（不剩下一两个字单独一列）
        parts = []
        cur = []
        for c in cells:
            if c:
                cur.append(c)
            elif cur:
                parts.append(cur)
                cur = []
        if cur:
            parts.append(cur)
        packed = _pack_vertical_parts(parts, n, max_rows) if len(parts) >= n else None
        if packed:
            cols += packed
        else:
            per = -(-len(cells) // n)
            cols += [_trim_blanks(cells[k:k + per]) for k in range(0, len(cells), per)]
    return [c for c in cols if c]


def _vertical(it, size, px, py, aspect=16 / 9):
    """竖排译文的列和大小：贴着竖条时一列最多和原来的竖条一样高（至少 3 个字），否则按画面高度算。返回 (列, 宽, 高)。"""
    ref = it.get("rect") or it.get("near")
    if ref and is_vertical(ref, aspect):
        rows = max(3, min(int((ref[3] - ref[1]) * py / (size * _ROW)), int((py - 40) / (size * _ROW))))
    else:
        rows = max(3, int((py * 0.72) / (size * _ROW)))
    text = it.get("text") or "\n".join("\n".join(plain(l) for l in lines) for _, _, lines in it["layers"])
    cols = vertical_columns(text, rows)
    return cols, len(cols) * size * _COL, max((len(c) for c in cols), default=0) * size * _ROW


def _vchars(cols, bx0, by0, w, size, valign="start"):
    """每个字的中心位置：[[x, y, 字]]，第一列在最右边；空字符串占位不输出，只留出列内间距。
    valign：竖排多列的列内垂直对齐（start=顶对齐 / center=垂直居中 / end=底对齐）。"""
    max_rows = max((len(c) for c in cols), default=0)
    out = []
    for i, col in enumerate(cols):
        pad = max_rows - len(col)
        y_off = 0.0 if valign == "start" else (pad * size * _ROW / 2.0 if valign == "center" else pad * size * _ROW)
        cx = round(bx0 + w - size * _COL * (i + 0.5))
        for j, ch in enumerate(col):
            if ch:
                out.append([cx, round(by0 + y_off + size * _ROW * (j + 0.5)), ch])
    return out


def _apply_text_align(an, x, y, bx0, w, text_align):
    """保持字幕块水平范围 [bx0, bx0+w] 不变，套用独立的横排文字对齐（start=左 / center=中 / end=右）。"""
    if text_align not in ("start", "center", "end"):
        return an, round(x), round(y)
    row_base = 6 if an >= 7 else (3 if an >= 4 else 0)
    col = 1 if text_align == "start" else (2 if text_align == "center" else 3)
    nx = bx0 if col == 1 else (bx0 + w / 2 if col == 2 else bx0 + w)
    return row_base + col, round(nx), round(y)


def _dock_pos(an, w, h, px, py, margin_h=46, margin_v=46):
    """按 ASS 九宫格锚点 an（1-3 底部左/中/右，4-6 中部，7-9 顶部左/中/右）计算停靠坐标 (x, y, bx0, by0)。"""
    col = (an - 1) % 3
    if col == 0:
        x, bx0 = margin_h, margin_h
    elif col == 1:
        x, bx0 = px / 2, px / 2 - w / 2
    else:
        x, bx0 = px - margin_h, px - margin_h - w
    if an >= 7:
        y, by0 = margin_v, margin_v
    elif an >= 4:
        y, by0 = py / 2, py / 2 - h / 2
    else:
        y, by0 = py - margin_v, py - margin_v - h
    return x, y, bx0, by0


def _box(start, end, x0, x1, top, bottom):
    return {"start": start, "end": end, "x0": x0, "x1": x1, "top": top, "bottom": bottom}


def avoid_margin(item, boxes, base, x0, x1, height, py):
    """只在真的会撞上时才把台词往上推：时间重叠、左右重叠、上下也重叠。"""
    m = base
    for _ in range(3):  # 推上去之后可能又碰到上面的框
        top, bottom = py - m - height, py - m
        moved = False
        for b in boxes:
            if min(item["end"], b["end"]) - max(item["start"], b["start"]) <= 0.2:
                continue
            if b["x1"] < x0 - 20 or b["x0"] > x1 + 20:
                continue
            if b["top"] >= bottom or b["bottom"] <= top:
                continue
            m = max(m, int(py - b["top"]) + 12)
            moved = True
        if not moved:
            break
    return m


def slide_x(item, boxes, base, w, height, px, py):
    """台词只是左右擦到一块画面字（右下角的人名条）时，原高度往左 / 右挪开，比整块推到画面中间好。
    返回挪到的中心 x；挪得太远（超过画面宽的 1/5）、出画面、挪了还撞的返回 None。"""
    top, bottom = py - base - height, py - base
    hits = [b for b in boxes if min(item["end"], b["end"]) - max(item["start"], b["start"]) > 0.2
            and b["top"] < bottom and b["bottom"] > top]
    if not hits:
        return None
    cands = sorted([min(b["x0"] for b in hits) - 24 - w / 2, max(b["x1"] for b in hits) + 24 + w / 2],
                   key=lambda c: abs(c - px / 2))
    for cx in cands:
        x0, x1 = cx - w / 2, cx + w / 2
        if abs(cx - px / 2) > px / 5 or x0 < px * 0.03 or x1 > px * 0.97:
            continue
        if all(b["x1"] < x0 - 20 or b["x0"] > x1 + 20 for b in hits):
            return cx
    return None


def place(items, profile, styles: dict, aspect, hardsub_boxes, margin_v=46, fallback="main"):
    """算出每条字幕在 1080p 画布上的位置（导出 ASS 和界面预览共用）。

    返回 (px, py, 用到的样式, 位置列表)：
      说明类 {"kind": "info", "item", "an", "x", "y"} 或 {"kind": "info", "item", "top": True}
      台词   {"kind": "main", "item", "margin_v", "rows", "ruby"}（margin_v 是底边到画面底部的距离）
             手动拖过位置的再带 "x", "y"（底边中点，像素）
    """
    py = 1080
    px = int(round(py * aspect))
    used = {}
    for it in items:
        for ly, _, _ in it["layers"]:
            name = profile.info_style if it["kind"] == "info" else ly.style
            used[name] = styles.get(name) or styles.get(fallback) or next(iter(styles.values()))

    boxes = []
    if profile.avoid_hardsub:
        for b in hardsub_boxes:
            r = b["rect"]
            if not b.get("vertical"):
                boxes.append(_box(b["start"], b["end"], r[0] * px, r[2] * px, r[1] * py, r[3] * py))

    placed = []
    info_st = used.get(profile.info_style)
    for it in (i for i in items if i["kind"] == "info"):
        lines = [plain(l) for l in it["layers"][0][2]]
        auto_v = (getattr(profile, "info_vertical", True) and profile.info_mode == "near" and bool(it.get("rect"))
                  and is_vertical(it["rect"], aspect) and it["layers"][0][1].split("-")[0] in VERTICAL_LANGS)
        vert = it["vertical"] if it.get("vertical") is not None else auto_v
        if vert:  # 竖排：贴着竖条放，手动拖过的按锚点放，指定了停靠位的按九宫格停靠
            size = info_st.size
            cols, w, h = _vertical(it, size, px, py, aspect)
            if it.get("pos"):
                an = it.get("align") or 2
                ax, ay = it["pos"][0] * px, it["pos"][1] * py
                bx0 = ax if an % 3 == 1 else ax - w / 2 if an % 3 == 2 else ax - w
                by0 = ay if an >= 7 else ay - h / 2 if an >= 4 else ay - h
            elif it.get("align"):
                _, _, bx0, by0 = _dock_pos(it["align"], w, h, px, py, margin_v=margin_v)
            elif it.get("rect"):
                _, _, _, bx0, by0 = _info_spot(it, True, w, h, px, py, boxes)
            else:
                bx0, by0 = (px - w) / 2, 24
            if profile.avoid_hardsub:
                boxes.append(_box(it["start"], it["end"], bx0, bx0 + w, by0, by0 + h))
            valign = it.get("text_align") or "start"
            placed.append({"kind": "info", "item": it, "an": 7, "x": round(bx0), "y": round(by0),
                           "vbox": [round(bx0), round(by0), round(w), round(h)], "vchars": _vchars(cols, bx0, by0, w, size, valign)})
        elif it.get("pos"):  # 手动拖过：位置按 align 锚点（默认 2），文字对齐可独立覆盖
            m = fonts.metrics(info_st.font)
            w = max((m.width(l, info_st.size) for l in lines), default=0)
            pos_an = it.get("align") or 2
            ax, ay = it["pos"][0] * px, it["pos"][1] * py
            bx0 = ax if pos_an % 3 == 1 else ax - w / 2 if pos_an % 3 == 2 else ax - w
            an, x, y = _apply_text_align(pos_an, ax, ay, bx0, w, it.get("text_align"))
            placed.append({"kind": "info", "item": it, "an": an, "x": x, "y": y})
        elif it.get("align"):  # 手动指定了九宫格停靠位置，文字对齐可独立覆盖
            m = fonts.metrics(info_st.font)
            w = max((m.width(l, info_st.size) for l in lines), default=0)
            h = len(lines) * info_st.size * 1.25
            an = it["align"]
            x, y, bx0, by0 = _dock_pos(an, w, h, px, py, margin_v=margin_v)
            an, x, y = _apply_text_align(an, x, y, bx0, w, it.get("text_align"))
            if profile.avoid_hardsub:
                boxes.append(_box(it["start"], it["end"], bx0, bx0 + w, by0, by0 + h))
            placed.append({"kind": "info", "item": it, "an": an, "x": x, "y": y})
        elif profile.info_mode == "near" and it.get("rect"):
            m = fonts.metrics(info_st.font)
            w = max(m.width(l, info_st.size) for l in lines)
            h = len(lines) * info_st.size * 1.25
            an, x, y, bx0, by0 = _info_spot(it, is_vertical(it["rect"], aspect), w, h, px, py, boxes)
            an, x, y = _apply_text_align(an, x, y, bx0, w, it.get("text_align"))
            if profile.avoid_hardsub:
                boxes.append(_box(it["start"], it["end"], bx0, bx0 + w, by0, by0 + h))
            placed.append({"kind": "info", "item": it, "an": an, "x": x, "y": y})
        else:
            if it.get("text_align"):
                m = fonts.metrics(info_st.font)
                w = max((m.width(l, info_st.size) for l in lines), default=0)
                an, x, y = _apply_text_align(8, px / 2, margin_v, px / 2 - w / 2, w, it.get("text_align"))
                placed.append({"kind": "info", "item": it, "an": an, "x": x, "y": y})
            else:
                placed.append({"kind": "info", "item": it, "top": True})

    # 跟着画面字的先放（位置定死在那块字旁边），底部的台词再按它们让开
    for it in sorted((i for i in items if i["kind"] == "main"), key=lambda i: (not i.get("near"), i["start"])):
        rows = _rows(it, used)
        ruby = any(r["ruby"] for r in rows)
        auto_v = (getattr(profile, "info_vertical", True) and bool(it.get("near"))
                  and is_vertical(it["near"], aspect) and it["layers"][0][1].split("-")[0] in VERTICAL_LANGS)
        vert = it["vertical"] if it.get("vertical") is not None else auto_v
        if vert:
            style_name = it["layers"][0][0].style
            size = used[style_name].size
            cols, w, h = _vertical(it, size, px, py, aspect)
            if it.get("pos"):
                an = it.get("align") or 2
                ax, ay = it["pos"][0] * px, it["pos"][1] * py
                bx0 = ax if an % 3 == 1 else ax - w / 2 if an % 3 == 2 else ax - w
                by0 = ay if an >= 7 else ay - h / 2 if an >= 4 else ay - h
            elif it.get("align"):
                _, _, bx0, by0 = _dock_pos(it["align"], w, h, px, py, margin_v=margin_v)
            elif it.get("near"):
                _, _, _, bx0, by0 = _info_spot(dict(it, rect=it["near"]), is_vertical(it["near"], aspect), w, h, px, py, boxes)
            else:
                mv = avoid_margin(it, boxes, margin_v, px / 2 - w / 2, px / 2 + w / 2, h, py)
                bx0, by0 = (px - w) / 2, max(8, py - mv - h)
            boxes.append(_box(it["start"], it["end"], bx0, bx0 + w, by0, by0 + h))
            valign = it.get("text_align") or "start"
            placed.append({"kind": "main", "item": it, "margin_v": round(py - (by0 + h)), "rows": rows, "ruby": False,
                           "style": style_name, "x": round(bx0), "y": round(by0),
                           "vbox": [round(bx0), round(by0), round(w), round(h)], "vchars": _vchars(cols, bx0, by0, w, size, valign)})
            continue
        w = max((r["width"] for r in rows), default=0) + 12
        h = sum(r["height"] for r in rows)
        if it.get("pos"):  # 手动拖过：不再自动避让硬字幕；位置按 align 锚点，文字对齐可独立覆盖
            pos_an = it.get("align") or 2
            ax, ay = it["pos"][0] * px, it["pos"][1] * py
            bx0 = ax if pos_an % 3 == 1 else ax - w / 2 if pos_an % 3 == 2 else ax - w
            an, x, y = _apply_text_align(pos_an, ax, ay, bx0, w, it.get("text_align"))
            placed.append({"kind": "main", "item": it, "margin_v": py - y, "rows": rows, "ruby": ruby, "an": an, "x": x, "y": y})
            continue
        if it.get("align"):  # 手动指定了九宫格停靠位置，文字对齐可独立覆盖
            an = it["align"]
            x, y, bx0, by0 = _dock_pos(an, w, h, px, py, margin_v=margin_v)
            an, x, y = _apply_text_align(an, x, y, bx0, w, it.get("text_align"))
            placed.append({"kind": "main", "item": it, "margin_v": round(py - (by0 + h)), "rows": rows, "ruby": ruby,
                           "an": an, "x": x, "y": y})
            boxes.append(_box(it["start"], it["end"], bx0, bx0 + w, by0, by0 + h))
            continue
        if it.get("near"):  # 跟着画面上的某块字（几个人同时说话、各自的字打在各自旁边）：和说明一样贴着那块字放
            _, _, _, bx0, by0 = _info_spot(dict(it, rect=it["near"]), is_vertical(it["near"], aspect), w, h, px, py, boxes)
            an, x, y = _apply_text_align(2, bx0 + w / 2, by0 + h, bx0, w, it.get("text_align"))
            placed.append({"kind": "main", "item": it, "margin_v": py - y, "rows": rows, "ruby": ruby, "an": an, "x": x, "y": y})
            boxes.append(_box(it["start"], it["end"], bx0, bx0 + w, by0, by0 + h))
            continue
        mv = avoid_margin(it, boxes, margin_v, px / 2 - w / 2, px / 2 + w / 2, h, py)
        if mv > margin_v:  # 要往上推：先看原高度左右挪一点能不能让开（挪得比推得少才挪）
            cx = slide_x(it, boxes, margin_v, w, h, px, py)
            if cx is not None and abs(cx - px / 2) < mv - margin_v:
                an, x, y = _apply_text_align(2, cx, py - margin_v, cx - w / 2, w, it.get("text_align"))
                placed.append({"kind": "main", "item": it, "margin_v": margin_v, "rows": rows, "ruby": ruby,
                               "an": an, "x": x, "y": y})
                boxes.append(_box(it["start"], it["end"], cx - w / 2, cx + w / 2, py - margin_v - h, py - margin_v))
                continue
        if it.get("text_align") and it.get("text_align") != "center":
            an, x, y = _apply_text_align(2, px / 2, py - mv, px / 2 - w / 2, w, it.get("text_align"))
            placed.append({"kind": "main", "item": it, "margin_v": mv, "rows": rows, "ruby": ruby, "an": an, "x": x, "y": y})
        else:
            placed.append({"kind": "main", "item": it, "margin_v": mv, "rows": rows, "ruby": ruby})
        # 放好的台词也占位置：同时显示的另一条字幕（两个人同时说、旁白和画面台词同时出现）放到它上面，不叠在一起
        boxes.append(_box(it["start"], it["end"], px / 2 - w / 2, px / 2 + w / 2, py - mv - h, py - mv))
    return px, py, used, placed


def write(path, items, profile, styles: dict, aspect, hardsub_boxes, margin_v=46, fallback="main"):
    """items 来自 layout.build。hardsub_boxes：[{start, end, rect, vertical}]，原画面硬字幕的位置。"""
    px, py, used, placed = place(items, profile, styles, aspect, hardsub_boxes, margin_v, fallback)
    out = [header(px, py, used, info_styles={profile.info_style})]
    for p in placed:
        it = p["item"]
        if p.get("vchars"):  # 竖排：一个字一个事件，各自定位（各家播放器显示得都一样）
            st_name = profile.info_style if p["kind"] == "info" else p.get("style") or it["layers"][0][0].style
            layer_no = 1 if p["kind"] == "info" else 0
            out += [f"Dialogue: {layer_no},{ts(it['start'])},{ts(it['end'])},{st_name},,0,0,0,,{{\\an5\\pos({x},{y})}}{c}"
                    for x, y, ch in p["vchars"] if (c := esc(ch))]
            continue
        if p["kind"] == "info":
            text = esc("\n".join(plain(l) for l in it["layers"][0][2]))
            if not text:
                continue
            tag = "{\\an8}" if p.get("top") else f"{{\\an{p['an']}\\pos({p['x']},{p['y']})}}"
            out.append(f"Dialogue: 1,{ts(it['start'])},{ts(it['end'])},{profile.info_style},,0,0,0,,{tag}{text}")
            continue
        if p["ruby"]:
            an = p.get("an") or 2
            total_h = sum(r["height"] for r in p["rows"])
            if p.get("y") is not None:
                bottom = p["y"] + total_h if an >= 7 else (p["y"] + total_h / 2 if an >= 4 else p["y"])
            else:
                bottom = py - p["margin_v"]
            out += _positioned(it, p["rows"], px, bottom, p.get("x"), an=an)
            continue
        first = it["layers"][0][0].style
        parts = []
        for k, (ly, _, lines) in enumerate(it["layers"]):
            seg = esc("\n".join(plain(l) for l in lines))
            if seg:
                parts.append(seg if not parts else f"{{\\r{ly.style}}}{seg}")
        if not parts:
            continue
        body = "\\N".join(parts)
        if p.get("x") is not None:
            an = p.get("an") or 2
            body = f"{{\\an{an}\\pos({p['x']},{p['y']})}}" + body
        out.append(f"Dialogue: 0,{ts(it['start'])},{ts(it['end'])},{first},,0,0,{p['margin_v']},,{body}")
    _save(path, out)


def plain(line):
    return "".join(t for t, _ in line)


RUBY_GAP = 0.06  # 注音与底字的间距（底字字号的比例）


def _rows(it, used):
    """每一行的尺寸。带注音的行高 = 底字字号 + 注音字号 + 间距；块宽取底字和注音中较宽的。"""
    rows = []
    for ly, _, lines in it["layers"]:
        st = used[ly.style]
        m = fonts.metrics(st.font)
        rsize = st.size * ly.annotate.size
        for line in lines:
            chunks = []
            for i, (text, rt) in enumerate(line):
                bw = m.width(text, st.size)
                cw = bw
                if rt:
                    # 注音比底字宽时，可以向两侧的普通文字（假名等）各探出一个注音字宽，探不下的部分才撑宽底字；
                    # 两边挨着别的注音时不能探出，免得注音叠在一起
                    extra = m.width(rt, rsize) - bw
                    if extra > 0:
                        left_ok = i > 0 and not line[i - 1][1]
                        right_ok = i + 1 < len(line) and not line[i + 1][1]
                        allow = rsize if (left_ok and right_ok) else 0
                        cw = bw + max(0.0, extra - 2 * allow)
                chunks.append((text, rt, bw, cw))
            has_rt = any(rt for _, rt in line)
            rows.append({"ly": ly, "st": st, "chunks": chunks, "ruby": has_rt, "rsize": rsize,
                         "width": sum(c[3] for c in chunks),
                         "height": st.size + (rsize + st.size * RUBY_GAP if has_rt else 0)})
    return rows


def _positioned(it, rows, px, bottom, cx=None, an=2):
    """逐块定位：底字和注音都用 \\an2 以同一个中心 x 定位，注音一定正好在底字上方；
    宽度只影响块与块之间的间距。没有注音的块用 \\an1 从左边定位。
    an 的列（1/4/7 左对齐、2/5/8 居中、3/6/9 右对齐）决定每行的起始横坐标。"""
    out = []
    t0, t1 = ts(it["start"]), ts(it["end"])
    y = bottom
    for r in reversed(rows):
        ly, st = r["ly"], r["st"]
        ax = px / 2 if cx is None else cx
        if an % 3 == 1:
            x = ax
        elif an % 3 == 0:
            x = ax - r["width"]
        else:
            x = ax - r["width"] / 2
        ruby_y = y - st.size - st.size * RUBY_GAP
        col = _inline_color(ly.annotate.color) if ly.annotate.color else ""
        bord = st.outline * ly.annotate.size
        for text, rt, bw, cw in r["chunks"]:
            body = esc(text).replace(" ", "\\h")
            if rt:
                cx = round(x + cw / 2)
                out.append(f"Dialogue: 0,{t0},{t1},{ly.style},ruby,0,0,0,,{{\\an2\\pos({cx},{round(y)})}}{body}")
                out.append(f"Dialogue: 0,{t0},{t1},{ly.style},ruby,0,0,0,,{{\\an2\\pos({cx},{round(ruby_y)})"
                           f"\\fs{r['rsize']:.0f}\\bord{bord:.1f}\\shad{st.shadow * ly.annotate.size:.1f}{col}}}{esc(rt)}")
            elif text:
                out.append(f"Dialogue: 0,{t0},{t1},{ly.style},ruby,0,0,0,,{{\\an1\\pos({round(x + (cw - bw) / 2)},{round(y)})}}{body}")
            x += cw
        y -= r["height"]
    return out


def _inline_color(hex_rgb):
    h = hex_rgb.lstrip("#")
    return f"\\c&H{h[4:6]}{h[2:4]}{h[0:2]}&".upper() if len(h) == 6 else ""


MERGED_COLORS = {"subs": "#FFFFFF", "telop": "#C8F0FF", "info": "#FFE680", "asr": "#B4B4B4"}


def write_merged(path, cues, styles: dict, aspect, hardsub_boxes, fallback="main"):
    """原文合并字幕（不经过大模型）：白=字幕，浅蓝=画面台词，黄=画面说明，灰斜体=只有语音。"""
    py = 1080
    px = int(round(py * aspect))
    base = styles.get("orig_main") or styles.get(fallback) or next(iter(styles.values()))
    used = {}
    for kind, col in MERGED_COLORS.items():
        used[kind] = base.model_copy(update={"color": col, "italic": kind == "asr",
                                             "size": base.size * (0.8 if kind == "info" else 1)})
    out = [header(px, py, used)]
    for c in sorted(cues, key=lambda c: c["start"]):
        kind = c.get("kind", "subs")
        text = esc(c["orig"]["text"])
        end = max(c["end"], c["start"] + 0.8)
        if kind == "info" and c.get("rect"):
            an, x, y = info_pos(c["rect"], is_vertical(c["rect"], aspect), px, py)
            text = f"{{\\an{an}\\pos({x},{y})}}" + text
        out.append(f"Dialogue: 0,{ts(c['start'])},{ts(end)},{kind},,0,0,0,,{text}")
    _save(path, out)


def _save(path, lines):
    with open(path, "w", encoding="utf-8-sig", newline="\n") as f:
        f.write("\n".join(lines) + "\n")


def from_srt(srt_path, out, style, aspect=16 / 9):
    """SRT 压制成硬字幕用：套上一个样式（字体、字号、描边）转成 ASS，字幕放在底部正中，和播放器里显示 SRT 差不多。"""
    import pysubs2

    subs = pysubs2.load(str(srt_path), encoding="utf-8-sig")
    py = 1080
    px = round(py * aspect)
    out_lines = [header(px, py, {"Default": style})]
    for ev in subs.events:
        if ev.is_comment or not ev.plaintext.strip():
            continue
        out_lines.append(f"Dialogue: 0,{ts(ev.start / 1000)},{ts(ev.end / 1000)},Default,,0,0,0,,{esc(ev.plaintext)}")
    with open(out, "w", encoding="utf-8-sig", newline="\n") as f:
        f.write("\n".join(out_lines) + "\n")
    return out
