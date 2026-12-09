import { useEffect, useRef, useState } from "react";
import { Icon } from "../components/Icon";

/** Crop transparent/white margins and return a PNG data URL. */
function trimCanvas(src: HTMLCanvasElement, whiteToAlpha = false): string | null {
  const ctx = src.getContext("2d")!;
  const { width, height } = src;
  const img = ctx.getImageData(0, 0, width, height);
  const d = img.data;
  let x0 = width, y0 = height, x1 = -1, y1 = -1;
  for (let y = 0; y < height; y++) {
    for (let x = 0; x < width; x++) {
      const i = (y * width + x) * 4;
      if (whiteToAlpha && d[i] > 225 && d[i + 1] > 225 && d[i + 2] > 225) d[i + 3] = 0;
      if (d[i + 3] > 16) {
        if (x < x0) x0 = x; if (x > x1) x1 = x; if (y < y0) y0 = y; if (y > y1) y1 = y;
      }
    }
  }
  if (x1 < 0) return null;
  if (whiteToAlpha) ctx.putImageData(img, 0, 0);
  const pad = 6;
  x0 = Math.max(0, x0 - pad); y0 = Math.max(0, y0 - pad); x1 = Math.min(width - 1, x1 + pad); y1 = Math.min(height - 1, y1 + pad);
  const out = document.createElement("canvas");
  out.width = x1 - x0 + 1; out.height = y1 - y0 + 1;
  out.getContext("2d")!.drawImage(src, x0, y0, out.width, out.height, 0, 0, out.width, out.height);
  return out.toDataURL("image/png");
}

const INKS = ["#111827", "#1d3fbf", "#0b6b3a"];
const SCRIPTS = [
  { id: "Caveat", css: "600 64px Caveat" },
  { id: "Dancing Script", css: "600 58px 'Dancing Script'" },
  { id: "Serif", css: "italic 52px 'Times New Roman', serif" },
];

export function SignatureModal({ onDone, onClose }: { onDone: (dataUrl: string) => void; onClose: () => void }) {
  const [tab, setTab] = useState<"draw" | "type" | "upload">("draw");
  const [ink, setInk] = useState(INKS[0]);
  const [typed, setTyped] = useState("");
  const [script, setScript] = useState(SCRIPTS[0]);
  const [upload, setUpload] = useState<string | null>(null);
  const [removeBg, setRemoveBg] = useState(true);
  const [empty, setEmpty] = useState(true);
  const pad = useRef<HTMLCanvasElement>(null);
  const drawing = useRef(false);
  const last = useRef<{ x: number; y: number } | null>(null);

  useEffect(() => {
    const onKey = (e: KeyboardEvent) => e.key === "Escape" && onClose();
    document.addEventListener("keydown", onKey);
    return () => document.removeEventListener("keydown", onKey);
  }, [onClose]);

  useEffect(() => {
    const c = pad.current;
    if (!c) return;
    const dpr = window.devicePixelRatio || 1;
    c.width = c.clientWidth * dpr; c.height = c.clientHeight * dpr;
    const ctx = c.getContext("2d")!;
    ctx.scale(dpr, dpr);
    ctx.lineCap = "round"; ctx.lineJoin = "round";
    setEmpty(true);
  }, [tab]);

  const point = (e: React.PointerEvent<HTMLCanvasElement>) => {
    const b = e.currentTarget.getBoundingClientRect();
    return { x: e.clientX - b.left, y: e.clientY - b.top, p: e.pressure || 0.5 };
  };

  const finish = async () => {
    if (tab === "draw" && pad.current) {
      const url = trimCanvas(pad.current);
      if (url) onDone(url);
    } else if (tab === "type" && typed.trim()) {
      await document.fonts.load(script.css);
      const c = document.createElement("canvas");
      c.width = 1400; c.height = 220;
      const ctx = c.getContext("2d")!;
      ctx.font = script.css.replace(/\d+px/, (m) => `${parseInt(m) * 2}px`);
      ctx.fillStyle = ink; ctx.textBaseline = "middle";
      ctx.fillText(typed.trim(), 20, 115);
      const url = trimCanvas(c);
      if (url) onDone(url);
    } else if (tab === "upload" && upload) {
      const img = new Image();
      img.src = upload;
      await img.decode();
      const c = document.createElement("canvas");
      const scale = Math.min(1, 1200 / img.width);
      c.width = img.width * scale; c.height = img.height * scale;
      c.getContext("2d")!.drawImage(img, 0, 0, c.width, c.height);
      const url = trimCanvas(c, removeBg);
      if (url) onDone(url);
    }
  };

  const canFinish = (tab === "draw" && !empty) || (tab === "type" && typed.trim()) || (tab === "upload" && upload);

  return (
    <div className="fixed inset-0 z-[70] flex items-center justify-center bg-ink/40 p-4" role="dialog" aria-modal="true" aria-label="Create signature" onClick={onClose}>
      <div className="w-full max-w-xl rounded-2xl bg-paper shadow-[var(--shadow-lift)]" onClick={(e) => e.stopPropagation()}>
        <div className="flex items-center justify-between px-5 pt-4">
          <h2 className="text-xl font-semibold">Your signature</h2>
          <button className="btn btn-ghost btn-sm" onClick={onClose} aria-label="Close"><Icon name="x" size={18} /></button>
        </div>
        <div className="px-5 pt-3">
          <div className="seg" role="tablist">
            {(["draw", "type", "upload"] as const).map((t) => (
              <button key={t} role="tab" aria-selected={tab === t} aria-pressed={tab === t} onClick={() => setTab(t)}>
                {t === "draw" ? "Draw" : t === "type" ? "Type" : "Upload image"}
              </button>
            ))}
          </div>
        </div>
        <div className="p-5">
          {tab !== "upload" && (
            <div className="flex items-center gap-2 mb-3 text-sm">
              Ink
              {INKS.map((c) => (
                <button key={c} aria-label={`Ink ${c}`} aria-pressed={ink === c} onClick={() => setInk(c)}
                  className={`h-6 w-6 rounded-full border-2 ${ink === c ? "border-ink" : "border-transparent"}`} style={{ background: c }} />
              ))}
            </div>
          )}
          {tab === "draw" && (
            <div className="relative">
              <canvas ref={pad} className="w-full h-48 rounded-lg border border-rule-2 bg-[linear-gradient(transparent_75%,var(--color-rule)_75%,var(--color-rule)_calc(75%+1px),transparent_calc(75%+1px))] touch-none cursor-crosshair"
                onPointerDown={(e) => { e.currentTarget.setPointerCapture(e.pointerId); drawing.current = true; last.current = point(e); }}
                onPointerMove={(e) => {
                  if (!drawing.current || !last.current) return;
                  const p = point(e);
                  const ctx = e.currentTarget.getContext("2d")!;
                  ctx.strokeStyle = ink; ctx.lineWidth = 1.6 + p.p * 2.2;
                  ctx.beginPath(); ctx.moveTo(last.current.x, last.current.y); ctx.lineTo(p.x, p.y); ctx.stroke();
                  last.current = p; setEmpty(false);
                }}
                onPointerUp={() => { drawing.current = false; last.current = null; }} aria-label="Signature drawing pad" />
              <button className="absolute right-2 top-2 btn btn-ghost btn-sm" onClick={() => {
                const c = pad.current!; c.getContext("2d")!.clearRect(0, 0, c.width, c.height); setEmpty(true);
              }}>Clear</button>
              <p className="field-help">Sign with your mouse, finger or stylus.</p>
            </div>
          )}
          {tab === "type" && (
            <div className="space-y-3">
              <input className="input !text-lg" placeholder="Type your name" value={typed} onChange={(e) => setTyped(e.target.value)} autoFocus aria-label="Your name" />
              <div className="grid gap-2">
                {SCRIPTS.map((s) => (
                  <button key={s.id} onClick={() => setScript(s)} aria-pressed={script.id === s.id}
                    className={`rounded-lg border px-4 py-2 text-left text-3xl truncate ${script.id === s.id ? "border-ink bg-mark-soft" : "border-rule-2"}`}
                    style={{ font: s.css.replace(/\d+px/, "30px"), color: ink }}>
                    {typed || "Your name"}
                  </button>
                ))}
              </div>
            </div>
          )}
          {tab === "upload" && (
            <div className="space-y-3">
              <label className="btn btn-secondary">
                <input type="file" accept="image/png,image/jpeg" className="sr-only" onChange={(e) => {
                  const f = e.target.files?.[0];
                  if (f) { const r = new FileReader(); r.onload = () => setUpload(String(r.result)); r.readAsDataURL(f); }
                }} />
                <Icon name="upload" size={16} /> Choose an image of your signature
              </label>
              {upload && <img src={upload} alt="Uploaded signature" className="max-h-36 rounded border border-rule" />}
              <label className="flex items-center gap-2 text-sm"><input type="checkbox" checked={removeBg} onChange={(e) => setRemoveBg(e.target.checked)} /> Make the white background transparent</label>
            </div>
          )}
        </div>
        <div className="flex justify-end gap-2 border-t border-rule px-5 py-3">
          <button className="btn btn-ghost" onClick={onClose}>Cancel</button>
          <button className="btn btn-primary" disabled={!canFinish} onClick={finish}>Use signature</button>
        </div>
      </div>
    </div>
  );
}
