import type { ReactNode } from "react";
import { Icon } from "../components/Icon";
import type { Defaults, EdObj, FontFamily, Tool } from "./types";

function Row({ label, children }: { label: string; children: ReactNode }) {
  return (
    <div className="space-y-1">
      <div className="text-[12.5px] font-semibold text-ink-2">{label}</div>
      {children}
    </div>
  );
}

function ColorPick({ value, onChange, allowNone, label }: { value: string | null | undefined; onChange: (v: string | null) => void; allowNone?: boolean; label: string }) {
  const swatches = ["#000000", "#ffffff", "#d32f2f", "#1d4ed8", "#15803d", "#f59e0b", "#7c3aed", "#ffeb3b"];
  return (
    <div className="flex flex-wrap items-center gap-1.5">
      {allowNone && (
        <button aria-label={`No ${label}`} aria-pressed={!value} onClick={() => onChange(null)}
          className={`h-6 w-6 rounded border ${!value ? "ring-2 ring-ink" : "border-rule-2"} bg-[linear-gradient(135deg,transparent_45%,#d32f2f_45%,#d32f2f_55%,transparent_55%)]`} />
      )}
      {swatches.map((c) => (
        <button key={c} aria-label={`${label} ${c}`} aria-pressed={value?.toLowerCase() === c} onClick={() => onChange(c)}
          className={`h-6 w-6 rounded border border-rule-2 ${value?.toLowerCase() === c ? "ring-2 ring-ink ring-offset-1" : ""}`} style={{ background: c }} />
      ))}
      <input type="color" aria-label={`Custom ${label}`} value={value || "#000000"} onChange={(e) => onChange(e.target.value)} className="h-6 w-8 rounded border border-rule-2 bg-paper p-0" />
    </div>
  );
}

function TextControls({ v, set }: { v: Partial<EdObj>; set: (p: Partial<EdObj>) => void }) {
  return (
    <>
      <Row label="Font">
        <div className="flex gap-2">
          <select className="input !py-1" value={v.font} onChange={(e) => set({ font: e.target.value as FontFamily })} aria-label="Font">
            <option value="helvetica">Helvetica</option><option value="times">Times</option><option value="courier">Courier</option>
          </select>
          <input type="number" className="input !py-1 !w-20" min={4} max={300} value={Math.round((v.size || 12) * 10) / 10}
            onChange={(e) => set({ size: Math.max(4, Number(e.target.value) || 12) })} aria-label="Font size" />
        </div>
      </Row>
      <div className="flex gap-1">
        <button className={`btn btn-sm ${v.bold ? "btn-primary" : "btn-secondary"}`} aria-pressed={!!v.bold} aria-label="Bold" onClick={() => set({ bold: !v.bold })}><Icon name="bold" size={15} /></button>
        <button className={`btn btn-sm ${v.italic ? "btn-primary" : "btn-secondary"}`} aria-pressed={!!v.italic} aria-label="Italic" onClick={() => set({ italic: !v.italic })}><Icon name="italic" size={15} /></button>
        {v.underline !== undefined && (
          <button className={`btn btn-sm ${v.underline ? "btn-primary" : "btn-secondary"}`} aria-pressed={!!v.underline} aria-label="Underline" onClick={() => set({ underline: !v.underline })}><Icon name="underline" size={15} /></button>
        )}
        {v.align !== undefined && (["left", "center", "right"] as const).map((a) => (
          <button key={a} className={`btn btn-sm ${v.align === a ? "btn-primary" : "btn-secondary"}`} aria-pressed={v.align === a} aria-label={`Align ${a}`}
            onClick={() => set({ align: a })}><Icon name={a === "left" ? "alignLeft" : a === "center" ? "alignCenter" : "alignRight"} size={15} /></button>
        ))}
      </div>
      <Row label="Colour"><ColorPick label="text colour" value={v.color} onChange={(c) => set({ color: c || "#000000" })} /></Row>
    </>
  );
}

const HELP: Record<string, string> = {
  select: "Click anything you added to move, resize or rotate it. Click an existing image to move or delete it.",
  edit: "Click a line of text to change it. The new text uses the closest standard font.",
  text: "Click where you want to type.",
  image: "Click on a page to place an image.",
  sign: "Click on a page to place your signature.",
  link: "Drag to make an area clickable, or click an existing link to change it.",
  form: "Drag to draw a form field.",
  shape: "Drag on the page to draw.",
  annotate: "Drag across text to mark it. Notes are placed with a click.",
  whiteout: "Drag over anything you want to cover with white.",
  redact: "Drag over content to remove it permanently when you apply changes.",
};

export function Properties({ obj, tool, defaults, setDefaults, onChange, onDelete, onDuplicate, pageCount, onChangeSignature }: {
  obj: EdObj | null; tool: Tool; defaults: Defaults; setDefaults: (d: Defaults) => void;
  onChange: (patch: Partial<EdObj>) => void; onDelete: () => void; onDuplicate: () => void; pageCount: number; onChangeSignature: () => void;
}) {
  if (!obj) {
    return (
      <div className="space-y-4">
        <p className="text-sm text-ink-2">{HELP[tool.kind]}</p>
        {tool.kind === "text" && <TextControls v={defaults.text} set={(p) => setDefaults({ ...defaults, text: { ...defaults.text, ...p } as Defaults["text"] })} />}
        {tool.kind === "shape" && (
          <>
            <Row label="Line colour"><ColorPick label="line colour" allowNone={tool.shape !== "line" && tool.shape !== "arrow" && tool.shape !== "ink"} value={defaults.shape.stroke}
              onChange={(c) => setDefaults({ ...defaults, shape: { ...defaults.shape, stroke: c } })} /></Row>
            {(tool.shape === "rect" || tool.shape === "ellipse") && (
              <Row label="Fill"><ColorPick label="fill" allowNone value={defaults.shape.fill} onChange={(c) => setDefaults({ ...defaults, shape: { ...defaults.shape, fill: c } })} /></Row>
            )}
            <Row label={`Line width: ${defaults.shape.stroke_width} pt`}>
              <input type="range" min={0.5} max={12} step={0.5} value={defaults.shape.stroke_width} className="w-full" aria-label="Line width"
                onChange={(e) => setDefaults({ ...defaults, shape: { ...defaults.shape, stroke_width: Number(e.target.value) } })} />
            </Row>
          </>
        )}
        {tool.kind === "annotate" && tool.mark !== "note" && (
          <Row label="Colour"><ColorPick label="mark colour" value={defaults.mark[tool.mark]}
            onChange={(c) => setDefaults({ ...defaults, mark: { ...defaults.mark, [tool.mark]: c || "#ffeb3b" } })} /></Row>
        )}
        {tool.kind === "whiteout" && <Row label="Cover colour"><ColorPick label="cover colour" value={defaults.whiteout} onChange={(c) => setDefaults({ ...defaults, whiteout: c || "#ffffff" })} /></Row>}
        {tool.kind === "sign" && <button className="btn btn-secondary btn-sm" onClick={onChangeSignature}><Icon name="sign" size={15} /> Create a new signature</button>}
      </div>
    );
  }

  const set = onChange;
  const t = obj.type;
  const label: Record<string, string> = {
    text: "Text", text_edit: "Edited text", image: "Image", image_edit: "Existing image", rect: "Rectangle", ellipse: "Ellipse", line: "Line",
    arrow: "Arrow", ink: "Drawing", whiteout: "Whiteout", redact: "Redaction", highlight: "Highlight", underline: "Underline", strike: "Strike-out",
    note: "Comment", link: "Link", link_edit: "Existing link", field: "Form field",
  };
  return (
    <div className="space-y-4">
      <div className="flex items-center justify-between">
        <h3 className="font-semibold">{label[t] || t}</h3>
        <div className="flex gap-1">
          {!["text_edit", "image_edit", "link_edit"].includes(t) && <button className="btn btn-ghost btn-sm" onClick={onDuplicate} aria-label="Duplicate"><Icon name="copy" size={16} /></button>}
          <button className="btn btn-ghost btn-sm text-danger" onClick={onDelete} aria-label="Delete"><Icon name="trash" size={16} /></button>
        </div>
      </div>
      {(t === "text" || t === "text_edit") && <TextControls v={obj} set={set} />}
      {t === "text_edit" && <p className="field-help">Double-click the text on the page to change the words. Delete removes your change and restores the original.</p>}
      {t === "text" && <p className="field-help">Double-click the box on the page to type.</p>}
      {(t === "rect" || t === "ellipse" || t === "line" || t === "arrow" || t === "ink") && (
        <>
          <Row label="Line colour"><ColorPick label="line colour" allowNone={t === "rect" || t === "ellipse"} value={obj.stroke} onChange={(c) => set({ stroke: c })} /></Row>
          {(t === "rect" || t === "ellipse") && <Row label="Fill"><ColorPick label="fill" allowNone value={obj.fill} onChange={(c) => set({ fill: c })} /></Row>}
          <Row label={`Line width: ${obj.stroke_width} pt`}>
            <input type="range" min={0.5} max={12} step={0.5} value={obj.stroke_width || 1} className="w-full" aria-label="Line width" onChange={(e) => set({ stroke_width: Number(e.target.value) })} />
          </Row>
        </>
      )}
      {(t === "whiteout" || t === "redact") && <Row label="Colour"><ColorPick label="colour" value={obj.fill} onChange={(c) => set({ fill: c || (t === "redact" ? "#000000" : "#ffffff") })} /></Row>}
      {t === "redact" && <p className="field-help">Everything under this box (text, images and drawings) is permanently removed from the file.</p>}
      {(t === "highlight" || t === "underline" || t === "strike" || t === "note") && (
        <Row label="Colour"><ColorPick label="colour" value={obj.color} onChange={(c) => set({ color: c || "#ffeb3b" })} /></Row>
      )}
      {t === "note" && (
        <Row label="Comment"><textarea className="input min-h-24" value={obj.text || ""} onChange={(e) => set({ text: e.target.value })} aria-label="Comment text" /></Row>
      )}
      {(t === "image" || t === "rect" || t === "ellipse" || t === "line" || t === "arrow" || t === "ink" || t === "text") && (
        <Row label={`Opacity: ${Math.round((obj.opacity ?? 1) * 100)}%`}>
          <input type="range" min={0.1} max={1} step={0.05} value={obj.opacity ?? 1} className="w-full" aria-label="Opacity" onChange={(e) => set({ opacity: Number(e.target.value) })} />
        </Row>
      )}
      {(t === "text" || t === "image" || t === "rect" || t === "ellipse" || t === "image_edit" || t === "whiteout") && (
        <Row label="Rotation">
          <div className="flex items-center gap-2">
            <input type="number" className="input !py-1 !w-24" value={obj.rotation || 0} onChange={(e) => set({ rotation: ((Number(e.target.value) % 360) + 360) % 360 })} aria-label="Rotation in degrees" />
            <span className="text-sm text-ink-3">degrees</span>
          </div>
        </Row>
      )}
      {(t === "link" || t === "link_edit") && !obj.delete && (
        <>
          <Row label="Opens">
            <div className="seg">
              <button aria-pressed={!obj.target_page} onClick={() => set({ target_page: 0, url: obj.url || "https://" })}>Web address</button>
              <button aria-pressed={!!obj.target_page} onClick={() => set({ target_page: 1, url: "" })}>Page</button>
            </div>
          </Row>
          {obj.target_page ? (
            <Row label="Page number"><input type="number" min={1} max={pageCount} className="input" value={obj.target_page} onChange={(e) => set({ target_page: Math.max(1, Math.min(pageCount, Number(e.target.value) || 1)) })} aria-label="Target page" /></Row>
          ) : (
            <Row label="Address"><input className="input" value={obj.url || ""} placeholder="https://example.com" onChange={(e) => set({ url: e.target.value })} aria-label="Link address" /></Row>
          )}
        </>
      )}
      {t === "link_edit" && (
        <button className="btn btn-secondary btn-sm" onClick={() => set({ delete: !obj.delete })}>{obj.delete ? "Keep this link" : "Remove this link"}</button>
      )}
      {t === "image_edit" && (
        <button className="btn btn-secondary btn-sm" onClick={() => set({ delete: !obj.delete })}>{obj.delete ? "Keep this image" : "Remove image from page"}</button>
      )}
      {t === "field" && (
        <>
          <Row label="Field name"><input className="input" value={obj.name || ""} placeholder={`${obj.field_type}_field`} onChange={(e) => set({ name: e.target.value })} aria-label="Field name" /></Row>
          {(obj.field_type === "dropdown" || obj.field_type === "listbox") && (
            <Row label="Choices (one per line)">
              <textarea className="input min-h-24" value={(obj.options || []).join("\n")} onChange={(e) => set({ options: e.target.value.split("\n") })} aria-label="Choices" />
            </Row>
          )}
          {obj.field_type === "text" && (
            <>
              <Row label="Default text"><input className="input" value={String(obj.value ?? "")} onChange={(e) => set({ value: e.target.value })} aria-label="Default text" /></Row>
              <label className="flex items-center gap-2 text-sm"><input type="checkbox" checked={!!obj.multiline} onChange={(e) => set({ multiline: e.target.checked })} /> Several lines</label>
            </>
          )}
          {(obj.field_type === "checkbox" || obj.field_type === "radio") && (
            <label className="flex items-center gap-2 text-sm"><input type="checkbox" checked={!!obj.value} onChange={(e) => set({ value: e.target.checked })} /> Ticked by default</label>
          )}
          <label className="flex items-center gap-2 text-sm"><input type="checkbox" checked={!!obj.required} onChange={(e) => set({ required: e.target.checked })} /> Required</label>
        </>
      )}
      {obj.w > 0 && t !== "line" && t !== "arrow" && t !== "ink" && (
        <div className="grid grid-cols-4 gap-1.5 text-[12px] text-ink-3 tabular-nums">
          {(["x", "y", "w", "h"] as const).map((k) => (
            <label key={k} className="space-y-0.5"><span>{k}</span>
              <input type="number" className="input !px-1.5 !py-0.5 !text-[12px]" value={Math.round(obj[k] * 10) / 10}
                onChange={(e) => set({ [k]: Number(e.target.value) } as Partial<EdObj>)} aria-label={k} />
            </label>
          ))}
        </div>
      )}
    </div>
  );
}
