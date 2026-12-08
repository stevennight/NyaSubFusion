"""全局不变量回归测试：OCR 轨迹收敛与物理拆轨、振假名描边容差、VLM 图文归组、卡片框契约、排版优先级与逐行/局部避让。"""
from nyasub import lang
from nyasub.core.config import Config, LayoutCfg, LayerCfg, ProfileCfg
from nyasub.core.pipeline import Options, Run
from nyasub.fusion.fuse import fuse
from nyasub.llm.refine import box_at, fold_dups, match_moment, plan_moments
from nyasub.render import ass, fonts, layout
from nyasub.sources import ocr


def _step_frames(frames, fps=10.0, need=5):
    active, nid = [], 1
    for i, dets in enumerate(frames):
        t = i / fps
        norm_dets = [{"text": txt, "rect": r, "score": sc, "vertical": False} for txt, r, sc in dets]
        nid = ocr._step(active, norm_dets, t, nid, need, lambda i=i: f"f{i}.jpg")
    return ocr._rejoin(active)


def test_centered_relayout_extension_and_static_shrink_split_but_left_anchored_reveal_stays_one():
    # 1) 居中重排扩句（いやだ -> いやだって？）：x0 明显左移 -> 拆成两条
    r1 = (576.0, 652.0, 704.0, 707.0)  # h=55
    r2 = (513.0, 652.0, 764.0, 707.0)  # x0 左移 63px > 0.4*55
    trs = _step_frames([[("いやだ", r1, 0.98)]] * 10 + [[("いやだって？", r2, 0.98)]] * 10)
    assert [t.best_text() for t in trs] == ["いやだ", "いやだって？"]

    # 2) 静态换句变短（それは大砲だよ -> 大砲？）：中间子串 + 标点变化 + 居中内缩 -> 拆成两条
    r3 = (484.0, 653.0, 796.0, 706.0)
    r4 = (572.0, 653.0, 708.0, 706.0)
    trs2 = _step_frames([[("それは大砲だよ", r3, 0.98)]] * 10 + [[("大砲？", r4, 0.98)]] * 10)
    assert [t.best_text() for t in trs2] == ["それは大砲だよ", "大砲？"]

    # 3) 左边缘锚定渐显追加（横須賀ネイビーバーガー -> 横須賀ネイビーバーガー ポテトMで）：保持一条，收敛到完整句与完整框
    ra = (287.0, 652.0, 775.0, 707.0)
    rb = (286.0, 652.0, 990.0, 707.0)
    trs3 = _step_frames([[("横須賀ネイビーバーガー", ra, 0.99)]] * 20 + [[("横須賀ネイビーバーガー ポテトMで", rb, 0.98)]] * 10)
    assert len(trs3) == 1
    assert trs3[0].best_text() == "横須賀ネイビーバーガー ポテトMで"
    mr = trs3[0].median_rect()
    assert mr[2] > 950.0  # 收敛到完整句宽度而非前半句


def test_single_frame_background_bloat_does_not_pollute_static_rect_or_snapshot():
    clean_r = (260.0, 600.0, 913.0, 652.0)   # h=52
    bloat_r = (251.0, 571.0, 1028.0, 675.0)  # h=104 (2x 虚大单帧背景擦碰)
    frames = [[("どんどん自分で整備できる機会を", clean_r, 0.99)]] * 8
    frames.append([("どんどん自分で整備できる機会を1", bloat_r, 0.85)])
    frames += [[("どんどん自分で整備できる機会を", clean_r, 0.99)]] * 8
    trs = _step_frames(frames)
    assert len(trs) == 1
    tr = trs[0]
    assert tr.best_text() == "どんどん自分で整備できる機会を"
    mr = tr.median_rect()
    assert abs(mr[1] - 600.0) < 1.0 and abs(mr[3] - 652.0) < 1.0
    _, sr, _ = tr.converged_snapshot(tr.best_text(), mr)
    assert (sr[3] - sr[1]) <= 60.0  # 单帧虚大框被淘汰


def test_plan_moments_does_not_reuse_earlier_frame_for_late_reveal():
    early = {"id": "o1", "start": 436.2, "end": 438.6, "snap_t": 437.0, "rect": [0.07, 0.06, 0.12, 0.12], "text": "USS"}
    reveal = {"id": "o2", "start": 435.7, "end": 442.2, "snap_t": 439.7, "rect": [0.22, 0.91, 0.77, 0.98], "text": "横須賀ネイビーバーガー ポテトMで"}
    moments = plan_moments([early, reveal])
    assert 439.7 in moments and reveal in moments[439.7]
    # 静态字幕 box_at 始终返回多帧稳健 rect，不被单帧 snap_rect 覆盖
    noisy = {"id": "o3", "start": 10.0, "end": 15.0, "snap_t": 12.0,
             "rect": [0.2, 0.83, 0.7, 0.90], "snap_rect": [0.19, 0.75, 0.80, 0.95], "crop_rect": [0.19, 0.75, 0.80, 0.95]}
    assert box_at(noisy, 12.0) == [0.2, 0.83, 0.7, 0.90]


def test_attach_ruby_tolerates_outline_touch():
    ja = lang.get("ja")
    base = {"id": "o2857", "start": 3474.9, "end": 3481.9, "text": "横須賀を“終のすみか”にしたいですか？",
            "rect": [0.0168, 0.7819, 0.6941, 0.8743], "vertical": False, "lines": 1, "zone": "bottom", "score": 0.99}
    ruby = {"id": "o2858", "start": 3475.0, "end": 3481.9, "text": "つい",
            "rect": [0.1773, 0.7611, 0.2227, 0.7986], "vertical": False, "lines": 1, "zone": "bottom", "score": 0.99}
    out = {e["id"]: e for e in ocr.attach_ruby([ruby, base], ja)}
    assert out["o2858"].get("ruby_of") == "o2857"
    assert out["o2857"]["ruby"][0]["base"] == "終"


def test_match_moment_co_matches_drifted_vlm_two_line_caption_but_not_progressive_reveal():
    # 同生同灭两行，VLM 框上偏仅命中第 1 行 -> 图文联合归入同组
    l1 = {"id": "o1", "start": 10.0, "end": 13.0, "rect": [0.39, 0.835, 0.60, 0.907], "text": "ママが怒るよ", "vertical": False}
    l2 = {"id": "o2", "start": 10.0, "end": 13.0, "rect": [0.39, 0.900, 0.60, 0.983], "text": "ママは君に..", "vertical": False}
    vlm = [{"text": "ママが怒るよ\nママは君に…", "kind": "caption", "box": [0.397, 0.764, 0.603, 0.910]}]
    groups, misses = match_moment(vlm, [(l1, l1["rect"]), (l2, l2["rect"])], {"o1", "o2"})
    assert misses == []
    assert len(groups) == 1 and [e["id"] for e in groups[0][0]] == ["o1", "o2"]

    # 逐行渐显（第 1 行早出现 2 秒）-> 严禁吸合，保持独立两组
    p1 = dict(l1, start=8.0)
    groups2, _ = match_moment(vlm, [(p1, p1["rect"]), (l2, l2["rect"])], {"o1", "o2"})
    assert len(groups2) == 2

    # fold_dups：跨帧复核后多行块含整行且紧邻 -> 逐行渐显走剥离，同生同灭走合并
    early_l1 = {"id": "o10", "start": 100.0, "end": 110.0, "rect": [0.20, 0.833, 0.71, 0.906], "text": "第一行", "kind": "caption"}
    late_both = {"id": "o11", "start": 104.0, "end": 110.0, "rect": [0.20, 0.832, 0.80, 0.983], "text": "第一行\n第二行",
                 "kind": "caption", "pieces": [[0.20, 0.904, 0.80, 0.979, "第二行"]]}
    evs = [early_l1, late_both]
    assert fold_dups(evs) == 0
    assert late_both["text"] == "第二行" and late_both["rect"] == [0.20, 0.904, 0.80, 0.979]


def test_group_layout_cards_propagates_merged_into_and_card_rect_to_hardsub_boxes(tmp_path):
    e1 = {"id": "o1", "start": 10.0, "end": 13.0, "rect": [0.39, 0.835, 0.60, 0.907],
          "text": "船が出ちゃって", "vertical": False, "lines": 1, "zone": "bottom", "score": 0.99, "kind": "caption"}
    e2 = {"id": "o2", "start": 10.0, "end": 13.0, "rect": [0.33, 0.903, 0.67, 0.983],
          "text": "来ない人もいたんだよ", "vertical": False, "lines": 1, "zone": "bottom", "score": 0.99, "kind": "caption"}
    events = [dict(e1), dict(e2)]
    fused = fuse([], events, [], Config().fusion.model_dump(), lang.get("ja"), duration=60.0)
    fused["ocr_marks"] = {e["id"]: {k: e[k] for k in ("dropped", "dup_of", "caption", "merged_into", "card_rect") if e.get(k)} for e in events}
    assert fused["ocr_marks"]["o2"]["merged_into"] == "o1"
    assert fused["ocr_marks"]["o1"]["card_rect"] == [0.33, 0.835, 0.67, 0.983]

    vid = tmp_path / "t.mp4"
    vid.write_bytes(b"")
    run = Run(str(vid), Config(), Options())
    cues = [{"id": "q1", "sources": ["o1"]}]
    boxes = run._hardsub_boxes([e1, e2], fused, cues=cues, avoid_overrides={})
    assert [b["id"] for b in boxes] == ["o1"]
    assert boxes[0]["rect"] == [0.33, 0.835, 0.67, 0.983]


def test_explicit_near_overrides_dock_layout_and_per_row_and_info_local_avoidance():
    cfg = Config()
    cfg.render.layouts["歌词"] = LayoutCfg(
        placement="dock", align=7,
        layers=[LayerCfg(role="translation", show="on", style="main")],
    )
    prof = ProfileCfg(name="bilingual", default_layout="bilingual", type_layouts={"song": "歌词", "info": "info"})

    # 1) 自定义 dock 版式（align=7）单条点“跟随画面字”：不再被 align=7 劫持，贴原竖条右侧
    song_near = {"id": "q1", "start": 10.0, "end": 20.0, "type": "song", "onscreen": True,
                 "orig": {"lang": "ja", "text": "眠れぬ夜"}, "tr": {"zh-Hans": {"text": "♪ 度过无数个不眠之夜\n引领我走向黎明"}},
                 "near": [0.0641, 0.1514, 0.1555, 0.8486]}
    song_dock = {"id": "q2", "start": 30.0, "end": 35.0, "type": "song", "onscreen": False,
                 "orig": {"lang": "ja", "text": "歌"}, "tr": {"zh-Hans": {"text": "♪ 歌声"}}}
    items = layout.build([song_near, song_dock], prof, cfg, "ja")
    by_c = {it["cue"]: it for it in items}
    assert by_c["q1"]["align"] is None and by_c["q1"]["near"] == song_near["near"]
    assert by_c["q2"]["align"] == 7
    _, _, _, placed = ass.place(items, prof, cfg.render.styles, 16 / 9,
                                [{"start": 10.0, "end": 20.0, "rect": [0.0641, 0.1514, 0.1555, 0.8486], "vertical": True}])
    p1 = next(p for p in placed if p["item"]["cue"] == "q1")
    assert p1["vbox"][0] >= int(0.1555 * 1920)  # 落在原竖条右侧而非被挤到左下角

    # 2) 多行逐行轮廓碰撞（#467）：短第一行落在左右人名条缝隙中，不盲目顶到人名条上方
    c_467 = {"id": "q467", "start": 100.0, "end": 104.0, "type": "dialogue", "onscreen": True, "sources": ["o3"],
             "orig": {"lang": "ja", "text": "ござをひいて\nままごとしたり"},
             "tr": {"zh-Hans": {"text": "铺上草席\n玩过家家 做了各种各样的事"}}}
    hboxes = [
        {"id": "o1", "start": 100.0, "end": 105.0, "rect": [0.0727, 0.6472, 0.3742, 0.7333], "vertical": False},
        {"id": "o2", "start": 100.0, "end": 105.0, "rect": [0.5664, 0.5958, 0.8688, 0.7333], "vertical": False},
        {"id": "o3", "start": 100.0, "end": 104.0, "rect": [0.2133, 0.8347, 0.7867, 0.9764], "vertical": False},
    ]
    items_467 = layout.build([c_467], prof, cfg, "ja", ocr_rects={b["id"]: b for b in hboxes})
    _, _, _, placed_467 = ass.place(items_467, prof, cfg.render.styles, 16 / 9, hboxes)
    assert placed_467[0]["y"] >= 880  # 紧贴硬字幕上方（约 891），不跳到人名条上方（633）

    # 3) info 局部微横移避让（#605）：左下角说明字仅横向擦碰底部台词 24px 时，向左微让留在原字上方，不飞 AN8
    c_605 = {"id": "q605", "start": 200.0, "end": 220.0, "type": "info", "onscreen": True,
             "orig": {"lang": "ja", "text": "撮影：平和船団メンバー"},
             "tr": {"zh-Hans": {"text": "摄影：和平船团成员"}},
             "rect": [0.0211, 0.9375, 0.2008, 0.9806]}
    hboxes_605 = [
        {"id": "o10", "start": 200.0, "end": 220.0, "rect": [0.0211, 0.9375, 0.2008, 0.9806], "vertical": False},
        {"id": "o11", "start": 208.0, "end": 213.0, "rect": [0.2281, 0.8319, 0.7711, 0.9778], "vertical": False},
    ]
    items_605 = layout.build([c_605], prof, cfg, "ja")
    _, _, _, placed_605 = ass.place(items_605, prof, cfg.render.styles, 16 / 9, hboxes_605)
    assert placed_605[0]["an"] == 1 and placed_605[0]["y"] > 950  # 紧贴原字正上方，不飞去 AN8(y=24)


def test_missing_font_metrics_fallback_keeps_layout_stable_cross_platform(monkeypatch):
    """非 Windows 环境未安装 Microsoft YaHei 时（系统 CJK 回退 / 无任何字体兜底），字宽与 em_scale 估算不虚胖。"""
    cfg = Config()
    prof = ProfileCfg(name="bilingual", default_layout="bilingual", type_layouts={"info": "info"})
    c_467 = {"id": "q467", "start": 100.0, "end": 104.0, "type": "dialogue", "onscreen": True, "sources": ["o3"],
             "orig": {"lang": "ja", "text": "ござをひいて\nままごとしたり"},
             "tr": {"zh-Hans": {"text": "铺上草席\n玩过家家 做了各种各样的事"}}}
    hboxes = [
        {"id": "o1", "start": 100.0, "end": 105.0, "rect": [0.0727, 0.6472, 0.3742, 0.7333], "vertical": False},
        {"id": "o2", "start": 100.0, "end": 105.0, "rect": [0.5664, 0.5958, 0.8688, 0.7333], "vertical": False},
        {"id": "o3", "start": 100.0, "end": 104.0, "rect": [0.2133, 0.8347, 0.7867, 0.9764], "vertical": False},
    ]
    items_467 = layout.build([c_467], prof, cfg, "ja", ocr_rects={b["id"]: b for b in hboxes})

    # 1) 完全无可用系统字体时：em_scale 走 0.75 兜底，字宽不按 1.0 虚胖，#467 仍紧贴硬字幕上方
    with monkeypatch.context() as mp:
        mp.setattr(fonts, "find", lambda *a, **k: None)
        fonts.metrics.cache_clear()
        try:
            m = fonts.metrics("Microsoft YaHei")
            assert not m.found and m.cmap is None
            assert 0.65 <= m.em_scale <= 0.85
            assert 160 <= m.width("铺上草席", 60) <= 200
            _, _, _, placed = ass.place(items_467, prof, cfg.render.styles, 16 / 9, hboxes)
            assert placed[0]["y"] >= 880
        finally:
            fonts.metrics.cache_clear()

    # 2) 请求字体未安装但系统有 CJK 回退字体时：found 为 False，但实际按回退字体度量且不虚胖
    m_missing = fonts.metrics("NonExistentFont_CrossPlatform_Test")
    assert not m_missing.found
    if any(fonts.find(fb) for fb in fonts._FALLBACK_FONTS):
        assert m_missing.cmap is not None
    assert 0.60 <= m_missing.em_scale <= 0.85
    assert 150 <= m_missing.width("铺上草席", 60) <= 205
    fonts.metrics.cache_clear()
