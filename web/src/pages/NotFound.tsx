import { Link } from "react-router-dom";

export default function NotFound() {
  return (
    <div className="mx-auto max-w-xl px-5 py-24 text-center">
      <h1 className="text-4xl font-bold mb-3">This page doesn't exist</h1>
      <p className="text-ink-2 mb-8">The address may be mistyped, or the tool has moved.</p>
      <Link to="/" className="btn btn-primary btn-lg">See all tools</Link>
    </div>
  );
}
