import { lazy, Suspense } from "react";
import { BrowserRouter, Route, Routes, useParams } from "react-router-dom";
import Layout from "./components/Layout";
import { CapsProvider } from "./lib/caps";
import { toolBySlug } from "./lib/tools";
import Home from "./pages/Home";
import NotFound from "./pages/NotFound";
import Privacy from "./pages/Privacy";
import ToolPage from "./pages/ToolPage";

const Editor = lazy(() => import("./pages/Editor"));
const Organize = lazy(() => import("./pages/Organize"));
const Workflow = lazy(() => import("./pages/Workflow"));

function ToolRoute() {
  const { slug = "" } = useParams();
  const tool = toolBySlug(slug);
  if (!tool) return <NotFound />;
  if (tool.ui === "editor") return <Editor key={slug} tool={tool} />;
  if (tool.ui === "organize") return <Organize key={slug} tool={tool} />;
  if (tool.ui === "workflow") return <Workflow key={slug} tool={tool} />;
  return <ToolPage key={slug} tool={tool} />;
}

function Loading() {
  return <div className="p-16 text-center text-ink-3">Loading…</div>;
}

export default function App() {
  return (
    <CapsProvider>
      <BrowserRouter>
        <Suspense fallback={<Loading />}>
          <Routes>
            <Route element={<Layout />}>
              <Route index element={<Home />} />
              <Route path="privacy" element={<Privacy />} />
              <Route path=":slug" element={<ToolRoute />} />
              <Route path="*" element={<NotFound />} />
            </Route>
          </Routes>
        </Suspense>
      </BrowserRouter>
    </CapsProvider>
  );
}
