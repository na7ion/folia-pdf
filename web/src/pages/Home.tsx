import { useState } from "react";
import { Link, useNavigate } from "react-router-dom";
import { CategoryMark } from "../components/CategoryMark";
import { Icon, toolIcon } from "../components/Icon";
import { ToolSearch } from "../components/Layout";
import { uploadFile, type FileRec } from "../lib/api";
import { useCaps } from "../lib/caps";
import { CATEGORIES, TOOLS, type ToolDef } from "../lib/tools";

function ToolRow({ t }: { t: ToolDef }) {
  return (
    <Link to={`/${t.slug}`} className="group flex items-start gap-3 rounded-lg p-2.5 -m-0.5 hover:bg-paper focus-visible:bg-paper">
      <CategoryMark category={t.category} icon={toolIcon(t.slug)} size={36} />
      <span className="min-w-0">
        <span className="block font-semibold text-[15px] leading-tight group-hover:underline underline-offset-2 decoration-2 decoration-mark">{t.name}</span>
        <span className="block text-[13.5px] text-ink-3 leading-snug mt-0.5">{t.short}</span>
      </span>
    </Link>
  );
}

const SUGGEST: Record<string, string[]> = {
  pdf: ["edit-pdf", "merge", "compress", "split", "pdf-to-word", "fill-and-sign", "organize", "ocr", "protect", "pdf-to-jpg"],
  image: ["jpg-to-pdf", "ocr", "scan-to-text"],
  office: ["word-to-pdf"],
  html: ["html-to-pdf"],
  text: ["html-to-pdf", "word-to-pdf"],
};

function DropSheet() {
  const nav = useNavigate();
  const [over, setOver] = useState(false);
  const [busy, setBusy] = useState<number | null>(null);
  const [error, setError] = useState("");
  const [file, setFile] = useState<FileRec | null>(null);

  const take = async (f: File | undefined) => {
    if (!f) return;
    setError("");
    setBusy(0);
    try {
      setFile(await uploadFile(f, (p) => setBusy(p)));
    } catch (e) {
      setError((e as Error).message);
    }
    setBusy(null);
  };

  if (file) {
    const slugs = SUGGEST[file.kind] || [];
    return (
      <div className="sheet rounded-[4px] p-6 relative">
        <div className="flex items-center gap-2 text-sm text-ink-3 mb-1"><Icon name="check" size={16} className="text-ok" /> Uploaded</div>
        <p className="font-semibold truncate mb-4">{file.name}</p>
        <p className="text-sm text-ink-2 mb-2">What do you want to do with it?</p>
        <div className="grid grid-cols-2 gap-1.5">
          {slugs.map((s) => TOOLS.find((t) => t.slug === s)!).map((t) => (
            <button key={t.slug} onClick={() => nav(`/${t.slug}`, { state: { files: [file] } })}
              className="flex items-center gap-2 rounded-md px-2 py-1.5 text-left text-sm hover:bg-desk">
              <Icon name={toolIcon(t.slug)} size={16} style={{ color: `var(--color-cat-${t.category})` }} /> {t.name}
            </button>
          ))}
        </div>
        <button className="mt-4 text-sm text-ink-3 underline underline-offset-2" onClick={() => setFile(null)}>Use another file</button>
      </div>
    );
  }

  return (
    <label
      onDragOver={(e) => { e.preventDefault(); setOver(true); }}
      onDragLeave={() => setOver(false)}
      onDrop={(e) => { e.preventDefault(); setOver(false); take(e.dataTransfer.files[0]); }}
      className={`sheet relative block rounded-[4px] cursor-pointer transition-transform ${over ? "-rotate-1 scale-[1.02]" : ""}`}
    >
      <input type="file" className="sr-only" onChange={(e) => take(e.target.files?.[0])} />
      {/* folded corner */}
      <span className="absolute right-0 top-0 h-10 w-10 bg-[linear-gradient(225deg,var(--color-desk)_50%,var(--color-desk-2)_50%)]" aria-hidden="true" />
      <div className="aspect-[1/1.18] sm:aspect-[1/1.05] p-7 flex flex-col">
        <div className="space-y-2.5" aria-hidden="true">
          <div className="h-3 w-2/3 rounded-sm bg-desk-2" />
          <div className="h-2 w-full rounded-sm bg-desk" />
          <div className="h-2 w-11/12 rounded-sm bg-desk" />
          <div className={`h-2 w-4/5 rounded-sm ${over ? "bg-mark" : "bg-desk"}`} />
        </div>
        <div className="flex-1 flex flex-col items-center justify-center text-center gap-3">
          <span className={`inline-flex h-14 w-14 items-center justify-center rounded-full ${over ? "bg-mark" : "bg-ink text-white"}`}>
            <Icon name="upload" size={26} />
          </span>
          <span className="font-display text-xl font-semibold">{busy !== null ? `Uploading ${Math.round(busy * 100)}%` : "Drop a file here"}</span>
          <span className="text-sm text-ink-3 max-w-[16rem]">or click to choose one. We'll show what you can do with it.</span>
          {error && <span role="alert" className="text-sm text-danger">{error}</span>}
        </div>
      </div>
    </label>
  );
}

export default function Home() {
  const caps = useCaps();
  const popular = TOOLS.filter((t) => t.popular);
  return (
    <>
      <section className="border-b border-rule bg-[radial-gradient(circle_at_80%_10%,#f6f7f4,transparent_60%)]">
        <div className="mx-auto max-w-[1240px] px-5 py-12 md:py-16 grid gap-10 md:grid-cols-[1.25fr_0.75fr] items-center">
          <div>
            <h1 className="text-[40px] sm:text-[54px] md:text-[62px] font-bold leading-[1.02] tracking-[-0.025em] max-w-[15ch]">
              Edit, sign and convert PDFs right here.
            </h1>
            <p className="mt-5 text-lg text-ink-2 max-w-[52ch]">
              {TOOLS.length} tools for changing text, merging, splitting, compressing, converting, securing and reading scanned documents.
              Nothing to install, and every file is deleted after {caps?.retention_minutes ?? 60} minutes.
            </p>
            <div className="mt-8 max-w-xl"><ToolSearch large /></div>
            <div className="mt-5 flex flex-wrap gap-2">
              {popular.slice(0, 7).map((t) => (
                <Link key={t.slug} to={`/${t.slug}`} className="inline-flex items-center gap-1.5 rounded-full border border-rule-2 bg-paper px-3 py-1.5 text-sm font-medium hover:border-ink">
                  <Icon name={toolIcon(t.slug)} size={15} style={{ color: `var(--color-cat-${t.category})` }} />{t.name}
                </Link>
              ))}
            </div>
          </div>
          <div className="max-w-sm w-full justify-self-center md:justify-self-end"><DropSheet /></div>
        </div>
      </section>

      <div className="mx-auto max-w-[1240px] w-full px-5 py-12 grid gap-10 lg:grid-cols-[200px_1fr]">
        <nav aria-label="Tool categories" className="hidden lg:block">
          <ul className="sticky top-6 space-y-1 text-sm">
            <li><a href="#popular" className="block rounded-md px-2 py-1.5 font-semibold hover:bg-paper">Most used</a></li>
            {CATEGORIES.map((c) => (
              <li key={c.id}>
                <a href={`#${c.id}`} className="flex items-center gap-2 rounded-md px-2 py-1.5 text-ink-2 hover:bg-paper hover:text-ink">
                  <span className="h-2.5 w-2.5 rounded-sm" style={{ background: `var(--color-cat-${c.id})` }} />{c.name}
                </a>
              </li>
            ))}
          </ul>
        </nav>
        <div className="space-y-12">
          <section id="popular" aria-labelledby="popular-h">
            <h2 id="popular-h" className="text-2xl font-semibold mb-4">Most used</h2>
            <div className="grid gap-x-6 gap-y-3 sm:grid-cols-2 xl:grid-cols-3">
              {popular.map((t) => <ToolRow key={t.slug} t={t} />)}
            </div>
          </section>
          {CATEGORIES.map((c) => (
            <section key={c.id} id={c.id} aria-labelledby={`${c.id}-h`} className="scroll-mt-6 border-t border-rule pt-8">
              <div className="flex flex-wrap items-baseline gap-x-4 gap-y-1 mb-4">
                <h2 id={`${c.id}-h`} className="text-2xl font-semibold">{c.name}</h2>
                <p className="text-ink-3">{c.blurb}</p>
              </div>
              <div className="grid gap-x-6 gap-y-3 sm:grid-cols-2 xl:grid-cols-3">
                {TOOLS.filter((t) => t.category === c.id).map((t) => <ToolRow key={t.slug} t={t} />)}
              </div>
            </section>
          ))}
        </div>
      </div>
    </>
  );
}
