import { useEffect, useRef } from "react";
import { Icon } from "../components/Icon";
import { FONT_CSS, RESIZABLE, ROTATABLE, type EdObj } from "./types";

export function objBox(o: EdObj): [number, number, number, number] {
  if ((o.type === "line" || o.type === "arrow") && o.points?.length) {
    const xs = o.points.map((p) => p[0]), ys = o.points.map((p) => p[1]);
    return [Math.min(...xs), Math.min(...ys), Math.max(...xs) - Math.min(...xs), Math.max(...ys) - Math.min(...ys)];
  }
  if (o.type === "ink" && o.paths?.length) {
    const pts = o.paths.flat();
    const xs = pts.map((p) => p[0]), ys = pts.map((p) => p[1]);
    return [Math.min(...xs), Math.min(...ys), Math.max(...xs) - Math.min(...xs), Math.max(...ys) - Math.min(...ys)];
  }
  if (["highlight", "underline", "strike"].includes(o.type) && o.rects?.length) {
    const x0 = Math.min(...o.rects.map((r) => r[0])), y0 = Math.min(...o.rects.map((r) => r[1]));
    const x1 = Math.max(...o.rects.map((r) => r[2])), y1 = Math.max(...o.rects.map((r) => r[3]));
    return [x0, y0, x1 - x0, y1 - y0];
  }
  return [o.x, o.y, o.w, o.h];
}

/** Translate an object by (dx, dy) points. */
export function moved(o: EdObj, dx: number, dy: number): Partial<EdObj> {
  const shift = (p: number[]) => [p[0] + dx, p[1] + dy];
  return {
    x: o.x + dx, y: o.y + dy,
    ...(o.points ? { points: o.points.map(shift) } : {}),
    ...(o.paths ? { paths: o.paths.map((path) => path.map(shift)) } : {}),
    ...(o.rects ? { rects: o.rects.map((r) => [r[0] + dx, r[1] + dy, r[2] + dx, r[3] + dy]) } : {}),
  };
}

interface Props {
  o: EdObj;
  z: number;
  selected: boolean;
  editing: boolean;
  interactive: boolean;
  onSelect: (id: string) => void;
  onChange: (id: string, patch: Partial<EdObj>, transient?: boolean) => void;
  onCommit: () => void;
  onEdit: (id: string | null) => void;
}

const HANDLES = ["nw", "n", "ne", "e", "se", "s", "sw", "w"] as const;

export function ObjectView({ o, z, selected, editing, interactive, onSelect, onChange, onCommit, onEdit }: Props) {
  const ta = useRef<HTMLTextAreaElement>(null);
  useEffect(() => {
    if (!editing) return;
    const id = requestAnimationFrame(() => {
      if (!ta.current) return;
      ta.current.focus();
      const len = ta.current.value.length;
      ta.current.setSelectionRange(len, len);
    });
    return () => cancelAnimationFrame(id);
  }, [editing]);
  // keep text boxes as tall as their content
  useEffect(() => {
    if (!ta.current || !editing) return;
    const need = ta.current.scrollHeight / z;
    if (Math.abs(need - o.h) > 0.5) onChange(o.id, { h: need }, true);
  });

  const startDrag = (e: React.PointerEvent, mode: "move" | (typeof HANDLES)[number] | "rotate" | "p0" | "p1") => {
    if (!interactive || e.button !== 0) return;
    e.stopPropagation();
    e.preventDefault();
    onSelect(o.id);
    if (editing && mode === "move") return;
    const start = { x: e.clientX, y: e.clientY };
    const orig = { ...o, points: o.points?.map((p) => [...p]) };
    const target = e.currentTarget as HTMLElement;
    target.setPointerCapture(e.pointerId);
    const [bx, by, bw, bh] = objBox(o);
    const pageEl = target.closest("[data-page-overlay]") as HTMLElement;
    let changed = false;
    const move = (ev: PointerEvent) => {
      const dx = (ev.clientX - start.x) / z;
      const dy = (ev.clientY - start.y) / z;
      if (!changed && Math.abs(dx) + Math.abs(dy) < 0.8) return;
      changed = true;
      if (mode === "move") return onChange(o.id, moved(orig as EdObj, dx, dy), true);
      if (mode === "p0" || mode === "p1") {
        const pts = orig.points!.map((p) => [...p]);
        const i = mode === "p0" ? 0 : pts.length - 1;
        pts[i] = [pts[i][0] + dx, pts[i][1] + dy];
        return onChange(o.id, { points: pts }, true);
      }
      if (mode === "rotate") {
        const r = pageEl.getBoundingClientRect();
        const cx = r.left + (bx + bw / 2) * z, cy = r.top + (by + bh / 2) * z;
        let a = (Math.atan2(ev.clientY - cy, ev.clientX - cx) * 180) / Math.PI + 90;
        if (ev.shiftKey) a = Math.round(a / 15) * 15;
        a = ((a % 360) + 360) % 360;
        if (Math.abs(a) < 3 || Math.abs(a - 360) < 3) a = 0;
        return onChange(o.id, { rotation: Math.round(a * 10) / 10 }, true);
      }
      // resize in the object's own (unrotated) axes
      const rad = ((o.rotation || 0) * Math.PI) / 180;
      const lx = dx * Math.cos(rad) + dy * Math.sin(rad);
      const ly = -dx * Math.sin(rad) + dy * Math.cos(rad);
      let { x, y, w, h } = orig;
      if (mode.includes("e")) w = Math.max(6, orig.w + lx);
      if (mode.includes("s")) h = Math.max(6, orig.h + ly);
      if (mode.includes("w")) { w = Math.max(6, orig.w - lx); x = orig.x + (orig.w - w); }
      if (mode.includes("n")) { h = Math.max(6, orig.h - ly); y = orig.y + (orig.h - h); }
      if ((o.type === "image" || o.type === "image_edit") && mode.length === 2 && !ev.shiftKey) {
        const ratio = orig.w / orig.h;
        if (w / h > ratio) w = h * ratio; else h = w / ratio;
        if (mode.includes("w")) x = orig.x + orig.w - w;
        if (mode.includes("n")) y = orig.y + orig.h - h;
      }
      const patch: Partial<EdObj> = { x, y, w, h };
      if (o.type === "text" && (mode === "n" || mode === "s" || mode.length === 2)) delete patch.h;
      onChange(o.id, patch, true);
    };
    const up = () => {
      target.removeEventListener("pointermove", move);
      target.removeEventListener("pointerup", up);
      if (changed) onCommit();
    };
    target.addEventListener("pointermove", move);
    target.addEventListener("pointerup", up);
  };

  const [bx, by, bw, bh] = objBox(o);
  const rot = o.rotation || 0;
  const boxStyle: React.CSSProperties = {
    position: "absolute", left: bx * z, top: by * z, width: Math.max(bw, 1) * z, height: Math.max(bh, 1) * z,
    transform: rot ? `rotate(${rot}deg)` : undefined, transformOrigin: "center",
  };
  const textStyle: React.CSSProperties = {
    fontFamily: FONT_CSS[o.font || "helvetica"], fontSize: (o.size || 12) * z, color: o.color, fontWeight: o.bold ? 700 : 400,
    fontStyle: o.italic ? "italic" : "normal", textDecoration: o.underline ? "underline" : "none",
    lineHeight: o.line_height || 1.2, textAlign: o.align || "left", whiteSpace: "pre-wrap", overflowWrap: "break-word",
  };

  let body: React.ReactNode = null;
  const svgLayer = o.type === "line" || o.type === "arrow" || o.type === "ink";
  switch (o.type) {
    case "text":
      body = editing ? (
        <textarea ref={ta} value={o.text || ""} spellCheck
          onChange={(e) => onChange(o.id, { text: e.target.value }, true)}
          onBlur={() => { onEdit(null); onCommit(); }}
          onKeyDown={(e) => { if (e.key === "Escape") (e.target as HTMLTextAreaElement).blur(); e.stopPropagation(); }}
          className="block w-full h-full resize-none bg-transparent outline-none p-0 m-0 overflow-hidden" style={{ ...textStyle, opacity: o.opacity ?? 1 }}
          aria-label="Text" />
      ) : <div style={{ ...textStyle, opacity: o.opacity ?? 1 }}>{o.text || <span className="text-ink-3">Type here</span>}</div>;
      break;
    case "text_edit":
      body = editing ? (
        <input autoFocus value={o.text || ""} onChange={(e) => onChange(o.id, { text: e.target.value, w: Math.max(o.orig?.[2] ? o.orig[2] - o.orig[0] : 0, (e.target.value.length * (o.size || 12) * 0.55)) }, true)}
          onBlur={() => { onEdit(null); onCommit(); }} onKeyDown={(e) => { if (e.key === "Enter" || e.key === "Escape") (e.target as HTMLInputElement).blur(); e.stopPropagation(); }}
          className="block w-full h-full bg-white outline-none p-0 m-0" style={{ ...textStyle, whiteSpace: "pre", lineHeight: `${bh * z}px` }} aria-label="Edit text" />
      ) : <div className="bg-white h-full" style={{ ...textStyle, whiteSpace: "pre", lineHeight: `${bh * z}px` }}>{o.delete ? "" : o.text}</div>;
      break;
    case "image":
      body = <img src={o.data} alt="" draggable={false} className="block w-full h-full select-none" style={{ opacity: o.opacity ?? 1 }} />;
      break;
    case "image_edit":
      body = o.delete ? null : <img src={o.preview} alt="" draggable={false} className="block w-full h-full select-none" />;
      break;
    case "rect":
    case "ellipse":
      body = <div className="w-full h-full" style={{
        border: o.stroke ? `${(o.stroke_width ?? 1) * z}px solid ${o.stroke}` : undefined, background: o.fill || "transparent",
        borderRadius: o.type === "ellipse" ? "50%" : 0, opacity: o.opacity ?? 1,
      }} />;
      break;
    case "whiteout":
      body = <div className="w-full h-full" style={{ background: o.fill || "#ffffff", outline: selected ? undefined : "1px dashed rgba(24,32,44,.18)" }} />;
      break;
    case "redact":
      body = <div className="w-full h-full flex items-center justify-center text-[10px] font-semibold text-white/80"
        style={{ background: o.fill || "#000", backgroundImage: "repeating-linear-gradient(45deg,transparent 0 6px,rgba(255,255,255,.12) 6px 8px)" }}>
        {bw * z > 70 ? "Redacted" : ""}
      </div>;
      break;
    case "highlight":
    case "underline":
    case "strike":
      body = null;
      break;
    case "note":
      body = <div className="w-full h-full flex items-center justify-center rounded-sm shadow" style={{ background: o.color || "#ffc107" }}><Icon name="note" size={Math.max(10, 14 * z)} /></div>;
      break;
    case "link":
      body = <div className="w-full h-full border-2 border-dashed border-[#2f5bd3] bg-[#2f5bd3]/10 text-[11px] text-[#2f5bd3] overflow-hidden px-1 whitespace-nowrap">{o.url || (o.target_page ? `→ page ${o.target_page}` : "Link")}</div>;
      break;
    case "link_edit":
      body = <div className={`w-full h-full border-2 ${o.delete ? "border-danger bg-danger/10" : "border-[#2f5bd3] bg-[#2f5bd3]/10"} text-[11px] px-1 overflow-hidden whitespace-nowrap`}>
        {o.delete ? "Link removed" : o.url || `→ page ${o.target_page}`}</div>;
      break;
    case "field":
      body = <div className="w-full h-full border border-[#6b7a99] bg-[#e8eeff] text-[10px] text-[#3a4a70] overflow-hidden flex items-center px-1"
        style={{ borderRadius: o.field_type === "radio" ? "50%" : 2 }}>
        {o.field_type === "checkbox" ? (o.value ? "✓" : "") : o.field_type === "radio" ? "" : (o.name || o.field_type)}
        {o.field_type === "dropdown" && <span className="ml-auto">▾</span>}
      </div>;
      break;
  }

  const markRects = ["highlight", "underline", "strike"].includes(o.type) ? (
    (o.rects || []).map((r, i) => (
      <div key={i} className="absolute" onPointerDown={(e) => startDrag(e, "move")}
        style={{ left: r[0] * z, top: r[1] * z, width: (r[2] - r[0]) * z, height: (r[3] - r[1]) * z, cursor: interactive ? "move" : undefined }}>
        {o.type === "highlight" && <div className="w-full h-full mix-blend-multiply" style={{ background: o.color, opacity: o.opacity && o.opacity < 1 ? o.opacity : 0.45 }} />}
        {o.type === "underline" && <div className="absolute left-0 right-0 bottom-0" style={{ height: Math.max(1, 1.2 * z), background: o.color }} />}
        {o.type === "strike" && <div className="absolute left-0 right-0 top-1/2" style={{ height: Math.max(1, 1.2 * z), background: o.color }} />}
      </div>
    ))
  ) : null;

  const svg = svgLayer ? (
    <svg className="absolute inset-0 overflow-visible pointer-events-none" width="100%" height="100%">
      {o.type === "arrow" && (
        <defs>
          <marker id={`ah-${o.id}`} viewBox="0 0 10 10" refX="8" refY="5" markerWidth="5" markerHeight="5" orient="auto-start-reverse">
            <path d="M0 0L10 5L0 10z" fill={o.stroke || "#000"} />
          </marker>
        </defs>
      )}
      {(o.type === "ink" ? o.paths || [] : [o.points || []]).map((pts, i) => {
        const d = pts.map((p, j) => `${j ? "L" : "M"}${p[0] * z} ${p[1] * z}`).join(" ");
        return (
          <g key={i}>
            <path d={d} stroke="transparent" strokeWidth={Math.max(12, (o.stroke_width || 2) * z + 8)} fill="none" className={interactive ? "pointer-events-auto cursor-move" : ""}
              onPointerDown={(e) => startDrag(e, "move")} />
            <path d={d} stroke={o.stroke || "#000"} strokeWidth={(o.stroke_width || 2) * z} fill="none" strokeLinecap="round" strokeLinejoin="round"
              opacity={o.opacity ?? 1} markerEnd={o.type === "arrow" ? `url(#ah-${o.id})` : undefined} />
          </g>
        );
      })}
    </svg>
  ) : null;

  return (
    <>
      {o.type === "image_edit" && o.orig && (
        <div className="absolute bg-white" style={{ left: o.orig[0] * z, top: o.orig[1] * z, width: (o.orig[2] - o.orig[0]) * z, height: (o.orig[3] - o.orig[1]) * z }} />
      )}
      {svg}
      {markRects}
      {body !== null && (
        <div style={{ ...boxStyle, cursor: interactive && !editing ? "move" : undefined }} className={selected ? "z-10" : ""}
          onPointerDown={(e) => startDrag(e, "move")}
          onDoubleClick={() => (o.type === "text" || o.type === "text_edit") && onEdit(o.id)}>
          {body}
        </div>
      )}
      {selected && (
        <div style={boxStyle} className="pointer-events-none z-20">
          <div className="absolute -inset-[3px] border-[1.5px] border-[#2f5bd3]" />
          {RESIZABLE.has(o.type) && !editing && HANDLES.map((h) => (
            <span key={h} onPointerDown={(e) => startDrag(e, h)}
              className="pointer-events-auto absolute h-2.5 w-2.5 bg-white border-[1.5px] border-[#2f5bd3] rounded-[2px]"
              style={{
                left: h.includes("w") ? -7 : h.includes("e") ? "calc(100% + 1px)" : "calc(50% - 5px)",
                top: h.includes("n") ? -7 : h.includes("s") ? "calc(100% + 1px)" : "calc(50% - 5px)",
                cursor: `${h}-resize`,
              }} />
          ))}
          {ROTATABLE.has(o.type) && !editing && (
            <span onPointerDown={(e) => startDrag(e, "rotate")} title="Rotate (Shift snaps to 15°)"
              className="pointer-events-auto absolute left-1/2 -top-7 -ml-[7px] h-3.5 w-3.5 rounded-full bg-white border-[1.5px] border-[#2f5bd3] cursor-grab" />
          )}
        </div>
      )}
      {selected && (o.type === "line" || o.type === "arrow") && o.points && o.points.length >= 2 && (
        <>
          {(["p0", "p1"] as const).map((k) => {
            const p = k === "p0" ? o.points![0] : o.points![o.points!.length - 1];
            return <span key={k} onPointerDown={(e) => startDrag(e, k)} className="absolute z-20 h-3 w-3 -ml-1.5 -mt-1.5 rounded-full bg-white border-[1.5px] border-[#2f5bd3] cursor-crosshair"
              style={{ left: p[0] * z, top: p[1] * z }} />;
          })}
        </>
      )}
    </>
  );
}
