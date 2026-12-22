import {
  useEffect,
  useRef,
  useState,
  type FormEvent,
  type KeyboardEvent,
  type ReactNode,
} from "react";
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

function getRefusalLabel(trace: ToolTrace): string | null {
  if (trace.status !== "error" && !isErrorResult(trace.result)) return null;
  const code = extractErrorCode(trace.result);
  if (!code) return "error";
  const upper = code.toUpperCase();
  if (upper.includes("SAFETY") || upper.includes("ALLERGEN") || upper.includes("DIET")) {
    return "Blocked: safety rule";
  }
  if (upper.includes("CLOSED")) return "Blocked: closed";
  if (upper.includes("BUDGET")) return "Blocked: over budget";
  if (upper.includes("HIGH_VALUE")) return "Needs 2nd confirm";
  if (upper.includes("INVALID_CONFIRMATION")) return "Invalid/stale confirm";
  if (upper.includes("DIFFERENT_RESTAURANT")) return "One restaurant per cart";
  if (upper.includes("CANCEL")) return "Cancel unavailable";
  return "Blocked";
}

function isErrorResult(result: unknown): boolean {
  return (
    typeof result === "object" &&
    result !== null &&
    "error" in result &&
    Boolean((result as { error?: unknown }).error)
  );
}

function extractErrorCode(result: unknown): string | null {
  if (typeof result !== "object" || result === null) return null;
  const r = result as { code?: unknown; error?: unknown };
  if (typeof r.code === "string") return r.code;
  if (typeof r.error === "string") return r.error;
  return null;
}

function ToolTraceBadge({ trace }: { trace: ToolTrace }) {
  const [open, setOpen] = useState(false);
  const refusalLabel = getRefusalLabel(trace);
  const visualStatus = refusalLabel ? "error" : trace.status;

  return (
    <div className={`trace-card trace-${visualStatus}`}>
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
              : refusalLabel ?? "done"}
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

function renderInlineMarkdown(text: string): ReactNode[] {
  const parts = text.split(/(\*\*[^*]+\*\*|`[^`]+`)/g);
  return parts.map((part, idx) => {
    if (part.startsWith("**") && part.endsWith("**") && part.length > 4) {
      return <strong key={idx}>{part.slice(2, -2)}</strong>;
    }
    if (part.startsWith("`") && part.endsWith("`") && part.length > 2) {
      return (
        <code key={idx} className="inline-code">
          {part.slice(1, -1)}
        </code>
      );
    }
    return part;
  });
}

function SafeMarkdown({ content }: { content: string }) {
  const lines = content.split("\n");
  const blocks: ReactNode[] = [];
  let listItems: string[] = [];

  function flushList(keyPrefix: number) {
    if (listItems.length === 0) return;
    blocks.push(
      <ul key={`list-${keyPrefix}`} className="md-list">
        {listItems.map((item, i) => (
          <li key={i}>{renderInlineMarkdown(item)}</li>
        ))}
      </ul>,
    );
    listItems = [];
  }

  lines.forEach((line, idx) => {
    const bulletMatch = line.match(/^\s*[-*]\s+(.*)$/);
    if (bulletMatch) {
      listItems.push(bulletMatch[1]);
      return;
    }
    flushList(idx);
    if (line.trim() === "") {
      return;
    }
    blocks.push(
      <p key={`p-${idx}`} className="md-p">
        {renderInlineMarkdown(line)}
      </p>,
    );
  });
  flushList(lines.length);

  return <div className="msg-text md-content">{blocks}</div>;
}

function formatMessageTime(iso?: string): string {
  if (!iso) return "";
  const d = new Date(iso);
  if (Number.isNaN(d.getTime())) return "";
  return d.toLocaleTimeString([], { hour: "2-digit", minute: "2-digit" });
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
  const [stickToBottom, setStickToBottom] = useState(true);
  const streamRef = useRef<HTMLDivElement | null>(null);
  const endRef = useRef<HTMLDivElement | null>(null);
  const inputRef = useRef<HTMLTextAreaElement | null>(null);

  useEffect(() => {
    if (stickToBottom) {
      endRef.current?.scrollIntoView({ behavior: "smooth", block: "end" });
    }
  }, [messages, streaming, stickToBottom]);

  function handleStreamScroll() {
    const el = streamRef.current;
    if (!el) return;
    const distanceFromBottom = el.scrollHeight - el.scrollTop - el.clientHeight;
    setStickToBottom(distanceFromBottom < 80);
  }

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
          <h2>Genie</h2>
          <span className={`chat-status-inline ${streaming ? "chat-status-active" : ""}`}>
            <span className="chat-status-dot" aria-hidden="true" />
            {streaming ? "Thinking…" : "Ready"}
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

      <div
        className="chat-stream"
        role="log"
        aria-live="polite"
        ref={streamRef}
        onScroll={handleStreamScroll}
      >
        {messages.length === 0 ? (
          <div className="chat-empty">
            <div className="chat-empty-mark" aria-hidden="true">
              <svg width="24" height="24" viewBox="0 0 24 24" fill="none">
                <path d="M4 13h16a8 8 0 0 1-16 0Z" stroke="currentColor" strokeWidth="1.6" strokeLinejoin="round" />
                <path d="M9 7c0 1.4-1 2.1-1 3.3M14.5 5.5c0 1.7-1 2.4-1 3.8" stroke="currentColor" strokeWidth="1.6" strokeLinecap="round" />
              </svg>
            </div>
            <h3>What are you craving today?</h3>
            <p>
              Tell Genie your mood, budget, or dietary rule. It checks open
              kitchens, enforces your allergens, and prepares a preview before
              you confirm.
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
                      <SafeMarkdown content={msg.content} />
                    ) : (
                      <span className="typing-dots" aria-label="Thinking">
                        <span />
                        <span />
                        <span />
                      </span>
                    )}
                  </div>
                )}

                {msg.timestamp && formatMessageTime(msg.timestamp) && (
                  <time className="msg-time" dateTime={msg.timestamp}>
                    {formatMessageTime(msg.timestamp)}
                  </time>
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

      {!stickToBottom && messages.length > 0 && (
        <button
          type="button"
          className="btn btn-secondary btn-sm jump-latest-btn"
          onClick={() => {
            setStickToBottom(true);
            endRef.current?.scrollIntoView({ behavior: "smooth", block: "end" });
          }}
        >
          ↓ Jump to latest
        </button>
      )}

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
