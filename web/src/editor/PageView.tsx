import { memo, useEffect, useRef, useState } from "react";
import type { InspectImage, InspectLine, InspectLink, InspectPage, InspectWidget } from "../lib/api";
import { renderPage, type PDFDocumentProxy } from "../lib/pdf";
import { ObjectView } from "./ObjectView";
import { oid, type Defaults, type EdObj, type Tool } from "./types";

interface Props {
  doc: PDFDocumentProxy;
  index: number;
  width: number;
  height: number;
  z: number;
  info?: InspectPage;
  objects: EdObj[];
  tool: Tool;
  selected: string | null;
  editing: string | null;
  defaults: Defaults;
  fieldValues: Record<number, unknown>;
  onVisible: (index: number, visible: boolean) => void;
  onCreate: (o: EdObj, edit?: boolean) => void;
  onSelect: (id: string | null) => void;
  onChange: (id: string, patch: Partial<EdObj>, transient?: boolean) => void;
  onCommit: () => void;
  onEdit: (id: string | null) => void;
  onExistingText: (line: InspectLine) => void;
  onExistingImage: (img: InspectImage, preview: string) => void;
  onExistingLink: (link: InspectLink) => void;
  onFieldValue: (w: InspectWidget, value: unknown) => void;
  onPlace: (kind: "sign" | "image", page: number, x: number, y: number) => void;
}

const DRAG_TOOLS = new Set(["shape", "whiteout", "redact", "link", "form", "annotate"]);

function markRects(info: InspectPage | undefined, r: number[]): number[][] {
  const [x0, y0, x1, y1] = r;
  const hits = (info?.lines || []).filter((l) => l.bbox[0] < x1 && l.bbox[2] > x0 && l.bbox[1] < y1 && l.bbox[3] > y0
    && Math.min(l.bbox[3], y1) - Math.max(l.bbox[1], y0) > (l.bbox[3] - l.bbox[1]) * 0.3);
  if (!hits.length) return [[x0, y0, x1, y1]];
  return hits.map((l) => [Math.max(x0, l.bbox[0]), l.bbox[1], Math.min(x1, l.bbox[2]), l.bbox[3]]);
}

function PageViewImpl(p: Props) {
  const { index, width, height, z, info, objects, tool } = p;
  const holder = useRef<HTMLDivElement>(null);
  const canvas = useRef<HTMLCanvasElement>(null);
  const [visible, setVisible] = useState(false);
  const [draft, setDraft] = useState<{ x0: number; y0: number; x1: number; y1: number; pts?: number[][] } | null>(null);
  const renderedAt = useRef(0);

  useEffect(() => {
    const el = holder.current!;
    const io = new IntersectionObserver(([e]) => { setVisible(e.isIntersecting); p.onVisible(index, e.isIntersecting); }, { rootMargin: "800px 0px" });
    io.observe(el);
    return () => io.disconnect();
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [index]);

  useEffect(() => {
    if (!visible || !canvas.current) return;
    if (renderedAt.current === z) return;
    let cancelled = false;
    const t = setTimeout(async () => {
      try {
        const page = await p.doc.getPage(index + 1);
        if (cancelled || !canvas.current) return;
        await renderPage(page, canvas.current, z);
        renderedAt.current = z;
      } catch { /* superseded render */ }
    }, renderedAt.current ? 120 : 0);
    return () => { cancelled = true; clearTimeout(t); };
  }, [visible, z, p.doc, index]);

  useEffect(() => {
    if (!visible && canvas.current && renderedAt.current) {
      canvas.current.width = 0; canvas.current.height = 0; renderedAt.current = 0;
    }
  }, [visible]);

  const local = (e: React.PointerEvent | PointerEvent) => {
    const r = holder.current!.getBoundingClientRect();
    return { x: Math.max(0, Math.min(width, (e.clientX - r.left) / z)), y: Math.max(0, Math.min(height, (e.clientY - r.top) / z)) };
  };

  const create = (o: Omit<EdObj, "id" | "page" | "rotation"> & Partial<EdObj>, edit = false) =>
    p.onCreate({ id: oid(), page: index, rotation: 0, ...o } as EdObj, edit);

  const onPointerDown = (e: React.PointerEvent) => {
    if (e.button !== 0) return;
    const target = e.target as HTMLElement;
    if (!target.dataset.base) return; // clicked on an object or an existing-content box
    const pt = local(e);
    const d = p.defaults;
    // Keep the browser from moving focus to the page (it would blur a text box we are about to open).
    if (tool.kind !== "select" && tool.kind !== "edit") e.preventDefault();
    switch (tool.kind) {
      case "select": case "edit": p.onSelect(null); return;
      case "text": {
        const size = d.text.size;
        create({ type: "text", x: pt.x, y: pt.y - size * 0.6, w: Math.min(260, width - pt.x - 4), h: size * 1.2, text: "", ...d.text, line_height: 1.2, opacity: 1 }, true);
        return;
      }
      case "sign": case "image": p.onPlace(tool.kind, index, pt.x, pt.y); return;
      case "annotate":
        if (tool.mark === "note") { create({ type: "note", x: pt.x - 9, y: pt.y - 9, w: 18, h: 18, text: "", color: "#ffc107" }); return; }
        break;
    }
    if (tool.kind === "shape" && tool.shape === "ink") {
      setDraft({ x0: pt.x, y0: pt.y, x1: pt.x, y1: pt.y, pts: [[pt.x, pt.y]] });
    } else if (DRAG_TOOLS.has(tool.kind)) {
      setDraft({ x0: pt.x, y0: pt.y, x1: pt.x, y1: pt.y });
    } else return;
    (e.currentTarget as HTMLElement).setPointerCapture(e.pointerId);
  };

  const onPointerMove = (e: React.PointerEvent) => {
    if (!draft) return;
    const pt = local(e);
    setDraft((dr) => dr && ({ ...dr, x1: pt.x, y1: pt.y, pts: dr.pts ? [...dr.pts, [pt.x, pt.y]] : undefined }));
  };

  const onPointerUp = () => {
    if (!draft) return;
    const dr = draft;
    setDraft(null);
    const d = p.defaults;
    const x = Math.min(dr.x0, dr.x1), y = Math.min(dr.y0, dr.y1);
    let w = Math.abs(dr.x1 - dr.x0), h = Math.abs(dr.y1 - dr.y0);
    const click = w < 4 && h < 4;
    if (tool.kind === "shape") {
      if (tool.shape === "ink") {
        if ((dr.pts?.length || 0) > 1) create({ type: "ink", x, y, w, h, paths: [dr.pts!], stroke: d.shape.stroke || "#111827", stroke_width: d.shape.stroke_width, opacity: d.shape.opacity });
        return;
      }
      if (tool.shape === "line" || tool.shape === "arrow") {
        const x1 = click ? dr.x0 + 100 : dr.x1, y1 = click ? dr.y0 : dr.y1;
        create({ type: tool.shape, x, y, w, h, points: [[dr.x0, dr.y0], [x1, y1]], stroke: d.shape.stroke || "#111827", stroke_width: d.shape.stroke_width, opacity: d.shape.opacity });
        return;
      }
      if (click) { w = 120; h = 80; }
      create({ type: tool.shape, x, y, w, h, stroke: d.shape.stroke, fill: d.shape.fill, stroke_width: d.shape.stroke_width, opacity: d.shape.opacity });
    } else if (tool.kind === "whiteout" || tool.kind === "redact") {
      if (click) { w = 120; h = 24; }
      create({ type: tool.kind, x, y, w, h, fill: tool.kind === "whiteout" ? d.whiteout : "#000000" });
    } else if (tool.kind === "link") {
      if (click) { w = 120; h = 18; }
      create({ type: "link", x, y, w, h, url: "", target_page: 0 });
    } else if (tool.kind === "form") {
      const square = tool.field === "checkbox" || tool.field === "radio";
      if (click || square) { w = square ? 14 : tool.field === "listbox" ? 140 : 170; h = square ? 14 : tool.field === "listbox" ? 60 : 22; }
      create({ type: "field", x, y, w, h, field_type: tool.field, name: "", size: 11, color: "#000000",
        options: tool.field === "dropdown" || tool.field === "listbox" ? ["Option 1", "Option 2"] : [], value: null });
    } else if (tool.kind === "annotate") {
      if (click) return;
      const rects = markRects(info, [x, y, x + w, y + h]);
      create({ type: tool.mark as "highlight", x, y, w, h, rects, color: d.mark[tool.mark as "highlight"], opacity: tool.mark === "highlight" ? 0.45 : 1 });
    }
  };

  const editedLines = new Set(objects.filter((o) => o.type === "text_edit").map((o) => o.ubbox?.join(",")));
  const editedImages = new Set(objects.filter((o) => o.type === "image_edit").map((o) => o.xref));
  const editedLinks = new Set(objects.filter((o) => o.type === "link_edit").map((o) => o.index));
  const cursor = tool.kind === "select" || tool.kind === "edit" ? "default" : tool.kind === "text" ? "text" : "crosshair";

  const cropPreview = (img: InspectImage): string => {
    const c = canvas.current;
    if (!c || !c.width) return "";
    const s = c.width / width;
    const [x0, y0, x1, y1] = img.bbox;
    const out = document.createElement("canvas");
    out.width = Math.max(1, Math.round((x1 - x0) * s)); out.height = Math.max(1, Math.round((y1 - y0) * s));
    out.getContext("2d")!.drawImage(c, x0 * s, y0 * s, out.width, out.height, 0, 0, out.width, out.height);
    return out.toDataURL("image/png");
  };

  return (
    <div ref={holder} data-page-overlay className="relative sheet mx-auto select-none" style={{ width: width * z, height: height * z, cursor, touchAction: draft ? "none" : undefined }}
      onPointerDown={onPointerDown} onPointerMove={onPointerMove} onPointerUp={onPointerUp} aria-label={`Page ${index + 1}`} role="region">
      <canvas ref={canvas} className="absolute inset-0 block" data-base="1" />
      <div className="absolute inset-0" data-base="1" />

      {/* existing text lines (edit text mode) */}
      {tool.kind === "edit" && info?.lines.filter((l) => l.editable && !editedLines.has(l.ubbox.join(","))).map((l) => (
        <button key={l.id} className="absolute border border-transparent hover:border-[#2f5bd3] hover:bg-[#2f5bd3]/10 rounded-[2px] cursor-text"
          style={{ left: l.bbox[0] * z - 1, top: l.bbox[1] * z - 1, width: (l.bbox[2] - l.bbox[0]) * z + 2, height: (l.bbox[3] - l.bbox[1]) * z + 2 }}
          onPointerDown={(e) => e.stopPropagation()} onClick={() => p.onExistingText(l)} aria-label={`Edit text: ${l.text}`} />
      ))}
      {/* existing links */}
      {tool.kind === "link" && info?.links.filter((l) => !editedLinks.has(l.index)).map((l) => (
        <button key={l.index} className="absolute border-2 border-dashed border-cat-security/70 bg-cat-security/5 hover:bg-cat-security/15"
          style={{ left: l.rect[0] * z, top: l.rect[1] * z, width: (l.rect[2] - l.rect[0]) * z, height: (l.rect[3] - l.rect[1]) * z }}
          onPointerDown={(e) => e.stopPropagation()} onClick={() => p.onExistingLink(l)}
          aria-label={`Edit link ${l.uri || (l.target ? `to page ${l.target}` : "")}`} title={l.uri || (l.target ? `Page ${l.target}` : "")} />
      ))}
      {/* existing images (select mode) */}
      {tool.kind === "select" && info?.images.filter((im) => !editedImages.has(im.xref)).map((im) => (
        <button key={im.xref} className="absolute border border-transparent hover:border-dashed hover:border-[#2f5bd3]"
          style={{ left: im.bbox[0] * z, top: im.bbox[1] * z, width: (im.bbox[2] - im.bbox[0]) * z, height: (im.bbox[3] - im.bbox[1]) * z }}
          onPointerDown={(e) => e.stopPropagation()} onClick={() => p.onExistingImage(im, cropPreview(im))} aria-label="Select image" />
      ))}
      {/* fillable form fields */}
      {info?.widgets.map((w) => {
        const v = w.xref in p.fieldValues ? p.fieldValues[w.xref] : w.value;
        const style: React.CSSProperties = { left: w.rect[0] * z, top: w.rect[1] * z, width: (w.rect[2] - w.rect[0]) * z, height: (w.rect[3] - w.rect[1]) * z,
          fontSize: Math.max(8, Math.min((w.rect[3] - w.rect[1]) * 0.65, w.font_size || 11)) * z };
        const cls = "absolute bg-[#e8eeff]/80 border border-[#7b8bb8] focus:bg-white focus:outline-2 focus:outline-[#2f5bd3]";
        const stop = (e: React.PointerEvent) => e.stopPropagation();
        if (w.type === "checkbox" || w.type === "radiobutton")
          return <input key={w.xref} type="checkbox" className={cls} style={style} checked={v !== false && v !== "Off" && v !== "" && v != null}
            disabled={w.readonly} aria-label={w.label || w.name} onPointerDown={stop} onChange={(e) => p.onFieldValue(w, e.target.checked)} />;
        if (w.type === "combobox" || w.type === "listbox")
          return <select key={w.xref} className={cls} style={style} value={String(v ?? "")} disabled={w.readonly} aria-label={w.label || w.name}
            onPointerDown={stop} onChange={(e) => p.onFieldValue(w, e.target.value)}>
            {(w.options || []).map((o) => <option key={o}>{o}</option>)}</select>;
        if (w.type === "text")
          return w.multiline
            ? <textarea key={w.xref} className={`${cls} resize-none p-0.5`} style={style} value={String(v ?? "")} disabled={w.readonly} aria-label={w.label || w.name}
              onPointerDown={stop} onChange={(e) => p.onFieldValue(w, e.target.value)} />
            : <input key={w.xref} className={`${cls} px-0.5`} style={style} value={String(v ?? "")} disabled={w.readonly} maxLength={w.max_len || undefined}
              aria-label={w.label || w.name} onPointerDown={stop} onChange={(e) => p.onFieldValue(w, e.target.value)} />;
        return null;
      })}

      {objects.map((o) => (
        <ObjectView key={o.id} o={o} z={z} selected={p.selected === o.id} editing={p.editing === o.id} interactive
          onSelect={p.onSelect} onChange={p.onChange} onCommit={p.onCommit} onEdit={p.onEdit} />
      ))}

      {draft && !draft.pts && (
        tool.kind === "shape" && (tool.shape === "line" || tool.shape === "arrow")
          ? <svg className="absolute inset-0 pointer-events-none" width="100%" height="100%"><line x1={draft.x0 * z} y1={draft.y0 * z} x2={draft.x1 * z} y2={draft.y1 * z} stroke="#2f5bd3" strokeWidth={2} strokeDasharray="4 3" /></svg>
          : <div className="absolute pointer-events-none border-[1.5px] border-dashed border-[#2f5bd3] bg-[#2f5bd3]/10"
            style={{ left: Math.min(draft.x0, draft.x1) * z, top: Math.min(draft.y0, draft.y1) * z, width: Math.abs(draft.x1 - draft.x0) * z, height: Math.abs(draft.y1 - draft.y0) * z }} />
      )}
      {draft?.pts && (
        <svg className="absolute inset-0 pointer-events-none" width="100%" height="100%">
          <path d={draft.pts.map((q, i) => `${i ? "L" : "M"}${q[0] * z} ${q[1] * z}`).join(" ")} stroke={p.defaults.shape.stroke || "#111827"}
            strokeWidth={p.defaults.shape.stroke_width * z} fill="none" strokeLinecap="round" strokeLinejoin="round" />
        </svg>
      )}
      <div className="absolute -bottom-6 left-0 right-0 text-center text-xs text-ink-3 pointer-events-none">{index + 1}</div>
    </div>
  );
}

export const PageView = memo(PageViewImpl);
