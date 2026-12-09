import { DndContext, KeyboardSensor, PointerSensor, closestCenter, useSensor, useSensors, type DragEndEvent } from "@dnd-kit/core";
import { SortableContext, arrayMove, rectSortingStrategy, sortableKeyboardCoordinates, useSortable } from "@dnd-kit/sortable";
import { CSS } from "@dnd-kit/utilities";
import { useCallback, useEffect, useRef, useState, type ReactNode } from "react";
import { ApiError, api, formatSize, uploadFile, type FileKind, type FileRec } from "../lib/api";
import { useCaps } from "../lib/caps";
import { pageThumb, rememberPassword } from "../lib/pdf";
import { ACCEPT_ATTR } from "../lib/tools";
import { Icon } from "./Icon";

export interface FileItem {
  key: string;
  name: string;
  size: number;
  status: "uploading" | "ready" | "error";
  progress: number;
  rec?: FileRec;
  error?: string;
}

let counter = 0;
const nextKey = () => `f${++counter}`;

/** Upload queue + list state shared by tool pages. */
export function useFiles(initial?: FileRec[], opts?: { accept: FileKind[]; multiple: boolean; max?: number }) {
  const [items, setItems] = useState<FileItem[]>(() =>
    (initial || []).map((rec) => ({ key: nextKey(), name: rec.name, size: rec.size, status: "ready" as const, progress: 1, rec })),
  );
  const caps = useCaps();
  const accept = opts?.accept;

  const add = useCallback(
    (files: File[]) => {
      const maxMb = caps?.limits.max_upload_mb ?? 200;
      let list = files;
      if (opts && !opts.multiple) list = list.slice(0, 1);
      const fresh: FileItem[] = list.map((f) => ({ key: nextKey(), name: f.name, size: f.size, status: "uploading", progress: 0 }));
      setItems((prev) => {
        const base = opts && !opts.multiple ? [] : prev;
        const merged = [...base, ...fresh];
        return opts?.max ? merged.slice(0, opts.max) : merged;
      });
      fresh.forEach((item, i) => {
        const f = list[i];
        const update = (patch: Partial<FileItem>) =>
          setItems((prev) => prev.map((x) => (x.key === item.key ? { ...x, ...patch } : x)));
        if (f.size > maxMb * 1024 * 1024) {
          update({ status: "error", error: `Larger than the ${maxMb} MB limit.` });
          return;
        }
        uploadFile(f, (p) => update({ progress: p }))
          .then((rec) => {
            if (accept && !accept.includes(rec.kind)) {
              update({ status: "error", error: `This tool doesn't accept ${rec.kind === "pdf" ? "PDF" : rec.kind} files.`, rec });
            } else update({ status: "ready", rec, progress: 1 });
          })
          .catch((e: ApiError) => update({ status: "error", error: e.message }));
      });
    },
    [caps, opts, accept],
  );

  const remove = (key: string) => setItems((prev) => prev.filter((x) => x.key !== key));
  const replace = (key: string, rec: FileRec) =>
    setItems((prev) => prev.map((x) => (x.key === key ? { ...x, rec, status: "ready", error: undefined } : x)));
  const reorder = (from: number, to: number) => setItems((prev) => arrayMove(prev, from, to));
  const clear = () => setItems([]);
  const ready = items.filter((x) => x.status === "ready" && x.rec).map((x) => x.rec!) as FileRec[];
  const busy = items.some((x) => x.status === "uploading");
  return { items, add, remove, replace, reorder, clear, ready, busy, setItems };
}

export function Dropzone({ accept, multiple, onFiles, compact = false, label }: {
  accept: FileKind[]; multiple: boolean; onFiles: (f: File[]) => void; compact?: boolean; label?: string;
}) {
  const [over, setOver] = useState(false);
  const input = useRef<HTMLInputElement>(null);
  const caps = useCaps();
  const kinds = accept.map((k) => ({ pdf: "PDF", image: "JPG, PNG, TIFF", office: "Word, Excel, PowerPoint", html: "HTML", text: "text", zip: "ZIP", other: "" }[k])).join(", ");
  const acceptAttr = accept.map((k) => ACCEPT_ATTR[k]).join(",");
  useEffect(() => {
    // Allow dropping anywhere on the page.
    const prevent = (e: DragEvent) => { if (e.dataTransfer?.types.includes("Files")) e.preventDefault(); };
    const drop = (e: DragEvent) => {
      if (!e.dataTransfer?.files.length) return;
      e.preventDefault();
      onFiles(Array.from(e.dataTransfer.files));
    };
    window.addEventListener("dragover", prevent);
    window.addEventListener("drop", drop);
    return () => { window.removeEventListener("dragover", prevent); window.removeEventListener("drop", drop); };
  }, [onFiles]);
  const open = () => input.current?.click();
  const field = (
    <input ref={input} type="file" multiple={multiple} accept={acceptAttr} className="sr-only" tabIndex={-1}
      onChange={(e) => { onFiles(Array.from(e.target.files || [])); e.target.value = ""; }} />
  );
  if (compact) {
    return (
      <>
        {field}
        <button type="button" className="btn btn-secondary" onClick={open}><Icon name="plus" size={16} /> {label || "Add files"}</button>
      </>
    );
  }
  return (
    <div
      onDragOver={(e) => { e.preventDefault(); setOver(true); }}
      onDragLeave={() => setOver(false)}
      onDrop={() => setOver(false)}
      className={`rounded-2xl border-2 border-dashed px-6 py-14 sm:py-20 text-center transition-colors ${over ? "border-ink bg-mark-soft" : "border-rule-2 bg-paper/60"}`}
    >
      {field}
      <button type="button" onClick={open} className="btn btn-primary btn-lg">
        <Icon name="upload" size={18} /> {label || (multiple ? "Choose files" : "Choose a file")}
      </button>
      <p className="mt-4 text-ink-2">or drop {multiple ? "them" : "it"} here</p>
      <p className="mt-1 text-sm text-ink-3">{kinds} · up to {caps?.limits.max_upload_mb ?? 200} MB {multiple ? "each" : ""}</p>
    </div>
  );
}

export function Thumb({ rec, page = 0, width = 150, rotate = 0, className = "" }: { rec?: FileRec; page?: number; width?: number; rotate?: number; className?: string }) {
  const [url, setUrl] = useState<string | null>(null);
  const [failed, setFailed] = useState(false);
  const [seen, setSeen] = useState(false);
  const box = useRef<HTMLDivElement>(null);
  // Render thumbnails only once they scroll near the viewport (documents can have thousands of pages).
  useEffect(() => {
    if (seen || !box.current) return;
    const io = new IntersectionObserver(([e]) => { if (e.isIntersecting) { setSeen(true); io.disconnect(); } }, { rootMargin: "400px" });
    io.observe(box.current);
    return () => io.disconnect();
  }, [seen]);
  useEffect(() => {
    let live = true;
    setUrl(null);
    if (!seen) return;
    if (rec?.kind === "pdf" && (!rec.encrypted)) {
      pageThumb(rec.id, page, width).then((u) => { if (live) { setUrl(u); setFailed(!u); } });
    } else if (rec?.kind === "image") {
      setUrl(api.contentUrl(rec.id));
    }
    return () => { live = false; };
  }, [rec?.id, rec?.encrypted, rec?.kind, page, width, seen]);
  const icon = !rec ? "page" : rec.kind === "office" ? "word" : rec.kind === "html" ? "html" : rec.encrypted ? "lock" : "page";
  return (
    <div ref={box} className={`flex items-center justify-center overflow-hidden ${className}`}>
      {url ? (
        <img src={url} alt="" draggable={false} className="max-h-full max-w-full sheet transition-transform"
          style={{ transform: rotate ? `rotate(${rotate}deg)` : undefined }} />
      ) : (
        <div className="sheet aspect-[1/1.3] h-full max-h-full flex items-center justify-center text-ink-3">
          <Icon name={failed ? "alert" : icon} size={28} />
        </div>
      )}
    </div>
  );
}

function UnlockForm({ item, onUnlocked }: { item: FileItem; onUnlocked: (rec: FileRec) => void }) {
  const [pw, setPw] = useState("");
  const [err, setErr] = useState("");
  const [busy, setBusy] = useState(false);
  return (
    <form className="mt-2 flex gap-1.5" onSubmit={async (e) => {
      e.preventDefault();
      setBusy(true);
      try {
        const rec = await api.unlock(item.rec!.id, pw);
        rememberPassword(rec.id, pw);
        onUnlocked(rec);
      } catch (x) {
        setErr((x as Error).message);
      }
      setBusy(false);
    }}>
      <input type="password" className="input !py-1 !text-[13px]" placeholder="Password" value={pw} onChange={(e) => setPw(e.target.value)}
        aria-label={`Password for ${item.name}`} aria-invalid={!!err} />
      <button className="btn btn-primary btn-sm" disabled={busy || !pw}>Open</button>
      {err && <span className="sr-only" role="alert">{err}</span>}
    </form>
  );
}

function SortableCard({ id, children }: { id: string; children: (handle: Record<string, unknown>) => ReactNode }) {
  const { attributes, listeners, setNodeRef, transform, transition, isDragging } = useSortable({ id });
  return (
    <li ref={setNodeRef} style={{ transform: CSS.Transform.toString(transform), transition, zIndex: isDragging ? 10 : undefined }}
      className={isDragging ? "opacity-80" : ""}>
      {children({ ...attributes, ...listeners })}
    </li>
  );
}

/** Grid of uploaded files with thumbnails; sortable when `sortable` is set. */
export function FileGrid({ files, sortable, roles, renderExtra }: {
  files: ReturnType<typeof useFiles>;
  sortable?: boolean;
  roles?: string[];
  renderExtra?: (item: FileItem, index: number) => ReactNode;
}) {
  const sensors = useSensors(
    useSensor(PointerSensor, { activationConstraint: { distance: 6 } }),
    useSensor(KeyboardSensor, { coordinateGetter: sortableKeyboardCoordinates }),
  );
  const onDragEnd = (e: DragEndEvent) => {
    if (!e.over || e.active.id === e.over.id) return;
    const from = files.items.findIndex((x) => x.key === e.active.id);
    const to = files.items.findIndex((x) => x.key === e.over!.id);
    files.reorder(from, to);
  };
  return (
    <DndContext sensors={sensors} collisionDetection={closestCenter} onDragEnd={onDragEnd}>
      <SortableContext items={files.items.map((x) => x.key)} strategy={rectSortingStrategy}>
        <ul className="grid gap-4 grid-cols-[repeat(auto-fill,minmax(168px,1fr))]">
          {files.items.map((item, i) => (
            <SortableCard key={item.key} id={item.key}>
              {(handle) => (
                <div className="relative rounded-xl border border-rule bg-paper p-3 h-full flex flex-col">
                  {roles?.[i] && <div className="text-xs font-semibold text-ink-3 mb-1.5">{roles[i]}</div>}
                  <div className={`h-40 ${sortable ? "cursor-grab active:cursor-grabbing" : ""}`} {...(sortable ? handle : {})}
                    aria-label={sortable ? `Reorder ${item.name}` : undefined}>
                    <Thumb rec={item.rec} className="h-full" width={160} />
                  </div>
                  <div className="mt-2.5 min-w-0">
                    <div className="truncate text-[13.5px] font-semibold" title={item.name}>{item.name}</div>
                    <div className="text-xs text-ink-3">
                      {formatSize(item.size)}
                      {item.rec?.pages ? ` · ${item.rec.pages} page${item.rec.pages > 1 ? "s" : ""}` : ""}
                    </div>
                  </div>
                  {item.status === "uploading" && (
                    <div className="mt-2 h-1.5 rounded-full bg-desk overflow-hidden" role="progressbar" aria-valuenow={Math.round(item.progress * 100)}
                      aria-valuemin={0} aria-valuemax={100} aria-label={`Uploading ${item.name}`}>
                      <div className="h-full bg-ink transition-[width]" style={{ width: `${Math.max(4, item.progress * 100)}%` }} />
                    </div>
                  )}
                  {item.status === "uploading" && item.progress >= 1 && <div className="text-xs text-ink-3 mt-1">Checking file…</div>}
                  {item.status === "error" && <div className="mt-2 text-[12.5px] text-danger" role="alert">{item.error}</div>}
                  {item.status === "ready" && item.rec?.encrypted && (
                    <div className="mt-2">
                      <div className="text-[12.5px] text-ink-2 flex items-center gap-1"><Icon name="lock" size={13} /> Password protected</div>
                      <UnlockForm item={item} onUnlocked={(rec) => files.replace(item.key, rec)} />
                    </div>
                  )}
                  {item.status === "ready" && renderExtra?.(item, i)}
                  <button type="button" onClick={() => files.remove(item.key)} aria-label={`Remove ${item.name}`}
                    className="absolute right-1.5 top-1.5 rounded-full bg-paper/90 p-1 text-ink-3 hover:text-ink hover:bg-desk">
                    <Icon name="x" size={16} />
                  </button>
                </div>
              )}
            </SortableCard>
          ))}
        </ul>
      </SortableContext>
    </DndContext>
  );
}
