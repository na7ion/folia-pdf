import {
  DndContext, DragOverlay, KeyboardSensor, PointerSensor, closestCorners, useDroppable, useSensor, useSensors,
  type DragEndEvent, type DragOverEvent, type DragStartEvent,
} from "@dnd-kit/core";
import { SortableContext, arrayMove, rectSortingStrategy, sortableKeyboardCoordinates, useSortable } from "@dnd-kit/sortable";
import { CSS } from "@dnd-kit/utilities";
import { useEffect, useMemo, useRef, useState } from "react";
import { useLocation } from "react-router-dom";
import { Dropzone, FileGrid, Thumb, useFiles } from "../components/files";
import { Icon } from "../components/Icon";
import { ErrorPanel, JobProgress, ResultsPanel } from "../components/Results";
import { runJob, type FileRec, type Job } from "../lib/api";
import type { ToolDef } from "../lib/tools";
import { ToolHeader } from "./ToolPage";

interface PageItem { id: string; fileId: string | null; page: number; rotate: number }
interface Lane { id: string; name: string; pages: PageItem[] }

const SOURCE_COLORS = ["#2f5bd3", "#b7791f", "#0f7f74", "#b83236", "#6b46c1", "#3f7d2a", "#c05621", "#9c2f72"];
let uid = 0;
const nid = (p: string) => `${p}${++uid}`;

function PageCard({ item, file, color, size, selected, onToggle, onRotate, onDelete, onDuplicate, index }: {
  item: PageItem; file?: FileRec; color: string; size: number; selected: boolean; index: number;
  onToggle: (shift: boolean) => void; onRotate: (d: number) => void; onDelete: () => void; onDuplicate: () => void;
}) {
  const { attributes, listeners, setNodeRef, transform, transition, isDragging } = useSortable({ id: item.id });
  return (
    <li ref={setNodeRef} style={{ transform: CSS.Transform.toString(transform), transition, width: size }}
      className={`group relative ${isDragging ? "opacity-30" : ""}`}>
      <div {...attributes} {...listeners}
        className={`relative rounded-lg p-2 cursor-grab active:cursor-grabbing outline-offset-2 ${selected ? "bg-mark-soft ring-2 ring-ink" : "hover:bg-desk-2"}`}
        onClick={(e) => onToggle(e.shiftKey || e.metaKey || e.ctrlKey)}
        aria-label={`Page ${item.page + 1}${file ? ` of ${file.name}` : " (blank)"}. Position ${index + 1}.`}
        aria-pressed={selected}>
        <div style={{ height: size * 1.3 }} className="flex items-center justify-center">
          {item.fileId ? <Thumb rec={file} page={item.page} width={Math.round(size * 1.2)} rotate={item.rotate} className="h-full w-full" />
            : <div className="sheet h-[90%] aspect-[1/1.41] flex items-center justify-center text-xs text-ink-3" style={{ transform: `rotate(${item.rotate}deg)` }}>Blank</div>}
        </div>
        <div className="mt-1.5 flex items-center justify-center gap-1.5 text-xs text-ink-2">
          <span className="h-2 w-2 rounded-full" style={{ background: item.fileId ? color : "#c3c8be" }} />
          {item.fileId ? `p. ${item.page + 1}` : "blank"}
        </div>
      </div>
      <div className="absolute top-3 left-1/2 -translate-x-1/2 flex gap-0.5 rounded-lg bg-ink/90 p-0.5 text-white opacity-0 group-hover:opacity-100 group-focus-within:opacity-100">
        <button className="p-1 rounded hover:bg-white/20" aria-label="Rotate left" onClick={() => onRotate(270)}><Icon name="rotate" size={15} style={{ transform: "scaleX(-1)" }} /></button>
        <button className="p-1 rounded hover:bg-white/20" aria-label="Rotate right" onClick={() => onRotate(90)}><Icon name="rotate" size={15} /></button>
        <button className="p-1 rounded hover:bg-white/20" aria-label="Duplicate page" onClick={onDuplicate}><Icon name="copy" size={15} /></button>
        <button className="p-1 rounded hover:bg-white/20" aria-label="Delete page" onClick={onDelete}><Icon name="trash" size={15} /></button>
      </div>
    </li>
  );
}

function LaneDrop({ lane, children }: { lane: Lane; children: React.ReactNode }) {
  const { setNodeRef, isOver } = useDroppable({ id: lane.id });
  return (
    <div ref={setNodeRef} className={`min-h-40 rounded-xl border-2 border-dashed p-3 ${isOver ? "border-ink bg-mark-soft/60" : "border-transparent bg-desk"}`}>
      {children}
    </div>
  );
}

export default function Organize({ tool }: { tool: ToolDef }) {
  const loc = useLocation();
  const initial = (loc.state as { files?: FileRec[] } | null)?.files?.filter((f) => f.kind === "pdf");
  const files = useFiles(initial, { accept: ["pdf"], multiple: true });
  const [lanes, setLanes] = useState<Lane[]>([{ id: "lane1", name: "", pages: [] }]);
  const [selected, setSelected] = useState<Set<string>>(new Set());
  const [size, setSize] = useState(130);
  const [activeId, setActiveId] = useState<string | null>(null);
  const [phase, setPhase] = useState<"edit" | "running" | "done" | "error">("edit");
  const [job, setJob] = useState<Job | null>(null);
  const [error, setError] = useState("");
  const added = useRef(new Set<string>());
  const lastClicked = useRef<string | null>(null);

  const fileById = useMemo(() => Object.fromEntries(files.ready.map((f) => [f.id, f])), [files.ready]);
  const colorOf = (fid: string | null) => SOURCE_COLORS[Math.max(0, files.ready.findIndex((f) => f.id === fid)) % SOURCE_COLORS.length];

  // Add the pages of every newly ready (and unlocked) file to the first lane.
  useEffect(() => {
    const fresh = files.ready.filter((f) => !f.encrypted && f.pages && !added.current.has(f.id));
    if (!fresh.length) return;
    fresh.forEach((f) => added.current.add(f.id));
    setLanes((ls) => {
      const next = [...ls];
      const target = next[next.length === 1 ? 0 : next.length - 1];
      const pages = fresh.flatMap((f) => Array.from({ length: f.pages! }, (_, i) => ({ id: nid("p"), fileId: f.id, page: i, rotate: 0 })));
      next[next.indexOf(target)] = { ...target, name: target.name || fresh[0].name.replace(/\.pdf$/i, ""), pages: [...target.pages, ...pages] };
      return next;
    });
  }, [files.ready]);

  const sensors = useSensors(
    useSensor(PointerSensor, { activationConstraint: { distance: 6 } }),
    useSensor(KeyboardSensor, { coordinateGetter: sortableKeyboardCoordinates }),
  );
  const laneOf = (id: string) => lanes.find((l) => l.id === id || l.pages.some((p) => p.id === id));

  const onDragStart = (e: DragStartEvent) => setActiveId(String(e.active.id));
  const onDragOver = (e: DragOverEvent) => {
    const { active, over } = e;
    if (!over) return;
    const from = laneOf(String(active.id));
    const to = laneOf(String(over.id));
    if (!from || !to || from.id === to.id) return;
    setLanes((ls) => {
      const item = from.pages.find((p) => p.id === active.id)!;
      const overIndex = to.pages.findIndex((p) => p.id === over.id);
      return ls.map((l) => {
        if (l.id === from.id) return { ...l, pages: l.pages.filter((p) => p.id !== active.id) };
        if (l.id === to.id) {
          const pages = [...l.pages];
          pages.splice(overIndex >= 0 ? overIndex : pages.length, 0, item);
          return { ...l, pages };
        }
        return l;
      });
    });
  };
  const onDragEnd = (e: DragEndEvent) => {
    setActiveId(null);
    const { active, over } = e;
    if (!over) return;
    const lane = laneOf(String(active.id));
    if (!lane) return;
    const a = lane.pages.findIndex((p) => p.id === active.id);
    const b = lane.pages.findIndex((p) => p.id === over.id);
    if (a >= 0 && b >= 0 && a !== b) setLanes((ls) => ls.map((l) => (l.id === lane.id ? { ...l, pages: arrayMove(l.pages, a, b) } : l)));
  };

  const mapPages = (fn: (p: PageItem, lane: Lane) => PageItem | PageItem[] | null) =>
    setLanes((ls) => ls.map((l) => ({ ...l, pages: l.pages.flatMap((p) => { const r = fn(p, l); return r === null ? [] : r; }) })));
  const rotate = (ids: Set<string>, d: number) => mapPages((p) => (ids.has(p.id) ? { ...p, rotate: (p.rotate + d) % 360 } : p));
  const remove = (ids: Set<string>) => { mapPages((p) => (ids.has(p.id) ? null : p)); setSelected(new Set()); };
  const duplicate = (ids: Set<string>) => mapPages((p) => (ids.has(p.id) ? [p, { ...p, id: nid("p") }] : p));
  const insertBlank = (ids: Set<string>) => mapPages((p) => (ids.has(p.id) ? [p, { id: nid("p"), fileId: null, page: 0, rotate: 0 }] : p));
  const moveToNewLane = (ids: Set<string>) => {
    setLanes((ls) => {
      const moved = ls.flatMap((l) => l.pages.filter((p) => ids.has(p.id)));
      return [...ls.map((l) => ({ ...l, pages: l.pages.filter((p) => !ids.has(p.id)) })), { id: nid("lane"), name: `Document ${ls.length + 1}`, pages: moved }];
    });
    setSelected(new Set());
  };
  const splitByFile = () => {
    setLanes((ls) => {
      const all = ls.flatMap((l) => l.pages);
      const byFile = files.ready.filter((f) => all.some((p) => p.fileId === f.id)).map((f) => ({
        id: nid("lane"), name: f.name.replace(/\.pdf$/i, ""), pages: all.filter((p) => p.fileId === f.id),
      }));
      const blanks = all.filter((p) => !p.fileId);
      if (blanks.length && byFile.length) byFile[byFile.length - 1].pages.push(...blanks);
      return byFile.length ? byFile : ls;
    });
  };
  const combineAll = () => setLanes((ls) => [{ id: nid("lane"), name: ls[0]?.name || "Combined", pages: ls.flatMap((l) => l.pages) }]);

  const toggle = (id: string, extend: boolean) => {
    setSelected((s) => {
      const n = new Set(extend ? s : []);
      if (extend && lastClicked.current) {
        const lane = laneOf(id);
        const a = lane?.pages.findIndex((p) => p.id === lastClicked.current) ?? -1;
        const b = lane?.pages.findIndex((p) => p.id === id) ?? -1;
        if (lane && a >= 0 && b >= 0) lane.pages.slice(Math.min(a, b), Math.max(a, b) + 1).forEach((p) => n.add(p.id));
        else if (n.has(id)) n.delete(id); else n.add(id);
      } else if (s.has(id) && s.size === 1) n.delete(id);
      else n.add(id);
      lastClicked.current = id;
      return n;
    });
  };

  const save = async (only?: Set<string>) => {
    const usedLanes = only
      ? [{ id: "sel", name: "selected pages", pages: lanes.flatMap((l) => l.pages.filter((p) => only.has(p.id))) }]
      : lanes.filter((l) => l.pages.length);
    if (!usedLanes.length) return;
    const fileIds = Array.from(new Set(usedLanes.flatMap((l) => l.pages.map((p) => p.fileId)).filter(Boolean))) as string[];
    const outputs = usedLanes.map((l) => ({
      name: (l.name.trim() || "document").replace(/[\\/:*?"<>|]/g, "_") + ".pdf",
      pages: l.pages.map((p) => (p.fileId ? { src: fileIds.indexOf(p.fileId), page: p.page, rotate: p.rotate } : { blank: true, rotate: p.rotate })),
    }));
    setPhase("running"); setError("");
    try {
      const final = await runJob("compose", fileIds, { outputs }, setJob);
      setJob(final);
      if (final.status === "done") setPhase("done"); else { setError(final.error || "Processing failed."); setPhase("error"); }
    } catch (e) { setError((e as Error).message); setPhase("error"); }
  };

  const active = activeId ? lanes.flatMap((l) => l.pages).find((p) => p.id === activeId) : null;
  const totalPages = lanes.reduce((n, l) => n + l.pages.length, 0);
  const locked = files.items.filter((i) => i.rec?.encrypted);

  return (
    <div className="mx-auto max-w-[1400px] w-full px-5 py-8">
      <div className="flex flex-col sm:flex-row sm:items-end justify-between gap-3 mb-6">
        <ToolHeader tool={tool} />
        <p className="text-ink-2 max-w-md sm:text-right">Drag pages to reorder them or move them between documents. Shift-click to select several.</p>
      </div>
      {phase === "done" && job ? <ResultsPanel job={job} onRestart={() => setPhase("edit")} title="Your documents are ready" />
        : phase === "error" ? <ErrorPanel message={error} onRetry={() => setPhase("edit")} onRestart={() => setPhase("edit")} />
        : phase === "running" ? <JobProgress job={job} label="Building documents…" />
        : files.items.length === 0 ? <Dropzone accept={["pdf"]} multiple onFiles={files.add} />
        : (
          <>
            {(locked.length > 0 || files.busy || files.items.some((i) => i.status === "error")) && (
              <div className="mb-5"><FileGrid files={{ ...files, items: files.items.filter((i) => i.status !== "ready" || i.rec?.encrypted) }} /></div>
            )}
            <div className="sticky top-0 z-20 -mx-5 px-5 py-3 mb-4 bg-desk/95 backdrop-blur border-b border-rule flex flex-wrap items-center gap-2">
              <Dropzone compact accept={["pdf"]} multiple onFiles={files.add} label="Add PDFs" />
              {selected.size > 0 ? (
                <>
                  <span className="text-sm font-semibold ml-1">{selected.size} selected</span>
                  <button className="btn btn-ghost btn-sm" onClick={() => rotate(selected, 270)}><Icon name="rotate" size={15} style={{ transform: "scaleX(-1)" }} /> Left</button>
                  <button className="btn btn-ghost btn-sm" onClick={() => rotate(selected, 90)}><Icon name="rotate" size={15} /> Right</button>
                  <button className="btn btn-ghost btn-sm" onClick={() => duplicate(selected)}><Icon name="copy" size={15} /> Duplicate</button>
                  <button className="btn btn-ghost btn-sm" onClick={() => insertBlank(selected)}><Icon name="blank" size={15} /> Blank after</button>
                  <button className="btn btn-ghost btn-sm" onClick={() => moveToNewLane(selected)}><Icon name="split" size={15} /> Move to new document</button>
                  <button className="btn btn-ghost btn-sm" onClick={() => save(selected)}><Icon name="extract" size={15} /> Extract</button>
                  <button className="btn btn-ghost btn-sm text-danger" onClick={() => remove(selected)}><Icon name="trash" size={15} /> Delete</button>
                  <button className="btn btn-ghost btn-sm" onClick={() => setSelected(new Set())}>Clear</button>
                </>
              ) : (
                <>
                  {lanes.length === 1 && files.ready.length > 1 && <button className="btn btn-ghost btn-sm" onClick={splitByFile}>One document per file</button>}
                  {lanes.length > 1 && <button className="btn btn-ghost btn-sm" onClick={combineAll}>Combine into one document</button>}
                  <button className="btn btn-ghost btn-sm" onClick={() => setLanes((ls) => [...ls, { id: nid("lane"), name: `Document ${ls.length + 1}`, pages: [] }])}>
                    <Icon name="plus" size={15} /> New document
                  </button>
                </>
              )}
              <label className="ml-auto flex items-center gap-2 text-sm text-ink-3">
                <Icon name="zoomOut" size={16} />
                <input type="range" min={90} max={240} value={size} onChange={(e) => setSize(Number(e.target.value))} aria-label="Thumbnail size" />
                <Icon name="zoomIn" size={16} />
              </label>
              <button className="btn btn-primary" disabled={!totalPages || files.busy} onClick={() => save()}>
                <Icon name="save" size={16} /> {lanes.filter((l) => l.pages.length).length > 1 ? "Save documents" : "Save PDF"}
              </button>
            </div>
            <DndContext sensors={sensors} collisionDetection={closestCorners} onDragStart={onDragStart} onDragOver={onDragOver} onDragEnd={onDragEnd}
              onDragCancel={() => setActiveId(null)}>
              <div className="space-y-6">
                {lanes.map((lane, li) => (
                  <section key={lane.id} aria-label={`Document ${li + 1}`} className="panel p-3 sm:p-4">
                    <div className="flex items-center gap-2 mb-2">
                      <Icon name="page" size={18} className="text-ink-3" />
                      <input className="font-semibold bg-transparent border-b border-transparent hover:border-rule-2 focus:border-ink outline-none px-1 min-w-0 max-w-[60vw]"
                        style={{ width: `${Math.max(10, lane.name.length + 2)}ch` }}
                        value={lane.name} placeholder="File name" aria-label="Output file name"
                        onChange={(e) => setLanes((ls) => ls.map((l) => (l.id === lane.id ? { ...l, name: e.target.value } : l)))} />
                      <span className="text-sm text-ink-3 -ml-2">.pdf · {lane.pages.length} page{lane.pages.length === 1 ? "" : "s"}</span>
                      {lanes.length > 1 && (
                        <button className="btn btn-ghost btn-sm ml-auto" aria-label="Remove this document"
                          onClick={() => setLanes((ls) => ls.filter((l) => l.id !== lane.id))}><Icon name="x" size={16} /></button>
                      )}
                    </div>
                    <LaneDrop lane={lane}>
                      <SortableContext id={lane.id} items={lane.pages.map((p) => p.id)} strategy={rectSortingStrategy}>
                        <ul className="flex flex-wrap gap-2">
                          {lane.pages.map((p, i) => (
                            <PageCard key={p.id} item={p} index={i} file={p.fileId ? fileById[p.fileId] : undefined} color={colorOf(p.fileId)} size={size}
                              selected={selected.has(p.id)} onToggle={(ext) => toggle(p.id, ext)}
                              onRotate={(d) => rotate(new Set([p.id]), d)} onDelete={() => remove(new Set([p.id]))} onDuplicate={() => duplicate(new Set([p.id]))} />
                          ))}
                          {lane.pages.length === 0 && <li className="text-sm text-ink-3 p-6">Drag pages here.</li>}
                        </ul>
                      </SortableContext>
                    </LaneDrop>
                  </section>
                ))}
              </div>
              <DragOverlay>
                {active ? (
                  <div className="rounded-lg p-2 bg-paper shadow-[var(--shadow-lift)]" style={{ width: size }}>
                    <div style={{ height: size * 1.3 }}>
                      {active.fileId ? <Thumb rec={fileById[active.fileId]} page={active.page} width={Math.round(size * 1.2)} rotate={active.rotate} className="h-full" />
                        : <div className="sheet h-full" />}
                    </div>
                  </div>
                ) : null}
              </DragOverlay>
            </DndContext>
            <div className="mt-6 flex flex-wrap gap-3 text-sm text-ink-3">
              {files.ready.map((f, i) => (
                <span key={f.id} className="inline-flex items-center gap-1.5"><span className="h-2.5 w-2.5 rounded-full" style={{ background: SOURCE_COLORS[i % SOURCE_COLORS.length] }} />{f.name}</span>
              ))}
            </div>
          </>
        )}
    </div>
  );
}
