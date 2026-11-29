"""作品包（.nyaseries.zip）导出与导入测试：跨电脑迁移、合并模式与覆盖模式、旧配置自动备份。"""
import base64
import io
import zipfile

from nyasub.core import config
from nyasub.core.store import load_json, save_json

from .test_server import client  # noqa: F401


def test_series_export_and_import_merge_replace(client, isolated_home):
    sdir = config.series_dir("新日本風土記")
    sdir.mkdir(parents=True, exist_ok=True)
    (sdir / "series.toml").write_text('version = 4\n[project]\ncontext = "NHK 纪录片"\n', encoding="utf-8")
    save_json(sdir / "glossary.json", {"summary": "", "terms": [{"src": "白浜", "tr": "白滨"}]})
    save_json(sdir / "readings.json", {"entries": [{"lang": "ja", "src": "白浜", "reading": "しらはま"}]})
    save_json(sdir / "songs.json", {"songs": [{"id": "op1", "title": "あいのうた", "lines": []}]})
    # backup/ 不应被打包进导出 zip
    (sdir / "backup").mkdir()
    (sdir / "backup" / "old.toml").write_text("x = 1\n", encoding="utf-8")

    # 1) 导出 zip
    r = client.get("/api/series/新日本風土記/export")
    assert r.status_code == 200 and r.headers["content-type"] == "application/zip"
    with zipfile.ZipFile(io.BytesIO(r.content)) as zf:
        names = set(zf.namelist())
        assert {"manifest.json", "series.toml", "glossary.json", "readings.json", "songs.json"} <= names
        assert not any("backup" in n for n in names)

    b64 = base64.b64encode(r.content).decode()

    # 2) 导入到新作品名
    r2 = client.post("/api/series/import", json={"data": b64, "name": "副本作品", "mode": "merge"})
    assert r2.status_code == 200
    d2 = r2.json()
    assert d2["name"] == "副本作品" and d2["terms"] == 1 and d2["readings"] == 1 and d2["songs"] == 1
    assert config.series_effective("副本作品").project.context == "NHK 纪录片"

    # 3) 合并模式：保留本机独有词条 + 合并新词条，并备份旧 series.toml
    dst = config.series_dir("副本作品")
    save_json(dst / "glossary.json", {"summary": "", "terms": [{"src": "奥出雲", "tr": "奥出云"}]})
    r3 = client.post("/api/series/import", json={"data": b64, "name": "副本作品", "mode": "merge"})
    assert r3.status_code == 200 and r3.json()["terms"] == 2
    srcs = {t["src"] for t in load_json(dst / "glossary.json")["terms"]}
    assert srcs == {"奥出雲", "白浜"}
    assert list((dst / "backup").glob("series-*-before-import.toml"))

    # 4) 覆盖模式：完全替换为包内词条
    r4 = client.post("/api/series/import", json={"data": b64, "name": "副本作品", "mode": "replace"})
    assert r4.status_code == 200 and r4.json()["terms"] == 1
    assert {t["src"] for t in load_json(dst / "glossary.json")["terms"]} == {"白浜"}

    # 5) 桌面端导出到指定文件夹（POST /export）
    out_dir = isolated_home / "exported"
    out_dir.mkdir()
    r5 = client.post("/api/series/新日本風土記/export", json={"dir": str(out_dir)})
    assert r5.status_code == 200
    assert (out_dir / "新日本風土記.nyaseries.zip").is_file()
