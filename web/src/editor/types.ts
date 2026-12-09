export type ObjType =
  | "text" | "image" | "rect" | "ellipse" | "line" | "arrow" | "ink" | "whiteout" | "redact" | "highlight" | "underline"
  | "strike" | "note" | "link" | "field" | "text_edit" | "image_edit" | "link_edit" | "field_value";

export type FontFamily = "helvetica" | "times" | "courier";
export type FieldKind = "text" | "checkbox" | "radio" | "dropdown" | "listbox";

export interface EdObj {
  id: string;
  type: ObjType;
  page: number;
  x: number;
  y: number;
  w: number;
  h: number;
  rotation: number; // clockwise degrees
  // text
  text?: string;
  font?: FontFamily;
  size?: number;
  color?: string;
  bold?: boolean;
  italic?: boolean;
  underline?: boolean;
  align?: "left" | "center" | "right";
  line_height?: number;
  // shapes
  stroke?: string | null;
  fill?: string | null;
  stroke_width?: number;
  opacity?: number;
  points?: number[][];
  paths?: number[][][];
  rects?: number[][];
  // image
  data?: string;
  // link
  url?: string;
  target_page?: number;
  // existing content
  ubbox?: number[];
  origin?: number[];
  xref?: number;
  index?: number;
  delete?: boolean;
  orig?: number[]; // original visual bbox of existing content
  preview?: string; // image preview for moved existing images
  name?: string;
  value?: string | boolean | string[] | null;
  field_type?: FieldKind;
  options?: string[];
  multiline?: boolean;
  required?: boolean;
}

export type Tool =
  | { kind: "select" } | { kind: "edit" } | { kind: "text" } | { kind: "image" } | { kind: "sign" } | { kind: "link" }
  | { kind: "form"; field: FieldKind } | { kind: "shape"; shape: "rect" | "ellipse" | "line" | "arrow" | "ink" }
  | { kind: "annotate"; mark: "highlight" | "underline" | "strike" | "note" } | { kind: "whiteout" } | { kind: "redact" };

export interface Defaults {
  text: { font: FontFamily; size: number; color: string; bold: boolean; italic: boolean; underline: boolean; align: "left" | "center" | "right" };
  shape: { stroke: string | null; fill: string | null; stroke_width: number; opacity: number };
  mark: { highlight: string; underline: string; strike: string };
  whiteout: string;
}

export const FONT_CSS: Record<FontFamily, string> = {
  helvetica: "Helvetica, Arial, 'Liberation Sans', sans-serif",
  times: "'Times New Roman', Times, 'Liberation Serif', serif",
  courier: "'Courier New', Courier, 'Liberation Mono', monospace",
};

let seq = 0;
export const oid = () => `o${Date.now().toString(36)}${(++seq).toString(36)}`;

export const ROTATABLE = new Set<ObjType>(["text", "image", "rect", "ellipse", "whiteout", "image_edit"]);
export const RESIZABLE = new Set<ObjType>(["text", "image", "rect", "ellipse", "whiteout", "redact", "link", "field", "image_edit", "text_edit"]);

/** Payload for the server, without UI-only fields. */
export function toItem(o: EdObj): Record<string, unknown> {
  const { id: _id, orig: _orig, preview: _preview, ...rest } = o;
  void _id; void _orig; void _preview;
  const out: Record<string, unknown> = { ...rest };
  if (o.type === "field") out.value = o.value ?? (o.field_type === "checkbox" || o.field_type === "radio" ? false : "");
  if (o.type === "text_edit" && o.text !== undefined) out.text = o.text.replace(/\n/g, " ");
  return out;
}
