"""按集记录大模型与云端接口的 Token 用量（存在项目目录 usage.json）。

记录维度：
- total：总计（真实请求数、缓存命中数、未返回用量的请求数、输入/输出/合计 token、图片数、音频数）
- by_purpose：按用途（vision / organize / translate / listen / asr / research）
- by_model：按「接口类型 / 接口名 / 模型名」，方便对比 agy 与直调 API 的实际消耗
"""
import os
import threading
import time
from pathlib import Path

from .store import load_json, save_json

_LOCKS_GUARD = threading.Lock()
_LOCKS: dict[str, threading.RLock] = {}


def _lock_for(path: Path) -> threading.RLock:
    key = os.path.normcase(os.path.abspath(str(path)))
    with _LOCKS_GUARD:
        lk = _LOCKS.get(key)
        if lk is None:
            lk = _LOCKS[key] = threading.RLock()
        return lk


def _empty_bucket() -> dict:
    return {"calls": 0, "cached": 0, "unreported": 0, "input": 0, "output": 0, "total": 0, "images": 0, "audio": 0}


def _empty_doc() -> dict:
    return {"total": _empty_bucket(), "by_purpose": {}, "by_model": {}, "updated": 0.0}


def _extract_tokens(usage: dict | None) -> tuple[int, int, int, bool]:
    """兼容 OpenAI / Gemini / ACP / Codex 各种 usage 字段名，返回 (input, output, total, reported)。"""
    if not isinstance(usage, dict):
        return 0, 0, 0, False
    inp = usage.get("prompt_tokens")
    if inp is None:
        inp = usage.get("input_tokens")
    if inp is None:
        inp = usage.get("inputTokens")
    out = usage.get("completion_tokens")
    if out is None:
        out = usage.get("output_tokens")
    if out is None:
        out = usage.get("outputTokens")
    tot = usage.get("total_tokens")
    if tot is None:
        tot = usage.get("totalTokens")
    if inp is None and out is None and tot is None:
        return 0, 0, 0, False
    i = int(inp or 0)
    o = int(out or 0)
    t = int(tot) if tot is not None else (i + o)
    return i, o, t, True


def _add(bucket: dict, *, cached: bool, inp: int, out: int, tot: int, reported: bool, images: int, audio: int):
    if cached:
        bucket["cached"] = bucket.get("cached", 0) + 1
        return
    bucket["calls"] = bucket.get("calls", 0) + 1
    if not reported:
        bucket["unreported"] = bucket.get("unreported", 0) + 1
    bucket["input"] = bucket.get("input", 0) + inp
    bucket["output"] = bucket.get("output", 0) + out
    bucket["total"] = bucket.get("total", 0) + tot
    bucket["images"] = bucket.get("images", 0) + int(images or 0)
    bucket["audio"] = bucket.get("audio", 0) + int(audio or 0)


def path_of(proj_dir) -> Path:
    return Path(proj_dir) / "usage.json"


def load(proj_dir) -> dict:
    if not proj_dir:
        return _empty_doc()
    p = path_of(proj_dir)
    if not p.is_file():
        return _empty_doc()
    with _lock_for(p):
        data = load_json(p, None)
        if not isinstance(data, dict) or "total" not in data:
            return _empty_doc()
        return data


def reset(proj_dir) -> dict:
    doc = _empty_doc()
    if not proj_dir:
        return doc
    p = path_of(proj_dir)
    with _lock_for(p):
        if p.is_file():
            p.unlink()
    return doc


def record(
    proj_dir,
    *,
    purpose: str = "translate",
    kind: str = "openai",
    provider: str = "",
    model: str = "",
    usage: dict | None = None,
    cached: bool = False,
    images: int = 0,
    audio: int = 0,
):
    """记录一次真实请求或缓存命中。任何写入异常都不影响主流程。"""
    if not proj_dir:
        return
    try:
        p = path_of(proj_dir)
        inp, out, tot, reported = _extract_tokens(usage)
        purpose = (purpose or "translate").strip() or "translate"
        kind = (kind or "openai").strip() or "openai"
        provider = (provider or "").strip()
        model = (model or "").strip() or "unknown"
        mkey = f"{kind}:{provider}:{model}" if provider else f"{kind}:{model}"
        with _lock_for(p):
            doc = load_json(p, None)
            if not isinstance(doc, dict) or "total" not in doc:
                doc = _empty_doc()
            _add(doc["total"], cached=cached, inp=inp, out=out, tot=tot, reported=reported, images=images, audio=audio)
            pb = doc.setdefault("by_purpose", {}).setdefault(purpose, _empty_bucket())
            _add(pb, cached=cached, inp=inp, out=out, tot=tot, reported=reported, images=images, audio=audio)
            mb = doc.setdefault("by_model", {}).setdefault(
                mkey, {**_empty_bucket(), "kind": kind, "provider": provider, "model": model}
            )
            _add(mb, cached=cached, inp=inp, out=out, tot=tot, reported=reported, images=images, audio=audio)
            doc["updated"] = round(time.time(), 3)
            save_json(p, doc)
    except Exception:
        pass
