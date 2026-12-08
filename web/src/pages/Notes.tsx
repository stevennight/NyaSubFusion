// 资料：给大模型和注音用的背景资料——节目说明、本集概要、术语表、读音词典。改了自动保存。
import { useEffect, useState } from "react";
import { api, isCancelledError } from "../api";
import { Modal } from "../components/Modal";
import { SongLookupModal } from "../components/SongLookupModal";
import { SaveChip, useDoc, useDraft, useRemote, type SaveState } from "../doc";
import { useStore } from "../store";
import type { Cfg, Glossary, Provider, Reading, Term } from "../types";
import { langName, setIn } from "../util";

const TYPES = ["地名", "人名", "团体", "场所", "物品", "方言", "其他"];
type Scope = "all" | "series" | "episode";
/** 人工给的术语（手动加的、导入的）：大模型听音频识别时也参考它们的写法；自动整理的（可能带着识别错字）不参考 */
const userTerm = (t: Term) => t.from === "manual" || t.from === "import";
/** 人工确认过的：手动加的、导入的，加上自动整理后人改过的（重新翻译时不会被新整理的换掉） */
const keptTerm = (t: Term) => userTerm(t) || !!t.edited;

/** 节目说明写什么（各集、作品共用的说明） */
const CONTEXT_HINT = "写节目类型、故事背景、简介、说话的特点；也写会影响称呼的设定（谁小时候被当成女孩养大、谁管谁叫什么），"
  + "语音听不清时多模态大模型照这个写对称呼，翻译时也会参考。"
  + "人名、地名这类名单放进旁边的术语表（可以导入），不用写在这里。";

export const TERMS_FORMAT = "一行一条：原文 | 读音 | 译法 | 类型 | 备注（用 | 或 Tab 分开，后面几项可以空着；# 开头的行不读）";

/** 导入的文字 → 术语。类型不认识的算“其他” */
export function parseTerms(text: string): Term[] {
  const out: Term[] = [];
  for (const raw of text.split(/\r?\n/)) {
    const line = raw.trim();
    if (!line || line.startsWith("#")) continue;
    const [src, reading, tr, type, note] = line.split(line.includes("\t") ? "\t" : "|").map((x) => x.trim());
    if (!src) continue;
    out.push({ src, ...(reading ? { reading } : {}), ...(tr ? { tr } : {}), type: TYPES.includes(type ?? "") ? type : "其他",
               ...(note ? { note } : {}), from: "import" });
  }
  return [...new Map(out.map((t) => [t.src, t] as const)).values()];  // 同一个原文写了两遍：用后面那条
}

export function formatTerms(terms: Term[]): string {
  return ["# " + TERMS_FORMAT, ...terms.map((t) => [t.src, t.reading ?? "", t.tr ?? "", t.type ?? "其他", t.note ?? ""].join(" | ").replace(/( \| )+$/, ""))].join("\n");
}

/** 导入：同一个原文已经有的，用导入的覆盖（空着的项保留原来的）；clearAuto：先删掉自动整理的 */
export function importTerms(cur: Term[], add: Term[], clearAuto: boolean): Term[] {
  const base = clearAuto ? cur.filter(keptTerm) : [...cur];
  const idx = new Map(base.map((t, i) => [t.src, i] as const));
  const fresh: Term[] = [];
  for (const t of add) {
    const i = idx.get(t.src);
    if (i === undefined) { idx.set(t.src, -1); fresh.push(t); continue; }
    if (i >= 0) base[i] = { ...base[i], ...Object.fromEntries(Object.entries(t).filter(([, v]) => v)) };
  }
  return [...fresh, ...base];
}

function ImportTerms({ terms, onImport, onClose }: { terms: Term[]; onImport: (t: Term[], clearAuto: boolean) => void; onClose: () => void }) {
  const [text, setText] = useState("");
  const [clearAuto, setClearAuto] = useState(false);
  const parsed = parseTerms(text);
  const known = new Set(terms.map((t) => t.src));
  const auto = terms.filter((t) => !keptTerm(t)).length;
  return (
    <Modal onClose={onClose} width={720}>
      <h3 style={{ marginTop: 0 }}>导入术语</h3>
      <div className="hint" style={{ marginBottom: 6 }}>{TERMS_FORMAT}。比如：<span className="ja">山田太郎 | やまだ たろう | 山田太郎 | 人名 | 主人公的哥哥，说话爱用自己的名字自称</span></div>
      <textarea className="inp ja" rows={14} style={{ width: "100%" }} placeholder="把名单粘贴到这里" value={text} onChange={(e) => setText(e.target.value)} />
      <label className="row" style={{ marginTop: 8 }}><input type="checkbox" checked={clearAuto} onChange={(e) => setClearAuto(e.target.checked)} />
        先删掉自动整理的术语（{auto} 条，只留手动加的、导入的、改过的）</label>
      <div className="hint">导入的和手动加的术语：翻译时统一译名，备注（是谁、和谁什么关系、说话习惯）也给翻译参考；选“多模态大模型”识别语音时照这里的写法写人名（只用原文和读音）。自动整理的只用来统一译名。备注写人物本身的情况，不要写某一集的台词。</div>
      <div className="row" style={{ marginTop: 10 }}>
        <span className="dim">读到 {parsed.length} 条（新增 {parsed.filter((t) => !known.has(t.src)).length}，覆盖 {parsed.filter((t) => known.has(t.src)).length}）</span>
        <span className="sp" />
        <button className="btn" onClick={onClose}>取消</button>
        <button className="btn pri" disabled={!parsed.length} onClick={() => { onImport(parsed, clearAuto); onClose(); }}>导入</button>
      </div>
    </Modal>
  );
}

function ExportTerms({ terms, onClose }: { terms: Term[]; onClose: () => void }) {
  const text = formatTerms(terms);
  return (
    <Modal onClose={onClose} width={720}>
      <h3 style={{ marginTop: 0 }}>导出术语</h3>
      <textarea className="inp ja" rows={16} style={{ width: "100%" }} readOnly value={text} onFocus={(e) => e.target.select()} />
      <div className="row" style={{ marginTop: 10 }}>
        <span className="hint">格式和导入一样：可以复制出去改好再导入回来。</span><span className="sp" />
        <button className="btn" onClick={() => navigator.clipboard?.writeText(text)}>复制</button>
        <button className="btn pri" onClick={onClose}>关闭</button>
      </div>
    </Modal>
  );
}

type Remote<T> = { v: T | null; update: (f: (cur: T) => T) => void; state: SaveState };

/** 一集的资料 */
export function NotesPage() {
  const s = useStore();
  const doc = useDoc();
  const pid = s.pid;
  const seriesName = String(s.config?.effective?.project?.series ?? "");
  const seriesRaw = useRemote<Cfg>(
    () => (seriesName ? api.seriesDoc(seriesName).then((d) => d.raw) : Promise.resolve({})),
    async (r) => {
      if (!seriesName) return;
      await api.putSeries(seriesName, r);
      await s.reload();
    },
    [seriesName],
    s.setError,
  );
  const ctx = useDraft(doc, (d) => String(d.effective.project?.context ?? d.raw.project?.context ?? ""), (raw, v) => setIn(raw, "project.context", v));
  const syn = useDraft(doc, (d) => String(d.raw.project?.synopsis ?? d.effective.project?.synopsis ?? ""), (raw, v) => setIn(raw, "project.synopsis", v));
  const gl = useRemote<Glossary>(() => api.glossary(pid!), async (g) => { await api.putGlossary(pid!, g.terms); await s.reload(); }, [pid], s.setError);
  const rd = useRemote<Record<string, Reading[]>>(() => api.readings(pid!), (r) => api.putReadings(pid!, r), [pid], s.setError);
  if (!pid || ctx.v === null || syn.v === null || (seriesName && !seriesRaw.v)) return <div className="empty">加载中…</div>;
  const effectiveCtx = seriesName ? String(seriesRaw.v?.project?.context ?? ctx.v) : ctx.v;
  const setEffectiveCtx = (v: string) => {
    if (seriesName) seriesRaw.update((r) => setIn(r, "project.context", v));
    else ctx.update(() => v);
  };
  return <NotesView context={effectiveCtx} setContext={setEffectiveCtx} ctxState={seriesName ? seriesRaw.state : ctx.state}
                    synopsis={syn.v} setSynopsis={(v) => syn.update(() => v)} synopsisState={syn.state} gl={gl} rd={rd} episode
                    hint={(seriesName ? "属于作品时，节目说明与整部作品实时共享（改一次全季生效）；本集独有剧情请写在下方「本集简介」。" : "")
                      + CONTEXT_HINT + "改了下次运行会重新翻译（用多模态大模型识别语音时也会重新识别）。"} />;
}

/** 作品的资料：作品共用的节目说明（各集实时共享）、术语表和读音词典 */
export function SeriesNotes({ name }: { name: string }) {
  const s = useStore();
  const raw = useRemote<Cfg>(() => api.seriesDoc(name).then((d) => d.raw), (r) => api.putSeries(name, r), [name], s.setError);
  const gl = useRemote<Glossary>(() => api.seriesGlossary(name), (g) => api.putSeriesGlossary(name, g.terms), [name], s.setError);
  const rd = useRemote<Record<string, Reading[]>>(() => api.seriesReadings(name), (r) => api.putSeriesReadings(name, r), [name], s.setError);
  if (!raw.v) return <div className="empty">加载中…</div>;
  return <NotesView context={String(raw.v.project?.context ?? "")} setContext={(v) => raw.update((r) => setIn(r, "project.context", v))} ctxState={raw.state}
                    synopsis="" setSynopsis={() => undefined} synopsisState="saved"
                    gl={gl} rd={rd} episode={false} hint={"各集实时共享的节目说明：修改后这部作品的所有集立即生效。" + CONTEXT_HINT} />;
}

function ResearchBar({ episode, seriesName, pid, defaultQuery, onApply }: {
  episode: boolean; seriesName: string; pid: string | null; defaultQuery: string;
  onApply: (res: { context: string; terms: Term[] }, writeContext: boolean) => void;
}) {
  const s = useStore();
  const [open, setOpen] = useState(false);
  const [query, setQuery] = useState(defaultQuery);
  const [pasted, setPasted] = useState("");
  const [providers, setProviders] = useState<Provider[]>([]);
  const [provider, setProvider] = useState("");
  const [onlineFallback, setOnlineFallback] = useState(true);
  const [writeCtx, setWriteCtx] = useState(true);
  const [busy, setBusy] = useState(false);
  const [draft, setDraft] = useState<{ context: string; terms: Term[]; songs: { title: string; artist?: string; role?: string }[]; sources: string[] } | null>(null);
  const [songModal, setSongModal] = useState<{ title: string; artist?: string; role?: string } | null>(null);
  const [savedSongs, setSavedSongs] = useState<string[]>([]);
  const [savingSong, setSavingSong] = useState(false);

  useEffect(() => { setQuery(defaultQuery); }, [defaultQuery]);
  useEffect(() => {
    if (!open || providers.length) return;
    api.settings().then((st) => setProviders((st.user_config?.llm?.providers as Provider[]) ?? [])).catch(() => {});
  }, [open, providers.length]);

  const run = async (usePasted: boolean) => {
    setBusy(true);
    try {
      const body = { query, ...(usePasted ? { pasted_text: pasted } : {}), ...(provider ? { provider } : {}), online_fallback: onlineFallback };
      const label = usePasted ? "AI 整理粘贴资料" : `联网检索资料：${query}`;
      const res = await s.runOp(
        label,
        (op) => (episode && pid ? api.researchProject(pid, body, op) : api.researchSeries(seriesName, body, op)),
        { detail: usePasted ? "请求大模型整理人物卡与简介…" : "检索百科与官方资料…" },
      );
      setDraft(res);
      if (!res.context && !res.terms?.length) s.toast("未检索到资料，可尝试勾选联网补缺或粘贴文本由 AI 整理");
    } catch (e) { if (!isCancelledError(e)) s.setError((e as Error).message); }
    finally { setBusy(false); }
  };

  if (!open) {
    return (
      <div className="row" style={{ marginBottom: 10 }}>
        <button className="btn sm" onClick={() => setOpen(true)}>AI 联网查资料 / 粘贴文本建档…</button>
        <span className="hint">优先查 Bangumi / Wikipedia，查不到可走所选接口联网补缺或手工粘贴文本整理</span>
      </div>
    );
  }
  return (
    <div className="card" style={{ marginBottom: 12 }}>
      <div className="row" style={{ marginBottom: 8 }}>
        <b>{episode ? "单集" : "作品"} AI 联网建档 / 粘贴文本整理</b>
        <span className="sp" />
        <button className="btn sm" onClick={() => { setOpen(false); setDraft(null); }}>收起</button>
      </div>
      <div className="row wrap" style={{ gap: 8, marginBottom: 8 }}>
        <input className="inp" style={{ flex: 1, minWidth: 200 }} value={query} onChange={(e) => setQuery(e.target.value)} placeholder="作品名或单集标题" />
        <select className="inp" style={{ maxWidth: 210 }} value={provider} onChange={(e) => setProvider(e.target.value)} title="用于整理资料或联网补缺的接口">
          <option value="">跟随整理接口（默认）</option>
          {providers.map((p) => <option key={p.name} value={p.name}>{p.name}{p.kind === "agy" ? " [agy]" : p.kind === "codex" ? " [codex]" : ""}</option>)}
        </select>
        <button className="btn pri" disabled={busy || !query.trim()} onClick={() => run(false)}>{busy ? "检索中…" : "联网检索"}</button>
      </div>
      <label className="row" style={{ gap: 6, marginBottom: 8, cursor: "pointer" }}>
        <input type="checkbox" checked={onlineFallback} onChange={(e) => setOnlineFallback(e.target.checked)} />
        <span className="hint">第一层 API 没查全时，允许所选接口联网补缺（支持 agy / codex / OpenRouter :online）</span>
      </label>
      <textarea className="inp" rows={3} style={{ width: "100%", fontFamily: "inherit" }}
                placeholder="或直接粘贴百科 / 官网 / 角色介绍文本，点下方按钮由所选 AI 整理为结构化人物卡与简介"
                value={pasted} onChange={(e) => setPasted(e.target.value)} />
      <div className="row" style={{ marginTop: 6 }}>
        <span className="hint">所有结果先预览，确认后再写入</span>
        <span className="sp" />
        <button className="btn" disabled={busy || !pasted.trim()} onClick={() => run(true)}>{busy ? "整理中…" : "用粘贴文本 AI 整理"}</button>
      </div>
      {draft && (
        <div style={{ marginTop: 10, paddingTop: 10, borderTop: "1px solid var(--bd)" }}>
          <div className="hint" style={{ marginBottom: 4 }}>
            来源：{draft.sources.join("、") || "无"} · 术语 {draft.terms.length} 条
          </div>
          {draft.songs?.length > 0 && (
            <div className="row wrap" style={{ gap: 6, marginBottom: 6 }}>
              <span className="hint">识别到歌曲：</span>
              {draft.songs.map((sg, idx) => {
                const done = savedSongs.includes(sg.title);
                return (
                  <button key={`${sg.title}-${idx}`} className={`btn sm${done ? "" : " pri"}`}
                          disabled={!seriesName}
                          title={seriesName ? "打开统一搜歌弹窗，核对候选后一键加入作品歌曲库" : "需归属作品后才能加入歌曲库"}
                          onClick={() => setSongModal(sg)}>
                    {done ? `✓ 已入库《${sg.title}》` : `🎵 《${sg.title}》${sg.artist ? ` · ${sg.artist}` : ""} 搜词入库…`}
                  </button>
                );
              })}
            </div>
          )}
          {draft.context && <div className="muted" style={{ marginBottom: 6, whiteSpace: "pre-wrap" }}>{draft.context.slice(0, 400)}</div>}
          <div className="row wrap" style={{ gap: 10 }}>
            <label className="row" style={{ gap: 6, cursor: "pointer" }}>
              <input type="checkbox" checked={writeCtx} onChange={(e) => setWriteCtx(e.target.checked)} />
              <span>同时写入{episode ? "本集简介" : "节目说明"}</span>
            </label>
            <span className="sp" />
            <button className="btn pri sm" disabled={!draft.terms.length && !draft.context} onClick={() => { onApply(draft, writeCtx); setDraft(null); setOpen(false); }}>
              应用到资料
            </button>
          </div>
        </div>
      )}
      {songModal && seriesName && (
        <SongLookupModal
          heading={`搜词并加入作品「${seriesName}」歌曲库`}
          seriesName={seriesName}
          initialTitle={songModal.title}
          initialArtist={songModal.artist ?? ""}
          initialRole={songModal.role ?? "OP"}
          autoSearch
          confirmLabel="保存到作品歌曲库"
          busyConfirm={savingSong}
          onClose={() => setSongModal(null)}
          onConfirm={async (song) => {
            setSavingSong(true);
            try {
              const r = await api.upsertSeriesSong(seriesName, song);
              setSavedSongs((cur) => [...cur, songModal.title]);
              setSongModal(null);
              s.toast(`已将《${r.song.title}》（${r.song.lines.length} 句）加入作品歌曲库`);
            } catch (e) {
              s.setError((e as Error).message);
            } finally {
              setSavingSong(false);
            }
          }}
        />
      )}
    </div>
  );
}

function NotesView({ context, setContext, ctxState, synopsis, setSynopsis, synopsisState, gl, rd, episode, hint }: {
  context: string; setContext: (v: string) => void; ctxState: SaveState;
  synopsis: string; setSynopsis: (v: string) => void; synopsisState: SaveState;
  gl: Remote<Glossary>; rd: Remote<Record<string, Reading[]>>; episode: boolean; hint: string;
}) {
  const s = useStore();
  const [tab, setTab] = useState<"terms" | "readings">("terms");
  const [scope, setScope] = useState<Scope>("all");
  const [filter, setFilter] = useState("");
  const [dialog, setDialog] = useState<"" | "import" | "export">("");
  if (!gl.v || !rd.v) return <div className="empty">加载中…</div>;
  const g = gl.v;
  const series = g.series;
  // 范围：相对这一集（本集整理的 / 以前各集积累的）；不属于作品的项目，手动加的也算本集
  const mine = (t: Term) => t.from === g.episode || (!series && userTerm(t));
  // 来源：哪一集整理出来的（集名只取「」里的标题，全名在提示里）
  const origin = (t: Term) => (t.from === "manual" ? "手动" : t.from === "import" ? "导入" : t.from ? (t.from.match(/「([^」]+)」/)?.[1] ?? t.from) : "—");
  const originTip = (t: Term) => t.from === "manual" ? "手动加的" : t.from === "import" ? "导入的"
    : (t.from ? `${t.from} 这一集整理出来的` : "以前的，没有记录")
      + (t.edited ? "，你改过：重新翻译时不会被换掉，翻译照它来" : "；没改过的，这一集重新翻译时换成新整理的");
  const terms = g.terms.map((t, i) => [t, i] as const)
    .filter(([t]) => scope === "all" || (scope === "episode" ? mine(t) : !mine(t)))
    .filter(([t]) => !filter || [t.src, t.tr, t.reading].some((x) => x?.includes(filter)));
  // 改了自动整理的条目：记成“改过”，重新翻译时留着、照它翻
  const updTerm = (i: number, patch: Partial<Term>) => gl.update((x) => ({ ...x, terms: x.terms.map((t, k) =>
    (k === i ? { ...t, ...patch, ...(userTerm(t) ? {} : { edited: true }) } : t)) }));
  const readings = Object.entries(rd.v).flatMap(([sc, list]) => list.map((e, i) => ({ sc, i, e })))
    .filter(({ e }) => !filter || [e.src, e.reading].some((x) => x?.includes(filter)));
  const updReading = (sc: string, i: number, patch: Partial<Reading>) => rd.update((x) => ({ ...x, [sc]: x[sc].map((e, k) => (k === i ? { ...e, ...patch } : e)) }));
  const moveReading = (sc: string, i: number, to: string) => rd.update((x) => ({ ...x, [sc]: x[sc].filter((_, k) => k !== i), [to]: [...(x[to] ?? []), x[sc][i]] }));
  const annLangs = s.langs.filter((l) => l.annotations.length);
  const saving = [ctxState, synopsisState, gl.state, rd.state].find((x) => x !== "saved") ?? "saved";
  const translateStale = s.summary?.plan.find((p) => p.stage === "translate")?.status === "stale";
  return (
    <div className="page"><div className="wide">
      <div className="row" style={{ marginBottom: 12 }}>
        <span className="chip">{series ? `作品「${series}」：术语表、读音词典各集共用` : "不属于作品：术语表只在这一集里用"}</span>
        {episode && translateStale && <span className="chip warn">节目说明 / 本集简介 / 术语改了：下次运行会重新翻译</span>}
        <span className="sp" /><SaveChip state={saving} />
      </div>
      <ResearchBar
        episode={episode}
        seriesName={series}
        pid={s.pid}
        defaultQuery={episode ? (s.summary?.name ?? series) : series}
        onApply={(res, writeCtx) => {
          if (writeCtx && res.context) {
            if (episode) setSynopsis(res.context);
            else setContext(res.context);
          }
          if (res.terms?.length) {
            gl.update((x) => ({ ...x, terms: importTerms(x.terms, res.terms, false) }));
          }
          s.toast(`已应用资料（合入 ${res.terms?.length ?? 0} 条术语${writeCtx && res.context ? (episode ? " + 本集简介" : " + 节目说明") : ""}）`);
        }}
      />
      <div className="notes-grid">
        <div className="col">
          <div className="card">
            <h3>节目说明 <span className="dim" style={{ fontWeight: 400 }}>会告诉大模型</span></h3>
            <textarea className="inp" rows={5} placeholder="例如：北海道渔村纪录片，有大量老渔民方言采访" value={context} onChange={(e) => setContext(e.target.value)} />
            <div className="hint" style={{ marginTop: 6 }}>{hint}</div>
          </div>
          {episode && <div className="card">
            <h3>本集简介 <span className="dim" style={{ fontWeight: 400 }}>先用于生成本集概要</span></h3>
            <textarea className="inp" rows={6} placeholder="粘贴这一集的官方简介或自己整理的简介" value={synopsis} onChange={(e) => setSynopsis(e.target.value)} />
            <div className="hint" style={{ marginTop: 6 }}>大模型会结合本集字幕、语音和画面材料生成“本集概要”。简介只作为背景资料，不能单独新增字幕事实。</div>
          </div>}
          {episode && g.summary && (
            <div className="card">
              <h3>本集概要 <span className="dim" style={{ fontWeight: 400 }}>大模型生成，翻译时参考</span></h3>
              <div className="muted" style={{ whiteSpace: "pre-wrap" }}>{g.summary}</div>
            </div>
          )}
        </div>
        <div className="card">
          <div className="row wrap" style={{ marginBottom: 10 }}>
            <div className="seg">
              <button className={tab === "terms" ? "on" : ""} onClick={() => setTab("terms")}>术语表 {g.terms.length}</button>
              <button className={tab === "readings" ? "on" : ""} onClick={() => setTab("readings")}>读音词典 {Object.values(rd.v).reduce((n, l) => n + l.length, 0)}</button>
            </div>
            {tab === "terms" && series && episode && (<>
              <span className="dim">范围</span>
              <div className="seg">{([["all", "全部"], ["series", "作品共享"], ["episode", "本集新增"]] as const).map(([v, l]) =>
                <button key={v} className={scope === v ? "on" : ""} onClick={() => setScope(v)}>{l}</button>)}</div>
            </>)}
            <span className="sp" />
            <input className="inp" placeholder="搜索…" style={{ width: 140 }} value={filter} onChange={(e) => setFilter(e.target.value)} />
            <button className="btn sm" onClick={() => tab === "terms"
              ? gl.update((x) => ({ ...x, terms: [{ src: "", tr: "", type: "其他", from: "manual" }, ...x.terms] }))
              : rd.update((x) => { const sc = series ? "series" : "global"; return { ...x, [sc]: [{ lang: s.data?.src ?? "ja", src: "", reading: "" }, ...(x[sc] ?? [])] }; })}>＋ 新增</button>
            {tab === "terms" && <button className="btn sm" onClick={() => setDialog("import")}>导入</button>}
            {tab === "terms" && <button className="btn sm" disabled={!g.terms.length} onClick={() => setDialog("export")}>导出</button>}
          </div>
          {tab === "terms" ? (<>
            <div className="scroll-table">
              <table className="tb"><thead><tr><th>原文</th><th>读音</th><th>译法</th><th>类型</th><th>范围</th><th>来源</th><th /></tr></thead><tbody>
                {terms.map(([t, i]) => (
                  <tr key={i}>
                    <td><input className="inp ja" value={t.src} onChange={(e) => updTerm(i, { src: e.target.value })} /></td>
                    <td><input className="inp ja" value={t.reading ?? ""} onChange={(e) => updTerm(i, { reading: e.target.value })} /></td>
                    <td><input className="inp" value={t.tr ?? ""} onChange={(e) => updTerm(i, { tr: e.target.value })} /></td>
                    <td><select className="inp" value={t.type ?? "其他"} onChange={(e) => updTerm(i, { type: e.target.value })}>{TYPES.map((x) => <option key={x}>{x}</option>)}</select></td>
                    <td><span className={`scope ${series && !mine(t) ? "s" : "e"}`}>{mine(t) ? "本集" : series ? "作品" : "继承"}</span></td>
                    <td><span className="origin selectable" title={originTip(t)}>{origin(t)}</span>
                      {t.edited && !userTerm(t) && <span className="scope g" style={{ marginLeft: 4 }} title={originTip(t)}>改过</span>}</td>
                    <td><button className="btn sm ghost" onClick={() => gl.update((x) => ({ ...x, terms: x.terms.filter((_, k) => k !== i) }))}>×</button></td>
                  </tr>
                ))}
              </tbody></table>
              {g.terms.length === 0 && <div className="dim" style={{ padding: 12 }}>还没有术语。翻译时大模型会自动整理，也可以手动新增。</div>}
            </div>
            <div className="hint" style={{ marginTop: 6 }}>保存在 {g.path}；改了下次运行会重新翻译。自动整理的条目改过一次就记成“改过”，以后重新翻译不会被换掉。手动加的、导入的术语，备注也给翻译参考；选“多模态大模型”识别语音时也会参考名字的写法（改了原文、读音会重新识别）。</div>
            {dialog === "import" && <ImportTerms terms={g.terms} onClose={() => setDialog("")}
              onImport={(add, clearAuto) => { gl.update((x) => ({ ...x, terms: importTerms(x.terms, add, clearAuto) })); s.toast(`已导入 ${add.length} 条术语`); }} />}
            {dialog === "export" && <ExportTerms terms={g.terms} onClose={() => setDialog("")} />}
          </>) : (<>
            <div className="scroll-table">
              <table className="tb"><thead><tr><th>写法</th><th>读音</th><th>语言</th><th>范围</th><th /></tr></thead><tbody>
                {readings.map(({ sc, i, e }) => (
                  <tr key={`${sc}:${i}`}>
                    <td><input className="inp ja" value={e.src} onChange={(ev) => updReading(sc, i, { src: ev.target.value })} /></td>
                    <td><input className="inp ja" value={e.reading} onChange={(ev) => updReading(sc, i, { reading: ev.target.value })} /></td>
                    <td><select className="inp" value={e.lang} onChange={(ev) => updReading(sc, i, { lang: ev.target.value })}>
                      {annLangs.map((l) => <option key={l.code} value={l.code}>{l.name}</option>)}</select></td>
                    <td>{series ? <select className="inp" value={sc} onChange={(ev) => moveReading(sc, i, ev.target.value)}>
                      <option value="series">作品</option><option value="global">全局</option></select> : <span className="scope g">全局</span>}</td>
                    <td><button className="btn sm ghost" onClick={() => rd.update((x) => ({ ...x, [sc]: x[sc].filter((_, k) => k !== i) }))}>×</button></td>
                  </tr>
                ))}
              </tbody></table>
              {readings.length === 0 && <div className="dim" style={{ padding: 12 }}>还没有读音。审校时点汉字改读音，也会存到这里。</div>}
            </div>
            <div className="hint" style={{ marginTop: 6 }}>注音时：读音词典 &gt; 术语表的读音 &gt; 分词器。“全局”对所有项目有效{series ? `，“作品”只对「${series}」的各集有效` : ""}。没填读音的不会保存。语言：{langName(s.data?.src ?? "", s.langs)}。</div>
          </>)}
        </div>
      </div>
    </div></div>
  );
}
