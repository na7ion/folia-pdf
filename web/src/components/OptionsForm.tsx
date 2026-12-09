import { useEffect, useRef, useState, type ReactNode } from "react";
import { uploadFile, type FileRec } from "../lib/api";
import { useCaps } from "../lib/caps";
import { loadPdf, renderPage } from "../lib/pdf";
import { visibleFields, type Field, type Opts } from "../lib/tools";
import { Icon } from "./Icon";

type SetFn = (key: string, value: unknown) => void;

function FieldShell({ f, children, id }: { f: Field; children: ReactNode; id: string }) {
  return (
    <div className={f.half ? "col-span-1" : "col-span-2"}>
      {f.label && f.type !== "toggle" && <label className="field-label" htmlFor={id}>{f.label}</label>}
      {children}
      {f.help && f.type !== "toggle" && <p className="field-help" id={`${id}-help`}>{f.help}</p>}
    </div>
  );
}

function Segmented({ f, value, set, id }: { f: Field; value: unknown; set: SetFn; id: string }) {
  return (
    <div className="seg flex-wrap" role="group" aria-labelledby={id} id={id}>
      {f.options!.map((o) => (
        <button type="button" key={String(o.value)} aria-pressed={value === o.value} onClick={() => set(f.key, o.value)}>{o.label}</button>
      ))}
    </div>
  );
}

function Langs({ value, set, k }: { value: string[]; set: SetFn; k: string }) {
  const caps = useCaps();
  const langs = caps?.ocr_languages || [];
  const [q, setQ] = useState("");
  const shown = langs.filter((l) => !q || l.name.toLowerCase().includes(q.toLowerCase()));
  const toggle = (code: string) => {
    const next = value.includes(code) ? value.filter((c) => c !== code) : [...value, code].slice(0, 5);
    set(k, next.length ? next : value);
  };
  if (!langs.length) return <p className="text-sm text-danger">Text recognition isn't available on this server.</p>;
  return (
    <div className="rounded-lg border border-rule-2">
      <div className="flex flex-wrap gap-1.5 p-2 border-b border-rule">
        {value.map((c) => (
          <span key={c} className="inline-flex items-center gap-1 rounded-full bg-ink text-white text-xs font-semibold pl-2.5 pr-1 py-0.5">
            {langs.find((l) => l.code === c)?.name || c}
            <button type="button" onClick={() => toggle(c)} aria-label={`Remove ${c}`} className="rounded-full hover:bg-white/20 p-0.5"><Icon name="x" size={12} /></button>
          </span>
        ))}
      </div>
      <input className="w-full px-3 py-1.5 text-sm outline-none border-b border-rule" placeholder="Search languages" value={q}
        onChange={(e) => setQ(e.target.value)} aria-label="Search languages" />
      <ul className="max-h-40 overflow-auto py-1">
        {shown.map((l) => (
          <li key={l.code}>
            <label className="flex items-center gap-2 px-3 py-1 text-sm hover:bg-desk cursor-pointer">
              <input type="checkbox" checked={value.includes(l.code)} onChange={() => toggle(l.code)} /> {l.name}
            </label>
          </li>
        ))}
      </ul>
    </div>
  );
}

function ImagePick({ value, set, k }: { value: { $file: string; name?: string } | undefined; set: SetFn; k: string }) {
  const [busy, setBusy] = useState(false);
  const [err, setErr] = useState("");
  const [preview, setPreview] = useState<string | null>(null);
  return (
    <div className="flex items-center gap-3">
      {preview && <img src={preview} alt="" className="h-12 w-12 object-contain rounded border border-rule bg-desk" />}
      <label className="btn btn-secondary btn-sm">
        <input type="file" accept="image/png,image/jpeg,image/webp,image/gif" className="sr-only" onChange={async (e) => {
          const f = e.target.files?.[0];
          if (!f) return;
          setBusy(true); setErr("");
          try {
            const rec: FileRec = await uploadFile(f);
            if (rec.kind !== "image") throw new Error("Choose a PNG or JPG image.");
            set(k, { $file: rec.id, name: rec.name });
            setPreview(URL.createObjectURL(f));
          } catch (x) { setErr((x as Error).message); }
          setBusy(false);
        }} />
        <Icon name="image" size={16} /> {busy ? "Uploading…" : value ? "Change image" : "Choose image"}
      </label>
      {value?.name && <span className="text-sm text-ink-2 truncate">{value.name}</span>}
      {err && <span className="text-sm text-danger" role="alert">{err}</span>}
    </div>
  );
}

/** Draw a rectangle on the first page of a file. Value: fractions [x0,y0,x1,y1] or points. */
function AreaSelect({ file, value, set, k, units }: { file?: FileRec; value: number[] | undefined; set: SetFn; k: string; units: "fraction" | "points" }) {
  const canvas = useRef<HTMLCanvasElement>(null);
  const [size, setSize] = useState<{ w: number; h: number; pw: number; ph: number } | null>(null);
  const [drag, setDrag] = useState<{ x: number; y: number } | null>(null);
  const [page, setPage] = useState(0);
  const [pageCount, setPageCount] = useState(1);
  useEffect(() => {
    let live = true;
    if (!file || file.kind !== "pdf" || file.encrypted) return;
    (async () => {
      const doc = await loadPdf(file.id);
      setPageCount(doc.numPages);
      const p = await doc.getPage(page + 1);
      const vp = p.getViewport({ scale: 1 });
      const scale = Math.min(420 / vp.width, 520 / vp.height);
      if (!live || !canvas.current) return;
      await renderPage(p, canvas.current, scale);
      setSize({ w: vp.width * scale, h: vp.height * scale, pw: vp.width, ph: vp.height });
    })().catch(() => undefined);
    return () => { live = false; };
  }, [file, page]);
  if (!file) return <p className="text-sm text-ink-3">Add a PDF to select an area.</p>;
  const toPx = (v: number[]) => size ? (units === "fraction"
    ? [v[0] * size.w, v[1] * size.h, v[2] * size.w, v[3] * size.h]
    : v.map((x) => x * size.w / size.pw)) : [0, 0, 0, 0];
  const fromPx = (x0: number, y0: number, x1: number, y1: number) => {
    if (!size) return [];
    const r = [Math.min(x0, x1), Math.min(y0, y1), Math.max(x0, x1), Math.max(y0, y1)];
    return units === "fraction" ? [r[0] / size.w, r[1] / size.h, r[2] / size.w, r[3] / size.h].map((v) => +Math.max(0, Math.min(1, v)).toFixed(4))
      : r.map((v) => +(v * size.pw / size.w).toFixed(2));
  };
  const pos = (e: React.PointerEvent) => {
    const b = (e.currentTarget as HTMLElement).getBoundingClientRect();
    return { x: Math.max(0, Math.min(b.width, e.clientX - b.left)), y: Math.max(0, Math.min(b.height, e.clientY - b.top)) };
  };
  const px = value && value.length === 4 ? toPx(value) : null;
  return (
    <div>
      <div className="relative inline-block select-none touch-none cursor-crosshair bg-desk"
        onPointerDown={(e) => { (e.target as HTMLElement).setPointerCapture(e.pointerId); const p = pos(e); setDrag(p); set(k, fromPx(p.x, p.y, p.x, p.y)); }}
        onPointerMove={(e) => { if (drag) { const p = pos(e); set(k, fromPx(drag.x, drag.y, p.x, p.y)); } }}
        onPointerUp={() => setDrag(null)}>
        <canvas ref={canvas} className="block sheet" />
        {px && px[2] - px[0] > 2 && (
          <>
            <div className="absolute inset-0 pointer-events-none" style={{
              background: "rgba(24,32,44,.45)",
              clipPath: `polygon(0 0,100% 0,100% 100%,0 100%,0 ${px[1]}px,${px[0]}px ${px[1]}px,${px[0]}px ${px[3]}px,${px[2]}px ${px[3]}px,${px[2]}px ${px[1]}px,0 ${px[1]}px)`,
            }} />
            <div className="absolute border-2 border-mark pointer-events-none" style={{ left: px[0], top: px[1], width: px[2] - px[0], height: px[3] - px[1] }} />
          </>
        )}
      </div>
      {pageCount > 1 && (
        <div className="mt-2 flex items-center gap-2 text-sm">
          <button type="button" className="btn btn-ghost btn-sm" disabled={page === 0} onClick={() => setPage(page - 1)} aria-label="Previous page"><Icon name="chevronLeft" size={16} /></button>
          <span>Page {page + 1} of {pageCount}</span>
          <button type="button" className="btn btn-ghost btn-sm" disabled={page >= pageCount - 1} onClick={() => setPage(page + 1)} aria-label="Next page"><Icon name="chevronRight" size={16} /></button>
          <span className="text-ink-3">(preview only — the area applies to every selected page)</span>
        </div>
      )}
    </div>
  );
}

interface Bm { level: number; title: string; page: number }
function Bookmarks({ value, set, k, pages }: { value: Bm[]; set: SetFn; k: string; pages?: number | null }) {
  const update = (i: number, patch: Partial<Bm>) => set(k, value.map((b, j) => (j === i ? { ...b, ...patch } : b)));
  return (
    <div className="space-y-1.5">
      {value.length === 0 && <p className="text-sm text-ink-3">No bookmarks yet.</p>}
      {value.map((b, i) => (
        <div key={i} className="flex items-center gap-1.5" style={{ paddingLeft: (b.level - 1) * 16 }}>
          <input className="input !py-1 flex-1" value={b.title} aria-label={`Bookmark ${i + 1} title`} onChange={(e) => update(i, { title: e.target.value })} />
          <input type="number" min={1} max={pages || undefined} className="input !py-1 !w-16" value={b.page} aria-label={`Bookmark ${i + 1} page`}
            onChange={(e) => update(i, { page: Math.max(1, Number(e.target.value) || 1) })} />
          <button type="button" className="btn btn-ghost btn-sm !px-1.5" title="Outdent" aria-label="Move left" disabled={b.level <= 1} onClick={() => update(i, { level: b.level - 1 })}><Icon name="chevronLeft" size={15} /></button>
          <button type="button" className="btn btn-ghost btn-sm !px-1.5" title="Indent" aria-label="Move right" disabled={i === 0 || b.level > value[i - 1].level} onClick={() => update(i, { level: b.level + 1 })}><Icon name="chevronRight" size={15} /></button>
          <button type="button" className="btn btn-ghost btn-sm !px-1.5" aria-label="Delete bookmark" onClick={() => set(k, value.filter((_, j) => j !== i))}><Icon name="trash" size={15} /></button>
        </div>
      ))}
      <button type="button" className="btn btn-secondary btn-sm" onClick={() => set(k, [...value, { level: 1, title: "New bookmark", page: 1 }])}>
        <Icon name="plus" size={15} /> Add bookmark
      </button>
    </div>
  );
}

const POS = ["top-left", "top-center", "top-right", "bottom-left", "bottom-center", "bottom-right"];
function Positions({ value, set, k }: { value: Record<string, string>; set: SetFn; k: string }) {
  return (
    <div className="rounded-lg border border-rule-2 bg-desk p-2">
      <div className="sheet rounded-[2px] p-2 grid grid-cols-3 gap-1.5">
        {POS.map((p, i) => (
          <div key={p} className={i === 3 ? "col-span-1 mt-14" : i > 3 ? "mt-14" : ""}>
            <input className="input !py-1 !text-[13px]" placeholder={p.replace("-", " ").replace("center", "centre")}
              aria-label={`Text at ${p}`} value={value[p] || ""} onChange={(e) => set(k, { ...value, [p]: e.target.value })} />
          </div>
        ))}
      </div>
    </div>
  );
}

const PERMS = [
  ["allow_print", "Print"], ["allow_print_high", "Print in high quality"], ["allow_copy", "Copy text and images"],
  ["allow_modify", "Edit the document"], ["allow_annotate", "Add comments"], ["allow_forms", "Fill in forms"],
  ["allow_assemble", "Insert, delete and rotate pages"], ["allow_accessibility", "Use screen readers"],
] as const;
function Permissions({ value, set, k }: { value: Record<string, boolean>; set: SetFn; k: string }) {
  return (
    <div className="grid grid-cols-1 sm:grid-cols-2 gap-x-4 gap-y-1">
      {PERMS.map(([key, label]) => (
        <label key={key} className="flex items-center gap-2 text-sm py-0.5">
          <input type="checkbox" checked={value[key] !== false} onChange={(e) => set(k, { ...value, [key]: e.target.checked })} /> {label}
        </label>
      ))}
    </div>
  );
}

function Pairs({ value, set, k }: { value: { find: string; replace: string }[]; set: SetFn; k: string }) {
  const update = (i: number, patch: Partial<{ find: string; replace: string }>) => set(k, value.map((p, j) => (j === i ? { ...p, ...patch } : p)));
  return (
    <div className="space-y-2">
      {value.map((p, i) => (
        <div key={i} className="grid grid-cols-[1fr_1fr_auto] gap-1.5 items-center">
          <input className="input" placeholder="Find" value={p.find} aria-label={`Find ${i + 1}`} onChange={(e) => update(i, { find: e.target.value })} />
          <input className="input" placeholder="Replace with" value={p.replace} aria-label={`Replace ${i + 1}`} onChange={(e) => update(i, { replace: e.target.value })} />
          <button type="button" className="btn btn-ghost btn-sm" aria-label="Remove" disabled={value.length < 2} onClick={() => set(k, value.filter((_, j) => j !== i))}><Icon name="x" size={15} /></button>
        </div>
      ))}
      <button type="button" className="btn btn-secondary btn-sm" onClick={() => set(k, [...value, { find: "", replace: "" }])}><Icon name="plus" size={15} /> Add another</button>
    </div>
  );
}

export function FieldInput({ f, o, set, file, idPrefix = "opt" }: { f: Field; o: Opts; set: SetFn; file?: FileRec; idPrefix?: string }) {
  const id = `${idPrefix}-${f.key}-${f.type}`;
  const v = o[f.key];
  switch (f.type) {
    case "select":
      return (
        <select id={id} className="input" value={String(v ?? "")}
          onChange={(e) => { const opt = f.options!.find((x) => String(x.value) === e.target.value); set(f.key, opt ? opt.value : e.target.value); }}>
          {f.options!.map((x) => <option key={String(x.value)} value={String(x.value)}>{x.label}</option>)}
        </select>
      );
    case "segmented":
      return <Segmented f={f} value={v} set={set} id={id} />;
    case "toggle":
      return (
        <label className="flex items-start gap-2.5 py-1 cursor-pointer">
          <input id={id} type="checkbox" className="mt-[3px] h-4 w-4 shrink-0" checked={!!v} onChange={(e) => set(f.key, e.target.checked)} />
          <span><span className="text-sm text-ink">{f.label}</span>{f.help && <span className="block field-help !mt-0.5">{f.help}</span>}</span>
        </label>
      );
    case "number":
      return (
        <div className="flex items-center gap-2">
          <input id={id} type="number" className="input" value={v === undefined || v === null ? "" : String(v)} min={f.min} max={f.max} step={f.step ?? "any"}
            onChange={(e) => set(f.key, e.target.value === "" ? "" : Number(e.target.value))} />
          {f.unit && <span className="text-sm text-ink-3 shrink-0">{f.unit}</span>}
        </div>
      );
    case "slider":
      return (
        <div className="flex items-center gap-3">
          <input id={id} type="range" className="flex-1" min={f.min} max={f.max} step={f.step} value={Number(v ?? f.default)}
            onChange={(e) => set(f.key, Number(e.target.value))} />
          <output htmlFor={id} className="text-sm font-semibold tabular-nums w-20 text-right">
            {f.max !== undefined && f.max <= 1 && f.min !== undefined && f.min >= 0 && !f.unit ? `${Math.round(Number(v) * 100)}%`
              : f.unit === "of page" ? `${Math.round(Number(v) * 100)}% ${f.unit}` : `${v}${f.unit && f.unit !== "°" ? " " : ""}${f.unit ?? ""}`}
          </output>
        </div>
      );
    case "text":
    case "pages":
      return <div className="flex items-center gap-2"><input id={id} type="text" className="input" value={String(v ?? "")} placeholder={f.placeholder}
        onChange={(e) => set(f.key, e.target.value)} />{f.unit && <span className="text-sm text-ink-3">{f.unit}</span>}</div>;
    case "password":
      return <input id={id} type="password" autoComplete="new-password" className="input" value={String(v ?? "")} onChange={(e) => set(f.key, e.target.value)} />;
    case "textarea":
      return <textarea id={id} className="input font-mono !text-[13px] min-h-28" value={String(v ?? "")} placeholder={f.placeholder} onChange={(e) => set(f.key, e.target.value)} />;
    case "color":
      return (
        <div className="flex items-center gap-2">
          <input id={id} type="color" className="h-9 w-12 rounded border border-rule-2 bg-paper p-0.5" value={String(v ?? "#000000")} onChange={(e) => set(f.key, e.target.value)} />
          <span className="text-sm text-ink-3 font-mono">{String(v ?? "")}</span>
        </div>
      );
    case "langs":
      return <Langs value={(v as string[]) || ["eng"]} set={set} k={f.key} />;
    case "image":
      return <ImagePick value={v as { $file: string; name?: string } | undefined} set={set} k={f.key} />;
    case "area":
      return <AreaSelect file={file} value={v as number[] | undefined} set={set} k={f.key} units={f.units || "fraction"} />;
    case "bookmarks":
      return <Bookmarks value={(v as Bm[]) || []} set={set} k={f.key} pages={file?.pages} />;
    case "positions":
      return <Positions value={(v as Record<string, string>) || {}} set={set} k={f.key} />;
    case "permissions":
      return <Permissions value={(v as Record<string, boolean>) || {}} set={set} k={f.key} />;
    case "pairs":
      return <Pairs value={(v as { find: string; replace: string }[]) || [{ find: "", replace: "" }]} set={set} k={f.key} />;
    case "checks": {
      const list = (v as string[]) || [];
      return (
        <div className="grid sm:grid-cols-2 gap-x-4">
          {f.options!.map((x) => (
            <label key={String(x.value)} className="flex items-center gap-2 text-sm py-0.5">
              <input type="checkbox" checked={list.includes(String(x.value))} onChange={(e) => {
                const val = String(x.value);
                let next = e.target.checked ? [...list.filter((y) => y !== "all"), val] : list.filter((y) => y !== val);
                if (val === "all" && e.target.checked) next = ["all"];
                set(f.key, next.length ? next : ["all"]);
              }} /> {x.label}
            </label>
          ))}
        </div>
      );
    }
  }
}

export function OptionsForm({ fields, o, set, file, idPrefix }: { fields: Field[]; o: Opts; set: SetFn; file?: FileRec; idPrefix?: string }) {
  const shown = visibleFields(fields, o);
  if (!shown.length) return null;
  return (
    <div className="grid grid-cols-2 gap-x-3 gap-y-4">
      {shown.map((f) => (
        <FieldShell key={`${f.key}-${f.type}-${f.label}`} f={f} id={`${idPrefix || "opt"}-${f.key}-${f.type}`}>
          <FieldInput f={f} o={o} set={set} file={file} idPrefix={idPrefix} />
        </FieldShell>
      ))}
    </div>
  );
}
