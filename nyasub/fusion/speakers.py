"""一条字幕里明确是两个人说的话（字幕的颜色 / 位置 / 说话人标记看得出来，或者大模型判断出来的）：
拆成各自独立的字幕，按说话的先后各占一段时间。分界用语音识别的逐字时间找第二个人开口的时刻，对不上才按字数估。"""
from difflib import SequenceMatcher

from ..textutil import norm

MIN_PART = 0.5  # 拆出来的每条至少显示这么久


def _heard(segs, t0, t1):
    """这段时间里语音识别听到的字：[(规范化后的字, 开始时间)]。
    有逐词时间戳（本机 Whisper）就用词时间；只有段级时间戳（云端 ASR / 强制对齐）时把整段字均匀摊在段内。"""
    out = []
    for s in segs:
        if s["end"] < t0 or s["start"] > t1:
            continue
        words = s.get("words") or []
        if words:
            for w in words:
                if t0 <= w["s"] <= t1:
                    out += [(ch, w["s"]) for ch in norm(w["w"])]
        elif (n := norm(s.get("text", ""))) and s["end"] > s["start"]:
            dur = s["end"] - s["start"]
            for k, ch in enumerate(n):
                t = round(s["start"] + dur * k / len(n), 3)
                if t0 <= t <= t1:
                    out.append((ch, t))
    return out


def speech_starts(parts, start, end, segs):
    """每一部分从什么时候开始（第一部分就是整条的开始）：[开始时间...]、有几个分界对上了语音。"""
    heard = _heard(segs, start - 1.0, end + 1.0)
    text = "".join(ch for ch, _ in heard)
    total = sum(len(norm(p)) for p in parts) or 1
    n_parts = len(parts)
    can_fit = (end - start) >= n_parts * MIN_PART

    def find(n, pos):
        """n 在听到的字里（pos 以后）第一次连着对上两个字以上的地方：(在 text 里的位置, 对上的长度)；没有返回 None。
        只在 pos 以后找：两个人说一样的话（“生きててよかった”各说一遍）时，后一个人的不能对到前一个人说的上。"""
        if not text or not n or pos >= len(text):
            return None
        sm = SequenceMatcher(None, text[pos:], n, autojunk=False)
        b = next((b for b in sm.get_matching_blocks() if b.size >= min(2, len(n))), None)
        return (pos + b.a, b.size) if b else None

    first = find(norm(parts[0]), 0)
    out, done, pos, matched = [start], len(norm(parts[0])), (first[0] + first[1]) if first else 0, 0
    for idx, p in enumerate(parts[1:], start=1):
        t, n = None, norm(p)
        hit = find(n, pos)
        if hit:
            t, pos = heard[hit[0]][1], hit[0] + hit[1]
        lo = out[-1] + MIN_PART
        hi = end - (n_parts - idx) * MIN_PART
        if t is not None and lo <= t <= hi:
            matched += 1
        else:  # 对不上或超出可用窗口：按字数估；总时长够拆时钳制进 [lo, hi]，避免短应答差几毫秒拖垮整条拆分
            t = start + (end - start) * done / total
            if can_fit:
                t = min(max(t, lo), hi)
        out.append(round(t, 3))
        done += len(n)
    return out, matched


def split_speakers(subs, segs):
    """带 voices（各行是谁说的）且不止一个人的字幕，拆成各自独立的字幕：c470 → c470、c470b。
    拆不开（总时长连每条 MIN_PART 秒都凑不够）的保持原样，并保留 voices 供下游标记换人。"""
    out = []
    for c in subs:
        vs, lines = c.get("voices"), c["text"].split("\n")
        if not vs or len(vs) != len(lines) or len(set(vs)) < 2:
            out.append({k: v for k, v in c.items() if k not in ("voices", "speaker_check")})
            continue
        parts, cur = [], None
        for v, line in zip(vs, lines):
            if parts and v == cur:
                parts[-1] += "\n" + line
            else:
                parts.append(line)
            cur = v
        starts, _ = speech_starts(parts, c["start"], c["end"], segs or [])
        ends = starts[1:] + [c["end"]]
        if any(b - a < MIN_PART - 1e-6 for a, b in zip(starts, ends)):
            out.append({k: v for k, v in c.items() if k != "speaker_check"})
            continue
        base = {k: v for k, v in c.items() if k not in ("voices", "speaker_check", "id", "start", "end", "text")}
        for k, (p, a, b) in enumerate(zip(parts, starts, ends)):
            out.append({**base, "id": c["id"] + ("" if k == 0 else chr(ord("a") + k)), "start": a, "end": b,
                        "text": p, "split_from": c["id"]})
    return out
