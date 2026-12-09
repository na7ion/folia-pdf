import type { FileKind, FileRec } from "./api";

export type Category = "edit" | "organize" | "split" | "compress" | "convert" | "security" | "pages" | "ocr" | "advanced";
export type Opts = Record<string, unknown>;

export type FieldType =
  | "select" | "segmented" | "toggle" | "number" | "text" | "password" | "pages" | "color" | "slider" | "textarea"
  | "langs" | "image" | "positions" | "area" | "bookmarks" | "checks" | "pairs" | "permissions";

export interface Choice { value: string | number | boolean; label: string }

export interface Field {
  key: string;
  type: FieldType;
  label?: string;
  help?: string;
  default?: unknown;
  options?: Choice[];
  min?: number;
  max?: number;
  step?: number;
  unit?: string;
  placeholder?: string;
  showIf?: (o: Opts) => boolean;
  half?: boolean;
  /** area fields: "fraction" (0..1 of the page) or "points" (PDF points) */
  units?: "fraction" | "points";
}

export type EditorMode = "select" | "text" | "edit" | "image" | "sign" | "link" | "form" | "shape" | "annotate" | "whiteout" | "redact" | "find";

export interface ToolDef {
  slug: string;
  name: string;
  short: string;
  category: Category;
  engine: string;
  accept: FileKind[];
  multiple: boolean;
  minFiles?: number;
  maxFiles?: number;
  action: string;
  fields: Field[];
  perFile?: Field[];
  ui?: "generic" | "editor" | "organize" | "workflow";
  editorMode?: EditorMode;
  /** extra fixed options sent to the engine */
  fixed?: Opts;
  build?: (o: Opts, files: FileRec[]) => Opts;
  prefill?: "metadata" | "toc";
  needs?: "ocr" | "office" | "html";
  allowNoFiles?: boolean;
  popular?: boolean;
  keywords?: string;
  fileRoles?: string[];
  /** usable as a workflow step */
  step?: boolean;
}

export const CATEGORIES: { id: Category; name: string; blurb: string }[] = [
  { id: "edit", name: "Edit & sign", blurb: "Change text, add images, fill forms, sign" },
  { id: "organize", name: "Merge & organize", blurb: "Combine files, reorder and rotate pages" },
  { id: "split", name: "Split", blurb: "Break documents into smaller files" },
  { id: "compress", name: "Compress", blurb: "Make files smaller" },
  { id: "convert", name: "Convert", blurb: "To and from Word, Excel, images and more" },
  { id: "security", name: "Security", blurb: "Passwords, permissions, watermarks" },
  { id: "pages", name: "Page tools", blurb: "Crop, resize, number and stamp pages" },
  { id: "ocr", name: "Scans & OCR", blurb: "Make scanned documents searchable" },
  { id: "advanced", name: "Automation", blurb: "Chain tools and process files in batches" },
];

const PDF: FileKind[] = ["pdf"];
const PDF_IMG: FileKind[] = ["pdf", "image"];

const fontFields: Field[] = [
  { key: "font", type: "select", label: "Font", default: "helvetica", half: true,
    options: [{ value: "helvetica", label: "Helvetica" }, { value: "times", label: "Times" }, { value: "courier", label: "Courier" }] },
  { key: "size", type: "number", label: "Size", default: 10, min: 4, max: 200, unit: "pt", half: true },
  { key: "color", type: "color", label: "Colour", default: "#000000", half: true },
  { key: "margin_mm", type: "number", label: "Distance from edge", default: 10, min: 0, max: 200, unit: "mm", half: true },
  { key: "bold", type: "toggle", label: "Bold", default: false, half: true },
  { key: "italic", type: "toggle", label: "Italic", default: false, half: true },
];
const POSITION6: Choice[] = [
  { value: "top-left", label: "Top left" }, { value: "top-center", label: "Top centre" }, { value: "top-right", label: "Top right" },
  { value: "bottom-left", label: "Bottom left" }, { value: "bottom-center", label: "Bottom centre" }, { value: "bottom-right", label: "Bottom right" },
];
const NUMBER_STYLE: Choice[] = [
  { value: "arabic", label: "1, 2, 3" }, { value: "roman", label: "i, ii, iii" }, { value: "ROMAN", label: "I, II, III" },
  { value: "alpha", label: "a, b, c" }, { value: "ALPHA", label: "A, B, C" },
];
const PAPER: Choice[] = [
  { value: "a4", label: "A4" }, { value: "letter", label: "US Letter" }, { value: "legal", label: "US Legal" },
  { value: "a3", label: "A3" }, { value: "a5", label: "A5" }, { value: "b5", label: "B5" }, { value: "tabloid", label: "Tabloid" },
];
const pagesField = (label = "Pages", def = "all", help?: string): Field => ({
  key: "pages", type: "pages", label, default: def, placeholder: "all, or e.g. 1-3, 5, 8-", help,
});

const editorTool = (slug: string, name: string, short: string, mode: EditorMode, extra: Partial<ToolDef> = {}): ToolDef => ({
  slug, name, short, category: "edit", engine: "edit_apply", accept: PDF, multiple: false, action: "Open editor",
  fields: [], ui: "editor", editorMode: mode, ...extra,
});

const toPdfConvert = (slug: string, name: string, short: string, accept: string): ToolDef => ({
  slug, name, short, category: "convert", engine: "office_to_pdf", accept: ["office", "text"], multiple: true,
  action: "Convert to PDF", fields: [], needs: "office", keywords: accept, step: false,
});

export const TOOLS: ToolDef[] = [
  // ---------------------------------------------------------------- edit & sign
  editorTool("edit-pdf", "Edit PDF", "Change existing text, add text, images, shapes and links", "select",
    { popular: true, keywords: "editor modify change text typewriter" }),
  editorTool("fill-and-sign", "Fill & sign", "Fill in form fields and add your signature", "sign",
    { popular: true, keywords: "signature e-sign forms fill" }),
  editorTool("edit-text", "Edit existing text", "Click any line of text to rewrite it", "edit", { keywords: "change text typo fix" }),
  editorTool("annotate-pdf", "Annotate", "Highlight, underline, strike out and comment", "annotate",
    { keywords: "highlight underline strikethrough comment note markup" }),
  editorTool("create-forms", "Create forms", "Add text fields, checkboxes and dropdowns", "form",
    { keywords: "fillable form fields checkbox dropdown radio" }),
  editorTool("add-links", "Add & edit links", "Insert hyperlinks or change existing ones", "link", { keywords: "hyperlink url" }),
  editorTool("whiteout", "Whiteout", "Cover parts of a page with white boxes", "whiteout", { keywords: "erase hide cover white out" }),
  editorTool("redact", "Redact", "Permanently remove sensitive text and images", "redact", { keywords: "blackout black bar censor remove" }),
  {
    slug: "find-and-replace", name: "Find & replace", short: "Replace text throughout a document", category: "edit",
    engine: "find_replace", accept: PDF, multiple: true, action: "Replace text", step: true, keywords: "search substitute",
    fields: [
      { key: "pairs", type: "pairs", label: "Replacements", default: [{ find: "", replace: "" }] },
      { key: "match_case", type: "toggle", label: "Match case", default: false, half: true },
      { key: "whole_word", type: "toggle", label: "Whole words only", default: false, half: true },
    ],
  },
  // ---------------------------------------------------------------- organize
  {
    slug: "merge", name: "Merge PDF", short: "Combine PDFs and images into one document", category: "organize",
    engine: "merge", accept: PDF_IMG, multiple: true, minFiles: 1, action: "Merge files", popular: true, step: true,
    keywords: "combine join append",
    perFile: [{ key: "ranges", type: "pages", label: "Pages", default: "all", placeholder: "all" }],
    fields: [
      { key: "bookmarks", type: "select", label: "Bookmarks", default: "files_keep", options: [
        { value: "files_keep", label: "One per file, keep existing" }, { value: "files", label: "One per file" },
        { value: "keep", label: "Keep existing only" }, { value: "none", label: "None" }] },
      { key: "toc_page", type: "toggle", label: "Add a table of contents page", default: false },
      { key: "footer_filename", type: "toggle", label: "Print the file name in each page footer", default: false },
      { key: "forms", type: "select", label: "Form fields", default: "merge", options: [
        { value: "merge", label: "Keep (merge fields with the same name)" }, { value: "rename", label: "Keep (rename duplicates)" },
        { value: "flatten", label: "Flatten into the page" }, { value: "discard", label: "Remove" }] },
      { key: "page_size", type: "select", label: "Page size", default: "keep", options: [
        { value: "keep", label: "Keep original sizes" }, { value: "first", label: "Same as the first page" },
        { value: "a4", label: "A4" }, { value: "letter", label: "US Letter" }] },
      { key: "blank_if_odd", type: "toggle", label: "Add a blank page after files with an odd page count", default: false,
        help: "Keeps every file starting on a new sheet when printed double-sided." },
    ],
  },
  {
    slug: "organize", name: "Organize pages", short: "Reorder, rotate, delete and move pages visually", category: "organize",
    engine: "compose", accept: PDF, multiple: true, action: "Save documents", fields: [], ui: "organize", popular: true,
    keywords: "reorder rearrange sort move pages visual",
  },
  {
    slug: "rotate", name: "Rotate pages", short: "Turn pages permanently", category: "organize", engine: "rotate",
    accept: PDF, multiple: true, action: "Rotate pages", step: true, keywords: "turn orientation",
    fields: [
      { key: "angle", type: "segmented", label: "Rotation", default: 90, options: [
        { value: 90, label: "Clockwise" }, { value: 180, label: "Upside down" }, { value: 270, label: "Anticlockwise" }] },
      pagesField(),
    ],
  },
  {
    slug: "delete-pages", name: "Delete pages", short: "Remove pages you don't need", category: "organize",
    engine: "delete_pages", accept: PDF, multiple: true, action: "Delete pages", step: true, keywords: "remove",
    fields: [{ key: "pages", type: "pages", label: "Pages to delete", default: "", placeholder: "e.g. 2, 5-7" }],
  },
  {
    slug: "extract-pages", name: "Extract pages", short: "Copy selected pages into a new PDF", category: "organize",
    engine: "extract_pages", accept: PDF, multiple: true, action: "Extract pages", step: true, keywords: "select copy",
    fields: [
      { key: "pages", type: "pages", label: "Pages to extract", default: "", placeholder: "e.g. 1-3, 8" },
      { key: "separate", type: "toggle", label: "Save each page as its own file", default: false },
    ],
  },
  {
    slug: "duplicate-pages", name: "Duplicate pages", short: "Repeat pages in place", category: "organize",
    engine: "duplicate_pages", accept: PDF, multiple: true, action: "Duplicate pages", step: true, keywords: "copy repeat",
    fields: [pagesField("Pages to duplicate"), { key: "copies", type: "number", label: "Copies of each", default: 1, min: 1, max: 20 }],
  },
  {
    slug: "alternate-mix", name: "Alternate & mix", short: "Interleave pages from two or more PDFs", category: "organize",
    engine: "alternate_mix", accept: PDF_IMG, multiple: true, minFiles: 2, action: "Mix pages",
    keywords: "interleave odd even scans collate duplex",
    perFile: [
      { key: "reverse", type: "toggle", label: "Reverse order", default: false },
      { key: "take", type: "number", label: "Pages per turn", default: 1, min: 1, max: 50 },
    ],
    fields: [{ key: "repeat_shorter", type: "toggle", label: "Repeat shorter files until the longest ends", default: false }],
  },
  {
    slug: "insert-pages", name: "Insert pages & covers", short: "Add a cover, back page or separator sheets", category: "organize",
    engine: "insert_pages", accept: PDF_IMG, multiple: true, minFiles: 2, maxFiles: 2, action: "Insert pages",
    keywords: "cover page add pages separator", fileRoles: ["Main document", "Pages to insert"],
    fields: [
      { key: "position", type: "segmented", label: "Where", default: "start", options: [
        { value: "start", label: "At the start" }, { value: "end", label: "At the end" }, { value: "after", label: "After page…" }] },
      { key: "after_page", type: "number", label: "After page", default: 1, min: 1, showIf: (o) => o.position === "after" },
      { key: "every", type: "number", label: "Or repeat after every N pages", default: 0, min: 0, help: "0 inserts once." },
      { key: "insert_pages", type: "pages", label: "Pages of the inserted file", default: "all" },
    ],
  },
  // ---------------------------------------------------------------- split
  {
    slug: "split", name: "Split PDF", short: "Split by page numbers, ranges or every page", category: "split", engine: "split",
    accept: PDF, multiple: true, action: "Split PDF", popular: true, step: true, keywords: "separate divide break",
    fields: [
      { key: "mode", type: "select", label: "How to split", default: "every_page", options: [
        { value: "every_page", label: "Every page into its own file" }, { value: "after_pages", label: "After specific pages" },
        { value: "ranges", label: "Into custom page ranges" }, { value: "every_n", label: "Every N pages" },
        { value: "odd_even", label: "Odd and even pages" }] },
      { key: "pages", type: "pages", label: "Split after pages", default: "", placeholder: "e.g. 3, 7",
        showIf: (o) => o.mode === "after_pages" },
      { key: "pages", type: "pages", label: "Ranges (one file each)", default: "", placeholder: "e.g. 1-3, 4-10, 11-",
        showIf: (o) => o.mode === "ranges" },
      { key: "n", type: "number", label: "Pages per file", default: 2, min: 1, showIf: (o) => o.mode === "every_n" },
    ],
  },
  {
    slug: "split-by-bookmarks", name: "Split by bookmarks", short: "One file per chapter or section", category: "split",
    engine: "split", fixed: { mode: "bookmarks" }, accept: PDF, multiple: true, action: "Split PDF", step: true,
    keywords: "outline chapters sections",
    fields: [
      { key: "bookmark_level", type: "number", label: "Bookmark level", default: 1, min: 1, max: 10,
        help: "Level 1 splits at top-level bookmarks, level 2 at their children." },
      { key: "bookmark_match", type: "text", label: "Only bookmarks containing (optional)", default: "", placeholder: "e.g. Chapter" },
    ],
  },
  {
    slug: "split-by-size", name: "Split by size", short: "Keep every file under a size limit", category: "split",
    engine: "split", fixed: { mode: "size" }, accept: PDF, multiple: true, action: "Split PDF", step: true,
    keywords: "email attachment limit mb",
    fields: [{ key: "max_mb", type: "number", label: "Maximum size per file", default: 5, min: 0.1, step: 0.5, unit: "MB" }],
  },
  {
    slug: "split-by-text", name: "Split by text", short: "Start a new file when text in an area changes", category: "split",
    engine: "split", fixed: { mode: "text" }, accept: PDF, multiple: false, action: "Split PDF",
    keywords: "invoice number customer name content",
    fields: [
      { key: "by", type: "segmented", label: "Split when", default: "area", options: [
        { value: "area", label: "Text in an area changes" }, { value: "pattern", label: "A page contains text" }] },
      { key: "area", type: "area", units: "points", label: "Select the area that holds the changing text",
        showIf: (o) => o.by !== "pattern", help: "Drag a box around e.g. the invoice number on the first page." },
      { key: "pattern", type: "text", label: "Text or pattern", default: "", placeholder: "e.g. Invoice No.",
        showIf: (o) => o.by === "pattern", help: "A new file starts at every page containing this text (regular expressions allowed)." },
      { key: "name_by_text", type: "toggle", label: "Name files after the text found", default: true },
    ],
    build: (o) => ({ ...o, area: o.by === "pattern" ? null : o.area, pattern: o.by === "pattern" ? o.pattern : "" }),
  },
  {
    slug: "split-in-half", name: "Split pages in half", short: "Cut two-page scans into single pages", category: "split",
    engine: "split_half", accept: PDF, multiple: true, action: "Split pages", step: true, keywords: "two page scan spread book a3",
    fields: [
      { key: "direction", type: "segmented", label: "Cut", default: "vertical", options: [
        { value: "vertical", label: "Left | right" }, { value: "horizontal", label: "Top / bottom" }] },
      { key: "ratio", type: "slider", label: "Cut position", default: 0.5, min: 0.2, max: 0.8, step: 0.01 },
      { key: "right_to_left", type: "toggle", label: "Right-to-left reading order", default: false, showIf: (o) => o.direction !== "horizontal" },
      { key: "skip_first", type: "toggle", label: "Keep the first page whole (cover)", default: false, half: true },
      { key: "skip_last", type: "toggle", label: "Keep the last page whole", default: false, half: true },
      pagesField("Pages to split"),
    ],
  },
  // ---------------------------------------------------------------- compress
  {
    slug: "compress", name: "Compress PDF", short: "Reduce file size while keeping it readable", category: "compress",
    engine: "compress", accept: PDF, multiple: true, action: "Compress PDF", popular: true, step: true, keywords: "shrink reduce smaller optimize",
    fields: [
      { key: "level", type: "segmented", label: "Compression", default: "medium", options: [
        { value: "low", label: "Light" }, { value: "medium", label: "Balanced" }, { value: "high", label: "Strong" }, { value: "custom", label: "Custom" }] },
      { key: "dpi", type: "slider", label: "Image resolution", default: 150, min: 50, max: 300, step: 10, unit: "dpi",
        showIf: (o) => o.level === "custom" },
      { key: "quality", type: "slider", label: "Image quality", default: 70, min: 10, max: 95, step: 5, unit: "%",
        showIf: (o) => o.level === "custom" },
      { key: "grayscale", type: "toggle", label: "Convert to grayscale", default: false },
      { key: "remove_metadata", type: "toggle", label: "Remove document properties", default: false },
    ],
  },
  // ---------------------------------------------------------------- convert
  {
    slug: "pdf-to-word", name: "PDF to Word", short: "Editable .docx with layout, tables and images", category: "convert",
    engine: "pdf_to_word", accept: PDF, multiple: true, action: "Convert to Word", popular: true, step: true, keywords: "docx doc microsoft",
    fields: [pagesField()],
  },
  {
    slug: "pdf-to-excel", name: "PDF to Excel", short: "Pull tables into an .xlsx workbook", category: "convert",
    engine: "pdf_to_excel", accept: PDF, multiple: true, action: "Convert to Excel", popular: true, step: true, keywords: "xlsx spreadsheet table",
    fields: [
      { key: "layout", type: "select", label: "Sheets", default: "sheet_per_table", options: [
        { value: "sheet_per_table", label: "One sheet per table" }, { value: "sheet_per_page", label: "One sheet per page" },
        { value: "single_sheet", label: "Everything on one sheet" }] },
      { key: "detect_numbers", type: "toggle", label: "Store numbers as numbers", default: true },
      pagesField(),
    ],
  },
  {
    slug: "pdf-to-csv", name: "PDF to CSV", short: "Export tables as comma-separated values", category: "convert",
    engine: "pdf_to_csv", accept: PDF, multiple: true, action: "Convert to CSV", step: true, keywords: "table data",
    fields: [
      { key: "single_file", type: "toggle", label: "All tables in one file", default: true },
      { key: "delimiter", type: "segmented", label: "Separator", default: ",", options: [
        { value: ",", label: "Comma" }, { value: ";", label: "Semicolon" }, { value: "\t", label: "Tab" }] },
      pagesField(),
    ],
  },
  {
    slug: "pdf-to-powerpoint", name: "PDF to PowerPoint", short: "Slides with editable text boxes", category: "convert",
    engine: "pdf_to_ppt", accept: PDF, multiple: true, action: "Convert to PowerPoint", step: true, keywords: "pptx slides presentation",
    fields: [{ key: "editable_text", type: "toggle", label: "Make text editable", default: true }, pagesField()],
  },
  {
    slug: "pdf-to-jpg", name: "PDF to JPG", short: "Save every page as an image", category: "convert", engine: "pdf_to_image",
    fixed: { format: "jpg" }, accept: PDF, multiple: true, action: "Convert to JPG", popular: true, step: true, keywords: "image picture jpeg",
    fields: [
      { key: "dpi", type: "select", label: "Resolution", default: 150, options: [
        { value: 72, label: "72 dpi (screen)" }, { value: 150, label: "150 dpi" }, { value: 300, label: "300 dpi (print)" }, { value: 600, label: "600 dpi" }] },
      { key: "quality", type: "slider", label: "Quality", default: 90, min: 30, max: 100, step: 5, unit: "%" },
      { key: "color", type: "segmented", label: "Colour", default: "color", options: [{ value: "color", label: "Colour" }, { value: "gray", label: "Grayscale" }] },
      pagesField(),
    ],
  },
  {
    slug: "pdf-to-png", name: "PDF to PNG", short: "Lossless page images, optional transparency", category: "convert",
    engine: "pdf_to_image", fixed: { format: "png" }, accept: PDF, multiple: true, action: "Convert to PNG", step: true, keywords: "image",
    fields: [
      { key: "dpi", type: "select", label: "Resolution", default: 150, options: [
        { value: 72, label: "72 dpi" }, { value: 150, label: "150 dpi" }, { value: 300, label: "300 dpi" }] },
      { key: "color", type: "segmented", label: "Colour", default: "color", options: [
        { value: "color", label: "Colour" }, { value: "gray", label: "Grayscale" }, { value: "bw", label: "Black & white" }] },
      { key: "transparent", type: "toggle", label: "Transparent background", default: false, showIf: (o) => o.color === "color" },
      pagesField(),
    ],
  },
  {
    slug: "pdf-to-tiff", name: "PDF to TIFF", short: "Multi-page TIFF for archiving and fax", category: "convert",
    engine: "pdf_to_image", fixed: { format: "tiff" }, accept: PDF, multiple: true, action: "Convert to TIFF", step: true, keywords: "tif fax archive",
    fields: [
      { key: "dpi", type: "select", label: "Resolution", default: 200, options: [
        { value: 100, label: "100 dpi" }, { value: 200, label: "200 dpi" }, { value: 300, label: "300 dpi" }] },
      { key: "color", type: "segmented", label: "Colour", default: "color", options: [
        { value: "color", label: "Colour" }, { value: "gray", label: "Grayscale" }, { value: "bw", label: "Black & white" }] },
      { key: "tiff_multipage", type: "toggle", label: "One multi-page file", default: true },
      pagesField(),
    ],
  },
  {
    slug: "pdf-to-text", name: "PDF to text", short: "Extract plain text or Markdown", category: "convert", engine: "pdf_to_text",
    accept: PDF, multiple: true, action: "Extract text", step: true, keywords: "txt markdown md copy",
    fields: [
      { key: "format", type: "segmented", label: "Format", default: "text", options: [
        { value: "text", label: "Plain text" }, { value: "layout", label: "Keep layout" }, { value: "markdown", label: "Markdown" }] },
      { key: "page_breaks", type: "toggle", label: "Mark page breaks", default: true, showIf: (o) => o.format !== "markdown" },
      pagesField(),
    ],
  },
  toPdfConvert("word-to-pdf", "Word to PDF", "Convert .docx, .doc and .odt documents", "docx doc odt rtf"),
  toPdfConvert("excel-to-pdf", "Excel to PDF", "Convert .xlsx, .xls and .ods spreadsheets", "xlsx xls ods spreadsheet"),
  toPdfConvert("powerpoint-to-pdf", "PowerPoint to PDF", "Convert .pptx, .ppt and .odp slides", "pptx ppt odp slides"),
  {
    slug: "jpg-to-pdf", name: "Images to PDF", short: "Turn JPG, PNG and TIFF images into a PDF", category: "convert",
    engine: "image_to_pdf", accept: ["image"], multiple: true, action: "Create PDF", popular: true, keywords: "jpg png tiff photo scan picture",
    fields: [
      { key: "page_size", type: "select", label: "Page size", default: "fit", options: [{ value: "fit", label: "Same as the image" }, ...PAPER] },
      { key: "orientation", type: "segmented", label: "Orientation", default: "auto", showIf: (o) => o.page_size !== "fit", options: [
        { value: "auto", label: "Automatic" }, { value: "portrait", label: "Portrait" }, { value: "landscape", label: "Landscape" }] },
      { key: "margin_mm", type: "number", label: "Margin", default: 0, min: 0, max: 100, unit: "mm" },
      { key: "combine", type: "toggle", label: "Combine all images into one PDF", default: true },
    ],
  },
  {
    slug: "html-to-pdf", name: "HTML to PDF", short: "Convert web pages, HTML files or markup", category: "convert",
    engine: "html_to_pdf", accept: ["html", "text"], multiple: true, action: "Convert to PDF", needs: "html", allowNoFiles: true,
    keywords: "web page url website html",
    fields: [
      { key: "url", type: "text", label: "Web address", default: "", placeholder: "https://…", help: "Or upload .html files, or paste markup below." },
      { key: "html", type: "textarea", label: "Paste HTML (optional)", default: "" },
      { key: "page_size", type: "select", label: "Page size", default: "A4", half: true, options: [
        { value: "A4", label: "A4" }, { value: "Letter", label: "US Letter" }, { value: "Legal", label: "US Legal" }, { value: "A3", label: "A3" }] },
      { key: "landscape", type: "toggle", label: "Landscape", default: false, half: true },
      { key: "single_page", type: "toggle", label: "One long page (no page breaks)", default: false },
      { key: "media", type: "segmented", label: "Styles", default: "screen", options: [{ value: "screen", label: "As on screen" }, { value: "print", label: "Print styles" }] },
      { key: "margin_mm", type: "number", label: "Margins", default: 10, min: 0, max: 50, unit: "mm", half: true },
      { key: "background", type: "toggle", label: "Print backgrounds", default: true, half: true },
    ],
  },
  // ---------------------------------------------------------------- security
  {
    slug: "protect", name: "Protect PDF", short: "Add a password and limit printing or copying", category: "security", engine: "protect",
    accept: PDF, multiple: true, action: "Protect PDF", popular: true, step: true, keywords: "password encrypt lock secure permissions",
    fields: [
      { key: "user_password", type: "password", label: "Password to open", default: "", help: "Leave empty to allow opening without a password." },
      { key: "owner_password", type: "password", label: "Password to change permissions", default: "",
        help: "Needed to lift the restrictions below later." },
      { key: "perms", type: "permissions", label: "Allow people to" },
      { key: "algorithm", type: "select", label: "Encryption", default: "aes256", options: [
        { value: "aes256", label: "AES 256-bit (recommended)" }, { value: "aes128", label: "AES 128-bit" }, { value: "rc4", label: "RC4 128-bit (legacy readers)" }] },
    ],
  },
  {
    slug: "unlock", name: "Unlock PDF", short: "Remove a password or usage restrictions", category: "security", engine: "unlock",
    accept: PDF, multiple: true, action: "Unlock PDF", step: true, keywords: "remove password decrypt restrictions",
    fields: [
      { key: "password", type: "password", label: "Password", default: "", help: "The document's open or owner password." },
      { key: "confirm_rights", type: "toggle", label: "I own this document or am authorised to remove its restrictions", default: false,
        help: "Required for files that open freely but block printing, copying or editing." },
    ],
  },
  {
    slug: "watermark", name: "Watermark", short: "Stamp text or an image across pages", category: "security", engine: "watermark",
    accept: PDF, multiple: true, action: "Add watermark", step: true, keywords: "stamp confidential draft logo",
    fields: [
      { key: "mode", type: "segmented", label: "Watermark", default: "text", options: [{ value: "text", label: "Text" }, { value: "image", label: "Image" }] },
      { key: "text", type: "text", label: "Text", default: "CONFIDENTIAL", showIf: (o) => o.mode !== "image" },
      { key: "image_file", type: "image", label: "Image", showIf: (o) => o.mode === "image" },
      { key: "image_scale", type: "slider", label: "Image width", default: 0.5, min: 0.05, max: 1, step: 0.05, unit: "of page",
        showIf: (o) => o.mode === "image" },
      { key: "font", type: "select", label: "Font", default: "helvetica", half: true, showIf: (o) => o.mode !== "image",
        options: [{ value: "helvetica", label: "Helvetica" }, { value: "times", label: "Times" }, { value: "courier", label: "Courier" }] },
      { key: "size", type: "number", label: "Size", default: 60, min: 4, max: 400, unit: "pt", half: true, showIf: (o) => o.mode !== "image" },
      { key: "color", type: "color", label: "Colour", default: "#d32f2f", half: true, showIf: (o) => o.mode !== "image" },
      { key: "bold", type: "toggle", label: "Bold", default: true, half: true, showIf: (o) => o.mode !== "image" },
      { key: "opacity", type: "slider", label: "Opacity", default: 0.3, min: 0.05, max: 1, step: 0.05 },
      { key: "angle", type: "slider", label: "Angle", default: 45, min: -90, max: 90, step: 5, unit: "°" },
      { key: "position", type: "select", label: "Position", default: "center", options: [
        { value: "center", label: "Centre" }, { value: "tile", label: "Tiled across the page" }, { value: "top-left", label: "Top left" },
        { value: "top-center", label: "Top centre" }, { value: "top-right", label: "Top right" }, { value: "bottom-left", label: "Bottom left" },
        { value: "bottom-center", label: "Bottom centre" }, { value: "bottom-right", label: "Bottom right" }] },
      { key: "layer", type: "segmented", label: "Layer", default: "over", options: [{ value: "over", label: "Over content" }, { value: "under", label: "Behind content" }] },
      pagesField(),
    ],
  },
  {
    slug: "flatten", name: "Flatten PDF", short: "Make form fields and comments part of the page", category: "security", engine: "flatten",
    accept: PDF, multiple: true, action: "Flatten PDF", step: true, keywords: "forms annotations lock fields",
    fields: [
      { key: "forms", type: "toggle", label: "Form fields", default: true },
      { key: "annotations", type: "toggle", label: "Comments and annotations", default: true },
    ],
  },
  // ---------------------------------------------------------------- page tools
  {
    slug: "crop", name: "Crop PDF", short: "Trim margins or select an area to keep", category: "pages", engine: "crop",
    accept: PDF, multiple: true, action: "Crop PDF", step: true, keywords: "trim cut margins whitespace",
    fields: [
      { key: "mode", type: "segmented", label: "Crop by", default: "box", options: [
        { value: "box", label: "Drawing a box" }, { value: "auto", label: "Removing white margins" }, { value: "margins", label: "Exact margins" }] },
      { key: "box", type: "area", units: "fraction", label: "Drag to select the area to keep", showIf: (o) => o.mode === "box" },
      { key: "padding_mm", type: "number", label: "Space to keep around content", default: 2, min: 0, max: 50, unit: "mm", showIf: (o) => o.mode === "auto" },
      { key: "margins_mm", type: "text", label: "Margins to remove (top, right, bottom, left)", default: "10, 10, 10, 10", unit: "mm",
        showIf: (o) => o.mode === "margins" },
      pagesField(),
    ],
    build: (o) => ({ ...o, margins_mm: String(o.margins_mm ?? "0,0,0,0").split(/[,\s]+/).filter(Boolean).map(Number).concat([0, 0, 0, 0]).slice(0, 4) }),
  },
  {
    slug: "resize", name: "Resize pages", short: "Change page size to A4, Letter or custom", category: "pages", engine: "resize",
    accept: PDF, multiple: true, action: "Resize pages", step: true, keywords: "page size scale a4 letter",
    fields: [
      { key: "size", type: "select", label: "Page size", default: "a4", options: [...PAPER, { value: "custom", label: "Custom" }] },
      { key: "width_mm", type: "number", label: "Width", default: 210, min: 20, max: 5000, unit: "mm", half: true, showIf: (o) => o.size === "custom" },
      { key: "height_mm", type: "number", label: "Height", default: 297, min: 20, max: 5000, unit: "mm", half: true, showIf: (o) => o.size === "custom" },
      { key: "orientation", type: "segmented", label: "Orientation", default: "auto", options: [
        { value: "auto", label: "Match each page" }, { value: "portrait", label: "Portrait" }, { value: "landscape", label: "Landscape" }] },
      { key: "mode", type: "select", label: "Content", default: "fit", options: [
        { value: "fit", label: "Scale to fit, keep proportions" }, { value: "stretch", label: "Stretch to fill" }, { value: "canvas", label: "Keep content size, change paper only" }] },
      pagesField(),
    ],
  },
  {
    slug: "add-margins", name: "Add margins", short: "Extra white space around pages", category: "pages", engine: "margins",
    accept: PDF, multiple: true, action: "Add margins", step: true, keywords: "padding border binding gutter",
    fields: [
      { key: "top_mm", type: "number", label: "Top", default: 10, min: 0, max: 500, unit: "mm", half: true },
      { key: "bottom_mm", type: "number", label: "Bottom", default: 10, min: 0, max: 500, unit: "mm", half: true },
      { key: "left_mm", type: "number", label: "Left", default: 10, min: 0, max: 500, unit: "mm", half: true },
      { key: "right_mm", type: "number", label: "Right", default: 10, min: 0, max: 500, unit: "mm", half: true },
      { key: "keep_size", type: "toggle", label: "Keep the page size (shrink the content instead)", default: false },
      pagesField(),
    ],
  },
  {
    slug: "flip", name: "Flip pages", short: "Mirror pages horizontally or vertically", category: "pages", engine: "flip",
    accept: PDF, multiple: true, action: "Flip pages", step: true, keywords: "mirror reverse",
    fields: [
      { key: "direction", type: "segmented", label: "Direction", default: "horizontal", options: [
        { value: "horizontal", label: "Horizontal" }, { value: "vertical", label: "Vertical" }, { value: "both", label: "Both" }] },
      pagesField(),
    ],
  },
  {
    slug: "grayscale", name: "Grayscale PDF", short: "Remove colour from text, graphics and images", category: "pages", engine: "grayscale",
    accept: PDF, multiple: true, action: "Convert to grayscale", step: true, keywords: "black white monochrome greyscale colour",
    fields: [
      { key: "text_and_graphics", type: "toggle", label: "Text and graphics", default: true },
      { key: "images", type: "toggle", label: "Images", default: true },
    ],
  },
  {
    slug: "page-numbers", name: "Page numbers", short: "Number pages in any position and style", category: "pages", engine: "page_numbers",
    accept: PDF, multiple: true, action: "Add page numbers", popular: true, step: true, keywords: "numbering pagination",
    fields: [
      { key: "position", type: "select", label: "Position", default: "bottom-center", options: POSITION6 },
      { key: "template", type: "text", label: "Format", default: "{n}", help: "Use {n} for the number and {total} for the page count, e.g. Page {n} of {total}." },
      { key: "style", type: "select", label: "Numbers", default: "arabic", options: NUMBER_STYLE, half: true },
      { key: "start", type: "number", label: "Start at", default: 1, min: 0, half: true },
      { key: "pages", type: "pages", label: "Pages to number", default: "all", placeholder: "all, or e.g. 3-" },
      { key: "count_from", type: "segmented", label: "Count from", default: "first_selected", options: [
        { value: "first_selected", label: "First numbered page" }, { value: "first_page", label: "First page of the file" }] },
      { key: "mirror", type: "toggle", label: "Mirror left/right on even pages (books)", default: false },
      ...fontFields,
    ],
  },
  {
    slug: "header-footer", name: "Header & footer", short: "Add text, dates and file names to page edges", category: "pages", engine: "header_footer",
    accept: PDF, multiple: true, action: "Add header & footer", step: true, keywords: "stamp date filename",
    fields: [
      { key: "texts", type: "positions", label: "Text", default: {}, help: "Placeholders: {n} page, {total} pages, {filename}, {date}, {time}." },
      { key: "style", type: "select", label: "Number style", default: "arabic", options: NUMBER_STYLE, half: true },
      { key: "start", type: "number", label: "First number", default: 1, min: 0, half: true },
      { key: "skip_first", type: "toggle", label: "Skip the first page", default: false },
      pagesField(),
      ...fontFields,
    ],
  },
  {
    slug: "bates-numbering", name: "Bates numbering", short: "Legal page identifiers across many files", category: "pages", engine: "bates",
    accept: PDF, multiple: true, action: "Add Bates numbers", step: true, keywords: "legal discovery numbering stamp",
    fields: [
      { key: "prefix", type: "text", label: "Prefix", default: "", placeholder: "e.g. ACME", half: true },
      { key: "suffix", type: "text", label: "Suffix", default: "", half: true },
      { key: "start", type: "number", label: "Start number", default: 1, min: 0, half: true },
      { key: "digits", type: "number", label: "Digits", default: 6, min: 1, max: 15, half: true },
      { key: "position", type: "select", label: "Position", default: "bottom-right", options: POSITION6 },
      { key: "rename_files", type: "toggle", label: "Name files by their Bates range", default: false },
      ...fontFields,
    ],
  },
  {
    slug: "bookmarks", name: "Edit bookmarks", short: "Create, edit or generate a table of contents", category: "pages", engine: "bookmarks",
    accept: PDF, multiple: false, action: "Save bookmarks", prefill: "toc", keywords: "outline toc table of contents navigation",
    fields: [
      { key: "mode", type: "segmented", label: "Bookmarks", default: "set", options: [
        { value: "set", label: "Edit by hand" }, { value: "auto", label: "Generate from headings" }] },
      { key: "bookmarks", type: "bookmarks", label: "Bookmarks", default: [], showIf: (o) => o.mode !== "auto" },
      { key: "auto_levels", type: "number", label: "Heading levels to detect", default: 2, min: 1, max: 4, showIf: (o) => o.mode === "auto" },
    ],
  },
  {
    slug: "metadata", name: "Edit metadata", short: "Title, author, subject and keywords", category: "pages", engine: "metadata",
    accept: PDF, multiple: false, action: "Save properties", prefill: "metadata", keywords: "properties author title info",
    fields: [
      { key: "title", type: "text", label: "Title", default: "" },
      { key: "author", type: "text", label: "Author", default: "" },
      { key: "subject", type: "text", label: "Subject", default: "" },
      { key: "keywords", type: "text", label: "Keywords", default: "" },
      { key: "creator", type: "text", label: "Created with", default: "", half: true },
      { key: "producer", type: "text", label: "Producer", default: "", half: true },
      { key: "clear_all", type: "toggle", label: "Remove all other properties", default: false },
    ],
  },
  {
    slug: "n-up", name: "N-up (pages per sheet)", short: "Print 2, 4 or more pages on one sheet", category: "pages", engine: "nup",
    accept: PDF, multiple: true, action: "Arrange pages", step: true, keywords: "nup multiple pages per sheet handout imposition",
    fields: [
      { key: "per_sheet", type: "segmented", label: "Pages per sheet", default: 2, options: [2, 4, 6, 8, 9, 16].map((n) => ({ value: n, label: String(n) })) },
      { key: "sheet", type: "select", label: "Sheet size", default: "a4", options: [{ value: "same", label: "Same as the pages" }, ...PAPER] },
      { key: "order", type: "segmented", label: "Order", default: "horizontal", options: [
        { value: "horizontal", label: "Across, then down" }, { value: "vertical", label: "Down, then across" }] },
      { key: "margin_mm", type: "number", label: "Margin", default: 5, min: 0, max: 50, unit: "mm", half: true },
      { key: "spacing_mm", type: "number", label: "Gap", default: 3, min: 0, max: 50, unit: "mm", half: true },
      { key: "borders", type: "toggle", label: "Draw page borders", default: false },
      { key: "right_to_left", type: "toggle", label: "Right to left", default: false },
    ],
  },
  {
    slug: "extract-images", name: "Extract images", short: "Save every embedded picture", category: "pages", engine: "extract_images",
    accept: PDF, multiple: true, action: "Extract images", keywords: "pictures photos export",
    fields: [
      { key: "format", type: "segmented", label: "Format", default: "original", options: [{ value: "original", label: "Original" }, { value: "png", label: "PNG" }] },
      { key: "min_px", type: "number", label: "Skip images smaller than", default: 32, min: 1, unit: "px" },
      pagesField(),
    ],
  },
  {
    slug: "remove-annotations", name: "Remove annotations", short: "Delete comments, highlights, links or fields", category: "pages",
    engine: "remove_annotations", accept: PDF, multiple: true, action: "Remove annotations", step: true, keywords: "comments clean markup",
    fields: [
      { key: "types", type: "checks", label: "Remove", default: ["all"], options: [
        { value: "all", label: "Everything" }, { value: "comments", label: "Comments & notes" }, { value: "markup", label: "Highlights, underlines, strike-outs" },
        { value: "drawings", label: "Drawings & shapes" }, { value: "stamps", label: "Stamps" }, { value: "links", label: "Links" },
        { value: "forms", label: "Form fields" }, { value: "attachments", label: "File attachments" }] },
      pagesField(),
    ],
  },
  {
    slug: "repair", name: "Repair PDF", short: "Recover damaged or unreadable files", category: "pages", engine: "repair",
    accept: PDF, multiple: true, action: "Repair PDF", step: true, keywords: "fix broken corrupt recover", fields: [],
  },
  // ---------------------------------------------------------------- OCR
  {
    slug: "ocr", name: "OCR PDF", short: "Make scanned PDFs searchable and selectable", category: "ocr", engine: "ocr",
    accept: PDF_IMG, multiple: true, action: "Recognise text", needs: "ocr", popular: true, step: true,
    keywords: "scan searchable text recognition tesseract",
    fields: [
      { key: "languages", type: "langs", label: "Document languages", default: ["eng"] },
      { key: "auto_rotate", type: "toggle", label: "Turn sideways and upside-down pages upright", default: true },
      { key: "deskew", type: "toggle", label: "Straighten tilted pages", default: true },
      { key: "mode", type: "segmented", label: "Pages that already have text", default: "skip_text", options: [
        { value: "skip_text", label: "Skip them" }, { value: "force", label: "Recognise anyway" }] },
      { key: "output", type: "select", label: "Result", default: "pdf", options: [
        { value: "pdf", label: "Searchable PDF" }, { value: "both", label: "Searchable PDF and a text file" }, { value: "text", label: "Text file only" }] },
      pagesField(),
    ],
  },
  {
    slug: "scan-to-text", name: "Extract text from scans", short: "Read the text in scanned pages into a .txt file", category: "ocr",
    engine: "ocr", fixed: { output: "text" }, accept: PDF_IMG, multiple: true, action: "Extract text", needs: "ocr",
    keywords: "ocr image to text read scan",
    fields: [
      { key: "languages", type: "langs", label: "Document languages", default: ["eng"] },
      { key: "auto_rotate", type: "toggle", label: "Detect page orientation", default: true },
      { key: "deskew", type: "toggle", label: "Straighten tilted pages", default: true },
      pagesField(),
    ],
  },
  {
    slug: "deskew", name: "Deskew & rotate scans", short: "Straighten tilted scans and turn pages upright", category: "ocr",
    engine: "ocr", fixed: { output: "pdf", mode: "force" }, accept: PDF_IMG, multiple: true, action: "Straighten pages", needs: "ocr",
    keywords: "straighten tilt crooked scan orientation",
    fields: [
      { key: "languages", type: "langs", label: "Document languages", default: ["eng"], help: "Text is also made searchable." },
      { key: "auto_rotate", type: "toggle", label: "Turn pages upright", default: true },
      { key: "deskew", type: "toggle", label: "Straighten tilted pages", default: true },
    ],
  },
  // ---------------------------------------------------------------- advanced
  {
    slug: "workflows", name: "Workflows", short: "Chain tools and run them on many files at once", category: "advanced", engine: "workflow",
    accept: ["pdf", "image", "office", "html", "text"], multiple: true, action: "Run workflow", ui: "workflow", fields: [],
    keywords: "automate batch chain pipeline sequence",
  },
];

export const toolBySlug = (slug: string) => TOOLS.find((t) => t.slug === slug);

export function defaultOptions(fields: Field[]): Opts {
  const o: Opts = {};
  for (const f of fields) {
    if (f.default !== undefined && !(f.key in o)) o[f.key] = structuredClone(f.default);
  }
  return o;
}

/** Fields currently visible for a set of options. */
export const visibleFields = (fields: Field[], o: Opts) => fields.filter((f) => !f.showIf || f.showIf(o));

/** Turn form state into engine options (drops hidden fields, applies fixed values and per-tool build). */
export function buildOptions(tool: ToolDef, o: Opts, files: FileRec[], perFile?: Record<string, unknown[]>): Opts {
  const out: Opts = {};
  for (const f of visibleFields(tool.fields, o)) {
    if (f.type === "permissions") {
      Object.assign(out, (o[f.key] as Opts) || {});
      continue;
    }
    out[f.key] = o[f.key];
  }
  Object.assign(out, tool.fixed || {});
  if (perFile) Object.assign(out, perFile);
  return tool.build ? tool.build(out, files) : out;
}

export function searchTools(q: string): ToolDef[] {
  const s = q.trim().toLowerCase();
  if (!s) return TOOLS;
  const words = s.split(/\s+/);
  return TOOLS.map((t) => {
    const hay = `${t.name} ${t.short} ${t.keywords || ""} ${t.category}`.toLowerCase();
    let score = 0;
    for (const w of words) {
      if (t.name.toLowerCase().includes(w)) score += 3;
      else if (hay.includes(w)) score += 1;
      else return { t, score: -1 };
    }
    return { t, score };
  })
    .filter((x) => x.score > 0)
    .sort((a, b) => b.score - a.score)
    .map((x) => x.t);
}

export const ACCEPT_ATTR: Record<FileKind, string> = {
  pdf: ".pdf,application/pdf",
  image: ".jpg,.jpeg,.png,.tif,.tiff,.gif,.bmp,.webp,image/*",
  office: ".docx,.doc,.odt,.rtf,.xlsx,.xls,.ods,.pptx,.ppt,.odp",
  html: ".html,.htm",
  text: ".txt,.csv,.md",
  zip: ".zip",
  other: "",
};
