import { useCallback, useEffect, useRef, useState } from "react";
import {
  ApiError,
  cancelOrder,
  checkHealth,
  clearCart,
  clearChatHistory,
  clearStoredToken,
  confirmOrder,
  fetchCart,
  fetchChatHistory,
  fetchOrders,
  fetchProfile,
  getStoredToken,
  previewCart,
  setStoredToken,
  streamChat,
  updateCartItemQty,
} from "./api";
import AuthGate from "./components/AuthGate";
import CartOrdersPanel, { type SideTab } from "./components/CartOrdersPanel";
import ChatPanel from "./components/ChatPanel";
import ProfileModal from "./components/ProfileModal";
import type {
  Cart,
  ChatHistoryEntry,
  ChatMessage,
  ChatStreamEvent,
  Order,
  OrderPreview,
  Profile,
  ToolTrace,
  UserInfo,
} from "./types";

type HealthState = "checking" | "ok" | "error";

const HEALTH_POLL_INTERVAL_MS = 15_000;
const ORDERS_POLL_INTERVAL_MS = 10_000;

function makeId(prefix: string): string {
  return `${prefix}-${Date.now()}-${Math.random().toString(36).slice(2, 8)}`;
}

function normalizeHistoryEntry(entry: ChatHistoryEntry, idx: number): ChatMessage | null {
  const role = entry.role;
  if (role === "tool") return null;
  const content =
    typeof entry.content === "string"
      ? entry.content
      : typeof entry.message === "string"
        ? entry.message
        : "";
  const traces: ToolTrace[] = [];
  if (Array.isArray(entry.traces)) {
    traces.push(...entry.traces);
  } else if (Array.isArray(entry.tool_calls)) {
    for (let i = 0; i < entry.tool_calls.length; i += 1) {
      const tc = entry.tool_calls[i];
      traces.push({
        id: tc.id ?? `hist-tc-${idx}-${i}`,
        name: tc.name ?? "tool",
        args: tc.args,
        result: tc.result,
        status: "done",
      });
    }
  }
  if (!content && traces.length === 0) return null;
  return {
    id: entry.id ?? `hist-${idx}`,
    role: role === "user" || role === "system" ? role : "assistant",
    content,
    timestamp: entry.created_at ?? entry.timestamp,
    traces: traces.length > 0 ? traces : undefined,
  };
}

function extractPreview(event: ChatStreamEvent): OrderPreview | null {
  const candidate =
    event.preview && typeof event.preview === "object"
      ? (event.preview as OrderPreview)
      : event.data && typeof event.data === "object"
        ? (event.data as OrderPreview)
        : (event as unknown as OrderPreview);
  if (candidate && typeof candidate.confirmation_id === "string") {
    return candidate;
  }
  return null;
}

export default function App() {
  const [health, setHealth] = useState<HealthState>("checking");
  const [healthDetail, setHealthDetail] = useState("Checking API…");

  const [token, setToken] = useState<string | null>(() => getStoredToken());
  const [profile, setProfile] = useState<Profile | null>(null);
  const [userLabel, setUserLabel] = useState<string | null>(null);
  const [authBooting, setAuthBooting] = useState<boolean>(() => Boolean(getStoredToken()));
  const [profileModalOpen, setProfileModalOpen] = useState(false);

  const [messages, setMessages] = useState<ChatMessage[]>([]);
  const [streaming, setStreaming] = useState(false);
  const abortRef = useRef<AbortController | null>(null);
  const sidePanelRef = useRef<HTMLDivElement | null>(null);
  const [confirmDemoSignOut, setConfirmDemoSignOut] = useState(false);

  function scrollSidePanelOnMobile() {
    if (typeof window !== "undefined" && window.innerWidth <= 960) {
      sidePanelRef.current?.scrollIntoView({ behavior: "smooth", block: "start" });
    }
  }

  const [sideTab, setSideTab] = useState<SideTab>("cart");
  const [cart, setCart] = useState<Cart | null>(null);
  const [cartLoading, setCartLoading] = useState(false);
  const [preview, setPreview] = useState<OrderPreview | null>(null);
  const [orders, setOrders] = useState<Order[]>([]);
  const [ordersLoading, setOrdersLoading] = useState(false);
  const [autoRefreshOrders, setAutoRefreshOrders] = useState(true);
  const [actionError, setActionError] = useState<string | null>(null);
  const [actionNotice, setActionNotice] = useState<string | null>(null);

  // Auto-dismiss transient success notices after 4s
  useEffect(() => {
    if (!actionNotice) return;
    const t = window.setTimeout(() => setActionNotice(null), 4000);
    return () => window.clearTimeout(t);
  }, [actionNotice]);

  // Health check polling
  useEffect(() => {
    let active = true;
    async function poll() {
      try {
        await checkHealth();
        if (!active) return;
        setHealth("ok");
        setHealthDetail("API healthy");
      } catch (err) {
        if (!active) return;
        setHealth("error");
        if (err instanceof ApiError) {
          setHealthDetail(`API error (${err.status})`);
        } else {
          setHealthDetail("API unreachable");
        }
      }
    }
    void poll();
    const timer = window.setInterval(() => {
      void poll();
    }, HEALTH_POLL_INTERVAL_MS);
    return () => {
      active = false;
      window.clearInterval(timer);
    };
  }, []);

  const handleSignOut = useCallback(() => {
    abortRef.current?.abort();
    clearStoredToken();
    setToken(null);
    setProfile(null);
    setUserLabel(null);
    setMessages([]);
    setCart(null);
    setPreview(null);
    setOrders([]);
    setActionError(null);
    setActionNotice(null);
    setSideTab("cart");
  }, []);

  const refreshCart = useCallback(async () => {
    setCartLoading(true);
    try {
      const next = await fetchCart();
      setCart(next);
    } catch (err) {
      if (err instanceof ApiError && err.status === 401) {
        handleSignOut();
      }
    } finally {
      setCartLoading(false);
    }
  }, [handleSignOut]);

  const refreshOrders = useCallback(async () => {
    setOrdersLoading(true);
    try {
      const next = await fetchOrders();
      setOrders(next);
    } catch (err) {
      if (err instanceof ApiError && err.status === 401) {
        handleSignOut();
      }
    } finally {
      setOrdersLoading(false);
    }
  }, [handleSignOut]);

  const refreshHistory = useCallback(async () => {
    try {
      const raw = await fetchChatHistory();
      const normalized = raw
        .map((entry, idx) => normalizeHistoryEntry(entry, idx))
        .filter((m): m is ChatMessage => m !== null);
      setMessages(normalized);
    } catch {
      // ignore if history endpoint is empty/unavailable
    }
  }, []);

  // Bootstrap session if token exists in localStorage
  useEffect(() => {
    if (!token) {
      setAuthBooting(false);
      return;
    }
    let active = true;
    async function boot() {
      setAuthBooting(true);
      try {
        const prof = await fetchProfile();
        if (!active) return;
        setProfile(prof);
        await Promise.allSettled([
          refreshCart(),
          refreshOrders(),
          refreshHistory(),
        ]);
      } catch (err) {
        if (!active) return;
        if (err instanceof ApiError && err.status === 401) {
          handleSignOut();
        }
      } finally {
        if (active) setAuthBooting(false);
      }
    }
    void boot();
    return () => {
      active = false;
    };
  }, [token, refreshCart, refreshOrders, refreshHistory, handleSignOut]);

  // Auto-refresh orders when enabled & on Orders tab
  useEffect(() => {
    if (!token || !profile || !autoRefreshOrders || sideTab !== "orders") {
      return;
    }
    const timer = window.setInterval(() => {
      void refreshOrders();
    }, ORDERS_POLL_INTERVAL_MS);
    return () => window.clearInterval(timer);
  }, [token, profile, autoRefreshOrders, sideTab, refreshOrders]);

  function handleAuthenticated(payload: {
    token: string;
    profile: Profile;
    user?: UserInfo | null;
  }) {
    setStoredToken(payload.token);
    setToken(payload.token);
    setProfile(payload.profile);
    setUserLabel(payload.user?.email ?? null);
    setActionError(null);
    setActionNotice(null);
  }

  function clearFeedback() {
    setActionError(null);
    setActionNotice(null);
  }

  async function handleSendChat(text: string) {
    clearFeedback();
    const userMsg: ChatMessage = {
      id: makeId("user"),
      role: "user",
      content: text,
      timestamp: new Date().toISOString(),
    };
    const assistantId = makeId("asst");
    const assistantMsg: ChatMessage = {
      id: assistantId,
      role: "assistant",
      content: "",
      traces: [],
      timestamp: new Date().toISOString(),
    };

    setMessages((prev) => [...prev, userMsg, assistantMsg]);
    setStreaming(true);

    const controller = new AbortController();
    abortRef.current = controller;

    let shouldRefreshCart = false;
    let shouldRefreshOrders = false;

    const patchAssistant = (updater: (msg: ChatMessage) => ChatMessage) => {
      setMessages((prev) =>
        prev.map((m) => (m.id === assistantId ? updater(m) : m)),
      );
    };

    try {
      await streamChat(
        text,
        (event) => {
          if (event.type === "token") {
            const chunk =
              typeof event.text === "string"
                ? event.text
                : typeof event.content === "string"
                  ? event.content
                  : typeof event.delta === "string"
                    ? event.delta
                    : typeof event.token === "string"
                      ? event.token
                      : "";
            if (chunk) {
              patchAssistant((m) => ({ ...m, content: m.content + chunk }));
            }
          } else if (event.type === "tool_call") {
            const traceName =
              typeof event.name === "string"
                ? event.name
                : typeof event.tool === "string"
                  ? event.tool
                  : "tool_call";
            const traceId =
              typeof event.id === "string"
                ? event.id
                : typeof event.call_id === "string"
                  ? event.call_id
                  : makeId("tc");
            const args =
              event.args !== undefined
                ? event.args
                : event.arguments !== undefined
                  ? event.arguments
                  : event.input;
            patchAssistant((m) => ({
              ...m,
              traces: [
                ...(m.traces ?? []),
                { id: traceId, name: traceName, args, status: "running" },
              ],
            }));
          } else if (event.type === "tool_result") {
            const traceName =
              typeof event.name === "string"
                ? event.name
                : typeof event.tool === "string"
                  ? event.tool
                  : undefined;
            const traceId =
              typeof event.id === "string"
                ? event.id
                : typeof event.call_id === "string"
                  ? event.call_id
                  : undefined;
            const result =
              event.result !== undefined
                ? event.result
                : event.output !== undefined
                  ? event.output
                  : event.data;
            const isErr = Boolean(event.error || event.is_error);

            if (
              traceName &&
              /cart|preview|order/i.test(traceName)
            ) {
              shouldRefreshCart = true;
              if (/order/i.test(traceName)) shouldRefreshOrders = true;
            }

            patchAssistant((m) => {
              const existing = [...(m.traces ?? [])];
              let matchIdx = -1;
              if (traceId) {
                matchIdx = existing.findIndex((t) => t.id === traceId);
              }
              if (matchIdx === -1 && traceName) {
                for (let i = existing.length - 1; i >= 0; i -= 1) {
                  if (existing[i].name === traceName && existing[i].status === "running") {
                    matchIdx = i;
                    break;
                  }
                }
              }
              if (matchIdx >= 0) {
                existing[matchIdx] = {
                  ...existing[matchIdx],
                  result: isErr ? event.error ?? result : result,
                  status: isErr ? "error" : "done",
                };
              } else {
                existing.push({
                  id: traceId ?? makeId("tr"),
                  name: traceName ?? "tool_result",
                  result: isErr ? event.error ?? result : result,
                  status: isErr ? "error" : "done",
                });
              }
              return { ...m, traces: existing };
            });
          } else if (event.type === "preview") {
            const p = extractPreview(event);
            if (p) {
              setPreview(p);
              patchAssistant((m) => ({ ...m, preview: p }));
              shouldRefreshCart = true;
            }
          } else if (event.type === "order_placed") {
            const placed = (event.order ?? event.data ?? event) as
              | Order
              | Record<string, unknown>;
            setPreview(null);
            patchAssistant((m) => ({ ...m, orderPlaced: placed }));
            shouldRefreshCart = true;
            shouldRefreshOrders = true;
          } else if (event.type === "error") {
            const errText =
              typeof event.message === "string"
                ? event.message
                : typeof event.error === "string"
                  ? event.error
                  : typeof event.detail === "string"
                    ? event.detail
                    : "Chat request failed.";
            patchAssistant((m) => ({
              ...m,
              content: m.content ? `${m.content}\n\n${errText}` : errText,
              isError: true,
            }));
          }
        },
        controller.signal,
      );
    } catch (err) {
      if ((err as { name?: string })?.name === "AbortError") {
        patchAssistant((m) => ({
          ...m,
          content: m.content || "(Stopped)",
        }));
      } else {
        const msg = err instanceof Error ? err.message : "Stream error.";
        patchAssistant((m) => ({
          ...m,
          content: m.content ? `${m.content}\n\n${msg}` : msg,
          isError: true,
        }));
        if (err instanceof ApiError && err.status === 401) {
          handleSignOut();
        }
      }
    } finally {
      abortRef.current = null;
      setStreaming(false);
      if (shouldRefreshCart) void refreshCart();
      if (shouldRefreshOrders) void refreshOrders();
    }
  }

  function handleStopStream() {
    abortRef.current?.abort();
  }

  async function handleClearHistory() {
    clearFeedback();
    try {
      await clearChatHistory();
      setMessages([]);
      setActionNotice("Chat history cleared.");
    } catch (err) {
      setActionError(
        err instanceof Error ? err.message : "Failed to clear chat history.",
      );
    }
  }

  async function handleUpdateQty(dishId: string, quantity: number) {
    clearFeedback();
    setCartLoading(true);
    try {
      const next = await updateCartItemQty(dishId, Math.max(0, quantity));
      setCart(next);
      setPreview(null);
    } catch (err) {
      setActionError(
        err instanceof Error ? err.message : "Failed to update cart item.",
      );
    } finally {
      setCartLoading(false);
    }
  }

  async function handleClearCart() {
    clearFeedback();
    setCartLoading(true);
    try {
      await clearCart();
      setPreview(null);
      await refreshCart();
      setActionNotice("Cart cleared.");
    } catch (err) {
      setActionError(
        err instanceof Error ? err.message : "Failed to clear cart.",
      );
      setCartLoading(false);
    }
  }

  async function handlePreviewOrder() {
    clearFeedback();
    setCartLoading(true);
    try {
      const p = await previewCart();
      setPreview(p);
      setActionNotice("Order preview ready. Review and confirm below.");
    } catch (err) {
      setActionError(
        err instanceof Error ? err.message : "Could not generate preview.",
      );
    } finally {
      setCartLoading(false);
    }
  }

  async function handleConfirmOrder(
    confirmationId: string,
    confirmHighValue: boolean,
  ) {
    clearFeedback();
    setCartLoading(true);
    try {
      await confirmOrder({
        confirmation_id: confirmationId,
        confirm_high_value: confirmHighValue,
      });
      setPreview(null);
      setActionNotice("Order placed successfully!");
      await Promise.allSettled([refreshCart(), refreshOrders()]);
      setSideTab("orders");
    } catch (err) {
      setActionError(
        err instanceof Error ? err.message : "Order confirmation failed.",
      );
    } finally {
      setCartLoading(false);
    }
  }

  async function handleCancelOrder(orderId: string) {
    clearFeedback();
    setOrdersLoading(true);
    try {
      await cancelOrder(orderId);
      setActionNotice(`Order #${orderId.slice(0, 8)} cancelled.`);
      await refreshOrders();
    } catch (err) {
      setActionError(
        err instanceof Error ? err.message : "Could not cancel order.",
      );
      setOrdersLoading(false);
    }
  }

  return (
    <div className="app-shell">
      <header className="app-header">
        <div className="brand">
          <div className="brand-mark" aria-hidden="true">
            TG
          </div>
          <div>
            <h1>Twiggy Genie</h1>
            <p>Safety-first food discovery &amp; ordering</p>
          </div>
        </div>

        <div className="header-right">
          {profile && (
            <div className="user-summary" aria-label="Active profile summary">
              <span className="summary-chip">{profile.city}</span>
              <span className={`summary-chip chip-diet-${profile.diet}`}>
                {profile.diet}
              </span>
              {profile.allergens.length > 0 ? (
                <span
                  className="summary-chip chip-allergen"
                  title={`Excluded: ${profile.allergens.join(", ")}`}
                >
                  No {profile.allergens.join(", ")}
                </span>
              ) : (
                <span className="summary-chip summary-chip-muted">
                  No allergens set
                </span>
              )}
              {userLabel && userLabel !== "Quick Demo" && (
                <span className="user-email">{userLabel}</span>
              )}
            </div>
          )}

          <div className="header-actions">
            <div
              className={`status-pill status-${health}`}
              role="status"
              aria-live="polite"
            >
              <span className="dot" aria-hidden="true" />
              <span>{healthDetail}</span>
            </div>

            {profile && (
              <>
                <button
                  type="button"
                  className="btn btn-secondary btn-sm"
                  onClick={() => setProfileModalOpen(true)}
                >
                  Profile
                </button>
                {userLabel === "Quick Demo" && confirmDemoSignOut ? (
                  <div className="inline-confirm" role="group" aria-label="Confirm leaving Quick Demo">
                    <button
                      type="button"
                      className="btn btn-danger btn-sm"
                      onClick={() => {
                        setConfirmDemoSignOut(false);
                        handleSignOut();
                      }}
                    >
                      Leave demo
                    </button>
                    <button
                      type="button"
                      className="btn btn-ghost btn-sm"
                      onClick={() => setConfirmDemoSignOut(false)}
                    >
                      Stay
                    </button>
                  </div>
                ) : (
                  <button
                    type="button"
                    className="btn btn-ghost btn-sm"
                    onClick={() => {
                      if (userLabel === "Quick Demo") {
                        setConfirmDemoSignOut(true);
                      } else {
                        handleSignOut();
                      }
                    }}
                  >
                    Sign out
                  </button>
                )}
              </>
            )}
          </div>
        </div>
      </header>

      {authBooting ? (
        <main className="boot-state">
          <div className="spinner" aria-hidden="true" />
          <p>Restoring your Twiggy Genie session…</p>
        </main>
      ) : !token || !profile ? (
        <main className="auth-main">
          <AuthGate onAuthenticated={handleAuthenticated} />
        </main>
      ) : (
        <>
          {health === "error" && (
            <div className="alert alert-error workspace-offline-banner" role="alert">
              API is unreachable right now. Chat and ordering actions may fail
              until connection returns.
            </div>
          )}
          <main className="workspace-grid">
          <ChatPanel
            messages={messages}
            streaming={streaming}
            onSend={(text) => void handleSendChat(text)}
            onStop={handleStopStream}
            onClearHistory={() => void handleClearHistory()}
            onJumpToCart={() => {
              setSideTab("cart");
              scrollSidePanelOnMobile();
            }}
            onJumpToOrders={() => {
              setSideTab("orders");
              void refreshOrders();
              scrollSidePanelOnMobile();
            }}
          />

          <div ref={sidePanelRef} className="side-panel-anchor">
          <CartOrdersPanel
            activeTab={sideTab}
            onTabChange={(tab) => {
              setSideTab(tab);
              setActionNotice(null);
              setActionError(null);
              if (tab === "orders") void refreshOrders();
              if (tab === "cart") void refreshCart();
            }}
            cart={cart}
            preview={preview}
            orders={orders}
            cartLoading={cartLoading}
            ordersLoading={ordersLoading}
            actionError={actionError}
            actionNotice={actionNotice}
            onDismissError={() => setActionError(null)}
            onDismissNotice={() => setActionNotice(null)}
            autoRefreshOrders={autoRefreshOrders}
            onToggleAutoRefresh={() => setAutoRefreshOrders((v) => !v)}
            onUpdateQty={(dishId, qty) => void handleUpdateQty(dishId, qty)}
            onClearCart={() => void handleClearCart()}
            onPreviewOrder={() => void handlePreviewOrder()}
            onDismissPreview={() => setPreview(null)}
            onConfirmOrder={(id, hv) => void handleConfirmOrder(id, hv)}
            onRefreshOrders={() => void refreshOrders()}
            onCancelOrder={(id) => void handleCancelOrder(id)}
            onCartChanged={() => {
              void refreshCart();
            }}
          />
          </div>
        </main>
        </>
      )}

      {profileModalOpen && profile && (
        <ProfileModal
          profile={profile}
          hasActivePreview={preview !== null}
          onClose={() => setProfileModalOpen(false)}
          onSaved={(updated) => {
            const changed =
              updated.city !== profile.city ||
              updated.address !== profile.address ||
              updated.diet !== profile.diet ||
              updated.default_budget !== profile.default_budget ||
              [...updated.allergens].sort().join(",") !==
                [...profile.allergens].sort().join(",");
            setProfile(updated);
            if (changed && preview) {
              setPreview(null);
              setActionNotice(
                "Profile updated. Your previous preview was cleared — generate a fresh preview before confirming.",
              );
            } else {
              setActionNotice("Profile preferences updated.");
            }
            void refreshCart();
          }}
        />
      )}
    </div>
  );
}
