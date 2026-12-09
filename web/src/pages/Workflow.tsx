import { useState } from "react";
import { useLocation } from "react-router-dom";
import { Dropzone, FileGrid, useFiles } from "../components/files";
import { Icon, toolIcon } from "../components/Icon";
import { OptionsForm } from "../components/OptionsForm";
import { ErrorPanel, JobProgress, ResultsPanel } from "../components/Results";
import { runJob, type FileRec, type Job } from "../lib/api";
import { CATEGORIES, TOOLS, buildOptions, defaultOptions, toolBySlug, type Opts, type ToolDef } from "../lib/tools";
import { CapabilityNotice, ToolHeader } from "./ToolPage";

interface Step { id: string; slug: string; opts: Opts }
interface Saved { name: string; steps: { slug: string; opts: Opts }[] }

const STORAGE = "folia.workflows";
const STEP_TOOLS = TOOLS.filter((t) => t.step);
const FINAL_ONLY = new Set(["pdf_to_word", "pdf_to_excel", "pdf_to_csv", "pdf_to_ppt", "pdf_to_image", "pdf_to_text", "extract_images"]);
let n = 0;
const sid = () => `s${++n}`;

const PRESETS: Saved[] = [
  { name: "Make scans searchable and small", steps: [{ slug: "ocr", opts: {} }, { slug: "compress", opts: { level: "medium" } }] },
  { name: "Prepare a bundle for sharing", steps: [{ slug: "merge", opts: {} }, { slug: "page-numbers", opts: { template: "Page {n} of {total}" } }, { slug: "protect", opts: {} }] },
  { name: "Archive copy", steps: [{ slug: "flatten", opts: {} }, { slug: "grayscale", opts: {} }, { slug: "compress", opts: { level: "high" } }] },
  { name: "Stamp as draft", steps: [{ slug: "watermark", opts: { text: "DRAFT" } }, { slug: "header-footer", opts: { texts: { "bottom-right": "{date}" } } }] },
];

/** Never persist passwords. */
const withoutSecrets = (s: Step): Opts => {
  const secret = new Set(toolBySlug(s.slug)!.fields.filter((f) => f.type === "password").map((f) => f.key));
  return Object.fromEntries(Object.entries(s.opts).filter(([k]) => !secret.has(k)));
};
const loadSaved = (): Saved[] => { try { return JSON.parse(localStorage.getItem(STORAGE) || "[]"); } catch { return []; } };
const mkStep = (slug: string, opts: Opts = {}): Step => ({ id: sid(), slug, opts: { ...defaultOptions(toolBySlug(slug)!.fields), ...opts } });

function StepPicker({ onPick, onClose, last }: { onPick: (slug: string) => void; onClose: () => void; last: boolean }) {
  return (
    <div className="panel p-4 mt-2">
      <div className="flex items-center justify-between mb-3">
        <h3 className="font-semibold">Choose a step</h3>
        <button className="btn btn-ghost btn-sm" onClick={onClose} aria-label="Close"><Icon name="x" size={16} /></button>
      </div>
      <div className="grid gap-4 sm:grid-cols-2 lg:grid-cols-3">
        {CATEGORIES.map((c) => {
          const list = STEP_TOOLS.filter((t) => t.category === c.id);
          if (!list.length) return null;
          return (
            <div key={c.id}>
              <div className="text-[13px] font-semibold text-ink-3 mb-1">{c.name}</div>
              {list.map((t) => (
                <button key={t.slug} onClick={() => onPick(t.slug)} className="w-full flex items-center gap-2 rounded-md px-2 py-1 text-left text-sm hover:bg-desk">
                  <Icon name={toolIcon(t.slug)} size={16} style={{ color: `var(--color-cat-${t.category})` }} />
                  {t.name}{FINAL_ONLY.has(t.engine) && !last ? <span className="text-xs text-ink-3">(last step)</span> : null}
                </button>
              ))}
            </div>
          );
        })}
      </div>
    </div>
  );
}

export default function Workflow({ tool }: { tool: ToolDef }) {
  const loc = useLocation();
  const initial = (loc.state as { files?: FileRec[] } | null)?.files;
  const files = useFiles(initial, { accept: tool.accept, multiple: true });
  const [steps, setSteps] = useState<Step[]>([]);
  const [picker, setPicker] = useState(false);
  const [open, setOpen] = useState<string | null>(null);
  const [saved, setSaved] = useState<Saved[]>(loadSaved);
  const [name, setName] = useState("");
  const [phase, setPhase] = useState<"edit" | "running" | "done" | "error">("edit");
  const [job, setJob] = useState<Job | null>(null);
  const [error, setError] = useState("");
  const [hint, setHint] = useState("");

  const persist = (list: Saved[]) => { setSaved(list); localStorage.setItem(STORAGE, JSON.stringify(list)); };
  const load = (w: Saved) => { const s = w.steps.filter((x) => toolBySlug(x.slug)).map((x) => mkStep(x.slug, x.opts)); setSteps(s); setOpen(s[0]?.id || null); setName(w.name); };
  const move = (i: number, d: number) => setSteps((s) => { const c = [...s]; const [x] = c.splice(i, 1); c.splice(i + d, 0, x); return c; });

  const problem = (): string | null => {
    if (!steps.length) return "Add at least one step.";
    if (!files.ready.length) return "Add files to process.";
    if (files.busy) return "Wait for the uploads to finish.";
    if (files.ready.some((f) => f.encrypted)) return "Enter the password for the protected file.";
    const bad = steps.slice(0, -1).find((s) => FINAL_ONLY.has(toolBySlug(s.slug)!.engine));
    if (bad) return `“${toolBySlug(bad.slug)!.name}” creates non-PDF files, so it must be the last step.`;
    return null;
  };

  const run = async () => {
    const p = problem();
    if (p) { setHint(p); return; }
    setHint(""); setPhase("running"); setError("");
    const payload = steps.map((s) => { const t = toolBySlug(s.slug)!; return { tool: t.engine, options: buildOptions(t, s.opts, files.ready) }; });
    try {
      const final = await runJob("workflow", files.ready.map((f) => f.id), { steps: payload }, setJob);
      setJob(final);
      if (final.status === "done") setPhase("done"); else { setError(final.error || "The workflow failed."); setPhase("error"); }
    } catch (e) { setError((e as Error).message); setPhase("error"); }
  };

  return (
    <div className="mx-auto max-w-[1240px] w-full px-5 py-8 sm:py-10">
      <div className="flex flex-col sm:flex-row sm:items-end justify-between gap-3 mb-6">
        <ToolHeader tool={tool} />
        <p className="text-ink-2 max-w-md sm:text-right">Set up a sequence once, then run it on any number of files. Each step works on the result of the one before.</p>
      </div>
      <CapabilityNotice tool={tool} />
      {phase === "done" && job ? <ResultsPanel job={job} onRestart={() => { setPhase("edit"); files.clear(); }} />
        : phase === "error" ? <ErrorPanel message={error} onRetry={() => setPhase("edit")} onRestart={() => setPhase("edit")} />
        : (
          <div className="grid gap-6 lg:grid-cols-[1fr_380px] items-start">
            <section aria-label="Steps" className="min-w-0">
              <div className="flex flex-wrap items-center gap-2 mb-3">
                <h2 className="text-xl font-semibold mr-auto">Steps</h2>
                {PRESETS.map((p) => <button key={p.name} className="btn btn-secondary btn-sm" onClick={() => load(p)}>{p.name}</button>)}
              </div>
              <ol className="space-y-2">
                {steps.map((s, i) => {
                  const t = toolBySlug(s.slug)!;
                  const isOpen = open === s.id;
                  return (
                    <li key={s.id} className="panel">
                      <div className="flex items-center gap-3 p-3">
                        <span className="flex h-7 w-7 items-center justify-center rounded-full bg-ink text-white text-sm font-semibold">{i + 1}</span>
                        <Icon name={toolIcon(t.slug)} size={18} style={{ color: `var(--color-cat-${t.category})` }} />
                        <button className="font-semibold text-left flex-1" aria-expanded={isOpen} onClick={() => setOpen(isOpen ? null : s.id)}>
                          {t.name} <span className="font-normal text-sm text-ink-3">{isOpen ? "" : "· change settings"}</span>
                        </button>
                        <button className="btn btn-ghost btn-sm" disabled={i === 0} onClick={() => move(i, -1)} aria-label="Move up"><Icon name="chevronDown" size={16} className="rotate-180" /></button>
                        <button className="btn btn-ghost btn-sm" disabled={i === steps.length - 1} onClick={() => move(i, 1)} aria-label="Move down"><Icon name="chevronDown" size={16} /></button>
                        <button className="btn btn-ghost btn-sm" onClick={() => setSteps((x) => x.filter((y) => y.id !== s.id))} aria-label="Remove step"><Icon name="trash" size={16} /></button>
                      </div>
                      {isOpen && (
                        <div className="border-t border-rule p-4">
                          {t.fields.length ? <OptionsForm idPrefix={s.id} fields={t.fields} o={s.opts} file={files.ready[0]}
                            set={(k, v) => setSteps((x) => x.map((y) => (y.id === s.id ? { ...y, opts: { ...y.opts, [k]: v } } : y)))} />
                            : <p className="text-sm text-ink-3">This step has no settings.</p>}
                        </div>
                      )}
                    </li>
                  );
                })}
              </ol>
              {steps.length === 0 && !picker && <p className="text-ink-3 mb-3">Start from one of the examples above, or add steps one by one.</p>}
              {picker ? <StepPicker last={true} onClose={() => setPicker(false)} onPick={(slug) => { const st = mkStep(slug); setSteps((x) => [...x, st]); setOpen(st.id); setPicker(false); }} />
                : <button className="btn btn-secondary mt-3" onClick={() => setPicker(true)}><Icon name="plus" size={16} /> Add step</button>}

              <h2 className="text-xl font-semibold mt-10 mb-3">Files</h2>
              {files.items.length === 0 ? <Dropzone accept={tool.accept} multiple onFiles={files.add} />
                : <>
                  <div className="mb-3"><Dropzone compact accept={tool.accept} multiple onFiles={files.add} label="Add more files" /></div>
                  <FileGrid files={files} sortable />
                </>}
            </section>
            <aside className="lg:sticky lg:top-6 space-y-4">
              {phase === "running" ? <JobProgress job={job} label="Running workflow…" /> : (
                <div className="panel p-5">
                  <h2 className="text-lg font-semibold mb-1">Run</h2>
                  <p className="text-sm text-ink-3 mb-4">
                    {steps.length} step{steps.length === 1 ? "" : "s"} · {files.ready.length} file{files.ready.length === 1 ? "" : "s"}.
                    {steps.some((s) => ["merge"].includes(toolBySlug(s.slug)!.engine)) ? " Files are combined at the merge step." : " Each file is processed on its own."}
                  </p>
                  {hint && <p className="mb-3 text-sm text-danger" role="alert">{hint}</p>}
                  <button className="btn btn-primary btn-lg w-full" onClick={run}>Run workflow</button>
                </div>
              )}
              <div className="panel p-5">
                <h2 className="text-lg font-semibold mb-3">Saved workflows</h2>
                <div className="flex gap-2">
                  <input className="input" placeholder="Name this workflow" value={name} onChange={(e) => setName(e.target.value)} aria-label="Workflow name" />
                  <button className="btn btn-secondary" disabled={!name.trim() || !steps.length}
                    onClick={() => persist([...saved.filter((w) => w.name !== name.trim()), { name: name.trim(), steps: steps.map((s) => ({ slug: s.slug, opts: withoutSecrets(s) })) }])}>Save</button>
                </div>
                <p className="field-help">Saved in this browser only. Passwords are not stored.</p>
                <ul className="mt-3 divide-y divide-rule">
                  {saved.map((w) => (
                    <li key={w.name} className="flex items-center gap-2 py-2">
                      <button className="text-sm font-medium text-left flex-1 hover:underline" onClick={() => load(w)}>{w.name}</button>
                      <span className="text-xs text-ink-3">{w.steps.length} steps</span>
                      <button className="btn btn-ghost btn-sm" aria-label={`Delete ${w.name}`} onClick={() => persist(saved.filter((x) => x.name !== w.name))}><Icon name="trash" size={15} /></button>
                    </li>
                  ))}
                  {saved.length === 0 && <li className="text-sm text-ink-3 py-2">None yet.</li>}
                </ul>
              </div>
            </aside>
          </div>
        )}
    </div>
  );
}
