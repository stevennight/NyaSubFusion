"""版式（render.layouts，配置格式 4）综合测试：
- v3 → v4 无损自动迁移与备份；
- 歌词场景（先原文后译文 + 左上角停靠 + 左对齐 + 独立样式 + 同停靠点重叠自动顺延叠放）；
- 优先级链（单条手动微调 > 单段/单条版式 > 类型映射 > 文件默认）与 follow_cue_layout=False 屏蔽；
- 类型映射为 off 跳过输出；
- 多段字幕（｜）分段 parts_layout 渲染与拆/合/切/换同步；
- 服务端 factory.layouts 与分段版式接口。
"""
import re
import tomllib

from nyasub.core import config, edits
from nyasub.core.config import Config, LayerCfg, LayoutCfg, ProfileCfg, StyleCfg
from nyasub.render import ass, layout, srt

from .test_server import client, opened  # noqa: F401


def _cue(cid, start, end, orig, tr, typ="dialogue", **extra):
    return {
        "id": cid, "start": start, "end": end, "type": typ, "sources": ["a1"], "onscreen": False,
        "orig": {"lang": "ja", "text": orig},
        "tr": {"zh-Hans": {"text": tr}} if tr else {},
        "flags": [],
        **extra,
    }


def test_v3_project_upgrades_losslessly_to_v4_with_backup(tmp_path, isolated_home):
    pf = tmp_path / "project.toml"
    pf.write_text("""version = 3
[render.styles.main]
size = 62
[render.styles.sub]
size = 36
[render.styles.info]
size = 44

[[render.profiles]]
name = "bilingual"
format = "ass"
filename = "{stem}.{tr}.{ext}"
info_mode = "near"
info_style = "info"
info_vertical = true
layers = [
  { role = "translation", style = "main" },
  { role = "original", show = "auto", style = "sub" },
]

[[render.profiles]]
name = "custom_orig_first"
format = "ass"
filename = "{stem}.custom.{ext}"
info_mode = "off"
layers = [
  { role = "original", show = "on", style = "sub" },
  { role = "translation", style = "main" },
]

[[render.profiles]]
name = "translation"
format = "srt"
filename = "{stem}.{tr}.{ext}"
info_mode = "top"
layers = [{ role = "translation", style = "main" }]
""", encoding="utf-8")

    cfg, _ = config.load(None, pf)
    raw = tomllib.loads(pf.read_text(encoding="utf-8"))
    assert raw["version"] == 4
    assert list((tmp_path / "backup").glob("project-*-v3.toml"))
    # v2 已删除的出厂样式不会在 v4 升级时复活
    assert set(cfg.render.styles) == {"main", "sub", "info"}
    # 与出厂一致的直接复用出厂版式名，定制的生成独立版式
    profs = {p.name: p for p in cfg.render.profiles}
    assert profs["bilingual"].default_layout == "bilingual"
    assert profs["bilingual"].type_layouts == {"info": "info", "name": "info", "title": "info"}
    assert profs["bilingual"].follow_cue_layout is True

    assert profs["custom_orig_first"].default_layout == "custom_orig_first"
    assert profs["custom_orig_first"].type_layouts == {"info": "off", "name": "off", "title": "off"}
    assert [l.role for l in cfg.render.layouts["custom_orig_first"].layers] == ["original", "translation"]

    assert profs["translation"].default_layout == "translation"
    assert profs["translation"].type_layouts == {"info": "info_top", "name": "info_top", "title": "info_top"}
    assert profs["translation"].follow_cue_layout is False


def test_lyrics_layout_orig_first_top_left_and_dock_stacking(tmp_path):
    cfg = Config()
    cfg.render.styles["song_orig"] = StyleCfg(font="Yu Gothic", size=40, color="#A8D8FF", outline=2)
    cfg.render.styles["song_tr"] = StyleCfg(font="Microsoft YaHei", size=44, color="#FFE680", outline=2)
    cfg.render.layouts["歌词"] = LayoutCfg(
        layers=[
            LayerCfg(role="original", show="on", style="song_orig"),
            LayerCfg(role="translation", style="song_tr"),
        ],
        placement="dock",
        align=7,
        text_align="start",
    )
    ass_prof = ProfileCfg(
        name="bilingual",
        default_layout="bilingual",
        type_layouts={"info": "info", "name": "info", "title": "info", "song": "歌词"},
        follow_cue_layout=True,
    )
    srt_prof = ProfileCfg(
        name="translation",
        format="srt",
        default_layout="translation",
        type_layouts={"info": "info_top", "name": "info_top", "title": "info_top"},
        follow_cue_layout=False,
    )

    cues = [
        _cue("s1", 10.0, 16.0, "夜空に星が降る", "星辰坠落夜空", typ="song"),
        _cue("s2", 12.0, 17.0, "君の名前を呼ぶ", "呼唤着你的名字", typ="song"),
        _cue("d1", 11.0, 15.0, "すごいね", "真厉害啊", typ="dialogue"),
        _cue("d2", 20.0, 23.0, "特別な台詞", "特殊台词", typ="dialogue", layout="歌词"),
    ]

    # 1) 双语 ASS：歌词按类型映射到“歌词”版式（先原文后译文、左上角左对齐），重叠歌词向下顺延不覆盖，底部台词不被截断
    items = layout.build(cues, ass_prof, cfg, "ja")
    by_cue = {it["cue"]: it for it in items}
    assert by_cue["s1"]["end"] == 16.0 and by_cue["d1"]["start"] == 11.0 and by_cue["d1"]["end"] == 15.0
    assert by_cue["s1"]["layout"] == "歌词" and by_cue["d2"]["layout"] == "歌词" and by_cue["d1"]["layout"] == "bilingual"

    out_ass = tmp_path / "out.ass"
    ass.write(out_ass, items, ass_prof, cfg.render.styles, 16 / 9, [])
    lines = [l for l in out_ass.read_text(encoding="utf-8-sig").splitlines() if l.startswith("Dialogue:")]
    s1_line = next(l for l in lines if "夜空に星が降る" in l)
    s2_line = next(l for l in lines if "君の名前を呼ぶ" in l)
    d1_line = next(l for l in lines if "真厉害啊" in l)
    d2_line = next(l for l in lines if "特別な台詞" in l)

    # 先原文（song_orig）后译文（song_tr）
    assert ",song_orig,," in s1_line and "{\\an7\\pos(" in s1_line
    assert s1_line.index("夜空に星が降る") < s1_line.index("{\\rsong_tr}星辰坠落夜空")
    assert ",song_orig,," in d2_line and "{\\an7\\pos(" in d2_line
    # 常规台词仍是先译文（main）后原文（sub）
    assert ",main,," in d1_line and d1_line.index("真厉害啊") < d1_line.index("{\\rsub}すごいね")

    # 两句同时出现的左上角歌词自动向下顺延叠放（s2 的 y 大于 s1 的 y）
    y1 = int(re.search(r"\\pos\(\d+,(\d+)\)", s1_line).group(1))
    y2 = int(re.search(r"\\pos\(\d+,(\d+)\)", s2_line).group(1))
    assert y2 > y1 + 40

    # 2) 纯译文 SRT：follow_cue_layout=False，忽略单条 layout="歌词"，始终只输出译文
    srt_items = layout.build(cues, srt_prof, cfg, "ja")
    out_srt = tmp_path / "out.srt"
    srt.write(out_srt, srt_items)
    srt_txt = out_srt.read_text(encoding="utf-8-sig")
    assert "星辰坠落夜空" in srt_txt and "特殊台词" in srt_txt
    assert "夜空に星が降る" not in srt_txt and "特別な台詞" not in srt_txt


def test_precedence_and_type_off():
    cfg = Config()
    cfg.render.layouts["top_left"] = LayoutCfg(
        layers=[LayerCfg(role="original", show="on", style="sub"), LayerCfg(role="translation", style="main")],
        placement="dock",
        align=7,
        text_align="start",
    )
    prof = ProfileCfg(
        name="bilingual",
        default_layout="bilingual",
        type_layouts={"sfx": "off", "song": "top_left"},
        follow_cue_layout=True,
    )
    # 1) sfx 映射为 off → 不输出
    c_sfx = _cue("q1", 1.0, 3.0, "ドン！", "咚！", typ="sfx")
    assert layout.build([c_sfx], prof, cfg, "ja") == []
    # 2) 单条手动微调（align=9, text_align="end", show_orig="off"）覆盖版式设定（align=7, text_align="start", show="on"）
    c_song = _cue("q2", 4.0, 8.0, "歌う", "歌唱", typ="song", align=9, text_align="end", show_orig="off")
    items = layout.build([c_song], prof, cfg, "ja")
    assert len(items) == 1
    assert items[0]["align"] == 9 and items[0]["text_align"] == "end"
    assert [ly.role for ly, _, _ in items[0]["layers"]] == ["translation"]


def test_multi_segment_parts_layout_and_edits():
    cfg = Config()
    cfg.render.layouts["歌词"] = LayoutCfg(
        layers=[LayerCfg(role="original", show="on", style="sub"), LayerCfg(role="translation", style="main")],
        placement="dock",
        align=7,
        text_align="start",
    )
    prof = ProfileCfg(name="bilingual", default_layout="bilingual", follow_cue_layout=True)
    cue = _cue(
        "q1", 0.0, 6.0, "前半｜後半", "前半译｜后半译",
        parts=[[0.0, 3.0], [3.0, 6.0]],
        parts_layout=[None, "歌词"],
    )
    items = layout.build([cue], prof, cfg, "ja")
    assert len(items) == 2
    by_start = {it["start"]: it for it in items}
    # 第一段跟随默认 bilingual（先译文后原文，常规底部）
    assert by_start[0.0]["layout"] == "bilingual" and by_start[0.0]["placement"] == "bottom"
    assert [ly.role for ly, _, _ in by_start[0.0]["layers"]] == ["translation", "original"]
    # 第二段使用“歌词”（先原文后译文，左上角停靠）
    assert by_start[3.0]["layout"] == "歌词" and by_start[3.0]["placement"] == "dock" and by_start[3.0]["align"] == 7
    assert [ly.role for ly, _, _ in by_start[3.0]["layers"]] == ["original", "translation"]

    # edits.py：互换分段与拆分成两条时，parts_layout 自动同步
    swapped = edits.piece_swap_fields(cue, 0, 1)
    assert swapped["parts_layout"] == ["歌词", None]
    ops, _ = edits.piece_split_ops(cue, [1])
    split_cues = edits.apply([cue], {"cues": {}, "ops": ops}, "ja")
    assert len(split_cues) == 2
    assert "layout" not in split_cues[0] and split_cues[1]["layout"] == "歌词"


def test_server_config_factory_and_layouts_validation(client, sample):
    pid, _ = opened(client, sample)
    r = client.get(f"/api/projects/{pid}/config").json()
    assert r["project"]["version"] == 4
    assert set(r["factory"]["layouts"]) == set(config.DEFAULT_LAYOUTS)
    assert set(config.DEFAULT_LAYOUTS).issubset(set(r["project"]["render"]["layouts"]))

    proj = r["project"]
    del proj["render"]["layouts"]["learn"]
    r2 = client.put(f"/api/projects/{pid}/config", json={"project": proj}).json()["config"]
    assert "learn" not in r2["effective"]["render"]["layouts"]

    proj["render"]["layouts"]["off"] = {"layers": [{"role": "translation", "style": "main"}]}
    assert client.put(f"/api/projects/{pid}/config", json={"project": proj}).status_code == 400
