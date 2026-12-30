import { Link, Route, Routes } from "react-router-dom";
import { ChatPage } from "./pages/ChatPage";

export default function App() {
  return (
    <div className="min-h-screen bg-bg font-sans text-text">
      <header className="flex h-16 items-baseline gap-6 border-b border-border px-6">
        <h1 className="font-mono text-lg font-semibold text-accent">
          AgentRadar
        </h1>
        <nav className="flex gap-4 font-mono text-sm text-text-dim">
          <Link className="hover:text-accent hover:underline" to="/">
            聊天
          </Link>
          <Link className="hover:text-accent hover:underline" to="/traces">
            traces
          </Link>
          <Link className="hover:text-accent hover:underline" to="/evals">
            evals
          </Link>
        </nav>
      </header>
      <Routes>
        <Route path="/" element={<ChatPage />} />
        <Route
          path="/traces"
          element={
            <div className="px-6 py-6 font-mono text-sm text-text-dim">
              Traces 页建设中(T4)
            </div>
          }
        />
        <Route
          path="/evals"
          element={
            <div className="px-6 py-6 font-mono text-sm text-text-dim">
              Eval 页建设中(T5)
            </div>
          }
        />
      </Routes>
    </div>
  );
}