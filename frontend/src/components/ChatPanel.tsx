import { useEffect, useRef, useState, type FormEvent, type KeyboardEvent } from "react";
import { formatINR } from "../api";
import type { ChatMessage, ToolTrace } from "../types";

const STARTER_PROMPTS = [
  "Find a veg meal under ₹300",
  "Jain lunch, gluten free",
  "Show open restaurants",
];

interface ChatPanelProps {
  messages: ChatMessage[];
  streaming: boolean;
  onSend: (text: string) => void;
  onStop: () => void;
  onClearHistory: () => void;
  onJumpToCart: () => void;
  onJumpToOrders: () => void;
}

function ToolTraceBadge({ trace }: { trace: ToolTrace }) {
  const [open, setOpen] = useState(false);

  return (
    <div className={`trace-card trace-${trace.status}`}>
      <button
        type="button"
        className="trace-toggle"
        onClick={() => setOpen((v) => !v)}
        aria-expanded={open}
      >
        <span className="trace-dot" aria-hidden="true" />
        <span className="trace-label">
          <strong>{trace.name}</strong>
          <span className="trace-status">
            {trace.status === "running"
              ? "running…"
              : trace.status === "error"
                ? "error"
                : "done"}
          </span>
        </span>
        <span className="trace-chevron" aria-hidden="true">
          {open ? "▾" : "▸"}
        </span>
      </button>

      {open && (
        <div className="trace-body">
          {trace.args !== undefined && (
            <div className="trace-section">
              <div className="trace-section-title">Arguments</div>
              <pre className="trace-json">
                {safeStringify(trace.args)}
              </pre>
            </div>
          )}
          {trace.result !== undefined && (
            <div className="trace-section">
              <div className="trace-section-title">Result</div>
              <pre className="trace-json">
                {safeStringify(trace.result)}
              </pre>
            </div>
          )}
        </div>
      )}
    </div>
  );
}

function safeStringify(value: unknown): string {
  if (typeof value === "string") {
    try {
      return JSON.stringify(JSON.parse(value), null, 2);
    } catch {
      return value;
    }
  }
  try {
    return JSON.stringify(value, null, 2);
  } catch {
    return String(value);
  }
}

export default function ChatPanel({
  messages,
  streaming,
  onSend,
  onStop,
  onClearHistory,
  onJumpToCart,
  onJumpToOrders,
}: ChatPanelProps) {
  const [input, setInput] = useState("");
  const [confirmClear, setConfirmClear] = useState(false);
  const endRef = useRef<HTMLDivElement | null>(null);
  const inputRef = useRef<HTMLTextAreaElement | null>(null);

  useEffect(() => {
    endRef.current?.scrollIntoView({ behavior: "smooth", block: "end" });
  }, [messages, streaming]);

  function submitCurrent() {
    const trimmed = input.trim();
    if (!trimmed || streaming) return;
    setInput("");
    onSend(trimmed);
  }

  function handleSubmit(e: FormEvent) {
    e.preventDefault();
    submitCurrent();
  }

  function handleKeyDown(e: KeyboardEvent<HTMLTextAreaElement>) {
    if (e.key === "Enter" && !e.shiftKey) {
      e.preventDefault();
      submitCurrent();
    }
  }

  function handleStarter(prompt: string) {
    if (streaming) return;
    onSend(prompt);
    inputRef.current?.focus();
  }

  return (
    <section className="panel chat-panel" aria-label="Twiggy Genie Chat">
      <div className="panel-header">
        <div className="panel-title-group">
          <h2>Genie Chat</h2>
          <span className="badge badge-warm">
            {streaming ? "Thinking…" : "Connected"}
          </span>
        </div>
        {confirmClear ? (
          <div className="inline-confirm" role="group" aria-label="Confirm clearing chat history">
            <button
              type="button"
              className="btn btn-danger btn-sm"
              onClick={() => {
                setConfirmClear(false);
                onClearHistory();
              }}
            >
              Yes, clear
            </button>
            <button
              type="button"
              className="btn btn-ghost btn-sm"
              onClick={() => setConfirmClear(false)}
            >
              Keep
            </button>
          </div>
        ) : (
          <button
            type="button"
            className="btn btn-ghost btn-sm"
            onClick={() => setConfirmClear(true)}
            disabled={streaming || messages.length === 0}
            title="Clear chat history"
          >
            Clear history
          </button>
        )}
      </div>

      <div className="chat-stream" role="log" aria-live="polite">
        {messages.length === 0 ? (
          <div className="chat-empty">
            <div className="chat-empty-icon" aria-hidden="true">
              ✦
            </div>
            <h3>What are you craving today?</h3>
            <p>
              Ask Genie to search open restaurants, respect your allergens &amp;
              budget, build your cart, and prepare an order preview before you
              confirm.
            </p>
            <div className="starter-grid">
              {STARTER_PROMPTS.map((prompt) => (
                <button
                  key={prompt}
                  type="button"
                  className="starter-chip"
                  onClick={() => handleStarter(prompt)}
                >
                  {prompt}
                </button>
              ))}
            </div>
          </div>
        ) : (
          messages.map((msg) => (
            <article
              key={msg.id}
              className={`msg-row msg-${msg.role} ${msg.isError ? "msg-error" : ""}`}
            >
              <div className="msg-avatar" aria-hidden="true">
                {msg.role === "user" ? "You" : "TG"}
              </div>
              <div className="msg-stack">
                {msg.traces && msg.traces.length > 0 && (
                  <div className="trace-list" aria-label="Tool traces">
                    {msg.traces.map((trace) => (
                      <ToolTraceBadge key={trace.id} trace={trace} />
                    ))}
                  </div>
                )}

                {(msg.content || (msg.role === "assistant" && streaming)) && (
                  <div className="msg-bubble">
                    {msg.content ? (
                      <span className="msg-text">{msg.content}</span>
                    ) : (
                      <span className="typing-dots" aria-label="Thinking">
                        <span />
                        <span />
                        <span />
                      </span>
                    )}
                  </div>
                )}

                {msg.preview && (
                  <div className="inline-callout callout-preview">
                    <div>
                      <strong>Order Preview Ready</strong>
                      <span>
                        {msg.preview.restaurant_name ?? "Your cart"} ·{" "}
                        {formatINR(msg.preview.total)}
                        {msg.preview.is_high_value ? " · High-value confirm required" : ""}
                      </span>
                    </div>
                    <button
                      type="button"
                      className="btn btn-primary btn-sm"
                      onClick={onJumpToCart}
                    >
                      Review &amp; Confirm →
                    </button>
                  </div>
                )}

                {msg.orderPlaced && (
                  <div className="inline-callout callout-success">
                    <div>
                      <strong>Order Placed!</strong>
                      <span>
                        {"id" in msg.orderPlaced && msg.orderPlaced.id
                          ? `Order #${String(msg.orderPlaced.id).slice(0, 8)}`
                          : "Your order has been confirmed."}
                      </span>
                    </div>
                    <button
                      type="button"
                      className="btn btn-secondary btn-sm"
                      onClick={onJumpToOrders}
                    >
                      Track Order →
                    </button>
                  </div>
                )}
              </div>
            </article>
          ))
        )}
        <div ref={endRef} />
      </div>

      <div className="chat-composer-wrap">
        {messages.length > 0 && (
          <div className="starter-strip">
            {STARTER_PROMPTS.map((prompt) => (
              <button
                key={prompt}
                type="button"
                className="starter-mini"
                onClick={() => handleStarter(prompt)}
                disabled={streaming}
              >
                {prompt}
              </button>
            ))}
          </div>
        )}
        <form className="chat-composer" onSubmit={handleSubmit}>
          <textarea
            ref={inputRef}
            className="chat-input"
            rows={1}
            placeholder="Ask Twiggy Genie (e.g. 'Add 2 paneer bowls under ₹400')…"
            value={input}
            onChange={(e) => setInput(e.target.value)}
            onKeyDown={handleKeyDown}
            disabled={streaming}
            aria-label="Message Twiggy Genie"
          />
          {streaming ? (
            <button
              type="button"
              className="btn btn-danger"
              onClick={onStop}
            >
              Stop
            </button>
          ) : (
            <button
              type="submit"
              className="btn btn-primary"
              disabled={!input.trim()}
            >
              Send
            </button>
          )}
        </form>
      </div>
    </section>
  );
}
