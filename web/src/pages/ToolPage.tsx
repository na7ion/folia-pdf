import { useEffect, useMemo, useRef, useState } from "react";
import { useLocation } from "react-router-dom";
import { CategoryMark } from "../components/CategoryMark";
import { Dropzone, FileGrid, useFiles, type FileItem } from "../components/files";
import { FieldInput, OptionsForm } from "../components/OptionsForm";
import { ErrorPanel, JobProgress, ResultsPanel } from "../components/Results";
import { Icon, toolIcon } from "../components/Icon";
import { api, runJob, type FileRec, type Job } from "../lib/api";
import { useCaps } from "../lib/caps";
import { CATEGORIES, buildOptions, defaultOptions, type Opts, type ToolDef } from "../lib/tools";

export function ToolHeader({ tool }: { tool: ToolDef }) {
  const cat = CATEGORIES.find((c) => c.id === tool.category)!;
  return (
    <div className="flex items-center gap-4">
      <CategoryMark category={tool.category} icon={toolIcon(tool.slug)} size={52} />
      <div>
        <div className="text-sm text-ink-3">{cat.name}</div>
        <h1 className="text-[30px] sm:text-[36px] font-bold leading-tight">{tool.name}</h1>
      </div>
    </div>
  );
}

export function CapabilityNotice({ tool }: { tool: ToolDef }) {
  const caps = useCaps();
  if (!caps || !tool.needs) return null;
  const missing = (tool.needs === "ocr" && !caps.ocr) || (tool.needs === "office" && !caps.office) || (tool.needs === "html" && !caps.html);
  if (!missing) return null;
  const what = { ocr: "Text recognition (Tesseract)", office: "Office conversion (LibreOffice)", html: "Web page rendering (a Chromium browser)" }[tool.needs];
  return (
    <div className="panel p-4 flex gap-2 text-sm border-danger/40" role="alert">
      <Icon name="alert" size={18} className="text-danger shrink-0" />
      <span>{what} isn't installed on this server, so this tool can't run here. Ask the administrator to install it.</span>
    </div>
  );
}

function clientCheck(tool: ToolDef, o: Opts, files: FileRec[], items: FileItem[]): string | null {
  if (items.some((i) => i.status === "uploading")) return "Wait for the uploads to finish.";
  if (!tool.allowNoFiles && files.length < (tool.minFiles || 1))
    return tool.minFiles && tool.minFiles > 1 ? `Add at least ${tool.minFiles} files.` : "Add a file first.";
  if (files.some((f) => f.encrypted) && tool.engine !== "unlock") return "Enter the password for the protected file.";
  if (tool.allowNoFiles && !files.length && !String(o.url || "").trim() && !String(o.html || "").trim())
    return "Upload a file, enter a web address or paste HTML.";
  for (const f of tool.fields) {
    if (f.showIf && !f.showIf(o)) continue;
    if (f.type === "area" && !(Array.isArray(o[f.key]) && (o[f.key] as number[]).length === 4 && (o[f.key] as number[])[2] - (o[f.key] as number[])[0] > 0))
      return "Drag a box on the page to select an area.";
    if (f.type === "image" && !o[f.key]) return "Choose an image.";
    if (f.type === "pages" && f.default === "" && !String(o[f.key] || "").trim()) return `Enter the ${f.label?.toLowerCase() || "pages"}.`;
  }
  if (tool.engine === "find_replace" && !(o.pairs as { find: string }[]).some((p) => p.find.trim())) return "Enter the text to find.";
  return null;
}

export default function ToolPage({ tool }: { tool: ToolDef }) {
  const loc = useLocation();
  const initial = (loc.state as { files?: FileRec[] } | null)?.files?.filter((f) => tool.accept.includes(f.kind));
  const files = useFiles(initial, { accept: tool.accept, multiple: tool.multiple, max: tool.maxFiles });
  const [opts, setOpts] = useState<Opts>(() => defaultOptions(tool.fields));
  const [perFile, setPerFile] = useState<Record<string, Opts>>({});
  const [phase, setPhase] = useState<"idle" | "running" | "done" | "error">("idle");
  const [job, setJob] = useState<Job | null>(null);
  const [error, setError] = useState("");
  const [hint, setHint] = useState("");
  const prefilled = useRef<string | null>(null);
  const set = (k: string, v: unknown) => { setOpts((o) => ({ ...o, [k]: v })); setHint(""); };
  const first = files.ready[0];

  // Prefill metadata / bookmarks from the document.
  useEffect(() => {
    if (!tool.prefill || !first || first.encrypted || prefilled.current === first.id) return;
    prefilled.current = first.id;
    api.inspect(first.id, []).then((info) => {
      if (tool.prefill === "metadata") {
        setOpts((o) => ({ ...o, ...Object.fromEntries(["title", "author", "subject", "keywords", "creator", "producer"].map((k) => [k, info.metadata[k] || ""])) }));
      } else {
        setOpts((o) => ({ ...o, bookmarks: info.toc.map(([level, title, page]) => ({ level, title, page: Math.max(1, page) })) }));
      }
    }).catch(() => undefined);
  }, [first, tool.prefill]);

  const perFileArrays = useMemo(() => {
    if (!tool.perFile) return undefined;
    const readyItems = files.items.filter((i) => i.status === "ready" && i.rec);
    return Object.fromEntries(tool.perFile.map((f) => [f.key, readyItems.map((i) => perFile[i.key]?.[f.key] ?? f.default)]));
  }, [tool.perFile, files.items, perFile]);

  const totalPages = files.ready.reduce((n, f) => n + (f.pages || 0), 0);

  const start = async () => {
    const problem = clientCheck(tool, opts, files.ready, files.items);
    if (problem) { setHint(problem); return; }
    setPhase("running"); setJob(null); setError("");
    try {
      const final = await runJob(tool.engine, files.ready.map((f) => f.id), buildOptions(tool, opts, files.ready, perFileArrays), setJob);
      setJob(final);
      if (final.status === "done") setPhase("done");
      else { setError(final.error || "Processing failed."); setPhase("error"); }
    } catch (e) {
      setError((e as Error).message); setPhase("error");
    }
  };
  const restart = () => { files.clear(); setPhase("idle"); setJob(null); setOpts(defaultOptions(tool.fields)); setPerFile({}); prefilled.current = null; };

  const showWorkspace = files.items.length > 0 || tool.allowNoFiles;

  return (
    <div className="mx-auto max-w-[1240px] w-full px-5 py-8 sm:py-10">
      <div className="flex flex-col sm:flex-row sm:items-end justify-between gap-3 mb-6">
        <ToolHeader tool={tool} />
        <p className="text-ink-2 max-w-md sm:text-right">{tool.short}.</p>
      </div>
      <div className="mb-6"><CapabilityNotice tool={tool} /></div>

      {phase === "done" && job ? (
        <ResultsPanel job={job} onRestart={restart} />
      ) : phase === "error" ? (
        <ErrorPanel message={error} onRetry={() => setPhase("idle")} onRestart={restart} />
      ) : !showWorkspace ? (
        <Dropzone accept={tool.accept} multiple={tool.multiple} onFiles={files.add} />
      ) : (
        <div className="grid gap-6 lg:grid-cols-[1fr_380px] items-start">
          <section aria-label="Files" className="min-w-0">
            {files.items.length > 0 ? (
              <>
                <div className="flex flex-wrap items-center justify-between gap-2 mb-3">
                  <p className="text-sm text-ink-2">
                    {files.items.length} file{files.items.length > 1 ? "s" : ""}{totalPages ? ` · ${totalPages} pages` : ""}
                    {tool.multiple && files.items.length > 1 && tool.perFile ? " · drag to change the order" : ""}
                  </p>
                  {(tool.multiple || files.items.length === 0) && (
                    <Dropzone compact accept={tool.accept} multiple={tool.multiple} onFiles={files.add} label={tool.multiple ? "Add more files" : "Choose file"} />
                  )}
                </div>
                <FileGrid files={files} sortable={tool.multiple} roles={tool.fileRoles}
                  renderExtra={tool.perFile ? (item) => (
                    <div className="mt-2 space-y-1.5 border-t border-rule pt-2">
                      {tool.perFile!.map((f) => (
                        <div key={f.key}>
                          {f.type !== "toggle" && <label className="text-xs font-semibold text-ink-3" htmlFor={`pf-${item.key}-${f.key}-${f.type}`}>{f.label}</label>}
                          <FieldInput f={f} idPrefix={`pf-${item.key}`} o={{ [f.key]: perFile[item.key]?.[f.key] ?? f.default }}
                            set={(k, v) => setPerFile((p) => ({ ...p, [item.key]: { ...p[item.key], [k]: v } }))} />
                        </div>
                      ))}
                    </div>
                  ) : undefined} />
              </>
            ) : (
              <Dropzone accept={tool.accept} multiple={tool.multiple} onFiles={files.add} label="Upload files (optional)" />
            )}
          </section>
          <aside className="lg:sticky lg:top-6 space-y-4" aria-label="Settings">
            {phase === "running" ? (
              <JobProgress job={job} label={`${tool.action.replace(/ PDF$/, "")}…`} />
            ) : (
              <div className="panel p-5">
                {tool.fields.length > 0 && <h2 className="text-lg font-semibold mb-4">Settings</h2>}
                <OptionsForm fields={tool.fields} o={opts} set={set} file={first} />
                {hint && <p className="mt-4 text-sm text-danger flex gap-1.5" role="alert"><Icon name="alert" size={16} className="shrink-0 mt-0.5" />{hint}</p>}
                <button className="btn btn-primary btn-lg w-full mt-5" onClick={start} disabled={files.busy}>
                  {files.busy ? "Uploading…" : tool.action}
                </button>
                {tool.multiple && files.ready.length > 1 && !["merge", "alternate_mix", "insert_pages", "image_to_pdf", "bates", "html_to_pdf"].includes(tool.engine) && (
                  <p className="mt-2 text-xs text-ink-3 text-center">Each file is processed separately.</p>
                )}
              </div>
            )}
          </aside>
        </div>
      )}
    </div>
  );
}
