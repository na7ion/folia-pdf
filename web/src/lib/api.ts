export type FileKind = "pdf" | "image" | "office" | "html" | "text" | "zip" | "other";

export interface FileRec {
  id: string;
  name: string;
  size: number;
  kind: FileKind;
  pages: number | null;
  encrypted: boolean;
  origin: "upload" | "result";
  expires: number;
  meta?: Record<string, unknown>;
}

export interface Job {
  id: string;
  tool: string;
  status: "queued" | "running" | "done" | "failed";
  progress: number;
  message: string;
  error: string | null;
  outputs: FileRec[];
  elapsed: number;
}

export interface Capabilities {
  ocr: boolean;
  ocr_languages: { code: string; name: string }[];
  office: boolean;
  html: boolean;
  url_fetch: boolean;
  limits: { max_upload_mb: number; max_pages: number; max_files: number };
  retention_minutes: number;
}

export class ApiError extends Error {
  status: number;
  constructor(message: string, status: number) {
    super(message);
    this.status = status;
  }
}

async function request<T>(method: string, url: string, body?: unknown): Promise<T> {
  let res: Response;
  try {
    res = await fetch(url, {
      method,
      credentials: "same-origin",
      headers: body !== undefined ? { "Content-Type": "application/json" } : undefined,
      body: body !== undefined ? JSON.stringify(body) : undefined,
    });
  } catch {
    throw new ApiError("Can't reach the server. Check your connection and try again.", 0);
  }
  const data = await res.json().catch(() => ({}));
  if (!res.ok) throw new ApiError((data as { error?: string }).error || `Request failed (${res.status}).`, res.status);
  return data as T;
}

export const api = {
  capabilities: () => request<Capabilities>("GET", "/api/capabilities"),
  file: (id: string) => request<FileRec>("GET", `/api/files/${id}`),
  files: () => request<FileRec[]>("GET", "/api/files"),
  deleteFile: (id: string) => request<{ ok: boolean }>("DELETE", `/api/files/${id}`),
  deleteSession: () => request<{ ok: boolean; deleted: number }>("DELETE", "/api/session"),
  unlock: (id: string, password: string) => request<FileRec>("POST", `/api/files/${id}/password`, { password }),
  createJob: (tool: string, files: string[], options: Record<string, unknown>) =>
    request<Job>("POST", "/api/jobs", { tool, files, options }),
  job: (id: string) => request<Job>("GET", `/api/jobs/${id}`),
  inspect: (file: string, pages: number[] | null) => request<InspectResult>("POST", "/api/inspect", { file, pages }),
  contentUrl: (id: string) => `/api/files/${id}/content`,
  downloadUrl: (id: string) => `/api/files/${id}/download`,
  zipUrl: (jobId: string) => `/api/jobs/${jobId}/zip`,
};

export function uploadFile(file: File, onProgress?: (fraction: number) => void, signal?: AbortSignal): Promise<FileRec> {
  return new Promise((resolve, reject) => {
    const xhr = new XMLHttpRequest();
    xhr.open("POST", "/api/files");
    xhr.setRequestHeader("X-File-Name", encodeURIComponent(file.name));
    xhr.setRequestHeader("Content-Type", "application/octet-stream");
    xhr.upload.onprogress = (e) => {
      if (e.lengthComputable && onProgress) onProgress(e.loaded / e.total);
    };
    xhr.onload = () => {
      let data: { error?: string } = {};
      try {
        data = JSON.parse(xhr.responseText);
      } catch {
        /* non-JSON */
      }
      if (xhr.status >= 200 && xhr.status < 300) resolve(data as FileRec);
      else reject(new ApiError(data.error || `Upload failed (${xhr.status}).`, xhr.status));
    };
    xhr.onerror = () => reject(new ApiError("The upload was interrupted. Check your connection.", 0));
    xhr.onabort = () => reject(new ApiError("Upload cancelled.", 0));
    signal?.addEventListener("abort", () => xhr.abort());
    xhr.send(file);
  });
}

/** Start a job and poll it until it finishes. */
export async function runJob(
  tool: string,
  files: string[],
  options: Record<string, unknown>,
  onUpdate?: (job: Job) => void,
): Promise<Job> {
  let job = await api.createJob(tool, files, options);
  onUpdate?.(job);
  let delay = 250;
  while (job.status === "running" || job.status === "queued") {
    await new Promise((r) => setTimeout(r, delay));
    delay = Math.min(1000, delay + 100);
    job = await api.job(job.id);
    onUpdate?.(job);
  }
  return job;
}

export interface InspectLine {
  id: string;
  text: string;
  bbox: [number, number, number, number];
  ubbox: [number, number, number, number];
  origin: [number, number];
  font: "helvetica" | "times" | "courier";
  font_name: string;
  bold: boolean;
  italic: boolean;
  size: number;
  color: string;
  editable: boolean;
}
export interface InspectLink {
  index: number;
  rect: [number, number, number, number];
  kind: "uri" | "page" | "other";
  uri?: string;
  target?: number;
}
export interface InspectImage {
  xref: number;
  bbox: [number, number, number, number];
  width: number;
  height: number;
}
export interface InspectWidget {
  xref: number;
  name: string;
  type: string;
  rect: [number, number, number, number];
  value: string | boolean | string[] | null;
  readonly: boolean;
  label: string;
  options?: string[];
  on_state?: string;
  checked?: boolean;
  multiline?: boolean;
  max_len?: number;
  font_size: number;
}
export interface InspectPage {
  page: number;
  width: number;
  height: number;
  rotation: number;
  lines: InspectLine[];
  links: InspectLink[];
  images: InspectImage[];
  widgets: InspectWidget[];
}
export interface InspectResult {
  page_count: number;
  pages: InspectPage[];
  toc: [number, string, number][];
  metadata: Record<string, string>;
  has_forms: boolean;
}

export function formatSize(bytes: number): string {
  if (bytes < 1024) return `${bytes} B`;
  if (bytes < 1024 * 1024) return `${(bytes / 1024).toFixed(0)} KB`;
  return `${(bytes / 1024 / 1024).toFixed(bytes < 10 * 1024 * 1024 ? 2 : 1)} MB`;
}
