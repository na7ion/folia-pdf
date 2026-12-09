import { useState } from "react";
import { useNavigate } from "react-router-dom";
import { api, formatSize, type FileRec, type Job } from "../lib/api";
import { TOOLS } from "../lib/tools";
import { Icon, toolIcon } from "./Icon";

export function JobProgress({ job, label }: { job: Job | null; label: string }) {
  const pct = job ? Math.round(job.progress * 100) : 0;
  return (
    <div className="panel p-6" role="status" aria-live="polite">
      <div className="flex items-center justify-between mb-3">
        <span className="font-semibold">{label}</span>
        <span className="tabular-nums text-ink-3 text-sm">{pct > 0 ? `${pct}%` : ""}</span>
      </div>
      <div className="h-2.5 rounded-full bg-desk overflow-hidden">
        {pct > 0 ? <div className="h-full bg-ink transition-[width] duration-300" style={{ width: `${pct}%` }} />
          : <div className="h-full w-1/3 bg-ink/70 progress-indeterminate" />}
      </div>
      <p className="mt-2.5 text-sm text-ink-3 min-h-5">{job?.message || "Starting…"}</p>
    </div>
  );
}

function kindIcon(name: string) {
  const ext = name.split(".").pop()?.toLowerCase();
  return { docx: "word", xlsx: "excel", pptx: "ppt", csv: "csv", txt: "txt", md: "txt", jpg: "image", png: "image", tiff: "image", jp2: "image" }[ext || ""] || "page";
}

function ContinueMenu({ files }: { files: FileRec[] }) {
  const nav = useNavigate();
  const [open, setOpen] = useState(false);
  const pdfs = files.filter((f) => f.kind === "pdf");
  if (!pdfs.length) return null;
  const options = TOOLS.filter((t) => t.accept.includes("pdf") && (t.multiple || pdfs.length === 1));
  return (
    <div className="relative">
      <button className="btn btn-secondary" aria-expanded={open} onClick={() => setOpen(!open)}>
        Continue with another tool <Icon name="chevronDown" size={16} />
      </button>
      {open && (
        <ul className="absolute right-0 z-30 mt-2 w-72 max-h-80 overflow-auto rounded-xl border border-rule bg-paper py-1.5 shadow-[var(--shadow-lift)]">
          {options.map((t) => (
            <li key={t.slug}>
              <button className="w-full flex items-center gap-2.5 px-3 py-1.5 text-left text-sm hover:bg-desk"
                onClick={() => nav(`/${t.slug}`, { state: { files: pdfs } })}>
                <Icon name={toolIcon(t.slug)} size={16} style={{ color: `var(--color-cat-${t.category})` }} /> {t.name}
              </button>
            </li>
          ))}
        </ul>
      )}
    </div>
  );
}

export function ResultsPanel({ job, onRestart, title }: { job: Job; onRestart: () => void; title?: string }) {
  const outs = job.outputs;
  const single = outs.length === 1;
  const warnings = Array.from(new Set(outs.map((o) => o.meta?.warning).filter(Boolean) as string[]));
  const notes = Array.from(new Set(outs.flatMap((o) => (o.meta?.notes as string[]) || [])));
  return (
    <div className="panel overflow-hidden">
      <div className="p-6 border-b border-rule bg-[linear-gradient(180deg,var(--color-mark-soft),transparent)]">
        <div className="flex items-center gap-2 text-ok font-semibold text-sm mb-1"><Icon name="check" size={18} /> Done in {job.elapsed.toFixed(1)} s</div>
        <h2 className="text-2xl font-semibold">{title || (single ? "Your file is ready" : `${outs.length} files are ready`)}</h2>
        {warnings.map((w) => <p key={w} className="mt-2 text-sm text-ink-2 flex gap-1.5"><Icon name="alert" size={16} className="shrink-0 mt-0.5 text-cat-ocr" />{w}</p>)}
        {notes.map((n) => <p key={n} className="mt-1 text-sm text-ink-2">{n}</p>)}
        <div className="mt-5 flex flex-wrap gap-2">
          {single ? (
            <a className="btn btn-primary btn-lg" href={api.downloadUrl(outs[0].id)}><Icon name="download" size={18} /> Download</a>
          ) : (
            <a className="btn btn-primary btn-lg" href={api.zipUrl(job.id)}><Icon name="download" size={18} /> Download all (ZIP)</a>
          )}
          <ContinueMenu files={outs} />
          <button className="btn btn-ghost" onClick={onRestart}>Start over</button>
        </div>
      </div>
      <ul className="divide-y divide-rule max-h-[28rem] overflow-auto">
        {outs.map((o) => {
          const m = o.meta || {};
          return (
            <li key={o.id} className="flex items-center gap-3 px-6 py-3">
              <Icon name={kindIcon(o.name)} size={20} className="text-ink-3 shrink-0" />
              <div className="min-w-0 flex-1">
                <div className="truncate font-medium text-[14.5px]">{o.name}</div>
                <div className="text-[13px] text-ink-3 flex flex-wrap gap-x-3">
                  <span>{formatSize(o.size)}</span>
                  {o.pages ? <span>{o.pages} page{o.pages > 1 ? "s" : ""}</span> : null}
                  {typeof m.original_size === "number" && (
                    <span className="text-ink-2">
                      {formatSize(m.original_size as number)} → {formatSize(m.compressed_size as number)}
                      <strong className="ml-1.5 text-ok">−{String(m.saved_percent)}%</strong>
                    </span>
                  )}
                  {typeof m.replaced === "number" && <span>{String(m.replaced)} replaced</span>}
                  {typeof m.words === "number" && <span>{String(m.words)} words recognised on {String(m.pages_ocr)} page(s)</span>}
                  {typeof m.tables === "number" && <span>{String(m.tables)} table(s)</span>}
                  {typeof m.bookmarks === "number" && <span>{String(m.bookmarks)} bookmarks</span>}
                  {typeof m.removed === "number" && <span>{String(m.removed)} removed</span>}
                  {Array.isArray(m.bates_range) && <span>{(m.bates_range as string[]).join(" – ")}</span>}
                </div>
              </div>
              {o.kind === "pdf" || o.kind === "image" ? (
                <a className="btn btn-ghost btn-sm" href={api.contentUrl(o.id)} target="_blank" rel="noreferrer" aria-label={`Preview ${o.name}`}><Icon name="eye" size={17} /></a>
              ) : null}
              <a className="btn btn-secondary btn-sm" href={api.downloadUrl(o.id)} aria-label={`Download ${o.name}`}><Icon name="download" size={16} /> <span className="hidden sm:inline">Download</span></a>
            </li>
          );
        })}
      </ul>
      {typeof outs[0]?.meta?.original_size === "number" && single && (
        <CompressionBar original={outs[0].meta!.original_size as number} result={outs[0].meta!.compressed_size as number} />
      )}
    </div>
  );
}

function CompressionBar({ original, result }: { original: number; result: number }) {
  const pct = Math.max(2, Math.round((result / original) * 100));
  return (
    <div className="px-6 py-5 border-t border-rule">
      <div className="text-sm font-semibold mb-2">Size comparison</div>
      <div className="space-y-1.5 text-[13px]">
        <div className="flex items-center gap-3"><span className="w-20 text-ink-3">Before</span><div className="h-3 flex-1 rounded bg-rule-2" /><span className="w-20 text-right tabular-nums">{formatSize(original)}</span></div>
        <div className="flex items-center gap-3"><span className="w-20 text-ink-3">After</span><div className="h-3 flex-1"><div className="h-3 rounded bg-ink" style={{ width: `${pct}%` }} /></div><span className="w-20 text-right tabular-nums">{formatSize(result)}</span></div>
      </div>
    </div>
  );
}

export function ErrorPanel({ message, onRetry, onRestart }: { message: string; onRetry?: () => void; onRestart: () => void }) {
  return (
    <div className="panel p-6 border-danger/40" role="alert">
      <div className="flex items-center gap-2 text-danger font-semibold mb-1"><Icon name="alert" size={18} /> That didn't work</div>
      <p className="text-ink-2">{message}</p>
      <div className="mt-4 flex gap-2">
        {onRetry && <button className="btn btn-primary" onClick={onRetry}>Change settings and try again</button>}
        <button className="btn btn-ghost" onClick={onRestart}>Start over</button>
      </div>
    </div>
  );
}
