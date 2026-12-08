import { useEffect, type ReactNode } from "react";
import { createPortal } from "react-dom";

/** 对话框：点遮罩或按 Esc 关掉 */
export function Modal({ onClose, children, width = 560 }: { onClose: () => void; children: ReactNode; width?: number }) {
  useEffect(() => {
    const onKey = (e: KeyboardEvent) => {
      if (e.key === "Escape" && !e.defaultPrevented && !e.isComposing) {
        e.preventDefault();
        onClose();
      }
    };
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, [onClose]);
  return createPortal(
    <div className="modal" onMouseDown={(e) => { if (e.target === e.currentTarget) onClose(); }}>
      <div className="modal-body" style={{ width, maxWidth: "94vw" }}>{children}</div>
    </div>, document.body);
}
