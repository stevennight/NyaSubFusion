"""项目目录读写。所有 JSON 原子写入，中断不会留下半个文件。"""
import hashlib
import json
import os
import threading
import time
from pathlib import Path


def _replace_retry(tmp: Path, path: Path, tries: int = 8):
    """Windows 下另一线程恰好在读同一文件时 os.replace 会瞬时抛 PermissionError，短暂退避重试即可。"""
    for i in range(tries):
        try:
            os.replace(tmp, path)
            return
        except PermissionError:
            if i == tries - 1:
                try:
                    tmp.unlink(missing_ok=True)
                except OSError:
                    pass
                raise
            time.sleep(0.015 * (i + 1))


def save_json(path, obj, compact=False):
    """compact：不缩进（各步的结果几 MB，带缩进要走纯 Python 的编码，审校时每改一处都要写一遍注音结果，慢好几倍）。"""
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(f"{path.name}.{os.getpid()}.{threading.get_ident()}.tmp")
    text = json.dumps(obj, ensure_ascii=False, separators=(",", ":")) if compact else json.dumps(obj, ensure_ascii=False, indent=1)
    with open(tmp, "w", encoding="utf-8") as f:
        f.write(text)
    _replace_retry(tmp, path)


def load_json(path, default=None):
    path = Path(path)
    if not path.exists():
        return default
    for i in range(6):
        try:
            with open(path, encoding="utf-8") as f:
                return json.load(f)
        except PermissionError:
            if i == 5:
                raise
            time.sleep(0.015 * (i + 1))


def write_text(path, text, encoding="utf-8"):
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(f"{path.name}.{os.getpid()}.{threading.get_ident()}.tmp")
    with open(tmp, "w", encoding=encoding, newline="") as f:
        f.write(text)
    _replace_retry(tmp, path)


def digest(obj) -> str:
    """任意可 JSON 化对象的稳定哈希。"""
    data = json.dumps(obj, ensure_ascii=False, sort_keys=True, default=str).encode("utf-8")
    return hashlib.sha1(data).hexdigest()


def file_stamp(path) -> dict:
    """文件指纹：路径 + 大小 + 修改时间（不读内容，几 GB 的视频也很快）。"""
    st = os.stat(path)
    return {"path": os.path.abspath(path), "size": st.st_size, "mtime": int(st.st_mtime)}


class ProjectDir:
    """视频旁边的 `<stem>.nyasub/` 目录。"""

    def __init__(self, video, workdir=None):
        self.video = Path(video).resolve()
        self.stem = self.video.stem
        self.root = Path(workdir).resolve() if workdir else self.video.with_name(self.stem + ".nyasub")
        self.out_base = self.video.with_name(self.stem)
        for sub in ("media", "stages", "crops", "llm_cache"):
            (self.root / sub).mkdir(parents=True, exist_ok=True)

    def media(self, name):
        return self.root / "media" / name

    def stage(self, name):
        return self.root / "stages" / name

    def __truediv__(self, name):
        return self.root / name
