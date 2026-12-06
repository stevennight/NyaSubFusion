"""v0.8.0 测试：本机 ONNX CTC 强制对齐、人声能量包络长音延伸/尾噪截断、歌曲局部连续性与 2 对 1 拆分对齐、排版层阅读缓冲。"""
import numpy as np

from nyasub.core import config, songs as songs_mod
from nyasub.render import layout
from nyasub.sources import forced_align
from nyasub.sources.asr_api import HOP


class _FakeWav:
    """用 50ms 分贝数组构造的轻量测试人声轨。"""
    def __init__(self, db_list, floor=-60.0):
        self.db = np.array(db_list, dtype=np.float32)
        self.floor = float(floor)
        self.duration = len(self.db) * HOP

    def _range(self, a, b):
        i = max(0, min(len(self.db), int(round(a / HOP))))
        j = max(i, min(len(self.db), int(round(b / HOP))))
        return i, j


def test_ctc_viterbi_align_basic():
    """标准 CTC Viterbi 能从逐帧声学概率中精确定位每个字符音素的帧区间。"""
    T, V = 40, 10
    lp = np.full((T, V), -10.0, dtype=np.float32)
    lp[:, 0] = -0.05  # blank 默认高概率
    # 音素 1 在帧 5..7，音素 2 在帧 12..15，音素 3 在帧 25..28
    lp[5:8, 1] = -0.02
    lp[5:8, 0] = -8.0
    lp[12:16, 2] = -0.02
    lp[12:16, 0] = -8.0
    lp[25:29, 3] = -0.02
    lp[25:29, 0] = -8.0

    spans = forced_align.ctc_viterbi_align(lp, [1, 2, 3], blank=0)
    assert len(spans) == 3
    assert spans[0][0] == 5 and spans[0][1] == 8
    assert spans[1][0] == 12 and spans[1][1] == 16
    assert spans[2][0] == 25 and spans[2][1] == 29

    # 软时间带测试：当同一音素在帧 10（0.2s）和帧 450（9.0s）同样清晰出现时，
    # 带粗估区间 (430, 470) 的软时间带能锁到真实位置 450 而不是被吸回 10
    T2 = 500
    lp2 = np.full((T2, V), -10.0, dtype=np.float32)
    lp2[:, 0] = -0.05
    lp2[10:14, 1] = -0.02
    lp2[10:14, 0] = -8.0
    lp2[450:454, 1] = -0.02
    lp2[450:454, 0] = -8.0
    sp_banded = forced_align.ctc_viterbi_align(lp2, [1], blank=0, token_bounds=[(430, 470)], frame_dur=0.02)
    assert 448 <= sp_banded[0][0] <= 454


def test_refine_with_vocal_envelope_sustained_and_noise():
    """人声包络精修：
    1) 唱歌长音（CTC 只打在开头，声音持续到 3.4s）→ 延伸到真正唱完；
    2) 句尾吸噪（1.8s 说完，中间静音 1.2s，3.0s 有孤立尾噪）→ 截断在 1.8s；
    3) 句首串尾（前 0.2s 杂音，静音 0.8s，6.0s 才开口）→ 起点推进到 6.0s。"""
    # 200 帧 = 10.0s（每帧 50ms）
    db = [-60.0] * 200
    # 场景 1: 0.5s..3.4s 持续歌唱（帧 10..68），CTC 过早截在 2.0s
    for f in range(10, 68):
        db[f] = -15.0
    # 场景 2: 4.0s..4.8s 主体语音（帧 80..96）+ 静音 + 5.8s..5.95s 极短弱底噪（0.15s, -30dB < peak-12dB）
    for f in range(80, 96):
        db[f] = -14.0
    for f in range(116, 119):
        db[f] = -30.0
    # 场景 3: 6.5s..6.7s 串入前句尾音（帧 130..134）+ 静音 0.8s + 7.5s..8.5s 真正开口（帧 150..170）
    for f in range(130, 134):
        db[f] = -18.0
    for f in range(150, 170):
        db[f] = -14.0

    w = _FakeWav(db)
    segs = [
        {"id": "a1", "start": 0.5, "end": 2.0, "text": "sustain", "timing": "aligned"},
        {"id": "a2", "start": 4.0, "end": 6.0, "text": "選べ", "timing": "aligned"},
        {"id": "a3", "start": 6.5, "end": 8.5, "text": "lead_bleed", "timing": "aligned"},
    ]
    out = forced_align.refine_with_vocal_envelope(segs, w)
    # 1) 长音延伸至 ~3.4s（不超过 a2.start - 0.05 = 3.95）
    assert 3.3 <= out[0]["end"] <= 3.5
    # 2) 句尾弱噪被截断在 ~4.8s
    assert 4.7 <= out[1]["end"] <= 4.95
    # 3) 句首串尾被裁到 ~7.5s
    assert 7.4 <= out[2]["start"] <= 7.6

    # 场景 4（防误砍停顿后的清晰短词，如「浜路…荘介…よしろ」）：1.5s 静音后 0.4s 清晰主声（-16dB）必须保留！
    db2 = [-60.0] * 140
    for f in range(10, 40):
        db2[f] = -15.0
    for f in range(70, 78):  # 3.5s..3.9s (0.4s 清晰短词)
        db2[f] = -16.0
    out2 = forced_align.refine_with_vocal_envelope(
        [{"id": "a5", "start": 0.5, "end": 3.9, "text": "浜路…荘介…よしろ…", "timing": "aligned"}],
        _FakeWav(db2),
    )
    assert out2[0]["end"] >= 3.85


def test_song_alignment_general_k_to_m_gap_bridging(tmp_path):
    """通用 K 对 M 夹心桥接：高置信锚点间夹着 1 对 1 日式英语听偏、或 2 对 2 快说唱，都能自动桥接回官方歌词；大段删减（10 行）不强行桥接。"""
    song = {
        "id": "rap-op",
        "title": "God FATE",
        "artist": "飛蘭",
        "role": "OP",
        "lines": [
            {"orig": "因果は奇跡に変わる", "tr": {}},
            {"orig": "《Don't stop! Don't wanna rests!》", "tr": {}},
            {"orig": "Shadow which GOD draw.", "tr": {}},
            {"orig": "Fast rap line one", "tr": {}},
            {"orig": "Fast rap line two", "tr": {}},
            {"orig": "涙の意味 無駄にはしない", "tr": {}},
        ],
    }
    songs_mod.save_songs(tmp_path, [song])
    cues = [
        {"id": "q1", "start": 10.0, "end": 14.0, "type": "song", "orig": {"lang": "ja", "text": "♪ 因果は奇跡に変わる"}, "tr": {}},
        {"id": "q2", "start": 14.2, "end": 16.5, "type": "song", "orig": {"lang": "ja", "text": "♪ さあ救われる"}, "tr": {}},
        {"id": "q3", "start": 16.8, "end": 20.5, "type": "song", "orig": {"lang": "ja", "text": "♪ Shadow which GOD draw."}, "tr": {}},
        {"id": "q4", "start": 20.8, "end": 23.0, "type": "song", "orig": {"lang": "ja", "text": "♪ ぜんぜんちがうききまちがい1"}, "tr": {}},
        {"id": "q5", "start": 23.2, "end": 25.5, "type": "song", "orig": {"lang": "ja", "text": "♪ ぜんぜんちがうききまちがい2"}, "tr": {}},
        {"id": "q6", "start": 26.0, "end": 30.0, "type": "song", "orig": {"lang": "ja", "text": "♪ 涙の意味 無駄にはしない"}, "tr": {}},
    ]
    n = songs_mod.align_and_fill_songs(cues, tmp_path, config.Config(), tgt_code="zh-Hans")
    assert n == 6
    assert cues[1]["orig"]["text"] == "♪ 《Don't stop! Don't wanna rests!》"
    assert cues[3]["orig"]["text"] == "♪ Fast rap line one"
    assert cues[4]["orig"]["text"] == "♪ Fast rap line two"


def test_song_alignment_prevents_30_line_title_jump(tmp_path):
    """OP 结尾的短尾音「Fate」绝不能跨 30 行跳到完整版末尾的歌名行《God FATE》。"""
    filler = [{"orig": f"別の歌詞行その{k}", "tr": {}} for k in range(30)]
    god_fate = {
        "id": "god-fate",
        "title": "God FATE",
        "artist": "飛蘭",
        "role": "OP",
        "lines": [
            {"orig": "果てなき闇の彼方へ", "tr": {"zh-Hans": "前往无尽黑暗的彼岸"}},
            {"orig": "吠えて交わる FATE", "tr": {"zh-Hans": "咆哮着交织的命运"}},
            {"orig": "この世界を信じて", "tr": {"zh-Hans": "相信这个世界"}},
            *filler,
            {"orig": "《God FATE》", "tr": {"zh-Hans": "《God FATE》"}},
        ],
    }
    songs_mod.save_songs(tmp_path, [god_fate])
    cues = [
        {"id": "q0", "start": 142.0, "end": 145.5, "type": "song",
         "orig": {"lang": "ja", "text": "♪ 果てなき闇の彼方へ"}, "tr": {}},
        {"id": "q1", "start": 146.0, "end": 149.0, "type": "song",
         "orig": {"lang": "ja", "text": "♪ 愛で交わる Fate"}, "tr": {}},
        {"id": "q2", "start": 149.2, "end": 150.5, "type": "song",
         "orig": {"lang": "ja", "text": "♪ Fate"}, "tr": {}},
    ]
    songs_mod.align_and_fill_songs(cues, tmp_path, config.Config(), tgt_code="zh-Hans")
    assert cues[0]["orig"]["text"] == "♪ 果てなき闇の彼方へ"
    assert cues[1]["orig"]["text"] == "♪ 吠えて交わる FATE"
    # q2 绝不能跨 30 行错配成《God FATE》，且不静默删掉原句
    assert len(cues) == 3 and "God FATE" not in cues[2]["orig"]["text"]


def test_song_alignment_phonetic_kana_and_lossless_parens(tmp_path):
    """日语汉字/假名读音匹配与全语言括号内容兼容（匹配时兼容括号注音/和声，输出时不盲删官方歌词括号）。"""
    hanyuu = {
        "id": "hanyuu",
        "title": "埴生の宿",
        "artist": "",
        "role": "insert",
        "lines": [
            {"orig": "埴生(はにゅう)の宿も わが宿", "tr": {}},
            {"orig": "玉のよそおい うらやまじ", "tr": {}},
            {"orig": "のどかなりや 春の空", "tr": {}},
            {"orig": "花はあるじ 鳥は友", "tr": {}},
        ],
    }
    songs_mod.save_songs(tmp_path, [hanyuu])
    cues = [
        {"id": "q1", "start": 251.4, "end": 254.3, "type": "song", "orig": {"lang": "ja", "text": "♪ 埴生の宿も"}, "tr": {}},
        {"id": "q2", "start": 254.4, "end": 257.9, "type": "song", "orig": {"lang": "ja", "text": "♪ 我が宿"}, "tr": {}},
        {"id": "q3", "start": 258.2, "end": 263.9, "type": "song", "orig": {"lang": "ja", "text": "♪ 玉の装い"}, "tr": {}},
        {"id": "q4", "start": 264.5, "end": 268.5, "type": "song", "orig": {"lang": "ja", "text": "♪ 羨まじ"}, "tr": {}},
        {"id": "q5", "start": 269.2, "end": 273.3, "type": "song", "orig": {"lang": "ja", "text": "♪ のどかなりや"}, "tr": {}},
        {"id": "q6", "start": 273.5, "end": 276.8, "type": "song", "orig": {"lang": "ja", "text": "♪ 春の空"}, "tr": {}},
        {"id": "q7", "start": 277.7, "end": 281.9, "type": "song", "orig": {"lang": "ja", "text": "♪ 花は主"}, "tr": {}},
        {"id": "q8", "start": 283.3, "end": 286.3, "type": "song", "orig": {"lang": "ja", "text": "♪ 鳥は友"}, "tr": {}},
    ]
    n = songs_mod.align_and_fill_songs(cues, tmp_path, config.Config(), tgt_code="zh-Hans")
    assert n == 8
    assert [c["orig"]["text"] for c in cues] == [
        "♪ 埴生(はにゅう)の宿も", "♪ わが宿",
        "♪ 玉のよそおい", "♪ うらやまじ",
        "♪ のどかなりや", "♪ 春の空",
        "♪ 花はあるじ", "♪ 鳥は友",
    ]
    # 英文和声括号也能高分匹配且不被删除
    assert songs_mod._line_sim("I love you", "I love you (yeah, yeah)") == 100.0


def test_song_alignment_2_to_1_split_prevents_verse2_jump(tmp_path):
    """插曲相邻两条短句「花は主」「鳥は友」应 2 对 1 拆分对齐到「花はあるじ 鳥は友」，而不是把「鳥は友」跳到 2 番「月はあるじ むしは友」。"""
    hanyuu = {
        "id": "hanyuu-no-yado",
        "title": "埴生の宿",
        "artist": "",
        "role": "insert",
        "lines": [
            {"orig": "埴生の宿も 我が宿", "tr": {}},
            {"orig": "玉の装い 羨まじ", "tr": {}},
            {"orig": "のどかなりや 春の空", "tr": {}},
            {"orig": "花はあるじ 鳥は友", "tr": {}},
            {"orig": "おお我が宿よ 楽しとも", "tr": {}},
            {"orig": "楽しきかな 埴生の宿", "tr": {}},
            # 2 番
            {"orig": "書読む窓も 我が窓", "tr": {}},
            {"orig": "瑠璃の床も 羨まじ", "tr": {}},
            {"orig": "清らなりや 秋の夜半", "tr": {}},
            {"orig": "月はあるじ 虫は友", "tr": {}},
        ],
    }
    songs_mod.save_songs(tmp_path, [hanyuu])
    cues = [
        {"id": "q1", "start": 250.0, "end": 255.0, "type": "song",
         "orig": {"lang": "ja", "text": "♪ 埴生の宿も 我が宿"}, "tr": {}},
        {"id": "q2", "start": 256.0, "end": 261.0, "type": "song",
         "orig": {"lang": "ja", "text": "♪ 玉の装い 羨まじ"}, "tr": {}},
        {"id": "q3", "start": 262.0, "end": 266.0, "type": "song",
         "orig": {"lang": "ja", "text": "♪ のどかなりや 春の空"}, "tr": {}},
        {"id": "q4", "start": 267.0, "end": 269.5, "type": "song",
         "orig": {"lang": "ja", "text": "♪ 花は主"}, "tr": {}},
        {"id": "q5", "start": 270.0, "end": 272.5, "type": "song",
         "orig": {"lang": "ja", "text": "♪ 鳥は友"}, "tr": {}},
    ]
    n = songs_mod.align_and_fill_songs(cues, tmp_path, config.Config(), tgt_code="zh-Hans")
    assert n == 5
    assert cues[3]["orig"]["text"] == "♪ 花はあるじ"
    assert cues[4]["orig"]["text"] == "♪ 鳥は友"
    assert cues[3]["song_ref"]["split"] == "first"
    assert cues[4]["song_ref"]["split"] == "second"

    # 2 对 1 拆分后若仅前半句有译文，绝不把半句译文写入整行歌词
    cues[3]["tr"]["zh-Hans"] = {"text": "♪ 花儿是主人"}
    assert songs_mod.save_translated_songs(cues, tmp_path, "zh-Hans") == 0
    saved = songs_mod.load_songs(tmp_path)[0]["lines"][3]
    assert not saved["tr"].get("zh-Hans")

    # 前后两半均有译文时，拼接成完整整行译文沉淀回歌曲库，后续整行命中不再少一半
    cues[4]["tr"]["zh-Hans"] = {"text": "♪ 鸟儿是朋友"}
    assert songs_mod.save_translated_songs(cues, tmp_path, "zh-Hans") == 1
    saved = songs_mod.load_songs(tmp_path)[0]["lines"][3]
    assert saved["tr"]["zh-Hans"] == "花儿是主人 鸟儿是朋友"

    # 后续单条整行命中时自动锁定完整译文
    ep_full = [
        {"id": "q1", "start": 250.0, "end": 255.0, "type": "song",
         "orig": {"lang": "ja", "text": "♪ 花はあるじ 鳥は友"}, "tr": {}},
    ]
    assert songs_mod.align_and_fill_songs(ep_full, tmp_path, config.Config(), tgt_code="zh-Hans") == 1
    assert ep_full[0]["song_locked"] is True
    assert ep_full[0]["tr"]["zh-Hans"]["text"] == "♪ 花儿是主人 鸟儿是朋友"


def test_trim_outlier_spans_and_safe_overlap():
    """CTC 离群音素剔除（去掉跨越 >1.5s 静音的 1~2 个孤立边缘音素，保留正常多词停顿）+ 乱序条目不压扁前句。"""
    # 10 个音素，frame_dur=0.02s：前 9 个聚在 1.0s..1.8s，最后 1 个跳到 9.5s（如 では、選べ 尾音吸噪）
    spans = [(50 + i * 4, 53 + i * 4, -0.5) for i in range(9)] + [(475, 478, -2.0)]
    trimmed = forced_align._trim_outlier_spans(spans, frame_dur=0.02, max_gap_s=1.5)
    assert len(trimmed) == 9 and trimmed[-1][1] == 53 + 8 * 4

    # 乱序条目（后一条 start 比前一条 start 还早）绝不能把前一条压扁成 0.08s
    w = _FakeWav([-15.0] * 200)
    segs = [
        {"id": "a1", "start": 2.0, "end": 4.0, "text": "信乃、それ村雨の！", "timing": "aligned"},
        {"id": "a2", "start": 1.5, "end": 1.9, "text": "ん？", "timing": "segment"},
    ]
    out = forced_align.refine_with_vocal_envelope(segs, w)
    assert out[0]["end"] >= 3.9


def test_layout_reading_buffer_respects_gaps_and_onscreen():
    """阅读缓冲（在翻译落盘前一次性施加，审校页与导出所见即所得）：
    纯语音来源空档处提前 0.08s / 留白 0.35s；紧邻句保持 >=0.05s 间隙不重叠；硬字幕/广播字幕不拉动；
    且 layout.build 不再二次叠加缓冲。"""
    cfg = config.Config()
    prof = next(p for p in cfg.render.profiles if p.name == "bilingual")
    cues = [
        {"id": "q1", "start": 10.0, "end": 12.0, "type": "dialogue", "sources": ["a1"],
         "orig": {"lang": "ja", "text": "おはよう"}, "tr": {"zh-Hans": {"text": "早上好"}}},
        {"id": "q2", "start": 12.15, "end": 14.0, "type": "dialogue", "sources": ["a2"],
         "orig": {"lang": "ja", "text": "こんにちは"}, "tr": {"zh-Hans": {"text": "你好"}}},
        {"id": "q3", "start": 20.0, "end": 22.0, "type": "dialogue", "sources": ["a3"], "onscreen": True,
         "orig": {"lang": "ja", "text": "画面字幕"}, "tr": {"zh-Hans": {"text": "画面字幕"}}},
        {"id": "q4", "start": 30.0, "end": 32.0, "type": "dialogue", "sources": ["c1"],
         "orig": {"lang": "ja", "text": "广播字幕"}, "tr": {"zh-Hans": {"text": "广播字幕"}}},
    ]
    layout.apply_reading_buffer(cues)
    # q1 开头空档充裕 -> 提前 0.08s；与 q2 间距仅 0.15s -> 保留 >=0.05s 间隙不重叠
    assert cues[0]["start"] == 9.92
    assert cues[1]["start"] - cues[0]["end"] >= 0.049
    # q2 后面空档充裕 -> 延后 0.35s
    assert cues[1]["end"] == 14.35
    # q3 是 onscreen -> 不拉动；q4 是广播字幕 c1 -> 不拉动
    assert cues[2]["start"] == 20.0 and cues[2]["end"] == 22.0
    assert cues[3]["start"] == 30.0 and cues[3]["end"] == 32.0
    # 经过 layout.build 导出不再二次拉动（审校页手动修改完全保真）
    items = layout.build(cues, prof, cfg, "ja")
    assert items[0]["start"] == 9.92 and items[1]["end"] == 14.35


def test_visual_width_and_sentence_punct_wrapping():
    """视觉宽度 + 句末标点优先级折行：
    1) 英日混排视觉宽度未超限时不再因半角字符数虚高而硬换行；
    2) 真超限时优先断在句末标点（asking. / draw.）后，绝不把短英文词组劈成 was / asking.。"""
    from nyasub import lang

    ja = lang.get("ja")
    # 视觉宽 ~21.2 <= 30：保持一行不强折
    s1 = "♪ This heart was asking. いつか還るまで"
    assert ja.wrap(s1, 30) == [s1]
    # 窄行宽（20）必须折行时：断在 asking. 后，不把 This heart was asking. 劈开
    assert ja.wrap(s1, 20) == ["♪ This heart was asking.", "いつか還るまで"]
    # 超长英文句：断在 draw. 后，不断成 "... draw. It / believes? ..."
    s2 = "♪ Shadow which GOD draw. It believes? It does not believe?"
    assert ja.wrap(s2, 30) == ["♪ Shadow which GOD draw.", "It believes? It does not believe?"]


def test_two_pass_anomaly_refinement_preserves_normal_and_fixes_stretched():
    """两遍式异常隔离对齐：
    1) 正常句子完全不进入第二遍（0 毫秒改动）；
    2) 单句因尾音误吸 6 秒后杂音而被拉长到 8s 并把后句顶晚时，第二遍局部加句内空白惩罚把前句拉回真实位置、释放后句空间。"""
    T, V = 650, 12  # 13.0s @ 0.02s/frame
    lp = np.full((T, V), -6.0, dtype=np.float32)
    lp[:, 0] = -0.05  # blank 默认高概率

    # 句 0（锚点）：tokens [1,2,3,4] 在 frames 20..40 (0.4s..0.8s)
    for k, tok in enumerate([1, 2, 3, 4]):
        lp[20 + k * 5: 23 + k * 5, tok] = -0.1
    # 句 1（异常句）：tokens [5,6,7,8,9,10] 真身在 frames 60..115 (1.2s..2.3s)，
    # 但尾部的 [8,9,10] 在 frames 420..450 (8.4s..9.0s) 出现更强的伪峰（模拟多人重叠杂音），第一遍会把句 1 拉长到 7.8s
    for k, tok in enumerate([5, 6, 7]):
        lp[60 + k * 8: 64 + k * 8, tok] = -0.1
    for k, tok in enumerate([8, 9, 10]):
        lp[90 + k * 8: 94 + k * 8, tok] = -2.2   # 真实尾音（被重叠声压弱）
        lp[420 + k * 8: 424 + k * 8, tok] = -0.05  # 6.6 秒后的伪峰（更强，诱发第一遍拉长）
    # 句 2（被顶飞的后句）：tokens [1,2,3,4] 真身在 frames 150..180 (3.0s..3.6s)，在 frames 470..490 也有相似杂音
    for k, tok in enumerate([1, 2, 3, 4]):
        lp[150 + k * 7: 154 + k * 7, tok] = -0.8
        lp[470 + k * 5: 474 + k * 5, tok] = -0.9
    # 句 3（后锚点）：tokens [5,6,7,8] 在 frames 580..610 (11.6s..12.2s，与句 2 间隔 > 1.5s)
    for k, tok in enumerate([5, 6, 7, 8]):
        lp[580 + k * 7: 584 + k * 7, tok] = -0.1

    flat = [1, 2, 3, 4, 5, 6, 7, 8, 9, 10, 1, 2, 3, 4, 5, 6, 7, 8]
    ranges = [(0, 0, 4), (1, 4, 10), (2, 10, 14), (3, 14, 18)]
    spans = forced_align.ctc_viterbi_align(lp, flat, blank=0)
    p2, fixed = forced_align._refine_anomalous_runs(lp, 0, T, flat, ranges, spans, 0, 0.02, intra_blank_penalty=0.03)
    assert fixed == 1
    # 锚点 0 和 3 完全未改动
    assert p2[0] == forced_align._trim_outlier_spans(spans[0:4], 0.02)
    assert p2[3] == forced_align._trim_outlier_spans(spans[14:18], 0.02)
    # 句 1 收回到真实位置（结束 < 3.0s），不再拉到 9.0s；句 2 回到真实位置（3.0s..3.6s）
    assert p2[1][-1][1] * 0.02 < 3.0
    assert 2.8 <= p2[2][0][0] * 0.02 <= 3.3 and p2[2][-1][1] * 0.02 <= 4.0


def test_silence_gate_prevents_teleport_into_non_vocal_noise():
    """无人声静音门控：当纯底噪/打铁段（-50dB）出现伪音素峰、而真实人声（-20dB）在 8 秒后时，
    静音门控只惩罚远离人声的静音帧的非 blank 发射，把对齐稳稳锁回真实人声段且不影响有声帧。"""
    T, V = 500, 10  # 10.0s @ 0.02s/frame
    lp = np.full((T, V), -6.0, dtype=np.float32)
    lp[:, 0] = -0.05
    # 伪峰落在 1.0s..1.4s（frames 50..70，无人声 -52dB），略强于 8.0s..8.4s 的真实人声（frames 400..420，-20dB）
    for k, tok in enumerate([1, 2, 3, 4]):
        lp[50 + k * 4: 53 + k * 4, tok] = -0.1
        lp[400 + k * 4: 403 + k * 4, tok] = -0.5

    db = [-52.0] * 200  # 10.0s @ 50ms/hop
    for f in range(156, 174):  # 7.8s..8.7s 有真实人声
        db[f] = -20.0
    w = _FakeWav(db, floor=-58.0)

    # 无门控会被吸到 1.0s 伪峰
    sp_raw = forced_align.ctc_viterbi_align(lp, [1, 2, 3, 4], blank=0)
    assert sp_raw[0][0] < 100

    # 加静音门控后锁到 8.0s 真实人声，且有声帧 log_probs 零改动
    gated = forced_align._apply_silence_gate(lp, w, actual_start=0.0, frame_dur=0.02, blank_id=0)
    assert np.array_equal(gated[400:420], lp[400:420])
    sp_gated = forced_align.ctc_viterbi_align(gated, [1, 2, 3, 4], blank=0)
    assert 398 <= sp_gated[0][0] <= 405

    # 异常压扁检测：10 个音素被压进 0.16s（< 0.025s/音素）应触发，正常 1.0s 不触发
    assert forced_align._is_crushed_seg([(i, i + 1, -2.0) for i in range(10)], frame_dur=0.02)
    assert not forced_align._is_crushed_seg([(i * 5, i * 5 + 3, -1.0) for i in range(10)], frame_dur=0.02)

    # 低置信拒收兜底：高置信大跳保留；低置信掉进静音 / 低置信跨 20s 乱跳 / 低置信压扁拒收
    good_spans = [(i * 5, i * 5 + 3, -0.5) for i in range(10)]
    bad_spans = [(i * 5, i * 5 + 3, -5.0) for i in range(10)]
    assert not forced_align._is_bad_alignment(good_spans, 1.0, 2.0, 40.0, 42.0, 0.02, w=w)  # 高置信不误拒
    assert forced_align._is_bad_alignment(bad_spans, 1.0, 2.0, 1.0, 2.0, 0.02, w=w)         # 低置信落入纯静音区
    assert forced_align._is_bad_alignment(bad_spans, 8.0, 8.6, 40.0, 42.0, 0.02, w=w)       # 低置信跨 >20s 大跳
    assert not forced_align._is_bad_alignment(bad_spans, 8.0, 8.6, 8.0, 8.6, 0.02, w=w)     # 在真实人声区附近不误拒


def test_repair_unaligned_segments_snaps_to_vocal_island_and_marks_silent_hallucination():
    """回退成 segment 的段落：
    1) 落在死静音里但前后已对齐邻居空档有清晰人声岛 → 吸附到人声岛；
    2) 与已对齐邻居顺序倒挂 → 拉回合法空档内的人声岛；
    3) 整个空档全死静音（纯静音幻觉） → 标记 no_speech/logprob 供融合层过滤。"""
    # 30.0s @ 50ms/hop = 600 帧
    db = [-65.0] * 600
    # 1.0..2.5s (a1), 6.0..7.2s (唯一人声岛, a2 真身), 11.0..12.5s (a3), 16.0..17.5s (a4 倒挂真身), 19.0..20.5s (a5), 27.0..28.5s (a7)
    for a, b in [(20, 50), (120, 144), (220, 250), (320, 350), (380, 410), (540, 570)]:
        for f in range(a, b):
            db[f] = -22.0
    w = _FakeWav(db, floor=-65.0)
    segs = [
        {"id": "a1", "start": 1.0, "end": 2.5, "text": "前句", "timing": "aligned"},
        {"id": "a2", "start": 3.5, "end": 5.0, "text": "いただきます。", "timing": "segment"},       # 停在死静音，真身在 6.0..7.2
        {"id": "a3", "start": 11.0, "end": 12.5, "text": "中句", "timing": "aligned"},
        {"id": "a4", "start": 8.0, "end": 9.5, "text": "倒挂句测试一下", "timing": "segment"},     # 倒挂到 a3 之前，真身在 16.0..17.5
        {"id": "a5", "start": 19.0, "end": 20.5, "text": "后句", "timing": "aligned"},
        {"id": "a6", "start": 22.0, "end": 24.0, "text": "静音幻觉句", "timing": "segment"},        # 空档 20.5..27.0 完全无人声
        {"id": "a7", "start": 27.0, "end": 28.5, "text": "尾句", "timing": "aligned"},
    ]
    out = forced_align._repair_unaligned_segments(segs, w)
    assert 5.9 <= out[1]["start"] <= 6.1 and 7.1 <= out[1]["end"] <= 7.3
    assert 15.9 <= out[3]["start"] <= 16.1 and 17.4 <= out[3]["end"] <= 17.6
    assert out[5].get("no_speech", 0) > 0.6 and out[5].get("logprob", 0) < -1.0
