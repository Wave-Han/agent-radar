import { Link } from "react-router-dom";

// Shell only in this scaffold task; pages route in progressively (T3-T6).
export default function App() {
  return (
    <div className="min-h-screen bg-bg font-sans text-text">
      <header className="flex items-baseline gap-6 border-b border-border px-6 py-4">
        <h1 className="font-mono text-lg">AgentRadar</h1>
        <nav className="font-mono text-sm text-text-dim">
          <Link className="hover:text-accent hover:underline" to="/">聊天</Link>
        </nav>
      </header>
      <main className="px-6 py-6 font-mono text-sm text-text-dim">
        页面建设中(round 22b)
      </main>
    </div>
  );
}
