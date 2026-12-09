import { useCallback, useEffect, useMemo, useRef, useState } from "react";
import { Link, useLocation } from "react-router-dom";
import { Dropzone, useFiles } from "../components/files";
import { Icon } from "../components/Icon";
import { Brand } from "../components/Layout";
import { ResultsPanel } from "../components/Results";
import { ObjectView } from "../editor/ObjectView";
import { PageView } from "../editor/PageView";
import { Properties } from "../editor/Properties";
import { SignatureModal } from "../editor/SignatureModal";
import { oid, toItem, type Defaults, type EdObj, type Tool } from "../editor/types";
import { api, runJob, type FileRec, type InspectImage, type InspectLine, type InspectLink, type InspectPage, type InspectWidget, type Job } from "../lib/api";
import { forgetPdf, loadPdf, pageThumb, type PDFDocumentProxy } from "../lib/pdf";
import type { EditorMode, ToolDef } from "../lib/tools";
import { CapabilityNotice, ToolHeader } from "./ToolPage";

void ObjectView;

const initialTool = (m?: EditorMode): Tool => {
  switch (m) {
    case "edit": return { kind: "edit" };
    case "text": return { kind: "text" };
    case "sign": return { kind: "sign" };
    case "link": return { kind: "link" };
    case "form": return { kind: "form", field: "text" };
    case "shape": return { kind: "shape", shape: "rect" };
    case "annotate": return { kind: "annotate", mark: "highlight" };
    case "whiteout": return { kind: "whiteout" };
    case "redact": return { kind: "redact" };
    default: return { kind: "select" };
  }
};

const DEFAULTS: Defaults = {
  text: { font: "helvetica", size: 14, color: "#000000", bold: false, italic: false, underline: false, align: "left" },
  shape: { stroke: "#d32f2f", fill: null, stroke_width: 2, opacity: 1 },
  mark: { highlight: "#ffeb3b", underline: "#1d4ed8", strike: "#d32f2f" },
  whiteout: "#ffffff",
};

interface Hist { past: EdObj[][]; present: EdObj[]; future: EdObj[][] }

function ThumbButton({ file, index, active, onClick }: { file: FileRec; index: number; active: boolean; onClick: () => void }) {
  const [url, setUrl] = useState<string | null>(null);
  const ref = useRef<HTMLButtonElement>(null);
  useEffect(() => {
    let live = true;
    const io = new IntersectionObserver(([e]) => {
      if (e.isIntersecting) { pageThumb(file.id, index, 120).then((u) => live && setUrl(u)); io.disconnect(); }
    }, { rootMargin: "300px" });
    if (ref.current) io.observe(ref.current);
    return () => { live = false; io.disconnect(); };
  }, [file.id, index]);
  useEffect(() => { if (active) ref.current?.scrollIntoView({ block: "nearest" }); }, [active]);
  return (
    <button ref={ref} onClick={onClick} aria-label={`Go to page ${index + 1}`} aria-current={active ? "page" : undefined}
      className={`block w-full rounded-md p-1.5 ${active ? "bg-mark-soft ring-2 ring-ink" : "hover:bg-desk-2"}`}>
      <div className="h-[130px] flex items-center justify-center">
        {url ? <img src={url} alt="" className="max-h-full max-w-full sheet" /> : <div className="sheet h-full w-[92px]" />}
      </div>
      <div className="mt-1 text-xs text-ink-2">{index + 1}</div>
    </button>
  );
}

type ToolBtn = { id: string; label: string; icon: string; tool: Tool };
const TOOLBAR: ToolBtn[] = [
  { id: "select", label: "Select", icon: "cursor", tool: { kind: "select" } },
  { id: "edit", label: "Edit text", icon: "text", tool: { kind: "edit" } },
  { id: "text", label: "Add text", icon: "plus", tool: { kind: "text" } },
  { id: "image", label: "Image", icon: "image", tool: { kind: "image" } },
  { id: "sign", label: "Sign", icon: "sign", tool: { kind: "sign" } },
  { id: "link", label: "Links", icon: "link", tool: { kind: "link" } },
  { id: "form", label: "Forms", icon: "form", tool: { kind: "form", field: "text" } },
  { id: "shape", label: "Shapes", icon: "rect", tool: { kind: "shape", shape: "rect" } },
  { id: "annotate", label: "Annotate", icon: "highlight", tool: { kind: "annotate", mark: "highlight" } },
  { id: "whiteout", label: "Whiteout", icon: "whiteout", tool: { kind: "whiteout" } },
  { id: "redact", label: "Redact", icon: "redact", tool: { kind: "redact" } },
];
const SUBTOOLS: Record<string, { label: string; icon: string; tool: Tool }[]> = {
  shape: [
    { label: "Rectangle", icon: "rect", tool: { kind: "shape", shape: "rect" } }, { label: "Ellipse", icon: "ellipse", tool: { kind: "shape", shape: "ellipse" } },
    { label: "Line", icon: "line", tool: { kind: "shape", shape: "line" } }, { label: "Arrow", icon: "arrow", tool: { kind: "shape", shape: "arrow" } },
    { label: "Freehand", icon: "pen", tool: { kind: "shape", shape: "ink" } },
  ],
  annotate: [
    { label: "Highlight", icon: "highlight", tool: { kind: "annotate", mark: "highlight" } }, { label: "Underline", icon: "underline", tool: { kind: "annotate", mark: "underline" } },
    { label: "Strike out", icon: "strike", tool: { kind: "annotate", mark: "strike" } }, { label: "Comment", icon: "note", tool: { kind: "annotate", mark: "note" } },
  ],
  form: [
    { label: "Text field", icon: "textfield", tool: { kind: "form", field: "text" } }, { label: "Checkbox", icon: "checkbox", tool: { kind: "form", field: "checkbox" } },
    { label: "Radio button", icon: "radio", tool: { kind: "form", field: "radio" } }, { label: "Dropdown", icon: "dropdown", tool: { kind: "form", field: "dropdown" } },
    { label: "List", icon: "menu", tool: { kind: "form", field: "listbox" } },
  ],
};
const sameTool = (a: Tool, b: Tool) => JSON.stringify(a) === JSON.stringify(b);

function FindReplace({ onClose, onRun, busy, result }: { onClose: () => void; onRun: (f: string, r: string, c: boolean, w: boolean) => void; busy: boolean; result: string }) {
  const [find, setFind] = useState("");
  const [rep, setRep] = useState("");
  const [mc, setMc] = useState(false);
  const [ww, setWw] = useState(false);
  return (
    <div className="fixed inset-0 z-[70] flex items-start justify-center bg-ink/30 pt-24 px-4" role="dialog" aria-modal="true" aria-label="Find and replace" onClick={onClose}>
      <form className="w-full max-w-md rounded-2xl bg-paper p-5 shadow-[var(--shadow-lift)] space-y-3" onClick={(e) => e.stopPropagation()}
        onSubmit={(e) => { e.preventDefault(); if (find) onRun(find, rep, mc, ww); }}>
        <div className="flex items-center justify-between"><h2 className="text-lg font-semibold">Find & replace</h2>
          <button type="button" className="btn btn-ghost btn-sm" onClick={onClose} aria-label="Close"><Icon name="x" size={16} /></button></div>
        <label className="block"><span className="field-label">Find</span><input autoFocus className="input" value={find} onChange={(e) => setFind(e.target.value)} /></label>
        <label className="block"><span className="field-label">Replace with</span><input className="input" value={rep} onChange={(e) => setRep(e.target.value)} /></label>
        <div className="flex gap-4 text-sm">
          <label className="flex items-center gap-2"><input type="checkbox" checked={mc} onChange={(e) => setMc(e.target.checked)} /> Match case</label>
          <label className="flex items-center gap-2"><input type="checkbox" checked={ww} onChange={(e) => setWw(e.target.checked)} /> Whole words</label>
        </div>
        <p className="field-help">Replaces every occurrence in the document. Your other unsaved changes are applied at the same time.</p>
        {result && <p className="text-sm font-semibold" role="status">{result}</p>}
        <div className="flex justify-end gap-2"><button type="button" className="btn btn-ghost" onClick={onClose}>Close</button>
          <button className="btn btn-primary" disabled={!find || busy}>{busy ? "Replacing…" : "Replace all"}</button></div>
      </form>
    </div>
  );
}

export default function Editor({ tool: toolDef }: { tool: ToolDef }) {
  const loc = useLocation();
  const initial = (loc.state as { files?: FileRec[] } | null)?.files?.filter((f) => f.kind === "pdf").slice(0, 1);
  const upload = useFiles(initial, { accept: ["pdf"], multiple: false });
  const [file, setFile] = useState<FileRec | null>(null);
  const [doc, setDoc] = useState<PDFDocumentProxy | null>(null);
  const [sizes, setSizes] = useState<{ w: number; h: number }[]>([]);
  const [loadError, setLoadError] = useState("");
  const [info, setInfo] = useState<Record<number, InspectPage>>({});
  const [hist, setHist] = useState<Hist>({ past: [], present: [], future: [] });
  const pending = useRef<EdObj[] | null>(null);
  const [selected, setSelected] = useState<string | null>(null);
  const [editing, setEditing] = useState<string | null>(null);
  const [tool, setTool] = useState<Tool>(() => initialTool(toolDef.editorMode));
  const [defaults, setDefaults] = useState<Defaults>(DEFAULTS);
  const [z, setZ] = useState(1);
  const [current, setCurrent] = useState(0);
  const [signatures, setSignatures] = useState<string[]>([]);
  const [sigModal, setSigModal] = useState<{ page: number; x: number; y: number } | null>(null);
  const [findOpen, setFindOpen] = useState(toolDef.editorMode === "find");
  const [findResult, setFindResult] = useState("");
  const [applying, setApplying] = useState<Job | null | "start">(null);
  const [result, setResult] = useState<Job | null>(null);
  const [error, setError] = useState("");
  const [showProps, setShowProps] = useState(false);
  const scroller = useRef<HTMLDivElement>(null);
  const imageInput = useRef<HTMLInputElement>(null);
  const placeAt = useRef<{ page: number; x: number; y: number } | null>(null);
  const visible = useRef(new Set<number>());
  const loading = useRef(new Set<number>());
  const objects = hist.present;

  // pick up the uploaded file
  useEffect(() => {
    const ready = upload.ready.find((f) => !f.encrypted);
    if (ready && ready.id !== file?.id && !file) setFile(ready);
  }, [upload.ready, file]);

  // load the document
  useEffect(() => {
    if (!file) return;
    let live = true;
    setDoc(null); setInfo({}); loading.current.clear(); setLoadError("");
    loadPdf(file.id).then(async (d) => {
      const s = await Promise.all(Array.from({ length: d.numPages }, async (_, i) => {
        const vp = (await d.getPage(i + 1)).getViewport({ scale: 1 });
        return { w: vp.width, h: vp.height };
      }));
      if (!live) return;
      setSizes(s); setDoc(d);
      const avail = (scroller.current?.clientWidth || 900) - 64;
      const maxW = Math.max(...s.map((x) => x.w));
      setZ(Math.max(0.3, Math.min(1.6, avail / maxW)));
    }).catch(() => live && setLoadError("This PDF could not be displayed."));
    return () => { live = false; };
  }, [file]);

  const loadInfo = useCallback((pages: number[]) => {
    if (!file) return;
    const todo = pages.filter((p) => !loading.current.has(p));
    if (!todo.length) return;
    todo.forEach((p) => loading.current.add(p));
    api.inspect(file.id, todo).then((r) => setInfo((prev) => ({ ...prev, ...Object.fromEntries(r.pages.map((pg) => [pg.page, pg])) })))
      .catch(() => todo.forEach((p) => loading.current.delete(p)));
  }, [file]);

  const onVisible = useCallback((i: number, vis: boolean) => {
    if (vis) visible.current.add(i); else visible.current.delete(i);
    if (vis) loadInfo([i]);
  }, [loadInfo]);

  // ---- history -------------------------------------------------------------
  const push = useCallback((fn: (o: EdObj[]) => EdObj[]) => {
    setHist((h) => ({ past: [...h.past.slice(-99), pending.current || h.present], present: fn(h.present), future: [] }));
    pending.current = null;
  }, []);
  const change = useCallback((id: string, patch: Partial<EdObj>, transient?: boolean) => {
    if (transient) {
      setHist((h) => {
        if (!pending.current) pending.current = h.present;
        return { ...h, present: h.present.map((o) => (o.id === id ? { ...o, ...patch } : o)) };
      });
    } else push((list) => list.map((o) => (o.id === id ? { ...o, ...patch } : o)));
  }, [push]);
  const commit = useCallback(() => {
    if (!pending.current) return;
    const before = pending.current;
    pending.current = null;
    setHist((h) => {
      // drop empty new text boxes
      const present = h.present.filter((o) => !(o.type === "text" && !(o.text || "").trim()));
      return { past: [...h.past.slice(-99), before], present, future: [] };
    });
  }, []);
  const create = useCallback((o: EdObj, edit?: boolean) => {
    push((list) => [...list, o]);
    setSelected(o.id);
    if (edit) { setEditing(o.id); pending.current = null; }
  }, [push]);
  const undo = () => setHist((h) => (h.past.length ? { past: h.past.slice(0, -1), present: h.past[h.past.length - 1], future: [h.present, ...h.future] } : h));
  const redo = () => setHist((h) => (h.future.length ? { past: [...h.past, h.present], present: h.future[0], future: h.future.slice(1) } : h));
  const remove = (id: string) => { push((l) => l.filter((o) => o.id !== id)); setSelected(null); setEditing(null); };
  const duplicate = (id: string) => {
    const o = objects.find((x) => x.id === id);
    if (!o) return;
    const c: EdObj = { ...structuredClone(o), id: oid(), x: o.x + 12, y: o.y + 12,
      points: o.points?.map((p) => [p[0] + 12, p[1] + 12]), paths: o.paths?.map((pa) => pa.map((p) => [p[0] + 12, p[1] + 12])),
      rects: o.rects?.map((r) => [r[0] + 12, r[1] + 12, r[2] + 12, r[3] + 12]) };
    create(c);
  };
  const onEdit = useCallback((id: string | null) => {
    setEditing(id);
    if (id) setHist((h) => { pending.current = pending.current || h.present; return h; });
  }, []);

  // ---- existing content ------------------------------------------------------
  const onExistingText = useCallback((l: InspectLine) => {
    const o: EdObj = { id: oid(), type: "text_edit", page: Number(l.id.split("-")[0]), x: l.bbox[0], y: l.bbox[1], w: l.bbox[2] - l.bbox[0], h: l.bbox[3] - l.bbox[1],
      rotation: 0, text: l.text, font: l.font, size: l.size, color: l.color, bold: l.bold, italic: l.italic, ubbox: l.ubbox, origin: l.origin, orig: l.bbox };
    push((list) => [...list, o]);
    setSelected(o.id); setEditing(o.id);
  }, [push]);
  const pageOfInfo = (pred: (p: InspectPage) => boolean) => Object.values(info).find(pred)?.page ?? current;
  const onExistingImage = useCallback((im: InspectImage, preview: string) => {
    const page = pageOfInfo((p) => p.images.some((x) => x.xref === im.xref && x.bbox.join() === im.bbox.join()));
    const o: EdObj = { id: oid(), type: "image_edit", page, x: im.bbox[0], y: im.bbox[1], w: im.bbox[2] - im.bbox[0], h: im.bbox[3] - im.bbox[1],
      rotation: 0, xref: im.xref, orig: im.bbox, preview };
    push((list) => [...list, o]);
    setSelected(o.id);
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [push, info, current]);
  const onExistingLink = useCallback((l: InspectLink) => {
    const page = pageOfInfo((p) => p.links.some((x) => x === l));
    const o: EdObj = { id: oid(), type: "link_edit", page, x: l.rect[0], y: l.rect[1], w: l.rect[2] - l.rect[0], h: l.rect[3] - l.rect[1], rotation: 0,
      index: l.index, url: l.kind === "uri" ? l.uri : "", target_page: l.kind === "page" ? l.target : 0 };
    push((list) => [...list, o]);
    setSelected(o.id);
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [push, info, current]);
  const onFieldValue = useCallback((w: InspectWidget, value: unknown) => {
    push((list) => {
      const rest = list.filter((o) => !(o.type === "field_value" && o.xref === w.xref));
      return [...rest, { id: oid(), type: "field_value", page: 0, x: 0, y: 0, w: 0, h: 0, rotation: 0, xref: w.xref, name: w.name, value: value as string }];
    });
  }, [push]);
  const fieldValues = useMemo(() => Object.fromEntries(objects.filter((o) => o.type === "field_value").map((o) => [o.xref!, o.value])), [objects]);

  // ---- images & signatures ----------------------------------------------------
  const placeImage = (dataUrl: string, at: { page: number; x: number; y: number }, maxW = 220) => {
    const img = new Image();
    img.onload = () => {
      const pw = sizes[at.page]?.w || 600;
      const w = Math.min(maxW, img.width * 0.75, pw * 0.8);
      const h = w * (img.height / img.width);
      create({ id: oid(), type: "image", page: at.page, x: Math.max(0, at.x - w / 2), y: Math.max(0, at.y - h / 2), w, h, rotation: 0, data: dataUrl, opacity: 1 });
      setTool({ kind: "select" });
    };
    img.src = dataUrl;
  };
  const centerOf = (page: number) => ({ page, x: (sizes[page]?.w || 600) / 2, y: (sizes[page]?.h || 800) / 3 });
  const onPlace = useCallback((kind: "sign" | "image", page: number, x: number, y: number) => {
    if (kind === "image") { placeAt.current = { page, x, y }; imageInput.current?.click(); return; }
    if (signatures.length) placeImage(signatures[signatures.length - 1], { page, x, y }, 170);
    else setSigModal({ page, x, y });
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [signatures, sizes]);

  const chooseTool = (t: Tool) => {
    setSelected(null); setEditing(null);
    if (t.kind === "image") { placeAt.current = centerOf(current); imageInput.current?.click(); }
    setTool(t);
  };

  // ---- keyboard -------------------------------------------------------------------
  useEffect(() => {
    const onKey = (e: KeyboardEvent) => {
      const el = e.target as HTMLElement;
      if (["INPUT", "TEXTAREA", "SELECT"].includes(el.tagName) || el.isContentEditable) return;
      const mod = e.ctrlKey || e.metaKey;
      if (mod && e.key.toLowerCase() === "z") { e.preventDefault(); if (e.shiftKey) redo(); else undo(); return; }
      if (mod && e.key.toLowerCase() === "y") { e.preventDefault(); redo(); return; }
      if (mod && (e.key === "=" || e.key === "+")) { e.preventDefault(); setZ((v) => Math.min(4, v * 1.2)); return; }
      if (mod && e.key === "-") { e.preventDefault(); setZ((v) => Math.max(0.25, v / 1.2)); return; }
      if (!selected) return;
      if (e.key === "Delete" || e.key === "Backspace") { e.preventDefault(); remove(selected); }
      if (e.key === "Escape") setSelected(null);
      if (e.key === "Enter") { const o = objects.find((x) => x.id === selected); if (o && (o.type === "text" || o.type === "text_edit")) { e.preventDefault(); onEdit(o.id); } }
      const step = e.shiftKey ? 10 : 1;
      const d = { ArrowLeft: [-step, 0], ArrowRight: [step, 0], ArrowUp: [0, -step], ArrowDown: [0, step] }[e.key];
      if (d) {
        e.preventDefault();
        const o = objects.find((x) => x.id === selected);
        if (o) change(o.id, { x: o.x + d[0], y: o.y + d[1], points: o.points?.map((p) => [p[0] + d[0], p[1] + d[1]]),
          paths: o.paths?.map((pa) => pa.map((p) => [p[0] + d[0], p[1] + d[1]])), rects: o.rects?.map((r) => [r[0] + d[0], r[1] + d[1], r[2] + d[0], r[3] + d[1]]) });
      }
    };
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  });

  // current page from scroll position
  const onScroll = () => {
    const sc = scroller.current;
    if (!sc) return;
    const pages = sc.querySelectorAll<HTMLElement>("[data-page-wrap]");
    const top = sc.scrollTop + sc.clientHeight * 0.3;
    let cur = 0;
    pages.forEach((el, i) => { if (el.offsetTop <= top) cur = i; });
    setCurrent(cur);
  };
  const goTo = (i: number) => {
    const el = scroller.current?.querySelectorAll<HTMLElement>("[data-page-wrap]")[i];
    if (el && scroller.current) scroller.current.scrollTo({ top: el.offsetTop - 16, behavior: "smooth" });
    setCurrent(i);
  };
  const fit = (mode: "width" | "page") => {
    const sc = scroller.current;
    if (!sc || !sizes.length) return;
    const s = sizes[current] || sizes[0];
    setZ(mode === "width" ? (sc.clientWidth - 64) / s.w : Math.min((sc.clientWidth - 64) / s.w, (sc.clientHeight - 48) / s.h));
  };

  // ---- apply -----------------------------------------------------------------------
  const apply = async (extra: Record<string, unknown>[] = []): Promise<Job | null> => {
    if (!file) return null;
    setApplying("start"); setError("");
    try {
      const items = [...objects.map(toItem), ...extra];
      const job = await runJob("edit_apply", [file.id], { items, output_name: file.name.replace(/(_edited)?\.pdf$/i, "") + "_edited.pdf" }, (j) => setApplying(j));
      setApplying(null);
      if (job.status !== "done") { setError(job.error || "The changes could not be applied."); return null; }
      return job;
    } catch (e) { setApplying(null); setError((e as Error).message); return null; }
  };
  const reloadWith = (rec: FileRec) => {
    if (file) forgetPdf(file.id);
    setHist({ past: [], present: [], future: [] }); setSelected(null); setEditing(null); setResult(null);
    setFile(rec);
  };
  const runReplace = async (f: string, r: string, mc: boolean, ww: boolean) => {
    setFindResult("");
    const job = await apply([{ type: "replace", find: f, replace: r, match_case: mc, whole_word: ww }]);
    if (job) {
      const n = Number(job.outputs[0]?.meta?.replaced || 0);
      setFindResult(n ? `Replaced ${n} occurrence${n > 1 ? "s" : ""}.` : `“${f}” was not found.`);
      reloadWith(job.outputs[0]);
    }
  };

  const changes = objects.length;
  const sel = objects.find((o) => o.id === selected) || null;
  useEffect(() => { if (sel) setShowProps(true); }, [sel]);
  const activeFamily = TOOLBAR.find((b) => b.tool.kind === tool.kind)?.id;

  // ---- upload screen -------------------------------------------------------------
  if (!file) {
    return (
      <div className="min-h-screen flex flex-col">
        <header className="bg-paper border-b border-rule"><div className="mx-auto max-w-[1240px] px-5 h-16 flex items-center gap-4"><Brand />
          <Link to="/" className="btn btn-ghost btn-sm ml-auto">All tools</Link></div></header>
        <div className="mx-auto max-w-[1000px] w-full px-5 py-10">
          <div className="mb-6"><ToolHeader tool={toolDef} /></div>
          <p className="text-ink-2 mb-6">{toolDef.short}.</p>
          <CapabilityNotice tool={toolDef} />
          {upload.items.length === 0 ? <Dropzone accept={["pdf"]} multiple={false} onFiles={upload.add} label="Choose a PDF to edit" /> : (
            <div className="panel p-6">
              {upload.items.map((it) => (
                <div key={it.key}>
                  <div className="font-semibold">{it.name}</div>
                  {it.status === "uploading" && <div className="mt-2 h-2 rounded-full bg-desk overflow-hidden"><div className="h-full bg-ink" style={{ width: `${it.progress * 100}%` }} /></div>}
                  {it.status === "error" && <p className="text-danger mt-1" role="alert">{it.error}</p>}
                  {it.rec?.encrypted && <EncryptedPrompt rec={it.rec} onOpen={(r) => upload.replace(it.key, r)} />}
                </div>
              ))}
              <button className="btn btn-ghost btn-sm mt-4" onClick={upload.clear}>Choose another file</button>
            </div>
          )}
        </div>
      </div>
    );
  }

  return (
    <div className="h-screen flex flex-col bg-desk">
      <input ref={imageInput} type="file" accept="image/png,image/jpeg,image/webp,image/gif" className="sr-only" onChange={(e) => {
        const f = e.target.files?.[0]; e.target.value = "";
        if (!f || !placeAt.current) return;
        const at = placeAt.current;
        const r = new FileReader(); r.onload = () => placeImage(String(r.result), at); r.readAsDataURL(f);
      }} />
      {/* top bar */}
      <header className="bg-paper border-b border-rule">
        <div className="flex items-center gap-2 px-3 h-14">
          <Brand />
          <div className="hidden md:block mx-3 min-w-0">
            <div className="truncate text-sm font-semibold max-w-[28ch]" title={file.name}>{file.name}</div>
            <div className="text-xs text-ink-3">{sizes.length} pages · {changes ? `${changes} unsaved change${changes > 1 ? "s" : ""}` : "no changes yet"}</div>
          </div>
          <div className="flex items-center gap-0.5 ml-auto md:ml-4">
            <button className="btn btn-ghost btn-sm" onClick={undo} disabled={!hist.past.length} aria-label="Undo" title="Undo (Ctrl+Z)"><Icon name="undo" size={18} /></button>
            <button className="btn btn-ghost btn-sm" onClick={redo} disabled={!hist.future.length} aria-label="Redo" title="Redo (Ctrl+Y)"><Icon name="redo" size={18} /></button>
          </div>
          <div className="hidden sm:flex items-center gap-0.5 ml-2 border-l border-rule pl-2">
            <button className="btn btn-ghost btn-sm" onClick={() => setZ((v) => Math.max(0.25, v / 1.2))} aria-label="Zoom out"><Icon name="zoomOut" size={18} /></button>
            <button className="btn btn-ghost btn-sm tabular-nums w-16" onClick={() => fit("width")} title="Fit width">{Math.round(z * 100)}%</button>
            <button className="btn btn-ghost btn-sm" onClick={() => setZ((v) => Math.min(4, v * 1.2))} aria-label="Zoom in"><Icon name="zoomIn" size={18} /></button>
            <button className="btn btn-ghost btn-sm hidden lg:inline-flex" onClick={() => fit("page")}>Whole page</button>
          </div>
          <div className="hidden sm:flex items-center gap-1 ml-2 border-l border-rule pl-2 text-sm">
            <button className="btn btn-ghost btn-sm" disabled={current === 0} onClick={() => goTo(current - 1)} aria-label="Previous page"><Icon name="chevronLeft" size={16} /></button>
            <input className="input !w-12 !py-0.5 text-center" value={current + 1} aria-label="Page number"
              onChange={(e) => { const n = Number(e.target.value); if (n >= 1 && n <= sizes.length) goTo(n - 1); }} />
            <span className="text-ink-3">/ {sizes.length}</span>
            <button className="btn btn-ghost btn-sm" disabled={current >= sizes.length - 1} onClick={() => goTo(current + 1)} aria-label="Next page"><Icon name="chevronRight" size={16} /></button>
          </div>
          <button className="btn btn-primary ml-3" disabled={!changes || applying !== null}
            onClick={async () => { const j = await apply(); if (j) setResult(j); }}>
            <Icon name="check" size={16} /> {applying ? `Applying ${applying !== "start" ? Math.round(applying.progress * 100) + "%" : "…"}` : "Apply changes"}
          </button>
        </div>
        {/* tools */}
        <div className="flex items-center gap-0.5 px-2 py-1.5 border-t border-rule overflow-x-auto" role="toolbar" aria-label="Editing tools">
          {TOOLBAR.map((b) => {
            const on = activeFamily === b.id;
            return (
              <button key={b.id} onClick={() => chooseTool(b.tool)} aria-pressed={on}
                className={`flex flex-col items-center justify-center gap-0.5 rounded-lg px-2.5 py-1 min-w-[62px] text-[11.5px] font-medium ${on ? "bg-ink text-white" : "text-ink-2 hover:bg-desk"}`}>
                <Icon name={b.icon} size={19} />{b.label}
              </button>
            );
          })}
          <span className="mx-1 h-8 border-l border-rule" />
          <button onClick={() => setFindOpen(true)} className="flex flex-col items-center gap-0.5 rounded-lg px-2.5 py-1 min-w-[62px] text-[11.5px] font-medium text-ink-2 hover:bg-desk">
            <Icon name="find" size={19} />Find & replace
          </button>
        </div>
        {activeFamily && SUBTOOLS[activeFamily] && (
          <div className="flex items-center gap-1 px-3 py-1.5 border-t border-rule bg-desk/60 overflow-x-auto" role="toolbar" aria-label="Tool options">
            {SUBTOOLS[activeFamily].map((s) => (
              <button key={s.label} onClick={() => setTool(s.tool)} aria-pressed={sameTool(tool, s.tool)}
                className={`btn btn-sm ${sameTool(tool, s.tool) ? "btn-primary" : "btn-ghost"}`}><Icon name={s.icon} size={15} />{s.label}</button>
            ))}
          </div>
        )}
      </header>
      {error && (
        <div className="bg-danger/10 border-b border-danger/30 px-4 py-2 text-sm text-danger flex items-center gap-2" role="alert">
          <Icon name="alert" size={16} /> {error}<button className="ml-auto underline" onClick={() => setError("")}>Dismiss</button>
        </div>
      )}
      <div className="flex-1 flex min-h-0">
        {/* thumbnails */}
        <nav className="hidden md:block w-[136px] shrink-0 overflow-y-auto border-r border-rule bg-paper/60 p-2 space-y-1" aria-label="Pages">
          {sizes.map((_, i) => <ThumbButton key={i} file={file} index={i} active={i === current} onClick={() => goTo(i)} />)}
        </nav>
        {/* pages */}
        <div ref={scroller} onScroll={onScroll} className="flex-1 overflow-auto px-4 sm:px-8 py-6"
          onPointerDown={(e) => { if (e.target === e.currentTarget) setSelected(null); }}>
          {loadError && <p className="text-danger text-center mt-20" role="alert">{loadError}</p>}
          {!doc && !loadError && <p className="text-ink-3 text-center mt-20">Opening document…</p>}
          {doc && (
            <div className="space-y-10 pb-16 w-max min-w-full">
              {sizes.map((s, i) => (
                <div key={i} data-page-wrap>
                  <PageView doc={doc} index={i} width={s.w} height={s.h} z={z} info={info[i]} objects={objects.filter((o) => o.page === i && o.type !== "field_value")}
                    tool={tool} selected={selected} editing={editing} defaults={defaults} fieldValues={fieldValues}
                    onVisible={onVisible} onCreate={create} onSelect={setSelected} onChange={change} onCommit={commit} onEdit={onEdit}
                    onExistingText={onExistingText} onExistingImage={onExistingImage} onExistingLink={onExistingLink} onFieldValue={onFieldValue} onPlace={onPlace} />
                </div>
              ))}
            </div>
          )}
        </div>
        {/* properties */}
        <aside className={`${showProps ? "fixed inset-x-0 bottom-0 max-h-[45vh] z-30 border-t" : "hidden"} lg:static lg:block lg:max-h-none w-full lg:w-[290px] shrink-0 overflow-y-auto lg:border-l border-rule bg-paper p-4`} aria-label="Properties">
          <button className="lg:hidden btn btn-ghost btn-sm float-right" onClick={() => setShowProps(false)} aria-label="Close properties"><Icon name="x" size={16} /></button>
          <Properties obj={sel} tool={tool} defaults={defaults} setDefaults={setDefaults} pageCount={sizes.length}
            onChange={(p) => sel && change(sel.id, p)} onDelete={() => sel && remove(sel.id)} onDuplicate={() => sel && duplicate(sel.id)}
            onChangeSignature={() => setSigModal(centerOf(current))} />
          {tool.kind === "sign" && signatures.length > 0 && !sel && (
            <div className="mt-4 space-y-2">
              <div className="text-[12.5px] font-semibold text-ink-2">Your signatures — click to place on page {current + 1}</div>
              {signatures.map((s, i) => (
                <button key={i} className="block w-full rounded-lg border border-rule p-2 hover:border-ink" onClick={() => placeImage(s, centerOf(current), 170)}>
                  <img src={s} alt={`Signature ${i + 1}`} className="max-h-14 mx-auto" />
                </button>
              ))}
            </div>
          )}
          {!sel && objects.length > 0 && (
            <div className="mt-6 border-t border-rule pt-4">
              <div className="text-[12.5px] font-semibold text-ink-2 mb-1">Unsaved changes</div>
              <ul className="text-sm text-ink-2 space-y-0.5 max-h-48 overflow-auto">
                {objects.map((o) => (
                  <li key={o.id}><button className="hover:underline text-left" onClick={() => { goTo(o.page); if (o.type !== "field_value") setSelected(o.id); }}>
                    {o.type.replace("_", " ")} · page {o.page + 1}</button></li>
                ))}
              </ul>
            </div>
          )}
        </aside>
      </div>
      {!showProps && sel && <button className="lg:hidden fixed bottom-4 right-4 btn btn-primary z-30" onClick={() => setShowProps(true)}>Properties</button>}
      {sigModal && (
        <SignatureModal onClose={() => setSigModal(null)} onDone={(url) => {
          setSignatures((s) => [...s, url]);
          placeImage(url, sigModal, 170);
          setSigModal(null);
        }} />
      )}
      {findOpen && <FindReplace onClose={() => { setFindOpen(false); setFindResult(""); }} onRun={runReplace} busy={applying !== null} result={findResult} />}
      {result && (
        <div className="fixed inset-0 z-[70] flex items-center justify-center bg-ink/40 p-4" role="dialog" aria-modal="true" aria-label="Changes applied">
          <div className="w-full max-w-2xl">
            <ResultsPanel job={result} title="Your edited PDF is ready" onRestart={() => setResult(null)} />
            <div className="mt-3 flex justify-center gap-2">
              <button className="btn btn-secondary" onClick={() => reloadWith(result.outputs[0])}>Keep editing the new version</button>
              <button className="btn btn-ghost bg-paper" onClick={() => setResult(null)}>Back to my changes</button>
            </div>
          </div>
        </div>
      )}
    </div>
  );
}

function EncryptedPrompt({ rec, onOpen }: { rec: FileRec; onOpen: (r: FileRec) => void }) {
  const [pw, setPw] = useState("");
  const [err, setErr] = useState("");
  return (
    <form className="mt-3 flex gap-2 items-center" onSubmit={async (e) => {
      e.preventDefault();
      try {
        const r = await api.unlock(rec.id, pw);
        const { rememberPassword } = await import("../lib/pdf");
        rememberPassword(r.id, pw);
        onOpen(r);
      } catch (x) { setErr((x as Error).message); }
    }}>
      <Icon name="lock" size={16} /><span className="text-sm">This PDF needs a password.</span>
      <input type="password" className="input !w-48" value={pw} onChange={(e) => setPw(e.target.value)} aria-label="Password" />
      <button className="btn btn-primary btn-sm" disabled={!pw}>Open</button>
      {err && <span className="text-sm text-danger" role="alert">{err}</span>}
    </form>
  );
}
