// 新建项目向导：第一次打开一个视频（还没有 project.toml）时显示。「任务」里批量加入用同一套选项（useSetup）。
import { useEffect, useState } from "react";
import { api, isCancelledError } from "../api";
import { useStore } from "../store";
import type { PresetInfo, ProjectSummary, SeriesInfo } from "../types";
import { SeriesPicker } from "./SeriesPicker";

export interface SetupOpts { preset: string; source: string; targets: string[]; series: string; context: string; synopsis: string }

/** 从视频文件名清洗出默认独立作品名（去掉扩展名与常见集数/分辨率后缀）。 */
export function defaultSeriesName(name: string): string {
  const base = (name || "").replace(/\.[^.]+$/, "").trim();
  const cleaned = base
    .replace(/[\[\(（【][^\]\)）】]*(?:1080p|2160p|720p|4k|x264|x265|hevc|web-?dl|bdrip|raw|aac|flac)[^\]\)）】]*[\]\)）】]/gi, " ")
    .replace(/(?:^|[\s._\-])(?:s\d{1,2}e\d{1,3}|ep?\s*\d{1,3}|第\s*\d{1,3}\s*[集话話回]|#\d{1,3})(?:$|[\s._\-].*)$/i, "")
    .replace(/[\\/:*?"<>|]/g, " ")
    .replace(/\s+/g, " ")
    .trim();
  return cleaned || base.replace(/[\\/:*?"<>|]/g, " ").trim() || "未命名作品";
}

/** 新建一集要选的：作品、节目说明、语言、预设。series：从作品页“加一集”进来时已经选好。
 *  返回两块界面：left（作品、节目说明、语言）、right（预设），和选好的值。 */
export function useSetup(series = "", batch = false) {
  const s = useStore();
  const [presets, setPresets] = useState<PresetInfo[]>([]);
  const [picked, setPicked] = useState<SeriesInfo | null>(null);   // 选了已有的作品
  const [o, setO] = useState<SetupOpts>({ preset: "documentary", source: "auto", targets: ["zh-Hans"], series, context: "", synopsis: "" });
  const set = (p: Partial<SetupOpts>) => setO((cur) => ({ ...cur, ...p }));
  useEffect(() => { api.presets().then((l) => { setPresets(l); const d = l.find((x) => x.default); if (d) set({ preset: d.id }); }); }, []);
  const follow = !!picked?.settings;   // 作品有默认设置：复制一份给这一集，不用选语言和预设
  const toggle = (code: string) => set({ targets: o.targets.includes(code) ? o.targets.filter((t) => t !== code) : [...o.targets, code] });
  const each = batch ? "每一集" : "这一集";

  const left = (<>
    <h3>作品 <span className="dim" style={{ fontWeight: 400, fontSize: 12 }}>单集电影/特番直接建同名独立作品即可</span></h3>
    <SeriesPicker value={o.series} onChange={(v) => set({ series: v })} onPicked={setPicked} />
    {follow && <div className="dim" style={{ fontSize: 12, marginTop: 6 }}>「{picked!.name}」有默认设置：{each}会复制一份作品的设置（语言、识别、输出都用它）。之后{each}和作品各自独立，在{each}的「处理」「输出」里改不影响作品。节目说明不填就用作品的，本集简介单独填写。</div>}
    <textarea className="inp" rows={3} style={{ marginTop: 8 }} placeholder="节目说明（会告诉大模型，例如：北海道渔村纪录片，大量老渔民方言采访）"
              value={o.context} onChange={(e) => set({ context: e.target.value })} />
    <textarea className="inp" rows={4} style={{ marginTop: 8 }} placeholder="本集简介（用于生成本集概要，再供翻译参考）"
              value={o.synopsis} onChange={(e) => set({ synopsis: e.target.value })} />
    {!follow && <><h3 style={{ marginTop: 14 }}>语言</h3>
      <div className="kv">
        <span className="lbl">源语言</span>
        <select className="inp" value={o.source} onChange={(e) => set({ source: e.target.value })}>
          <option value="auto">自动判断（按语音 / 字幕）</option>
          {s.langs.map((l) => <option key={l.code} value={l.code}>{l.name}</option>)}
        </select>
        <span className="lbl">翻译成</span>
        <div className="row wrap">{s.langs.map((l) => (
          <span key={l.code} className={`chip ${o.targets.includes(l.code) ? "acc" : ""}`} style={{ cursor: "pointer" }} onClick={() => toggle(l.code)}>{l.name}</span>))}</div>
      </div></>}
  </>);

  const right = (
    <div style={follow ? { opacity: 0.4, pointerEvents: "none" } : undefined}>
      <h3>内容预设{follow ? <span className="dim" style={{ fontWeight: 400, fontSize: 12 }}>（用作品的默认设置，不用选）</span> : null}</h3>
      <div style={{ display: "grid", gridTemplateColumns: "1fr 1fr", gap: 8 }}>
        {presets.map((x) => (
          <div key={x.id} onClick={() => set({ preset: x.id })} style={{ cursor: "pointer", border: `1px solid ${o.preset === x.id ? "var(--acc)" : "var(--line2)"}`,
            background: o.preset === x.id ? "#ff7aa812" : "var(--bg2)", borderRadius: 8, padding: 10 }}>
            <b>{x.name}</b>{!x.builtin && <span className="chip" style={{ marginLeft: 6 }}>我的</span>}{x.default && <span className="chip mini">新项目默认</span>}
            <div className="dim" style={{ fontSize: 12 }}>{x.desc}</div>
          </div>
        ))}
      </div>
      <div className="dim" style={{ fontSize: 12, marginTop: 8 }}>选的预设就是{each}的模板：设置写在项目的 project.toml 里，之后可以在「处理」「输出」里随时改，也能随时恢复成模板的值。</div>
    </div>
  );
  const ok = !!o.series.trim() && (follow || o.targets.length > 0);
  return { opts: { ...o, series: o.series.trim() }, left, right, ok };
}

export function SetupWizard({ summary, onDone, onCancel, series = "" }: { summary: ProjectSummary; onDone: () => void; onCancel: () => void; series?: string }) {
  const s = useStore();
  const st = useSetup(series || defaultSeriesName(summary.name));
  const [busy, setBusy] = useState(false);

  const p = summary.probe ?? {};
  const textSubs = (p.subtitles ?? []).filter((t) => !["hdmv_pgs_subtitle", "dvd_subtitle", "dvb_subtitle"].includes(t.codec));
  const create = async () => {
    setBusy(true);
    try {
      await s.runOp(`创建项目：${summary.name}`, (op) => api.setup(summary.id, st.opts, op), { detail: "写入项目配置…", cancelable: false });
      onDone();
    } catch (e) { if (!isCancelledError(e)) s.setError((e as Error).message); } finally { setBusy(false); }
  };

  return (
    <div style={{ position: "fixed", inset: 0, background: "#000a", display: "grid", placeItems: "center", zIndex: 60 }}>
      <div className="card" style={{ width: 860, maxHeight: "90vh", overflow: "auto" }}>
        <div className="row" style={{ marginBottom: 10 }}>
          <h2 style={{ margin: 0 }}>新建项目</h2><span className="dim">{summary.name}</span>
          {p.duration ? <span className="chip">{Math.floor(p.duration / 60)} 分 {Math.round(p.duration % 60)} 秒</span> : null}
        </div>
        <div className="grid2">
          <div>
            <h3>检测到的来源</h3>
            {p.error ? <div className="chip bad">{p.error}</div> : (
              <div style={{ display: "flex", flexDirection: "column", gap: 6, marginBottom: 14 }}>
                <div className="row"><span className="badge b-c">字幕</span>
                  {p.external_subs ? `同名外挂字幕：${p.external_subs.split(/[\\/]/).pop()}`
                    : textSubs.length ? `内封字幕 ${textSubs.length} 条：${textSubs.map((t) => `${t.codec}${t.lang ? " " + t.lang : ""}`).join("、")}`
                    : p.arib_ttml ? "可能有 4K 广播字幕（ARIB-TTML）" : <span className="dim">没有找到</span>}</div>
                <div className="row"><span className="badge b-a">语音</span>{p.has_audio ? "有音轨" : <span className="dim">没有音轨</span>}</div>
                <div className="row"><span className="badge b-o">画面字</span>{p.video ? `${p.video.width}×${p.video.height} ${p.video.codec ?? ""}` : <span className="dim">纯音频，不识别画面字</span>}</div>
              </div>
            )}
            {st.left}
          </div>
          {st.right}
        </div>
        <div className="row" style={{ marginTop: 14, justifyContent: "flex-end" }}>
          <button className="btn ghost" onClick={onCancel}>取消</button>
          <button className="btn pri" disabled={busy || !st.ok} onClick={create}>{busy ? "创建中…" : "创建项目"}</button>
        </div>
      </div>
    </div>
  );
}
