import { useCaps } from "../lib/caps";

export default function Privacy() {
  const caps = useCaps();
  const minutes = caps?.retention_minutes ?? 60;
  return (
    <article className="mx-auto max-w-[68ch] px-5 py-14">
      <h1 className="text-4xl font-bold mb-6">Privacy & security</h1>
      <div className="space-y-5 text-[16px] leading-relaxed text-ink-2">
        <p>Folia processes your documents on this server. Nothing is sent to third-party services.</p>
        <h2 className="text-xl font-semibold text-ink pt-2">What happens to your files</h2>
        <ul className="list-disc pl-5 space-y-2">
          <li>Uploads and results are stored in a temporary folder tied to your browser session.</li>
          <li>Every file is deleted automatically {minutes} minutes after it was created. You can delete them sooner from <em>Your files</em>.</li>
          <li>Files are never published at a public address. Downloads only work from the browser session that created them.</li>
          <li>Document contents are never written to logs.</li>
          <li>Passwords you enter to open protected PDFs are kept in memory for the session only.</li>
        </ul>
        <h2 className="text-xl font-semibold text-ink pt-2">How uploads are checked</h2>
        <ul className="list-disc pl-5 space-y-2">
          <li>File types are identified from their contents, not their names.</li>
          <li>Office documents are checked for unsafe expansion ("zip bombs") and images for excessive dimensions.</li>
          <li>Each job runs in an isolated worker process with time limits.</li>
          <li>Web pages converted to PDF cannot reach local files or private network addresses.</li>
        </ul>
      </div>
    </article>
  );
}
