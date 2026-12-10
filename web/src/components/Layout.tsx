import { useEffect, useRef, useState } from "react";
import { Link, Outlet, useLocation, useNavigate } from "react-router-dom";
import { api, formatSize, type FileRec } from "../lib/api";
import { useCaps } from "../lib/caps";
import { CATEGORIES, TOOLS, searchTools, toolBySlug } from "../lib/tools";
import { CategoryMark } from "./CategoryMark";
import { Icon, toolIcon } from "./Icon";

export function Brand() {
  return (
    <Link to="/" className="flex items-center gap-2 rounded-md" aria-label="Folia home">
      <svg width="28" height="28" viewBox="0 0 32 32" aria-hidden="true">
        <rect width="32" height="32" rx="7" fill="#18202C" />
        <path d="M9 7h10l5 5v13H9z" fill="#fff" />
        <path d="M19 7v5h5" fill="#FFD84A" />
        <rect x="12" y="16" width="9" height="3" fill="#FFD84A" />
      </svg>
      <span className="font-display text-[21px] font-bold tracking-tight">Folia</span>
    </Link>
  );
}

export function ToolSearch({ autoFocus = false, large = false, onDone }: { autoFocus?: boolean; large?: boolean; onDone?: () => void }) {
  const [q, setQ] = useState("");
  const [active, setActive] = useState(0);
  const [open, setOpen] = useState(false);
  const nav = useNavigate();
  const results = q.trim() ? searchTools(q).slice(0, 8) : [];
  const go = (slug: string) => {
    setQ("");
    setOpen(false);
    onDone?.();
    nav(`/${slug}`);
  };
  return (
    <div className="relative w-full">
      <label className="sr-only" htmlFor={large ? "hero-search" : "nav-search"}>Find a tool</label>
      <div className={`flex items-center gap-2 bg-paper border border-rule-2 focus-within:border-ink focus-within:shadow-[0_0_0_3px_var(--color-mark)] ${large ? "rounded-xl px-4 h-14" : "rounded-lg px-3 h-10"}`}>
        <Icon name="search" size={large ? 22 : 18} className="text-ink-3 shrink-0" />
        <input
          id={large ? "hero-search" : "nav-search"}
          autoFocus={autoFocus}
          value={q}
          onChange={(e) => { setQ(e.target.value); setActive(0); setOpen(true); }}
          onFocus={() => setOpen(true)}
          onBlur={() => setTimeout(() => setOpen(false), 150)}
          onKeyDown={(e) => {
            if (e.key === "ArrowDown") { e.preventDefault(); setActive((a) => Math.min(a + 1, results.length - 1)); }
            if (e.key === "ArrowUp") { e.preventDefault(); setActive((a) => Math.max(a - 1, 0)); }
            if (e.key === "Enter" && results[active]) go(results[active].slug);
            if (e.key === "Escape") setOpen(false);
          }}
          placeholder={large ? "Find a tool: merge, sign, smaller…" : "Find a tool"}
          className={`w-full bg-transparent outline-none placeholder:text-ink-3 ${large ? "text-[17px]" : "text-sm"}`}
          role="combobox"
          aria-expanded={open && results.length > 0}
          aria-controls="tool-search-results"
          aria-autocomplete="list"
        />
      </div>
      {open && q.trim() && (
        <ul id="tool-search-results" role="listbox"
          className="absolute z-50 mt-2 w-full bg-paper border border-rule rounded-xl shadow-[var(--shadow-lift)] py-1.5 max-h-[60vh] overflow-auto">
          {results.length === 0 && <li className="px-4 py-3 text-sm text-ink-3">No tool matches “{q}”.</li>}
          {results.map((t, i) => (
            <li key={t.slug} role="option" aria-selected={i === active}>
              <button
                onMouseDown={(e) => { e.preventDefault(); go(t.slug); }}
                onMouseEnter={() => setActive(i)}
                className={`w-full text-left flex items-center gap-3 px-3 py-2 ${i === active ? "bg-desk" : ""}`}
              >
                <CategoryMark category={t.category} icon={toolIcon(t.slug)} size={32} />
                <span>
                  <span className="block text-sm font-semibold">{t.name}</span>
                  <span className="block text-[13px] text-ink-3">{t.short}</span>
                </span>
              </button>
            </li>
          ))}
        </ul>
      )}
    </div>
  );
}

function ToolsMenu({ onClose }: { onClose: () => void }) {
  const ref = useRef<HTMLDivElement>(null);
  useEffect(() => {
    const onKey = (e: KeyboardEvent) => e.key === "Escape" && onClose();
    const onClick = (e: MouseEvent) => { if (ref.current && !ref.current.contains(e.target as Node)) onClose(); };
    document.addEventListener("keydown", onKey);
    setTimeout(() => document.addEventListener("click", onClick), 0);
    return () => { document.removeEventListener("keydown", onKey); document.removeEventListener("click", onClick); };
  }, [onClose]);
  return (
    <div ref={ref} className="absolute left-0 right-0 top-full z-40 bg-paper border-b border-rule shadow-[var(--shadow-lift)]">
      <div className="mx-auto max-w-[1240px] px-5 py-6 grid gap-x-8 gap-y-6 sm:grid-cols-2 lg:grid-cols-4 xl:grid-cols-5 max-h-[75vh] overflow-auto">
        <div className="sm:col-span-2 lg:hidden"><ToolSearch onDone={onClose} /></div>
        {CATEGORIES.map((c) => (
          <div key={c.id}>
            <h3 className="text-[13px] font-semibold text-ink-3 mb-2 font-sans tracking-normal">{c.name}</h3>
            <ul className="space-y-0.5">
              {TOOLS.filter((t) => t.category === c.id).map((t) => (
                <li key={t.slug}>
                  <Link to={`/${t.slug}`} onClick={onClose} className="flex items-center gap-2 rounded-md px-1.5 py-1 text-sm hover:bg-desk">
                    <Icon name={toolIcon(t.slug)} size={16} style={{ color: `var(--color-cat-${t.category})` }} />
                    {t.name}
                  </Link>
                </li>
              ))}
            </ul>
          </div>
        ))}
      </div>
    </div>
  );
}

function FilesDrawer({ onClose }: { onClose: () => void }) {
  const [files, setFiles] = useState<FileRec[] | null>(null);
  const [busy, setBusy] = useState(false);
  const load = () => api.files().then(setFiles).catch(() => setFiles([]));
  useEffect(() => {
    load();
    const onKey = (e: KeyboardEvent) => e.key === "Escape" && onClose();
    document.addEventListener("keydown", onKey);
    return () => document.removeEventListener("keydown", onKey);
  }, [onClose]);
  const minutesLeft = (exp: number) => Math.max(0, Math.round((exp * 1000 - Date.now()) / 60000));
  return (
    <div className="fixed inset-0 z-50 flex justify-end bg-ink/30" onClick={onClose} role="dialog" aria-modal="true" aria-label="Your files">
      <div className="h-full w-full max-w-md bg-paper shadow-[var(--shadow-lift)] flex flex-col" onClick={(e) => e.stopPropagation()}>
        <div className="flex items-center justify-between px-5 h-16 border-b border-rule">
          <h2 className="text-lg font-semibold">Your files</h2>
          <button className="btn btn-ghost btn-sm" onClick={onClose} aria-label="Close"><Icon name="x" size={18} /></button>
        </div>
        <div className="flex-1 overflow-auto px-5 py-4">
          <p className="text-sm text-ink-3 mb-4">
            Files you upload and the results you create are stored only for this browser session and deleted automatically.
          </p>
          {files === null && <p className="text-sm text-ink-3">Loading…</p>}
          {files?.length === 0 && <p className="text-sm text-ink-2">You have no files on the server right now.</p>}
          <ul className="divide-y divide-rule">
            {files?.map((f) => (
              <li key={f.id} className="py-2.5 flex items-center gap-3">
                <Icon name={f.kind === "pdf" ? "page" : f.kind === "image" ? "image" : "txt"} size={18} className="text-ink-3 shrink-0" />
                <div className="min-w-0 flex-1">
                  <div className="truncate text-sm font-medium">{f.name}</div>
                  <div className="text-xs text-ink-3">{formatSize(f.size)} · {f.origin === "result" ? "result" : "uploaded"} · deleted in {minutesLeft(f.expires)} min</div>
                </div>
                <a className="btn btn-ghost btn-sm" href={api.downloadUrl(f.id)} aria-label={`Download ${f.name}`}><Icon name="download" size={16} /></a>
                <button className="btn btn-ghost btn-sm" aria-label={`Delete ${f.name}`}
                  onClick={async () => { await api.deleteFile(f.id).catch(() => undefined); load(); }}>
                  <Icon name="trash" size={16} />
                </button>
              </li>
            ))}
          </ul>
        </div>
        <div className="border-t border-rule p-5">
          <button className="btn btn-secondary w-full" disabled={busy || !files?.length}
            onClick={async () => { setBusy(true); await api.deleteSession().catch(() => undefined); setBusy(false); load(); }}>
            <Icon name="trash" size={16} /> Delete all my files now
          </button>
        </div>
      </div>
    </div>
  );
}

export default function Layout() {
  const loc = useLocation();
  const [menu, setMenu] = useState(false);
  const [drawer, setDrawer] = useState(false);
  const caps = useCaps();
  const tool = toolBySlug(loc.pathname.slice(1));
  const fullBleed = tool?.ui === "editor";
  useEffect(() => setMenu(false), [loc.pathname]);
  useEffect(() => {
    document.title = tool ? `${tool.name} — Folia` : "Folia — PDF tools";
  }, [tool]);

  return (
    <div className="min-h-screen flex flex-col">
      <a href="#main" className="sr-only focus:not-sr-only focus:absolute focus:z-[60] focus:m-2 focus:p-2 focus:bg-paper">Skip to content</a>
      {!fullBleed && (
        <header className="relative z-40 bg-paper border-b border-rule">
          <div className="mx-auto max-w-[1240px] px-5 h-16 flex items-center gap-4">
            <Brand />
            <button className="btn btn-ghost btn-sm ml-2" aria-expanded={menu} onClick={() => setMenu((m) => !m)}>
              <span className="hidden sm:inline">All tools</span>
              <Icon name={menu ? "x" : "menu"} size={18} className="sm:hidden" />
              <Icon name="chevronDown" size={16} className="hidden sm:inline" />
            </button>
            <div className="hidden lg:block flex-1 max-w-md ml-auto">
              {loc.pathname !== "/" && <ToolSearch />}
            </div>
            <button className="btn btn-ghost btn-sm ml-auto lg:ml-0" onClick={() => setDrawer(true)}>
              <Icon name="layers" size={18} /> <span className="hidden sm:inline">Your files</span>
            </button>
          </div>
          {menu && <ToolsMenu onClose={() => setMenu(false)} />}
        </header>
      )}
      <main id="main" className="flex-1 flex flex-col">
        <Outlet />
      </main>
      {!fullBleed && (
        <footer className="border-t border-rule bg-paper mt-16">
          <div className="mx-auto max-w-[1240px] px-5 py-8 flex flex-col md:flex-row gap-4 md:items-center justify-between text-sm text-ink-3">
            <div className="flex items-center gap-3"><Brand /><span>PDF tools that run on this server.</span></div>
            <div className="flex flex-wrap gap-x-6 gap-y-2">
              <span>Files are deleted after {caps?.retention_minutes ?? 60} minutes</span>
              <Link to="/privacy" className="underline underline-offset-2 hover:text-ink">Privacy & security</Link>
              <button className="underline underline-offset-2 hover:text-ink" onClick={() => setDrawer(true)}>Delete my files</button>
            </div>
          </div>
          <div className="border-t border-rule">
            <p className="mx-auto max-w-[1240px] px-5 py-4 text-center text-xs text-ink-3">developed by zymon, alvin 8*80</p>
          </div>
        </footer>
      )}
      {drawer && <FilesDrawer onClose={() => setDrawer(false)} />}
    </div>
  );
}
