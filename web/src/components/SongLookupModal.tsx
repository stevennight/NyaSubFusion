// 统一搜歌与歌词结构化组件（作品歌曲库 / AI 联网建档 / 审校页对齐歌曲 三处共用）
// 交互严格遵守：LRCLIB 阶梯 -> 模型标准名回查 -> 全文模糊搜索（强制列候选让用户选 + 支持二次改词搜，禁止盲用）-> 显式进入阶段 4（联网查词 / 粘贴 AI 结构化）
import { useEffect, useState } from "react";
import { api, isCancelledError } from "../api";
import { useStore } from "../store";
import type { Provider, SongCandidate, SongItem, SongLine, SongLookupResult } from "../types";
import { Modal } from "./Modal";

const STAGE_TEXT: Record<SongLookupResult["stage"], string> = {
  lrclib_exact: "阶段 1：LRCLIB 精确命中",
  lrclib_canonical: "阶段 2：模型还原标准名后回查 LRCLIB 命中",
  lrclib_fulltext: "阶段 3：LRCLIB 全文模糊检索（请人工核对后选用）",
  empty: "LRCLIB 未命中候选（可修改关键词重搜，或进入下一方案）",
};

function fmtDur(sec: number): string {
  if (!sec || sec <= 0) return "";
  const m = Math.floor(sec / 60);
  const s = Math.round(sec % 60);
  return `${m}:${String(s).padStart(2, "0")}`;
}

function linesToEditText(lines: SongLine[], tgtCode = "zh-Hans"): string {
  return lines.map((ln) => {
    const tr = (ln.tr?.[tgtCode] ?? "").trim();
    return tr ? `${ln.orig} || ${tr}` : ln.orig;
  }).join("\n");
}

function editTextToLines(text: string, prevLines: SongLine[], tgtCode = "zh-Hans"): SongLine[] {
  const timeByOrig = new Map<string, number>();
  for (const ln of prevLines) {
    if (ln.t !== undefined && ln.orig.trim()) timeByOrig.set(ln.orig.trim(), ln.t);
  }
  return text.split(/\r?\n/).map((raw) => raw.trim()).filter(Boolean).map((raw) => {
    const idx = raw.indexOf("||");
    const orig = (idx >= 0 ? raw.slice(0, idx) : raw).trim();
    const trTxt = (idx >= 0 ? raw.slice(idx + 2) : "").trim();
    const row: SongLine = { orig, tr: trTxt ? { [tgtCode]: trTxt } : {} };
    const t = timeByOrig.get(orig);
    if (t !== undefined) row.t = t;
    return row;
  });
}

export interface SongLookupPanelProps {
  seriesName?: string;
  initialTitle?: string;
  initialArtist?: string;
  initialRole?: string;
  initialLookup?: SongLookupResult | null;
  initialDraft?: SongItem | null;
  autoSearch?: boolean;
  confirmLabel?: string;
  busyConfirm?: boolean;
  onConfirm: (song: SongItem) => void | Promise<void>;
  onCancel?: () => void;
}

export function SongLookupPanel({
  seriesName = "",
  initialTitle = "",
  initialArtist = "",
  initialRole = "OP",
  initialLookup = null,
  initialDraft = null,
  autoSearch = false,
  confirmLabel = "保存到作品歌曲库",
  busyConfirm = false,
  onConfirm,
  onCancel,
}: SongLookupPanelProps) {
  const s = useStore();
  const [title, setTitle] = useState(initialTitle);
  const [artist, setArtist] = useState(initialArtist);
  const [role, setRole] = useState(initialRole || "OP");
  const [providers, setProviders] = useState<Provider[]>([]);
  const [provider, setProvider] = useState("");

  const [busy, setBusy] = useState(false);
  const [lookup, setLookup] = useState<SongLookupResult | null>(initialLookup);
  const [customQuery, setCustomQuery] = useState("");
  const [showStage4, setShowStage4] = useState(false);
  const [pasteText, setPasteText] = useState("");
  const [useAiStructure, setUseAiStructure] = useState(true);

  const [draft, setDraft] = useState<SongItem | null>(initialDraft);
  const [draftText, setDraftText] = useState(initialDraft ? linesToEditText(initialDraft.lines) : "");

  useEffect(() => {
    api.settings().then((st) => setProviders((st.user_config?.llm?.providers as Provider[]) ?? [])).catch(() => {});
  }, []);

  useEffect(() => {
    if (initialLookup) {
      setLookup(initialLookup);
      setCustomQuery(initialLookup.canonical?.title || initialTitle);
    }
  }, [initialLookup, initialTitle]);

  useEffect(() => {
    if (initialDraft) {
      setDraft(initialDraft);
      setDraftText(linesToEditText(initialDraft.lines));
    }
  }, [initialDraft]);

  const runLookup = async (overrideQuery?: string) => {
    const q = (overrideQuery ?? "").trim();
    if (!q && !title.trim()) return;
    setBusy(true);
    setDraft(null);
    try {
      const res = await s.runOp(
        `查找歌词：${q || title.trim()}`,
        (op) => api.lookupSongs(
          q
            ? { custom_query: q, series: seriesName, provider: provider || undefined }
            : { title: title.trim(), artist: artist.trim(), series: seriesName, provider: provider || undefined },
          op,
        ),
        { detail: "检索歌词库与候选…" },
      );
      setLookup(res);
      setCustomQuery(q || res.canonical?.title || `${title.trim()} ${artist.trim()}`.trim());
      if (!res.candidates.length) {
        setShowStage4(true);
      }
    } catch (e) {
      if (!isCancelledError(e)) s.setError((e as Error).message);
    } finally {
      setBusy(false);
    }
  };

  useEffect(() => {
    if (autoSearch && initialTitle.trim() && !initialLookup && !initialDraft) {
      void runLookup();
    }
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, []);

  const pickCandidate = (cand: SongCandidate) => {
    const item: SongItem = {
      title: cand.title || title.trim(),
      artist: cand.artist || artist.trim(),
      role,
      source: cand.source || "lrclib",
      lines: cand.lines,
    };
    setTitle(item.title);
    setArtist(item.artist || "");
    setDraft(item);
    setDraftText(linesToEditText(item.lines));
    setShowStage4(false);
  };

  const runOnlineFallback = async () => {
    const t = (lookup?.canonical?.title || title).trim();
    const a = (lookup?.canonical?.artist || artist).trim();
    if (!t) return;
    setBusy(true);
    try {
      const res = await s.runOp(
        `联网查歌词：《${t}》`,
        (op) => api.fallbackSong({
          mode: "online", title: t, artist: a, series: seriesName, provider: provider || undefined,
        }, op),
        { detail: "请求接口联网检索官方歌词…" },
      );
      const item: SongItem = { ...res.song, role };
      setTitle(item.title);
      setArtist(item.artist || "");
      setDraft(item);
      setDraftText(linesToEditText(item.lines));
      setShowStage4(false);
      s.toast(`已通过联网查到《${item.title}》（${item.lines.length} 句），请预览确认`);
    } catch (e) {
      if (!isCancelledError(e)) s.setError((e as Error).message);
    } finally {
      setBusy(false);
    }
  };

  const runStructureFallback = async () => {
    if (!pasteText.trim()) return;
    setBusy(true);
    try {
      const res = await s.runOp(
        "结构化歌词文本",
        (op) => api.fallbackSong({
          mode: "structure",
          title: title.trim(),
          artist: artist.trim(),
          series: seriesName,
          provider: provider || undefined,
          raw_text: pasteText,
          use_llm: useAiStructure,
        }, op),
        { detail: useAiStructure ? "请大模型整理歌词与译文…" : "解析粘贴文本…" },
      );
      const item: SongItem = { ...res.song, title: res.song.title || title.trim(), artist: res.song.artist || artist.trim(), role };
      if (item.title) setTitle(item.title);
      if (item.artist) setArtist(item.artist);
      setDraft(item);
      setDraftText(linesToEditText(item.lines));
      setShowStage4(false);
      s.toast(`已结构化 ${item.lines.length} 句歌词，请预览确认`);
    } catch (e) {
      if (!isCancelledError(e)) s.setError((e as Error).message);
    } finally {
      setBusy(false);
    }
  };

  const handleConfirm = async () => {
    if (!draft) return;
    const t = title.trim() || draft.title.trim();
    const lines = editTextToLines(draftText, draft.lines);
    if (!t || !lines.length) {
      s.setError("请填写歌名并确保至少有一句歌词");
      return;
    }
    await onConfirm({
      ...draft,
      title: t,
      artist: artist.trim(),
      role,
      lines,
    });
  };

  return (
    <div className="col" style={{ gap: 10 }}>
      {/* 第一步：输入歌名 + 歌手发起查找 */}
      <div className="row wrap" style={{ gap: 8 }}>
        <input className="inp" style={{ flex: 2, minWidth: 160 }} placeholder="歌名（支持原名 / 中文译名 / 罗马音）"
               value={title} onChange={(e) => setTitle(e.target.value)}
               onKeyDown={(e) => { if (e.key === "Enter" && title.trim() && !busy) void runLookup(); }} />
        <input className="inp" style={{ flex: 1, minWidth: 120 }} placeholder="歌手（可选）"
               value={artist} onChange={(e) => setArtist(e.target.value)}
               onKeyDown={(e) => { if (e.key === "Enter" && title.trim() && !busy) void runLookup(); }} />
        <select className="inp" style={{ width: 104 }} value={role} onChange={(e) => setRole(e.target.value)}>
          <option value="OP">OP</option>
          <option value="ED">ED</option>
          <option value="insert">插曲/童谣</option>
        </select>
        <select className="inp" style={{ maxWidth: 170 }} value={provider} onChange={(e) => setProvider(e.target.value)} title="标准名还原 / 联网查词 / AI 结构化所用接口">
          <option value="">跟随整理接口</option>
          {providers.map((p) => (
            <option key={p.name} value={p.name}>{p.name}{p.kind === "agy" ? " [agy]" : p.kind === "codex" ? " [codex]" : ""}</option>
          ))}
        </select>
        <button className="btn pri" disabled={busy || !title.trim()} onClick={() => void runLookup()}>
          {busy ? "查找中…" : "自动查找歌词"}
        </button>
        <button className="btn" disabled={busy} onClick={() => setShowStage4((v) => !v)}>
          {showStage4 ? "收起兜底方案" : "粘贴歌词 / 兜底…"}
        </button>
      </div>

      {/* 阶段 1~3 结果：强制列出候选供用户选 + 提供二次搜索框，禁止自动盲用 */}
      {lookup && !draft && (
        <div style={{ border: "1px solid var(--bd)", borderRadius: 8, padding: 10, background: "var(--bg2)" }}>
          <div className="row wrap" style={{ gap: 6, marginBottom: 8 }}>
            <span className={`chip ${lookup.candidates.length ? "acc" : "warn"}`}>{STAGE_TEXT[lookup.stage]}</span>
            {lookup.canonical?.title && (
              <span className="hint">
                标准名还原：《{lookup.canonical.title}》{lookup.canonical.artist ? ` - ${lookup.canonical.artist}` : ""}（{lookup.canonical.source}）
              </span>
            )}
          </div>

          {lookup.candidates.length > 0 && (
            <div className="col" style={{ gap: 6, maxHeight: 280, overflow: "auto", marginBottom: 10 }}>
              {lookup.candidates.map((cand, idx) => (
                <div key={`${cand.title}-${cand.artist}-${idx}`}
                     style={{ border: "1px solid var(--bd)", borderRadius: 6, padding: "8px 10px", background: "var(--bg1)" }}>
                  <div className="row wrap" style={{ gap: 6 }}>
                    <b>{cand.title}</b>
                    <span className="dim">{cand.artist || "未知歌手"}</span>
                    {cand.album && <span className="hint">· {cand.album}</span>}
                    {cand.duration > 0 && <span className="chip mini">{fmtDur(cand.duration)}</span>}
                    {cand.has_lrc && <span className="chip ok mini" title="自带精确 LRC 时间戳，可用于时间轴校准">LRC 时间轴</span>}
                    <span className="chip mini">{cand.line_count} 句</span>
                    <span className="sp" />
                    <button className="btn sm pri" onClick={() => pickCandidate(cand)}>选用此版本</button>
                  </div>
                  {cand.preview?.length > 0 && (
                    <div className="hint" style={{ marginTop: 4, whiteSpace: "pre-line", lineHeight: 1.4 }}>
                      {cand.preview.join(" / ")}
                    </div>
                  )}
                </div>
              ))}
            </div>
          )}

          {/* 二次自定义搜索框（修改关键词重新全文搜索 LRCLIB）+ 显式进入阶段 4 */}
          <div className="row wrap" style={{ gap: 6, paddingTop: 8, borderTop: "1px solid var(--bd)" }}>
            <input className="inp" style={{ flex: 1, minWidth: 200 }}
                   placeholder="没找到对的？输入更准确的关键词（如日文原名、英文名或歌手）重搜 LRCLIB…"
                   value={customQuery} onChange={(e) => setCustomQuery(e.target.value)}
                   onKeyDown={(e) => { if (e.key === "Enter" && customQuery.trim() && !busy) void runLookup(customQuery); }} />
            <button className="btn sm" disabled={busy || !customQuery.trim()} onClick={() => void runLookup(customQuery)}>
              重新全文搜索
            </button>
            <button className="btn sm" disabled={busy} onClick={() => setShowStage4(true)}>
              都不是，进入下一方案 →
            </button>
          </div>
        </div>
      )}

      {/* 阶段 4：终极兜底（由用户显式触发：联网查官方歌词 / 粘贴任意文本 AI 结构化） */}
      {showStage4 && !draft && (
        <div style={{ border: "1px solid var(--bd)", borderRadius: 8, padding: 10, background: "var(--bg2)" }}>
          <div className="row wrap" style={{ gap: 8, marginBottom: 8 }}>
            <b>下一方案（兜底）</b>
            <span className="hint">当 LRCLIB 未收录冷门曲/新曲时，可联网查官方歌词，或直接粘贴网抄歌词由 AI 结构化</span>
            <span className="sp" />
            <button className="btn sm pri" disabled={busy || !title.trim()} onClick={() => void runOnlineFallback()}>
              {busy ? "查询中…" : "🌐 联网查官方歌词"}
            </button>
          </div>
          <textarea className="inp" rows={5} style={{ width: "100%", fontFamily: "inherit" }}
                    placeholder={"直接粘贴任意格式的歌词（纯原文、中日双语交替、LRC 时间轴、或「原文 || 译文」均可）"}
                    value={pasteText} onChange={(e) => setPasteText(e.target.value)} />
          <div className="row wrap" style={{ gap: 8, marginTop: 6 }}>
            <label className="row" style={{ gap: 5, cursor: "pointer" }}>
              <input type="checkbox" checked={useAiStructure} onChange={(e) => setUseAiStructure(e.target.checked)} />
              <span className="hint">用 AI 自动清洗作词/作曲杂项并配对双语译文（取消则本地按行解析）</span>
            </label>
            <span className="sp" />
            <button className="btn sm pri" disabled={busy || !pasteText.trim()} onClick={() => void runStructureFallback()}>
              {busy ? "结构化中…" : "✨ 结构化为草稿"}
            </button>
          </div>
        </div>
      )}

      {/* 草稿预览与微调（译文完全非必填：留空即可，首次翻译该歌时会自动沉淀译文回库） */}
      {draft && (
        <div style={{ border: "1px solid var(--acc)", borderRadius: 8, padding: 10, background: "var(--bg2)" }}>
          <div className="row wrap" style={{ gap: 6, marginBottom: 6 }}>
            <b>预览与微调草稿</b>
            <span className="chip mini">{draft.source || "manual"}</span>
            {draft.lines.some((ln) => ln.t !== undefined) && <span className="chip ok mini">保留 LRC 时间轴</span>}
            <span className="hint">译文完全非必填（留空将在首次翻译时自动沉淀并跨集锁定）；如需手动锁定可写成「原文 || 中文译文」</span>
            <span className="sp" />
            <button className="btn sm ghost" disabled={busyConfirm} onClick={() => setDraft(null)}>← 返回重选</button>
          </div>
          <textarea className="inp" rows={8} style={{ width: "100%", fontFamily: "inherit" }}
                    value={draftText} onChange={(e) => setDraftText(e.target.value)} />
          <div className="row" style={{ marginTop: 8, gap: 8 }}>
            <span className="dim">共 {draftText.split(/\r?\n/).filter((x) => x.trim()).length} 句</span>
            <span className="sp" />
            {onCancel && <button className="btn ghost" disabled={busyConfirm} onClick={onCancel}>取消</button>}
            <button className="btn pri" disabled={busyConfirm || !title.trim() || !draftText.trim()} onClick={() => void handleConfirm()}>
              {busyConfirm ? "处理中…" : confirmLabel}
            </button>
          </div>
        </div>
      )}
    </div>
  );
}

export function SongLookupModal(props: SongLookupPanelProps & { heading?: string; onClose: () => void }) {
  const { heading = "查找并录入歌曲", onClose, ...rest } = props;
  return (
    <Modal onClose={onClose} width={820}>
      <div className="row" style={{ marginBottom: 10 }}>
        <h3 style={{ margin: 0 }}>{heading}</h3>
        <span className="sp" />
        <button type="button" className="modal-x" title="关闭（Esc）" onClick={onClose}>✕</button>
      </div>
      <SongLookupPanel {...rest} onCancel={onClose} />
    </Modal>
  );
}
