import { useCallback, useEffect, useRef, useState } from "react";
import { Menu } from "lucide-react";
import {
  clearStoredToken,
  cancelOrder,
  checkHealth,
  clearCart,
  clearChatHistory,
  confirmOrder,
  fetchCart,
  fetchChatHistory,
  fetchOrders,
  fetchProfile,
  formatINR,
  getStoredToken,
  previewCart,
  revokeCurrentToken,
  setStoredToken,
  streamChat,
  updateCartItemQty,
} from "./api";
import type {
  Cart,
  ChatMessage,
  Order,
  OrderPreview,
  Profile,
  ToolTrace,
  UserInfo,
} from "./types";
import AuthGate from "./components/AuthGate";
import CartDrawer from "./components/CartDrawer";
import ChatPanel from "./components/ChatPanel";
import ExploreView from "./components/ExploreView";
import OrdersView from "./components/OrdersView";
import PreferencesView from "./components/PreferencesView";
import Sidebar, { type AppView } from "./components/Sidebar";

type HealthState = "checking" | "ok" | "error";

const USER_LABEL_KEY = "twiggy_genie_user_label";

function makeId(prefix: string): string {
  return `${prefix}-${Date.now()}-${Math.random().toString(36).slice(2, 8)}`;
}

function normalizeHistoryMessages(
  rows: Array<{
    id?: string | number;
    role?: string;
    content?: string;
    tool_calls?: Array<Record<string, unknown>> | null;
    created_at?: string;
  }>,
): ChatMessage[] {
  return rows.map((row, idx) => {
    const traces: ToolTrace[] = [];
    if (Array.isArray(row.tool_calls)) {
      row.tool_calls.forEach((tc, tIdx) => {
        if (tc && typeof tc === "object" && typeof tc.name === "string") {
          traces.push({
            id: `${row.id ?? idx}-t-${tIdx}`,
            name: tc.name,
            args: tc.args ?? tc.arguments ?? tc.input,
            result: tc.result ?? tc.output,
            status: tc.error ? "error" : "done",
          });
        }
      });
    }
    const role = row.role === "user" ? "user" : "assistant";
    return {
      id: String(row.id ?? `hist-${idx}`),
      role,
      content: row.content ?? "",
      traces: traces.length > 0 ? traces : undefined,
      timestamp: row.created_at,
    };
  });
}

function asPreview(raw: unknown): OrderPreview | null {
  if (!raw || typeof raw !== "object") return null;
  const obj = raw as Record<string, unknown>;
  if (typeof obj.confirmation_id !== "string") return null;
  return obj as unknown as OrderPreview;
}

function parsePreviewFromToolResult(
  name: string,
  result: unknown,
): OrderPreview | null {
  if (name !== "preview_order" || !result || typeof result !== "object") {
    return null;
  }
  const direct = asPreview(result);
  if (direct) return direct;
  const nested = (result as Record<string, unknown>).preview;
  return asPreview(nested);
}

export default function App() {
  const [health, setHealth] = useState<HealthState>("checking");
  const [healthDetail, setHealthDetail] = useState("Checking…");

  const [token, setToken] = useState<string | null>(() => getStoredToken());
  const [profile, setProfile] = useState<Profile | null>(null);
  const [userLabel, setUserLabel] = useState<string | null>(() => {
    try {
      return localStorage.getItem(USER_LABEL_KEY);
    } catch {
      return null;
    }
  });
  const [authBooting, setAuthBooting] = useState(Boolean(getStoredToken()));

  const [activeView, setActiveView] = useState<AppView>("chat");
  const [sidebarMobileOpen, setSidebarMobileOpen] = useState(false);
  const [cartMobileOpen, setCartMobileOpen] = useState(false);

  const [messages, setMessages] = useState<ChatMessage[]>([]);
  const [streaming, setStreaming] = useState(false);
  const abortRef = useRef<AbortController | null>(null);

  const [cart, setCart] = useState<Cart | null>(null);
  const [cartLoading, setCartLoading] = useState(false);
  const [preview, setPreview] = useState<OrderPreview | null>(null);
  const [orders, setOrders] = useState<Order[]>([]);
  const [ordersFetched, setOrdersFetched] = useState(false);
  const [ordersLoading, setOrdersLoading] = useState(false);
  const [ordersError, setOrdersError] = useState<string | null>(null);
  const [ordersLastUpdated, setOrdersLastUpdated] = useState<string | null>(null);
  const [autoRefreshOrders, setAutoRefreshOrders] = useState(true);
  const [actionError, setActionError] = useState<string | null>(null);
  const [actionNotice, setActionNotice] = useState<string | null>(null);

  // Auto-dismiss success notices only; keep errors persistent until dismissed (WCAG 2.2.1)
  useEffect(() => {
    if (!actionNotice) return;
    const t = window.setTimeout(() => setActionNotice(null), 4000);
    return () => window.clearTimeout(t);
  }, [actionNotice]);

  // Health polling
  useEffect(() => {
    let active = true;
    async function poll() {
      try {
        await checkHealth();
        if (!active) return;
        setHealth("ok");
        setHealthDetail("Online");
      } catch {
        if (!active) return;
        setHealth("error");
        setHealthDetail("Offline");
      }
    }
    void poll();
    const id = window.setInterval(poll, 30000);
    return () => {
      active = false;
      window.clearInterval(id);
    };
  }, []);

  const clearFeedback = useCallback(() => {
    setActionError(null);
    setActionNotice(null);
  }, []);

  const handleSignOut = useCallback(() => {
    abortRef.current?.abort();
    const existingToken = getStoredToken();
    if (existingToken) {
      void revokeCurrentToken(existingToken);
    }
    clearStoredToken();
    try {
      localStorage.removeItem(USER_LABEL_KEY);
    } catch {
      // ignore storage errors
    }
    setToken(null);
    setProfile(null);
    setUserLabel(null);
    setMessages([]);
    setCart(null);
    setPreview(null);
    setOrders([]);
    setOrdersFetched(false);
    setActiveView("chat");
    setSidebarMobileOpen(false);
    setCartMobileOpen(false);
    clearFeedback();
  }, [clearFeedback]);

  const refreshCart = useCallback(async () => {
    if (!getStoredToken()) return;
    setCartLoading(true);
    try {
      const next = await fetchCart();
      setCart(next);
      if (next.is_empty || next.items.length === 0) {
        setPreview(null);
      }
    } catch (err) {
      if (err instanceof Error && err.message.includes("401")) {
        handleSignOut();
      }
    } finally {
      setCartLoading(false);
    }
  }, [handleSignOut]);

  const refreshOrders = useCallback(async () => {
    if (!getStoredToken()) return;
    setOrdersLoading(true);
    setOrdersError(null);
    try {
      const list = await fetchOrders();
      setOrders(list);
      setOrdersFetched(true);
      setOrdersLastUpdated(
        new Date().toLocaleTimeString([], { hour: "2-digit", minute: "2-digit" }),
      );
    } catch (err) {
      if (err instanceof Error && err.message.includes("401")) {
        handleSignOut();
      } else {
        setOrdersError(
          err instanceof Error ? err.message : "Could not load orders.",
        );
      }
    } finally {
      setOrdersLoading(false);
    }
  }, [handleSignOut]);

  const loadWorkspaceData = useCallback(async () => {
    await Promise.allSettled([
      fetchChatHistory().then((rows) => setMessages(normalizeHistoryMessages(rows))),
      refreshCart(),
      refreshOrders(),
    ]);
  }, [refreshCart, refreshOrders]);

  // Restore session
  useEffect(() => {
    const existing = getStoredToken();
    if (!existing) {
      setAuthBooting(false);
      return;
    }
    let active = true;
    (async () => {
      try {
        const p = await fetchProfile();
        if (!active) return;
        setToken(existing);
        setProfile(p);
        await loadWorkspaceData();
      } catch {
        if (!active) return;
        handleSignOut();
      } finally {
        if (active) setAuthBooting(false);
      }
    })();
    return () => {
      active = false;
    };
  }, [handleSignOut, loadWorkspaceData]);

  // Auto-refresh orders while viewing Orders tab ONLY if non-terminal orders exist
  useEffect(() => {
    const hasActiveOrder = orders.some(
      (o) => !["DELIVERED", "CANCELLED"].includes(String(o.status).toUpperCase()),
    );
    if (
      !token ||
      !autoRefreshOrders ||
      activeView !== "orders" ||
      (ordersFetched && !hasActiveOrder)
    ) {
      return;
    }
    const id = window.setInterval(() => {
      void refreshOrders();
    }, 10000);
    return () => window.clearInterval(id);
  }, [token, autoRefreshOrders, activeView, orders, ordersFetched, refreshOrders]);

  function handleAuthenticated(payload: {
    token: string;
    profile: Profile;
    user?: UserInfo | null;
  }) {
    setStoredToken(payload.token);
    const label = payload.user?.email ?? "Signed in";
    try {
      localStorage.setItem(USER_LABEL_KEY, label);
    } catch {
      // ignore
    }
    setToken(payload.token);
    setProfile(payload.profile);
    setUserLabel(label);
    setActiveView("chat");
    clearFeedback();
    void loadWorkspaceData();
  }

  async function handleSendChat(text: string) {
    if (!text.trim() || streaming) return;
    clearFeedback();

    const userMsg: ChatMessage = {
      id: makeId("u"),
      role: "user",
      content: text,
      timestamp: new Date().toISOString(),
    };
    const assistantId = makeId("a");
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
        (ev) => {
          const type = String(ev.type || "");
          if (type === "token" && typeof ev.text === "string") {
            patchAssistant((m) => ({ ...m, content: m.content + ev.text }));
            return;
          }
          if (type === "tool_call") {
            const name = String(ev.name ?? "tool");
            const args = ev.args ?? ev.arguments ?? ev.input;
            const trace: ToolTrace = {
              id: makeId("t"),
              name,
              args,
              status: "running",
            };
            patchAssistant((m) => ({
              ...m,
              traces: [...(m.traces ?? []), trace],
            }));
            if (name.includes("cart") || name === "preview_order") {
              shouldRefreshCart = true;
            }
            return;
          }
          if (type === "tool_result") {
            const name = String(ev.name ?? "tool");
            const result = ev.result ?? ev.output;
            const isErr = Boolean(
              ev.error ||
                (result &&
                  typeof result === "object" &&
                  "error" in (result as Record<string, unknown>) &&
                  (result as Record<string, unknown>).error),
            );
            patchAssistant((m) => {
              const list = [...(m.traces ?? [])];
              let matchIdx = -1;
              for (let i = list.length - 1; i >= 0; i -= 1) {
                if (list[i].name === name && list[i].status === "running") {
                  matchIdx = i;
                  break;
                }
              }
              if (matchIdx >= 0) {
                list[matchIdx] = {
                  ...list[matchIdx],
                  result,
                  status: isErr ? "error" : "done",
                };
              } else {
                list.push({
                  id: makeId("t"),
                  name,
                  result,
                  status: isErr ? "error" : "done",
                });
              }
              return { ...m, traces: list };
            });

            const parsedPreview = parsePreviewFromToolResult(name, result);
            if (parsedPreview) {
              setPreview(parsedPreview);
              patchAssistant((m) => ({ ...m, preview: parsedPreview }));
            }
            if (
              name === "add_to_cart" ||
              name === "update_cart_item" ||
              name === "clear_cart" ||
              name === "preview_order"
            ) {
              shouldRefreshCart = true;
            }
            if (name === "cancel_order" || name === "track_order") {
              shouldRefreshOrders = true;
            }
            return;
          }
          if (type === "preview") {
            const p = asPreview(ev.preview ?? ev);
            if (p) {
              setPreview(p);
              patchAssistant((m) => ({ ...m, preview: p }));
            }
            shouldRefreshCart = true;
            return;
          }
          if (type === "order_placed") {
            const ord = (ev.order ?? ev) as Record<string, unknown>;
            setPreview(null);
            patchAssistant((m) => ({ ...m, orderPlaced: ord }));
            shouldRefreshCart = true;
            shouldRefreshOrders = true;
            setActionNotice("Order placed successfully!");
            return;
          }
          if (type === "error") {
            const msg = String(ev.message ?? "Genie encountered an error.");
            patchAssistant((m) => ({
              ...m,
              content: m.content ? `${m.content}\n\n${msg}` : msg,
              isError: true,
            }));
            return;
          }
          if (type === "done") {
            if (typeof ev.message === "string" && ev.message.trim()) {
              patchAssistant((m) => ({
                ...m,
                content: m.content.trim() ? m.content : String(ev.message),
              }));
            }
            const rawToolCalls = ev.tool_calls;
            if (Array.isArray(rawToolCalls) && rawToolCalls.length > 0) {
              patchAssistant((m) => {
                if (m.traces && m.traces.length > 0) return m;
                const mapped: ToolTrace[] = rawToolCalls
                  .filter((tc: unknown): tc is Record<string, unknown> =>
                    Boolean(tc && typeof tc === "object"),
                  )
                  .map((tc: Record<string, unknown>, i: number) => ({
                    id: makeId(`td-${i}`),
                    name: String(tc.name ?? "tool"),
                    args: tc.args ?? tc.arguments ?? tc.input,
                    result: tc.result ?? tc.output,
                    status: tc.error ? "error" : "done",
                  }));
                return { ...m, traces: mapped };
              });
            }
          }
        },
        controller.signal,
      );
    } catch (err) {
      if (err instanceof DOMException && err.name === "AbortError") {
        patchAssistant((m) => ({
          ...m,
          content: m.content || "(Stopped.)",
        }));
      } else {
        const msg = err instanceof Error ? err.message : "Failed to reach Genie.";
        patchAssistant((m) => ({ ...m, content: msg, isError: true }));
      }
    } finally {
      setStreaming(false);
      abortRef.current = null;
      if (shouldRefreshCart) void refreshCart();
      if (shouldRefreshOrders) void refreshOrders();
    }
  }

  async function handleClearHistory() {
    clearFeedback();
    try {
      await clearChatHistory();
      setMessages([]);
      setActionNotice("Started a fresh conversation.");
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
      setCartMobileOpen(true);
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
      setActionNotice("Order placed!");
      await Promise.allSettled([
        refreshCart(),
        refreshOrders(),
        fetchChatHistory().then((rows) => setMessages(normalizeHistoryMessages(rows))),
      ]);
      setCartMobileOpen(false);
      setActiveView("orders");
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

  const cartItemCount =
    cart?.items.reduce((sum, item) => sum + item.quantity, 0) ?? 0;

  if (authBooting) {
    return (
      <div className="boot-screen">
        <div className="spinner" aria-hidden="true" />
        <p>Restoring your Twiggy Genie session…</p>
      </div>
    );
  }

  if (!token || !profile) {
    return <AuthGate onAuthenticated={handleAuthenticated} />;
  }

  return (
    <div
      className={`app-layout ${(cartItemCount > 0 || preview) && !cartMobileOpen ? "has-mobile-cart-bar" : ""}`}
    >
      {/* Mobile top bar */}
      <header className="mobile-topbar">
        <button
          type="button"
          className="btn-icon"
          aria-label="Open navigation menu"
          onClick={() => setSidebarMobileOpen(true)}
        >
          <Menu size={20} strokeWidth={1.9} aria-hidden="true" />
        </button>
        <span className="mobile-wordmark">
          twiggy<span className="wordmark-light">genie</span>
          <span className="wordmark-dot" aria-hidden="true" />
        </span>
        <button
          type="button"
          className="mobile-cart-trigger"
          aria-label="Open cart"
          onClick={() => setCartMobileOpen(true)}
        >
          <span>Cart</span>
          {cartItemCount > 0 && (
            <span className="cart-count-pill tabular">{cartItemCount}</span>
          )}
        </button>
      </header>

      {/* Left Sidebar */}
      <Sidebar
        activeView={activeView}
        onSelectView={(v) => {
          setActiveView(v);
          clearFeedback();
          if (v === "orders") void refreshOrders();
        }}
        onNewConversation={() => void handleClearHistory()}
        hasMessages={messages.length > 0}
        orderCount={orders.length}
        profile={profile}
        userLabel={userLabel}
        health={health}
        healthDetail={healthDetail}
        onSignOut={handleSignOut}
        mobileOpen={sidebarMobileOpen}
        onCloseMobile={() => setSidebarMobileOpen(false)}
      />

      {/* Central Workspace */}
      <main className="tg-main">
        {health === "error" && (
          <div className="alert alert-error main-offline-banner" role="alert">
            API is unreachable right now. Actions may fail until connection returns.
          </div>
        )}

        {actionError && (
          <div className="alert alert-error alert-dismissible main-feedback-banner" role="alert">
            <span>{actionError}</span>
            <button
              type="button"
              className="alert-close"
              aria-label="Dismiss error"
              onClick={() => setActionError(null)}
            >
              ×
            </button>
          </div>
        )}
        {actionNotice && (
          <div className="alert alert-success alert-dismissible main-feedback-banner" role="status">
            <span>{actionNotice}</span>
            <button
              type="button"
              className="alert-close"
              aria-label="Dismiss notice"
              onClick={() => setActionNotice(null)}
            >
              ×
            </button>
          </div>
        )}

        {activeView === "chat" && (
          <ChatPanel
            messages={messages}
            streaming={streaming}
            city={profile.city}
            diet={profile.diet}
            activePreviewId={preview?.confirmation_id ?? null}
            onSend={(t) => void handleSendChat(t)}
            onStop={() => abortRef.current?.abort()}
            onClearHistory={() => void handleClearHistory()}
            onJumpToCart={(targetPreview) => {
              if (
                targetPreview &&
                targetPreview.confirmation_id === preview?.confirmation_id
              ) {
                setCartMobileOpen(true);
                window.setTimeout(() => {
                  const el =
                    document.querySelector<HTMLElement>(".preview-sheet") ??
                    document.querySelector<HTMLElement>(".tg-cart-panel");
                  if (el) {
                    el.scrollIntoView({ behavior: "smooth", block: "nearest" });
                    el.classList.remove("preview-pulse");
                    void el.offsetWidth;
                    el.classList.add("preview-pulse");
                    const uncheckedHighValue = el.querySelector<HTMLInputElement>(
                      '.high-value-check input[type="checkbox"]:not(:checked)',
                    );
                    const confirmBtn = el.querySelector<HTMLButtonElement>(
                      ".preview-sheet-actions .btn-primary:not(:disabled), .preview-sheet-actions .btn-danger:not(:disabled)",
                    );
                    const fallback = el.querySelector<HTMLElement>(
                      'button:not(:disabled), [href], input:not(:disabled), select:not(:disabled), textarea:not(:disabled), [tabindex]:not([tabindex="-1"])',
                    );
                    (uncheckedHighValue ?? confirmBtn ?? fallback)?.focus({
                      preventScroll: true,
                    });
                  }
                }, 60);
              }
            }}
            onJumpToOrders={() => {
              setActiveView("orders");
              void refreshOrders();
            }}
            onCartChanged={() => void refreshCart()}
          />
        )}

        {activeView === "explore" && (
          <ExploreView
            city={profile.city}
            diet={profile.diet}
            allergens={profile.allergens}
            onCartChanged={() => void refreshCart()}
            onOpenCart={() => setCartMobileOpen(true)}
          />
        )}

        {activeView === "orders" && (
          <OrdersView
            orders={orders}
            loading={ordersLoading}
            error={ordersError}
            lastUpdated={ordersLastUpdated}
            autoRefresh={autoRefreshOrders}
            onToggleAutoRefresh={() => setAutoRefreshOrders((v) => !v)}
            onRefresh={() => void refreshOrders()}
            onCancelOrder={(id) => void handleCancelOrder(id)}
            onExplore={() => setActiveView("explore")}
          />
        )}

        {activeView === "preferences" && (
          <PreferencesView
            profile={profile}
            token={token}
            hasActivePreview={preview !== null}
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
                  "Preferences updated. Previous preview cleared — review a fresh preview.",
                );
              }
              void refreshCart();
            }}
          />
        )}
      </main>

      {/* Right Contextual Live Cart Panel */}
      <CartDrawer
        cart={cart}
        profile={profile}
        preview={preview}
        cartLoading={cartLoading}
        actionError={actionError}
        actionNotice={actionNotice}
        onDismissError={() => setActionError(null)}
        onDismissNotice={() => setActionNotice(null)}
        onUpdateQty={(id, q) => void handleUpdateQty(id, q)}
        onClearCart={() => void handleClearCart()}
        onPreviewOrder={() => void handlePreviewOrder()}
        onDismissPreview={() => setPreview(null)}
        onConfirmOrder={(id, hv) => void handleConfirmOrder(id, hv)}
        onExplore={() => setActiveView("explore")}
        mobileOpen={cartMobileOpen}
        onCloseMobile={() => setCartMobileOpen(false)}
      />

      {/* Mobile sticky cart summary bar */}
      {(cartItemCount > 0 || preview) && !cartMobileOpen && (
        <button
          type="button"
          className="mobile-cart-bar"
          onClick={() => setCartMobileOpen(true)}
        >
          <span>
            {preview
              ? "Order preview ready"
              : `${cartItemCount} ${cartItemCount === 1 ? "item" : "items"} in cart`}
          </span>
          <strong className="tabular">
            {formatINR(preview ? preview.total : (cart?.total ?? 0))} →
          </strong>
        </button>
      )}
    </div>
  );
}
