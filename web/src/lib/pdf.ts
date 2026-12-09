import * as pdfjs from "pdfjs-dist";
import type { PDFDocumentProxy, PDFPageProxy } from "pdfjs-dist";
import workerUrl from "pdfjs-dist/build/pdf.worker.min.mjs?url";
import { api } from "./api";

pdfjs.GlobalWorkerOptions.workerSrc = workerUrl;

export type { PDFDocumentProxy, PDFPageProxy };

const docCache = new Map<string, Promise<PDFDocumentProxy>>();
const tasks = new Map<string, { destroy: () => Promise<void> }>();
const passwords = new Map<string, string>();

export function rememberPassword(fileId: string, password: string) {
  passwords.set(fileId, password);
}

export function loadPdf(fileId: string): Promise<PDFDocumentProxy> {
  let p = docCache.get(fileId);
  if (!p) {
    const task = pdfjs.getDocument({
      url: api.contentUrl(fileId),
      password: passwords.get(fileId),
      withCredentials: true,
      cMapUrl: "/pdfjs/cmaps/",
      cMapPacked: true,
      standardFontDataUrl: "/pdfjs/standard_fonts/",
      wasmUrl: "/pdfjs/wasm/",
      iccUrl: "/pdfjs/iccs/",
      enableXfa: false,
    });
    tasks.set(fileId, task);
    p = task.promise;
    p.catch(() => docCache.delete(fileId));
    docCache.set(fileId, p);
  }
  return p;
}

export function forgetPdf(fileId: string) {
  const p = docCache.get(fileId);
  docCache.delete(fileId);
  void p;
  tasks.get(fileId)?.destroy().catch(() => undefined);
  tasks.delete(fileId);
  thumbCache.forEach((v, k) => {
    if (k.startsWith(fileId + ":")) {
      v.then((url) => url && URL.revokeObjectURL(url)).catch(() => undefined);
      thumbCache.delete(k);
    }
  });
}

/** Render a page into a canvas at a given CSS width (or scale). Returns the render task's promise. */
export async function renderPage(
  page: PDFPageProxy,
  canvas: HTMLCanvasElement,
  scale: number,
  extraRotation = 0,
): Promise<void> {
  const dpr = Math.min(window.devicePixelRatio || 1, 2.5);
  const viewport = page.getViewport({ scale: scale * dpr, rotation: (page.rotate + extraRotation) % 360 });
  canvas.width = Math.floor(viewport.width);
  canvas.height = Math.floor(viewport.height);
  canvas.style.width = `${Math.floor(viewport.width / dpr)}px`;
  canvas.style.height = `${Math.floor(viewport.height / dpr)}px`;
  const task = page.render({ canvas, viewport });
  await task.promise;
}

const thumbCache = new Map<string, Promise<string | null>>();
let thumbQueue: Promise<unknown> = Promise.resolve();

/** A small PNG object URL of one page (0-based index). Rendering is serialised to keep memory flat. */
export function pageThumb(fileId: string, pageIndex: number, width = 180): Promise<string | null> {
  const key = `${fileId}:${pageIndex}:${width}`;
  let p = thumbCache.get(key);
  if (!p) {
    p = (thumbQueue = thumbQueue.then(async () => {
      try {
        const doc = await loadPdf(fileId);
        const page = await doc.getPage(pageIndex + 1);
        const base = page.getViewport({ scale: 1 });
        const scale = width / base.width;
        const viewport = page.getViewport({ scale });
        const canvas = document.createElement("canvas");
        canvas.width = Math.ceil(viewport.width);
        canvas.height = Math.ceil(viewport.height);
        await page.render({ canvas, viewport }).promise;
        const blob = await new Promise<Blob | null>((r) => canvas.toBlob(r, "image/png"));
        page.cleanup();
        return blob ? URL.createObjectURL(blob) : null;
      } catch {
        return null;
      }
    })) as Promise<string | null>;
    thumbCache.set(key, p);
  }
  return p;
}
