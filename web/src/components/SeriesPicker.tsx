import { useEffect, useState } from "react";
import { api } from "../api";
import type { SeriesInfo } from "../types";

/** 所属作品：从已有的作品里直接选，也可以新建一个（输入名字）。默认强制归属作品（单集项目 = 1 集作品）。 */
export function SeriesPicker({ value, onChange, onPicked, allowEmpty = false }: {
  value: string; onChange: (v: string) => void;
  onPicked?: (s: SeriesInfo | null) => void;   // 选中了哪个已有的作品（新建 / 未选时为 null）
  allowEmpty?: boolean;
}) {
  const [list, setList] = useState<SeriesInfo[]>([]);
  const [typing, setTyping] = useState(false);
  useEffect(() => { api.series().then(setList).catch(() => {}); }, []);
  const known = list.find((x) => x.name === value);
  useEffect(() => { onPicked?.(known ?? null); }, [known?.name, known?.settings]); // eslint-disable-line react-hooks/exhaustive-deps
  const editing = typing || (!allowEmpty && list.length === 0) || (!!value && !known);
  if (editing) {
    return (
      <div className="row" style={{ gap: 6 }}>
        <input className="inp" autoFocus={typing} placeholder="输入作品名（单集电影/特番直接作为独立作品名）" value={value} onChange={(e) => onChange(e.target.value)} style={{ flex: 1 }} />
        {list.length > 0 && <button className="btn sm" onClick={() => { setTyping(false); onChange(known ? value : list[0].name); }}>从已有的选</button>}
      </div>
    );
  }
  return (
    <select className="inp" value={value} onChange={(e) => {
      if (e.target.value === "\u0000new") { setTyping(true); onChange(""); } else onChange(e.target.value);
    }}>
      {allowEmpty ? <option value="">（不属于任何作品）</option> : !value && <option value="" disabled>请选择已有作品或新建作品…</option>}
      {list.map((x) => (
        <option key={x.name} value={x.name}>
          {x.name}{x.episodes ? ` · ${x.episodes} 集` : ""}{x.terms ? ` · ${x.terms} 条术语` : ""}{x.settings ? " · 有默认设置" : ""}
        </option>
      ))}
      <option value={"\u0000new"}>＋ 新作品…</option>
    </select>
  );
}
