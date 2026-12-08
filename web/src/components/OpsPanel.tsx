// 右下角全局进行中任务浮层：显示新建、翻译、重听、查资料等耗时操作的实时阶段、已用时与取消按钮。
import { useEffect, useState } from "react";
import { useStore } from "../store";

function fmtElapsed(ms: number): string {
  const sec = Math.max(0, Math.floor(ms / 1000));
  if (sec < 60) return `${sec}s`;
  const m = Math.floor(sec / 60);
  const s = sec % 60;
  return `${m}m ${String(s).padStart(2, "0")}s`;
}

export function OpsPanel() {
  const s = useStore();
  const [now, setNow] = useState(() => Date.now());

  useEffect(() => {
    if (!s.ops.length) return;
    setNow(Date.now());
    const t = window.setInterval(() => setNow(Date.now()), 1000);
    return () => clearInterval(t);
  }, [s.ops.length]);

  if (!s.ops.length) return null;

  return (
    <div className="ops-panel" role="status" aria-live="polite">
      {s.ops.map((op) => {
        const elapsed = fmtElapsed(now - op.startedAt);
        const pct = op.total && op.total > 0 ? Math.min(100, Math.max(0, Math.round(((op.done ?? 0) / op.total) * 100))) : null;
        return (
          <div key={op.id} className="op-card">
            <div className="op-head">
              <span className="op-spin" aria-hidden="true" />
              <b className="op-title" title={op.label}>{op.label}</b>
              <span className="op-time">{elapsed}</span>
              {op.cancelable && (
                <button className="btn sm ghost op-cancel" disabled={op.cancelling} onClick={() => s.cancelOp(op.id)}>
                  {op.cancelling ? "取消中…" : "取消"}
                </button>
              )}
            </div>
            <div className="op-detail" title={op.detail}>{op.detail}</div>
            {pct !== null && (
              <div className="op-bar"><i style={{ width: `${pct}%` }} /></div>
            )}
          </div>
        );
      })}
    </div>
  );
}
