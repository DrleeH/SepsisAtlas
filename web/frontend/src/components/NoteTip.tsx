import { useEffect, useRef, useState } from "react";
import { createPortal } from "react-dom";

export default function NoteTip({ text, lines = 1 }: { text: string; lines?: number }) {
  const t = (text || "").trim();
  const [open, setOpen] = useState(false);
  const [pinned, setPinned] = useState(false);
  const [pos, setPos] = useState({ top: 0, left: 0, maxH: 280, width: 400 });
  const trigger = useRef<HTMLButtonElement>(null);
  const floatRef = useRef<HTMLDivElement>(null);
  const hideTimer = useRef<number | null>(null);

  function clearHide() {
    if (hideTimer.current) {
      window.clearTimeout(hideTimer.current);
      hideTimer.current = null;
    }
  }

  function place() {
    const el = trigger.current;
    if (!el) return;
    const r = el.getBoundingClientRect();
    const width = Math.min(440, window.innerWidth - 24);
    let left = r.right - width;
    if (left < 12) left = 12;
    if (left + width > window.innerWidth - 12) left = Math.max(12, window.innerWidth - width - 12);
    const spaceBelow = window.innerHeight - r.bottom - 16;
    const spaceAbove = r.top - 16;
    const below = spaceBelow >= 160 || spaceBelow >= spaceAbove;
    const maxH = Math.min(Math.max(140, below ? spaceBelow : spaceAbove), Math.floor(window.innerHeight * 0.7));
    const top = below ? r.bottom + 8 : Math.max(12, r.top - 8 - maxH);
    setPos({ top, left, maxH, width });
  }

  function show() {
    clearHide();
    place();
    setOpen(true);
  }

  function hide() {
    if (pinned) return;
    clearHide();
    hideTimer.current = window.setTimeout(() => setOpen(false), 180);
  }

  useEffect(() => {
    if (!open) return;
    const onScroll = (e: Event) => {
      const node = e.target;
      if (node instanceof Node && floatRef.current?.contains(node)) return;
      setPinned(false);
      setOpen(false);
    };
    window.addEventListener("scroll", onScroll, true);
    window.addEventListener("resize", onScroll);
    return () => {
      window.removeEventListener("scroll", onScroll, true);
      window.removeEventListener("resize", onScroll);
    };
  }, [open]);

  useEffect(() => () => clearHide(), []);

  if (!t) return <span>—</span>;

  return (
    <>
      <button
        type="button"
        className={lines > 1 ? "note-tip note-tip-lines" : "note-tip"}
        ref={trigger}
        onMouseEnter={show}
        onMouseLeave={hide}
        onFocus={show}
        onBlur={() => {
          if (!pinned) hide();
        }}
        onClick={(e) => {
          e.preventDefault();
          e.stopPropagation();
          if (pinned) {
            setPinned(false);
            setOpen(false);
          } else {
            show();
            setPinned(true);
          }
        }}
      >
        {t}
      </button>
      {open
        ? createPortal(
            <div
              ref={floatRef}
              className="note-float"
              style={{
                top: pos.top,
                left: pos.left,
                maxHeight: pos.maxH,
                width: pos.width,
              }}
              onMouseEnter={show}
              onMouseLeave={hide}
            >
              {t}
            </div>,
            document.body
          )
        : null}
    </>
  );
}
