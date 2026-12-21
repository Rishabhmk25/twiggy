import { useEffect, useState } from "react";

type HealthState = "checking" | "ok" | "error";

const HEALTH_POLL_INTERVAL_MS = 15_000;

export default function App() {
  const [health, setHealth] = useState<HealthState>("checking");
  const [detail, setDetail] = useState<string>("Checking API…");

  useEffect(() => {
    let active = true;

    async function checkHealth() {
      try {
        const res = await fetch("/health", {
          headers: { Accept: "application/json" },
        });
        if (!active) return;

        if (res.ok) {
          setHealth("ok");
          setDetail("API healthy");
        } else {
          setHealth("error");
          setDetail(`API error (${res.status})`);
        }
      } catch {
        if (!active) return;
        setHealth("error");
        setDetail("API unreachable");
      }
    }

    void checkHealth();
    const timer = window.setInterval(() => {
      void checkHealth();
    }, HEALTH_POLL_INTERVAL_MS);

    return () => {
      active = false;
      window.clearInterval(timer);
    };
  }, []);

  return (
    <div className="app-shell">
      <header className="app-header">
        <div className="brand">
          <div className="brand-mark" aria-hidden="true">
            TG
          </div>
          <div>
            <h1>Twiggy Genie</h1>
            <p>Food discovery &amp; ordering assistant</p>
          </div>
        </div>

        <div
          className={`status-pill status-${health}`}
          role="status"
          aria-live="polite"
        >
          <span className="dot" aria-hidden="true" />
          <span>{detail}</span>
        </div>
      </header>

      <main className="workspace-grid">
        <section className="panel" aria-label="Chat panel placeholder">
          <div className="panel-header">
            <h2>Chat</h2>
            <span className="badge">Day 5</span>
          </div>
          <div className="panel-body">
            <p className="panel-title">Conversational search coming soon</p>
            <p>
              Ask for dishes by diet, spice level, budget, allergens, or ETA
              once the chat assistant lands on Day 5.
            </p>
          </div>
          <div className="panel-footer">
            <input
              className="input-stub"
              type="text"
              placeholder="Ask Twiggy Genie what you feel like eating…"
              disabled
              aria-label="Chat input placeholder"
            />
          </div>
        </section>

        <aside className="panel" aria-label="Cart panel placeholder">
          <div className="panel-header">
            <h2>Cart</h2>
            <span className="badge">Day 5</span>
          </div>
          <div className="panel-body">
            <p className="panel-title">Your cart is empty</p>
            <p>
              Selected items, totals, and checkout confirmation will appear
              here.
            </p>
          </div>
        </aside>
      </main>
    </div>
  );
}
