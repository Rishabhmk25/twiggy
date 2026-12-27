import {
  useEffect,
  useRef,
  useState,
  type FormEvent,
  type KeyboardEvent,
  type ReactNode,
} from "react";
import {
  ArrowUp,
  Check,
  ChevronDown,
  ChevronUp,
  Copy,
  Mic,
  MicOff,
  UtensilsCrossed,
  Volume2,
  VolumeX,
} from "lucide-react";
import { addCartItem, formatINR } from "../api";
import { formatAllergenLabel, type ChatMessage, type ToolTrace } from "../types";
import DietMark, { SpiceMeter } from "./DietMark";

function buildStarterPrompts(city: string, diet: string): string[] {
  if (diet === "jain") {
    return [
      "Something Jain-friendly under ₹300.",
      `Show open Jain kitchens in ${city}.`,
      "Find something mild that arrives fast.",
      "Something sweet without tree nuts.",
    ];
  }
  return [
    `Something spicy under ₹300.`,
    `Find me a ${diet === "nonveg" ? "dinner" : `${diet} dinner`}.`,
    "Something Jain-friendly nearby.",
    "Find something that arrives in 30 minutes.",
  ];
}

interface ChatPanelProps {
  messages: ChatMessage[];
  streaming: boolean;
  city: string;
  diet: string;
  activePreviewId: string | null;
  onSend: (text: string) => void;
  onStop: () => void;
  onClearHistory: () => void;
  onJumpToCart: (preview?: ChatMessage["preview"]) => void;
  onJumpToOrders: () => void;
  onCartChanged: () => void;
}

interface RecommendedDish {
  id: string;
  name: string;
  restaurant_name?: string;
  price: number;
  veg_type?: string;
  jain_friendly?: boolean;
  spice_level?: number;
  allergens?: string[];
  eta_minutes?: number;
}

function getFriendlyStep(trace: ToolTrace): { label: string; statusText: string; isError: boolean } {
  const code = extractErrorCode(trace.result);
  let statusText =
    trace.status === "running"
      ? "Running…"
      : trace.status === "error" || code
        ? "Blocked"
        : "Done";

  if (code) {
    const u = code.toUpperCase();
    if (u.includes("SAFETY") || u.includes("ALLERGEN") || u.includes("DIET")) {
      statusText = "Blocked · safety rule";
    } else if (u.includes("CLOSED")) {
      statusText = "Blocked · kitchen closed";
    } else if (u.includes("BUDGET")) {
      statusText = "Blocked · over budget";
    } else if (u.includes("HIGH_VALUE")) {
      statusText = "Needs 2nd confirm";
    } else if (u.includes("CONFIRMATION")) {
      statusText = "Invalid / stale confirm";
    } else if (u.includes("DIFFERENT_RESTAURANT")) {
      statusText = "One kitchen per cart";
    }
  }

  const labelMap: Record<string, string> = {
    search_restaurants: "Searching open restaurants",
    search_dishes: "Checking dishes & dietary rules",
    get_menu: "Reading restaurant menu",
    add_to_cart: "Adding dish to cart",
    update_cart_item: "Updating cart quantity",
    view_cart: "Reviewing current cart",
    preview_order: "Running safety check & preview",
    track_order: "Checking order status",
    cancel_order: "Cancelling order",
  };

  return {
    label: labelMap[trace.name] ?? trace.name,
    statusText,
    isError: trace.status === "error" || Boolean(code),
  };
}

function extractErrorCode(result: unknown): string | null {
  if (typeof result !== "object" || result === null) return null;
  const r = result as { code?: unknown; error?: unknown };
  if (typeof r.code === "string") return r.code;
  if (typeof r.error === "string") return r.error;
  return null;
}

function extractDishesFromTraces(traces?: ToolTrace[]): RecommendedDish[] {
  if (!traces || traces.length === 0) return [];
  // Prefer the latest search_dishes / get_menu trace that returned results
  for (let i = traces.length - 1; i >= 0; i -= 1) {
    const t = traces[i];
    if (t.status === "error" || !t.result || typeof t.result !== "object") continue;
    const res = t.result as Record<string, unknown>;
    let candidates: unknown[] = [];
    let restNameFallback: string | undefined;

    if (t.name === "search_dishes" && Array.isArray(res.dishes)) {
      candidates = res.dishes;
    } else if (t.name === "get_menu" && Array.isArray(res.dishes)) {
      candidates = res.dishes;
      if (res.restaurant && typeof res.restaurant === "object") {
        restNameFallback = String(
          (res.restaurant as Record<string, unknown>).name ?? "",
        );
      }
    }
    if (candidates.length === 0) continue;

    const seen = new Set<string>();
    const out: RecommendedDish[] = [];
    for (const raw of candidates) {
      if (!raw || typeof raw !== "object") continue;
      const d = raw as Record<string, unknown>;
      const id = typeof d.id === "string" ? d.id : "";
      const name = typeof d.name === "string" ? d.name : "";
      const price = typeof d.price === "number" ? d.price : NaN;
      if (!id || !name || !Number.isFinite(price) || seen.has(id)) continue;
      seen.add(id);
      out.push({
        id,
        name,
        restaurant_name:
          typeof d.restaurant_name === "string"
            ? d.restaurant_name
            : restNameFallback,
        price,
        veg_type: typeof d.veg_type === "string" ? d.veg_type : undefined,
        jain_friendly: Boolean(d.jain_friendly),
        spice_level: typeof d.spice_level === "number" ? d.spice_level : undefined,
        allergens: Array.isArray(d.allergens)
          ? d.allergens.filter((x): x is string => typeof x === "string")
          : undefined,
        eta_minutes: typeof d.eta_minutes === "number" ? d.eta_minutes : undefined,
      });
      if (out.length >= 4) break;
    }
    if (out.length > 0) return out;
  }
  return [];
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

function renderInlineMarkdown(text: string): ReactNode[] {
  const parts = text.split(/(\*\*[^*]+\*\*|`[^`]+`|\*[^*\n]+\*)/g);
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
    if (part.startsWith("*") && part.endsWith("*") && part.length > 2) {
      return <em key={idx}>{part.slice(1, -1)}</em>;
    }
    return part;
  });
}

function isTableRow(line: string): boolean {
  const t = line.trim();
  return t.startsWith("|") && t.endsWith("|") && t.split("|").length >= 3;
}

function isTableSeparator(line: string): boolean {
  const t = line.trim();
  if (!isTableRow(t)) return false;
  return t
    .slice(1, -1)
    .split("|")
    .every((cell) => /^\s*:?-{2,}:?\s*$/.test(cell));
}

function parseTableCells(line: string): string[] {
  return line
    .trim()
    .slice(1, -1)
    .split("|")
    .map((cell) => cell.trim());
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

  for (let idx = 0; idx < lines.length; idx += 1) {
    const line = lines[idx];

    // Markdown table block
    if (
      isTableRow(line) &&
      idx + 1 < lines.length &&
      isTableSeparator(lines[idx + 1])
    ) {
      flushList(idx);
      const headers = parseTableCells(line);
      const rows: string[][] = [];
      let rowIdx = idx + 2;
      while (rowIdx < lines.length && isTableRow(lines[rowIdx])) {
        rows.push(parseTableCells(lines[rowIdx]));
        rowIdx += 1;
      }
      blocks.push(
        <div key={`tbl-${idx}`} className="md-table-wrap">
          <table className="md-table">
            <thead>
              <tr>
                {headers.map((h, i) => (
                  <th key={i}>{renderInlineMarkdown(h)}</th>
                ))}
              </tr>
            </thead>
            <tbody>
              {rows.map((r, ri) => (
                <tr key={ri}>
                  {r.map((cell, ci) => (
                    <td key={ci}>{renderInlineMarkdown(cell)}</td>
                  ))}
                </tr>
              ))}
            </tbody>
          </table>
        </div>,
      );
      idx = rowIdx - 1;
      continue;
    }

    const bulletMatch = line.match(/^\s*[-*]\s+(.*)$/);
    if (bulletMatch) {
      listItems.push(bulletMatch[1]);
      continue;
    }
    flushList(idx);
    if (line.trim() !== "") {
      blocks.push(
        <p key={`p-${idx}`} className="md-p">
          {renderInlineMarkdown(line)}
        </p>,
      );
    }
  }
  flushList(lines.length);
  return <div className="md-content">{blocks}</div>;
}

function formatMessageTime(iso?: string): string {
  if (!iso) return "";
  const d = new Date(iso);
  if (Number.isNaN(d.getTime())) return "";
  return d.toLocaleTimeString([], { hour: "2-digit", minute: "2-digit" });
}

function ActivityTimeline({ traces }: { traces: ToolTrace[] }) {
  const hasRunning = traces.some((t) => t.status === "running");
  const hasError = traces.some((t) => getFriendlyStep(t).isError);
  const [expanded, setExpanded] = useState(hasError);
  const [copiedId, setCopiedId] = useState<string | null>(null);

  useEffect(() => {
    if (hasError) setExpanded(true);
  }, [hasError]);

  async function copyTrace(trace: ToolTrace) {
    try {
      await navigator.clipboard.writeText(
        safeStringify({ name: trace.name, args: trace.args, result: trace.result }),
      );
      setCopiedId(trace.id);
      window.setTimeout(() => setCopiedId(null), 1800);
    } catch {
      // ignore clipboard errors
    }
  }

  return (
    <div className={`activity-timeline ${hasError ? "activity-has-error" : ""}`}>
      <button
        type="button"
        className="activity-toggle"
        aria-expanded={expanded}
        onClick={() => setExpanded((v) => !v)}
      >
        <span
          className={`activity-dot ${
            hasRunning ? "dot-running" : hasError ? "dot-error" : "dot-ok"
          }`}
          aria-hidden="true"
        />
        <span className="activity-summary">
          {hasRunning
            ? "Genie is checking live kitchens…"
            : hasError
              ? `${traces.length} checks · guardrail triggered`
              : `${traces.length} verified ${traces.length === 1 ? "step" : "steps"}`}
        </span>
        <span className="activity-toggle-label">
          {expanded ? (
            <>Hide activity <ChevronUp size={13} strokeWidth={2} style={{ verticalAlign: "-2px" }} aria-hidden="true" /></>
          ) : (
            <>View activity <ChevronDown size={13} strokeWidth={2} style={{ verticalAlign: "-2px" }} aria-hidden="true" /></>
          )}
        </span>
      </button>

      {expanded && (
        <ol className="activity-steps">
          {traces.map((trace) => {
            const meta = getFriendlyStep(trace);
            return (
              <li key={trace.id} className="activity-step">
                <div className="activity-step-head">
                  <span className="activity-step-label">{meta.label}</span>
                  <span
                    className={`activity-step-status ${
                      meta.isError ? "step-err" : trace.status === "running" ? "step-run" : "step-ok"
                    }`}
                  >
                    {meta.statusText}
                  </span>
                </div>
                <details className="activity-tech">
                  <summary className="activity-tech-summary">
                    <span>Technical trace · {trace.name}</span>
                    <button
                      type="button"
                      className="btn-copy-mini"
                      aria-label={`Copy JSON for ${trace.name}`}
                      onClick={(e) => {
                        e.preventDefault();
                        void copyTrace(trace);
                      }}
                    >
                      {copiedId === trace.id ? <Check size={11} /> : <Copy size={11} />}
                    </button>
                  </summary>
                  {trace.args !== undefined && (
                    <pre className="trace-json">{safeStringify(trace.args)}</pre>
                  )}
                  {trace.result !== undefined && (
                    <pre className="trace-json">{safeStringify(trace.result)}</pre>
                  )}
                </details>
              </li>
            );
          })}
        </ol>
      )}
    </div>
  );
}

interface SpeechRecognitionInstance {
  lang: string;
  interimResults: boolean;
  onresult: ((ev: { results: ArrayLike<ArrayLike<{ transcript: string }>> }) => void) | null;
  onend: (() => void) | null;
  onerror: (() => void) | null;
  start: () => void;
  stop: () => void;
}

function getSpeechCtor(): (new () => SpeechRecognitionInstance) | null {
  if (typeof window === "undefined") return null;
  const w = window as unknown as {
    SpeechRecognition?: new () => SpeechRecognitionInstance;
    webkitSpeechRecognition?: new () => SpeechRecognitionInstance;
  };
  return w.SpeechRecognition ?? w.webkitSpeechRecognition ?? null;
}

export default function ChatPanel({
  messages,
  streaming,
  city,
  diet,
  activePreviewId,
  onSend,
  onStop,
  onClearHistory,
  onJumpToCart,
  onJumpToOrders,
  onCartChanged,
}: ChatPanelProps) {
  const [input, setInput] = useState("");
  const [confirmClear, setConfirmClear] = useState(false);
  const [stickToBottom, setStickToBottom] = useState(true);
  const [addingId, setAddingId] = useState<string | null>(null);
  const [toast, setToast] = useState<{ text: string; isError: boolean } | null>(null);
  const [listening, setListening] = useState(false);
  const [speakEnabled, setSpeakEnabled] = useState(false);
  const streamRef = useRef<HTMLDivElement | null>(null);
  const endRef = useRef<HTMLDivElement | null>(null);
  const inputRef = useRef<HTMLTextAreaElement | null>(null);
  const speechRef = useRef<SpeechRecognitionInstance | null>(null);
  const prevStreamingRef = useRef(streaming);
  const lastSpokenMsgIdRef = useRef<string | null>(null);
  const speechSupported = Boolean(getSpeechCtor());
  const ttsSupported =
    typeof window !== "undefined" && "speechSynthesis" in window && typeof SpeechSynthesisUtterance !== "undefined";
  const starterPrompts = buildStarterPrompts(city, diet);

  function stopSpeaking() {
    if (typeof window !== "undefined" && "speechSynthesis" in window) {
      window.speechSynthesis.cancel();
    }
  }

  function cleanTextForSpeech(raw: string): string {
    return raw
      .replace(/```[\s\S]*?```/g, " ")
      .replace(/`([^`]*)`/g, "$1")
      .replace(/\*\*([^*]+)\*\*/g, "$1")
      .replace(/\*([^*]+)\*/g, "$1")
      .replace(/^#+\s*/gm, "")
      .replace(/^\|.*\|$/gm, " ")
      .replace(/^\s*[-*•]\s+/gm, "")
      .replace(/\s+/g, " ")
      .trim();
  }

  useEffect(() => {
    return () => {
      stopSpeaking();
    };
  }, []);

  useEffect(() => {
    const wasStreaming = prevStreamingRef.current;
    prevStreamingRef.current = streaming;
    if (!speakEnabled || !ttsSupported || !wasStreaming || streaming) return;
    const last = messages[messages.length - 1];
    if (!last || last.role !== "assistant" || last.isError || !last.content) return;
    if (lastSpokenMsgIdRef.current === last.id) return;
    lastSpokenMsgIdRef.current = last.id;

    // Ensure the microphone is stopped so it cannot hear spoken output.
    if (speechRef.current) {
      try {
        speechRef.current.stop();
      } catch {
        // ignore if already stopped
      }
      setListening(false);
    }

    let text = cleanTextForSpeech(last.content);
    const total =
      last.preview && typeof last.preview.total === "number" ? last.preview.total : null;
    if (total !== null && !new RegExp(`\\b${total}\\b`).test(text)) {
      text = `${text} Total: ${total} rupees.`;
    }
    if (!text) return;

    stopSpeaking();
    const utt = new SpeechSynthesisUtterance(text);
    utt.lang = "en-IN";
    window.speechSynthesis.speak(utt);
  }, [streaming, messages, speakEnabled, ttsSupported]);

  useEffect(() => {
    if (inputRef.current) {
      inputRef.current.style.height = "auto";
      inputRef.current.style.height = `${Math.min(140, inputRef.current.scrollHeight)}px`;
    }
  }, [input]);

  useEffect(() => {
    if (stickToBottom) {
      endRef.current?.scrollIntoView({ behavior: "smooth", block: "end" });
    }
  }, [messages, streaming, stickToBottom]);

  function handleStreamScroll() {
    const el = streamRef.current;
    if (!el) return;
    setStickToBottom(el.scrollHeight - el.scrollTop - el.clientHeight < 90);
  }

  function submitCurrent() {
    const trimmed = input.trim();
    if (!trimmed || streaming) return;
    stopSpeaking();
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

  function toggleVoice() {
    const Ctor = getSpeechCtor();
    if (!Ctor) return;
    if (listening) {
      speechRef.current?.stop();
      setListening(false);
      return;
    }
    // Always stop spoken output before opening the microphone so it never hears itself.
    stopSpeaking();
    const rec = new Ctor();
    rec.lang = "en-IN";
    rec.interimResults = false;
    rec.onresult = (ev) => {
      const text = ev.results?.[0]?.[0]?.transcript ?? "";
      if (text) setInput((prev) => (prev ? `${prev} ${text}` : text));
    };
    rec.onend = () => setListening(false);
    rec.onerror = () => {
      setListening(false);
      setToast({ text: "Microphone access denied or unavailable.", isError: true });
    };
    try {
      speechRef.current = rec;
      setListening(true);
      rec.start();
    } catch {
      setListening(false);
      setToast({ text: "Could not start voice input.", isError: true });
    }
  }

  useEffect(() => {
    if (!toast || toast.isError) return;
    const id = window.setTimeout(() => setToast(null), 3500);
    return () => window.clearTimeout(id);
  }, [toast]);

  async function handleQuickAdd(dish: RecommendedDish) {
    setAddingId(dish.id);
    setToast(null);
    try {
      await addCartItem({ dish_id: dish.id, quantity: 1 });
      setToast({ text: `Added ${dish.name} to cart.`, isError: false });
      onCartChanged();
    } catch (err) {
      setToast({
        text: err instanceof Error ? err.message : "Could not add dish.",
        isError: true,
      });
    } finally {
      setAddingId(null);
    }
  }

  return (
    <section className="chat-workspace" aria-label="Twiggy Genie chat">
      <div className="chat-topbar">
        <div className="chat-topbar-left">
          <UtensilsCrossed size={16} strokeWidth={1.65} style={{ color: "var(--muted)" }} aria-hidden="true" />
          <span className="chat-topbar-title">Genie</span>
          <span className={`chat-live-pill ${streaming ? "is-streaming" : ""}`}>
            <span className="chat-live-dot" aria-hidden="true" />
            {streaming ? "Thinking…" : `${city} · ${diet}`}
          </span>
        </div>

        <div className="chat-topbar-actions" style={{ display: "flex", alignItems: "center", gap: "0.5rem" }}>
          {ttsSupported && (
            <button
              type="button"
              className="btn-link-muted"
              aria-pressed={speakEnabled}
              aria-label={speakEnabled ? "Mute spoken replies" : "Read replies aloud"}
              title={speakEnabled ? "Spoken replies on (click to mute)" : "Spoken replies off (click to enable)"}
              onClick={() => {
                setSpeakEnabled((prev) => {
                  const next = !prev;
                  if (!next) stopSpeaking();
                  return next;
                });
              }}
              style={{ display: "inline-flex", alignItems: "center", gap: "0.3rem" }}
            >
              {speakEnabled ? (
                <Volume2 size={15} strokeWidth={1.75} aria-hidden="true" />
              ) : (
                <VolumeX size={15} strokeWidth={1.75} aria-hidden="true" />
              )}
              <span>{speakEnabled ? "Voice on" : "Voice off"}</span>
            </button>
          )}
          {messages.length > 0 &&
            (confirmClear ? (
              <div className="inline-confirm" role="group" aria-label="Confirm clear conversation">
                <button
                  type="button"
                  className="btn btn-danger btn-sm"
                  onClick={() => {
                    setConfirmClear(false);
                    onClearHistory();
                  }}
                >
                  Clear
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
                className="btn-link-muted"
                disabled={streaming}
                onClick={() => setConfirmClear(true)}
              >
                Clear history
              </button>
            ))}
        </div>
      </div>

      <div
        className="chat-feed"
        role="log"
        aria-live="polite"
        ref={streamRef}
        onScroll={handleStreamScroll}
      >
        {messages.length === 0 ? (
          <div className="welcome-stage">
            <h1 className="welcome-headline">What are you eating today?</h1>
            <p className="welcome-copy">
              Tell Genie what you want in {city}. It filters for {diet} safety,
              builds your cart, and waits for your confirmation before placing
              any order.
            </p>
            <div className="prompt-chips">
              {starterPrompts.map((prompt) => (
                <button
                  key={prompt}
                  type="button"
                  className="prompt-chip"
                  onClick={() => {
                    onSend(prompt);
                    inputRef.current?.focus();
                  }}
                >
                  {prompt}
                </button>
              ))}
            </div>
          </div>
        ) : (
          messages.map((msg) => {
            const recs =
              msg.role === "assistant"
                ? extractDishesFromTraces(msg.traces)
                : [];
            return (
              <article
                key={msg.id}
                className={`msg-entry msg-entry-${msg.role} ${msg.isError ? "msg-entry-err" : ""}`}
              >
                <div className="msg-inner">
                  {msg.traces && msg.traces.length > 0 && (
                    <ActivityTimeline traces={msg.traces} />
                  )}

                  {(msg.content || (msg.role === "assistant" && streaming)) && (
                    <div className="msg-bubble-clean">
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

                  {recs.length > 0 && (
                    <div className="inline-rec-grid" aria-label="Matching dishes">
                      {recs.map((dish) => (
                        <div
                          key={dish.id}
                          className="inline-rec-card"
                        >
                          <div className="inline-rec-top">
                            <DietMark vegType={dish.veg_type} size={13} />
                            <strong>{dish.name}</strong>
                            {dish.jain_friendly && (
                              <span className="tag-jain">Jain</span>
                            )}
                          </div>
                          <div className="inline-rec-meta">
                            {dish.restaurant_name && (
                              <span>{dish.restaurant_name}</span>
                            )}
                            <strong className="tabular">{formatINR(dish.price)}</strong>
                            {dish.eta_minutes != null && (
                              <span className="tabular">{dish.eta_minutes}m</span>
                            )}
                            {dish.spice_level != null && (
                              <SpiceMeter level={dish.spice_level} />
                            )}
                          </div>
                          {dish.allergens && dish.allergens.length > 0 && (
                            <div className="allergen-pill-row">
                              {dish.allergens.map((a) => (
                                <span key={a} className="allergen-tag">
                                  Contains {formatAllergenLabel(a)}
                                </span>
                              ))}
                            </div>
                          )}
                          <button
                            type="button"
                            className="btn btn-secondary btn-sm inline-rec-btn"
                            disabled={addingId === dish.id}
                            onClick={() => void handleQuickAdd(dish)}
                          >
                            {addingId === dish.id ? "Adding…" : "Add to cart"}
                          </button>
                        </div>
                      ))}
                    </div>
                  )}

                  {msg.preview && (() => {
                    const isActivePreview =
                      activePreviewId !== null &&
                      msg.preview.confirmation_id === activePreviewId;
                    return (
                      <div className="chat-callout callout-preview">
                        <div>
                          <strong>
                            {isActivePreview ? "Order preview ready" : "Earlier preview"}
                          </strong>
                          <span>
                            {msg.preview.restaurant_name ?? "Your cart"} ·{" "}
                            {formatINR(msg.preview.total)}
                            {msg.preview.is_high_value
                              ? " · Extra confirm (> ₹2,000)"
                              : ""}
                          </span>
                        </div>
                        {isActivePreview ? (
                          <button
                            type="button"
                            className="btn btn-primary btn-sm"
                            onClick={() => onJumpToCart(msg.preview)}
                          >
                            Review &amp; confirm →
                          </button>
                        ) : (
                          <span className="preview-superseded-pill">
                            Superseded
                          </span>
                        )}
                      </div>
                    );
                  })()}

                  {msg.orderPlaced && (
                    <div className="chat-callout callout-success">
                      <div>
                        <strong>Order confirmed</strong>
                        <span>
                          {"order_id" in msg.orderPlaced && msg.orderPlaced.order_id
                            ? `Order #${String(msg.orderPlaced.order_id).slice(0, 8)}`
                            : "id" in msg.orderPlaced && msg.orderPlaced.id
                              ? `Order #${String(msg.orderPlaced.id).slice(0, 8)}`
                              : "Placed safely after your confirmation."}
                        </span>
                      </div>
                      <button
                        type="button"
                        className="btn btn-secondary btn-sm"
                        onClick={onJumpToOrders}
                      >
                        Track order →
                      </button>
                    </div>
                  )}

                  {msg.timestamp && formatMessageTime(msg.timestamp) && (
                    <time className="msg-time" dateTime={msg.timestamp}>
                      {formatMessageTime(msg.timestamp)}
                    </time>
                  )}
                </div>
              </article>
            );
          })
        )}
        <div ref={endRef} />
      </div>

      {toast && (
        <div
          className={`chat-toast ${toast.isError ? "chat-toast-error" : ""}`}
          role={toast.isError ? "alert" : "status"}
        >
          <span>{toast.text}</span>
          <button
            type="button"
            className="alert-close"
            aria-label="Dismiss message"
            onClick={() => setToast(null)}
          >
            ×
          </button>
        </div>
      )}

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

      <div className="composer-shell">
        {messages.length > 0 && !activePreviewId && (
          <div className="composer-suggestions">
            {starterPrompts.slice(0, 3).map((prompt) => (
              <button
                key={prompt}
                type="button"
                className="suggestion-mini"
                disabled={streaming}
                onClick={() => onSend(prompt)}
              >
                {prompt}
              </button>
            ))}
          </div>
        )}
        <form className="composer-box" onSubmit={handleSubmit}>
          <textarea
            ref={inputRef}
            className="composer-input"
            rows={1}
            placeholder={
              streaming
                ? "Genie is replying… click Stop to interrupt"
                : "Ask Genie for something spicy, Jain-friendly, or under ₹300…"
            }
            value={input}
            onChange={(e) => {
              if (ttsSupported && window.speechSynthesis.speaking) {
                stopSpeaking();
              }
              setInput(e.target.value);
            }}
            onKeyDown={handleKeyDown}
            disabled={streaming}
            aria-label="Message Twiggy Genie"
          />
          <div className="composer-actions">
            {speechSupported && (
              <button
                type="button"
                className={`btn-voice ${listening ? "btn-voice-active" : ""}`}
                onClick={toggleVoice}
                aria-label={listening ? "Stop voice input" : "Start voice input"}
                title={listening ? "Listening…" : "Voice input"}
              >
                {listening ? (
                  <MicOff size={16} strokeWidth={1.9} aria-hidden="true" />
                ) : (
                  <Mic size={16} strokeWidth={1.9} aria-hidden="true" />
                )}
              </button>
            )}
            {streaming ? (
              <button
                type="button"
                className="btn btn-danger btn-sm"
                onClick={onStop}
              >
                Stop
              </button>
            ) : (
              <button
                type="submit"
                className="btn btn-primary btn-send"
                disabled={!input.trim()}
                aria-label="Send message"
              >
                <ArrowUp size={17} strokeWidth={2.2} aria-hidden="true" />
              </button>
            )}
          </div>
        </form>
      </div>
    </section>
  );
}
