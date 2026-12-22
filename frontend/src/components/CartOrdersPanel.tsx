import { useEffect, useState, type KeyboardEvent } from "react";
import {
  canCancelStatus,
  formatINR,
  formatOrderStatus,
} from "../api";
import type { Cart, Order, OrderPreview } from "../types";
import BrowseTab from "./BrowseTab";

export type SideTab = "cart" | "orders" | "browse";

interface CartOrdersPanelProps {
  activeTab: SideTab;
  onTabChange: (tab: SideTab) => void;
  cart: Cart | null;
  preview: OrderPreview | null;
  orders: Order[];
  cartLoading: boolean;
  ordersLoading: boolean;
  actionError: string | null;
  actionNotice: string | null;
  onDismissError?: () => void;
  onDismissNotice?: () => void;
  autoRefreshOrders: boolean;
  onToggleAutoRefresh: () => void;
  onUpdateQty: (dishId: string, quantity: number) => void;
  onClearCart: () => void;
  onPreviewOrder: () => void;
  onDismissPreview: () => void;
  onConfirmOrder: (confirmationId: string, confirmHighValue: boolean) => void;
  onRefreshOrders: () => void;
  onCancelOrder: (orderId: string) => void;
  onCartChanged: () => void;
}

function formatTime(iso: string | null | undefined): string {
  if (!iso) return "";
  const d = new Date(iso);
  if (Number.isNaN(d.getTime())) return iso;
  return d.toLocaleTimeString([], { hour: "2-digit", minute: "2-digit" });
}

function formatCountdown(remainingSeconds: number): string {
  const clamped = Math.max(0, Math.floor(remainingSeconds));
  const mins = Math.floor(clamped / 60);
  const secs = clamped % 60;
  return `${mins}:${String(secs).padStart(2, "0")}`;
}

function computeRemainingSeconds(expiresAt?: string | null): number | null {
  if (!expiresAt) return null;
  const targetMs = new Date(expiresAt).getTime();
  if (Number.isNaN(targetMs)) return null;
  return Math.floor((targetMs - Date.now()) / 1000);
}

export default function CartOrdersPanel({
  activeTab,
  onTabChange,
  cart,
  preview,
  orders,
  cartLoading,
  ordersLoading,
  actionError,
  actionNotice,
  onDismissError,
  onDismissNotice,
  autoRefreshOrders,
  onToggleAutoRefresh,
  onUpdateQty,
  onClearCart,
  onPreviewOrder,
  onDismissPreview,
  onConfirmOrder,
  onRefreshOrders,
  onCancelOrder,
  onCartChanged,
}: CartOrdersPanelProps) {
  const [highValueChecked, setHighValueChecked] = useState(false);
  const [checkedForId, setCheckedForId] = useState<string | null>(null);
  const [confirmClearCart, setConfirmClearCart] = useState(false);
  const [confirmCancelOrderId, setConfirmCancelOrderId] = useState<string | null>(null);
  const [showCartDuringPreview, setShowCartDuringPreview] = useState(false);
  const [remainingSeconds, setRemainingSeconds] = useState<number | null>(() =>
    computeRemainingSeconds(preview?.expires_at),
  );

  useEffect(() => {
    setRemainingSeconds(computeRemainingSeconds(preview?.expires_at));
    setShowCartDuringPreview(false);
    if (!preview?.expires_at) return;
    const id = window.setInterval(() => {
      setRemainingSeconds(computeRemainingSeconds(preview.expires_at));
    }, 1000);
    return () => window.clearInterval(id);
  }, [preview?.confirmation_id, preview?.expires_at]);

  const itemCount =
    cart?.items.reduce((sum, item) => sum + item.quantity, 0) ?? 0;

  const isHighValue = Boolean(
    preview && (preview.is_high_value || preview.requires_high_value_confirm),
  );
  const isExpired = remainingSeconds !== null && remainingSeconds <= 0;
  const isExpiringSoon =
    remainingSeconds !== null && remainingSeconds > 0 && remainingSeconds <= 120;

  // Reset high-value acknowledgement if preview ID changes
  const effectiveChecked =
    Boolean(preview) && highValueChecked && checkedForId === preview?.confirmation_id;

  function handleConfirmClick() {
    if (!preview || isExpired) return;
    if (isHighValue && !effectiveChecked) return;
    setHighValueChecked(false);
    setCheckedForId(null);
    onConfirmOrder(preview.confirmation_id, isHighValue);
  }

  function handleSideTabKeyDown(e: KeyboardEvent<HTMLDivElement>) {
    const order: SideTab[] = ["cart", "orders", "browse"];
    const idx = order.indexOf(activeTab);
    if (e.key === "ArrowRight") {
      e.preventDefault();
      onTabChange(order[(idx + 1) % order.length]);
    } else if (e.key === "ArrowLeft") {
      e.preventDefault();
      onTabChange(order[(idx - 1 + order.length) % order.length]);
    } else if (e.key === "Home") {
      e.preventDefault();
      onTabChange(order[0]);
    } else if (e.key === "End") {
      e.preventDefault();
      onTabChange(order[order.length - 1]);
    }
  }

  return (
    <aside className="panel side-panel" aria-label="Cart, Preview, and Orders">
      <div className="panel-header panel-header-tabs">
        <div
          className="tabs"
          role="tablist"
          aria-label="Order workspace tabs"
          onKeyDown={handleSideTabKeyDown}
        >
          <button
            type="button"
            id="side-tab-cart"
            role="tab"
            aria-selected={activeTab === "cart"}
            aria-controls="side-panel-cart"
            tabIndex={activeTab === "cart" ? 0 : -1}
            className={`tab-btn ${activeTab === "cart" ? "tab-active" : ""}`}
            onClick={() => onTabChange("cart")}
          >
            Cart {itemCount > 0 ? `(${itemCount})` : ""}
            {preview && activeTab !== "cart" && (
              <span
                className="tab-preview-dot"
                title="Order preview awaiting confirmation"
                aria-label="Order preview awaiting confirmation"
              />
            )}
          </button>
          <button
            type="button"
            id="side-tab-orders"
            role="tab"
            aria-selected={activeTab === "orders"}
            aria-controls="side-panel-orders"
            tabIndex={activeTab === "orders" ? 0 : -1}
            className={`tab-btn ${activeTab === "orders" ? "tab-active" : ""}`}
            onClick={() => onTabChange("orders")}
          >
            Orders {orders.length > 0 ? `(${orders.length})` : ""}
          </button>
          <button
            type="button"
            id="side-tab-browse"
            role="tab"
            aria-selected={activeTab === "browse"}
            aria-controls="side-panel-browse"
            tabIndex={activeTab === "browse" ? 0 : -1}
            className={`tab-btn ${activeTab === "browse" ? "tab-active" : ""}`}
            onClick={() => onTabChange("browse")}
          >
            Browse
          </button>
        </div>
      </div>

      <div className="side-body">
        {actionError && (
          <div className="alert alert-error alert-dismissible" role="alert">
            <span>{actionError}</span>
            {onDismissError && (
              <button
                type="button"
                className="alert-close"
                aria-label="Dismiss error"
                onClick={onDismissError}
              >
                ×
              </button>
            )}
          </div>
        )}
        {actionNotice && (
          <div className="alert alert-success alert-dismissible" role="status">
            <span>{actionNotice}</span>
            {onDismissNotice && (
              <button
                type="button"
                className="alert-close"
                aria-label="Dismiss notice"
                onClick={onDismissNotice}
              >
                ×
              </button>
            )}
          </div>
        )}

        {activeTab === "cart" && (
          <div
            id="side-panel-cart"
            role="tabpanel"
            aria-labelledby="side-tab-cart"
            className="cart-view"
          >
            {/* Active Order Preview Card */}
            {preview && (
              <div className={`preview-card ${isHighValue ? "preview-high-value" : ""}`}>
                <div className="preview-header">
                  <div>
                    <span className="preview-eyebrow">
                      Order Preview Ready
                    </span>
                    <h3>{preview.restaurant_name ?? "Your Order"}</h3>
                  </div>
                  <button
                    type="button"
                    className="btn-icon"
                    onClick={() => {
                      setHighValueChecked(false);
                      setCheckedForId(null);
                      onDismissPreview();
                    }}
                    aria-label="Dismiss preview"
                  >
                    ✕
                  </button>
                </div>

                <ul className="preview-items">
                  {preview.items.map((item, idx) => (
                    <li key={item.dish_id ?? `${item.name}-${idx}`}>
                      <span>
                        {item.quantity} × {item.name}
                      </span>
                      <strong>
                        {formatINR(item.line_total ?? item.price * item.quantity)}
                      </strong>
                    </li>
                  ))}
                </ul>

                <div className="preview-meta">
                  <div className="preview-total-row">
                    <span>Total to pay</span>
                    <strong>{formatINR(preview.total)}</strong>
                  </div>
                  {preview.eta_minutes != null && (
                    <div className="preview-meta-row">
                      <span>Estimated ETA</span>
                      <span>{preview.eta_minutes} mins</span>
                    </div>
                  )}
                  {preview.address && (
                    <div className="preview-meta-row">
                      <span>Delivery address</span>
                      <span className="preview-addr">{preview.address}</span>
                    </div>
                  )}
                  {preview.expires_at && (
                    <div className="preview-meta-row">
                      <span>{isExpired ? "Preview status" : "Expires in"}</span>
                      <span
                        className={
                          isExpired
                            ? "expiry-expired"
                            : isExpiringSoon
                              ? "expiry-soon"
                              : ""
                        }
                        aria-live="off"
                      >
                        {isExpired
                          ? `Expired (was ${formatTime(preview.expires_at)})`
                          : remainingSeconds !== null
                            ? `${formatCountdown(remainingSeconds)} (${formatTime(preview.expires_at)})`
                            : formatTime(preview.expires_at)}
                      </span>
                    </div>
                  )}
                </div>

                {preview.warnings && preview.warnings.length > 0 && (
                  <div className="preview-warnings">
                    {preview.warnings.map((w, i) => (
                      <div key={i} className="warning-line">
                        ⚠ {w}
                      </div>
                    ))}
                  </div>
                )}

                {isHighValue && !isExpired && (
                  <div className="high-value-banner" role="alert">
                    <strong>Second Confirm Required (&gt; ₹2,000)</strong>
                    <p>
                      This order exceeds ₹2,000. Tick the box below after
                      reviewing items, address, and total to unlock confirmation.
                    </p>
                    <label className="high-value-check">
                      <input
                        type="checkbox"
                        checked={effectiveChecked}
                        onChange={(e) => {
                          setHighValueChecked(e.target.checked);
                          setCheckedForId(
                            e.target.checked ? preview.confirmation_id : null,
                          );
                        }}
                      />
                      <span>
                        I reviewed all items and confirm placing this{" "}
                        {formatINR(preview.total)} order.
                      </span>
                    </label>
                  </div>
                )}

                <div className="preview-actions">
                  {isExpired ? (
                    <button
                      type="button"
                      className="btn btn-primary btn-block"
                      onClick={() => {
                        setHighValueChecked(false);
                        setCheckedForId(null);
                        onPreviewOrder();
                      }}
                      disabled={cartLoading}
                    >
                      {cartLoading ? "Refreshing…" : "Refresh Preview"}
                    </button>
                  ) : isHighValue ? (
                    <button
                      type="button"
                      className="btn btn-danger btn-block"
                      onClick={handleConfirmClick}
                      disabled={!effectiveChecked || cartLoading}
                    >
                      {`Final Confirm · ${formatINR(preview.total)}`}
                    </button>
                  ) : (
                    <button
                      type="button"
                      className="btn btn-primary btn-block"
                      onClick={handleConfirmClick}
                      disabled={cartLoading}
                    >
                      {`Confirm Order · ${formatINR(preview.total)}`}
                    </button>
                  )}
                </div>
              </div>
            )}

            {/* Live Cart (collapsed behind toggle while preview is active to avoid duplicating items) */}
            {preview && !showCartDuringPreview && cart && !cart.is_empty ? (
              <button
                type="button"
                className="btn btn-secondary btn-block btn-sm"
                onClick={() => setShowCartDuringPreview(true)}
              >
                Edit cart (cancels preview)
              </button>
            ) : cartLoading && !cart ? (
              <p className="empty-inline">Loading cart…</p>
            ) : !cart || cart.is_empty || cart.items.length === 0 ? (
              <div className="empty-state">
                <div className="empty-state-mark" aria-hidden="true">
                  <svg width="22" height="22" viewBox="0 0 24 24" fill="none">
                    <path d="M6 7h12l1 13H5L6 7Z" stroke="currentColor" strokeWidth="1.6" strokeLinejoin="round" />
                    <path d="M9 7V6a3 3 0 0 1 6 0v1" stroke="currentColor" strokeWidth="1.6" strokeLinecap="round" />
                  </svg>
                </div>
                <h3>Your cart is empty</h3>
                <p>
                  Ask Genie to add dishes for you, or pick items directly from
                  the Browse tab.
                </p>
                <button
                  type="button"
                  className="btn btn-secondary btn-sm"
                  onClick={() => onTabChange("browse")}
                >
                  Browse menu
                </button>
              </div>
            ) : (
              <div className="cart-card">
                <div className="cart-card-header">
                  <div>
                    <span className="muted-xs">Restaurant</span>
                    <h3>{cart.restaurant_name ?? "Selected restaurant"}</h3>
                  </div>
                  {confirmClearCart ? (
                    <div className="inline-confirm" role="group" aria-label="Confirm clearing cart">
                      <button
                        type="button"
                        className="btn btn-danger btn-sm"
                        disabled={cartLoading}
                        onClick={() => {
                          setConfirmClearCart(false);
                          onClearCart();
                        }}
                      >
                        Yes, clear
                      </button>
                      <button
                        type="button"
                        className="btn btn-ghost btn-sm"
                        onClick={() => setConfirmClearCart(false)}
                      >
                        Keep
                      </button>
                    </div>
                  ) : (
                    <button
                      type="button"
                      className="btn btn-ghost btn-sm"
                      onClick={() => setConfirmClearCart(true)}
                      disabled={cartLoading}
                    >
                      Clear cart
                    </button>
                  )}
                </div>

                {(cart.max_budget != null || cart.extra_allergens.length > 0) && (
                  <div className="cart-limits">
                    {cart.max_budget != null && (
                      <span className="limit-pill">
                        Budget ≤ {formatINR(cart.max_budget)}
                      </span>
                    )}
                    {cart.extra_allergens.map((a) => (
                      <span key={a} className="limit-pill limit-pill-danger">
                        No {a}
                      </span>
                    ))}
                  </div>
                )}

                <ul className="cart-items">
                  {cart.items.map((item) => (
                    <li key={item.dish_id} className="cart-item-row">
                      <div className="cart-item-info">
                        <strong>{item.name}</strong>
                        <span className="muted-sm">
                          {formatINR(item.price)} each
                        </span>
                        {(item.veg_type ||
                          (item.allergens && item.allergens.length > 0)) && (
                          <div className="cart-item-tags">
                            {item.veg_type && (
                              <span className="mini-tag">
                                {item.veg_type === "veg"
                                  ? "Veg"
                                  : item.veg_type === "egg"
                                    ? "Egg"
                                    : "Non-veg"}
                              </span>
                            )}
                            {item.allergens?.map((a) => (
                              <span
                                key={a}
                                className="mini-tag mini-closed"
                              >
                                {a}
                              </span>
                            ))}
                          </div>
                        )}
                      </div>
                      <div className="cart-item-controls">
                        <div className="qty-stepper">
                          <button
                            type="button"
                            className="qty-btn"
                            aria-label={`Decrease quantity of ${item.name}`}
                            onClick={() =>
                              onUpdateQty(item.dish_id, item.quantity - 1)
                            }
                            disabled={cartLoading}
                          >
                            −
                          </button>
                          <span className="qty-val">{item.quantity}</span>
                          <button
                            type="button"
                            className="qty-btn"
                            aria-label={`Increase quantity of ${item.name}`}
                            onClick={() =>
                              onUpdateQty(item.dish_id, item.quantity + 1)
                            }
                            disabled={cartLoading}
                          >
                            +
                          </button>
                        </div>
                        <button
                          type="button"
                          className="btn-remove"
                          title="Remove item"
                          aria-label={`Remove ${item.name}`}
                          onClick={() => onUpdateQty(item.dish_id, 0)}
                          disabled={cartLoading}
                        >
                          ✕
                        </button>
                      </div>
                    </li>
                  ))}
                </ul>

                <div className="cart-summary">
                  <div className="summary-row">
                    <span>Subtotal</span>
                    <span>{formatINR(cart.subtotal)}</span>
                  </div>
                  <div className="summary-row summary-total">
                    <span>Total</span>
                    <strong>{formatINR(cart.total)}</strong>
                  </div>
                </div>

                <button
                  type="button"
                  className="btn btn-primary btn-block"
                  onClick={onPreviewOrder}
                  disabled={cartLoading}
                >
                  {cartLoading ? "Working…" : "Preview Order"}
                </button>
              </div>
            )}
          </div>
        )}

        {activeTab === "orders" && (
          <div
            id="side-panel-orders"
            role="tabpanel"
            aria-labelledby="side-tab-orders"
            className="orders-view"
          >
            <div className="orders-toolbar">
              <label className="checkbox-inline">
                <input
                  type="checkbox"
                  checked={autoRefreshOrders}
                  onChange={onToggleAutoRefresh}
                />
                <span>Auto-refresh (10s)</span>
              </label>
              <button
                type="button"
                className="btn btn-secondary btn-sm"
                onClick={onRefreshOrders}
                disabled={ordersLoading}
              >
                {ordersLoading ? "Refreshing…" : "Refresh"}
              </button>
            </div>

            {orders.length === 0 ? (
              <div className="empty-state">
                <div className="empty-state-mark" aria-hidden="true">
                  <svg width="22" height="22" viewBox="0 0 24 24" fill="none">
                    <path d="M6 4h12v16l-2.5-1.5L13 20l-2.5-1.5L8 20l-2-1.5V4Z" stroke="currentColor" strokeWidth="1.6" strokeLinejoin="round" />
                    <path d="M9 9h6M9 13h4" stroke="currentColor" strokeWidth="1.6" strokeLinecap="round" />
                  </svg>
                </div>
                <h3>No orders yet</h3>
                <p>
                  Once you confirm an order preview, live tracking statuses will
                  appear here.
                </p>
              </div>
            ) : (
              <div className="orders-list">
                {orders.map((order) => {
                  const id = order.id || order.order_id || "";
                  const statusUpper = String(order.status || "PLACED").toUpperCase();
                  const cancellable =
                    typeof order.can_cancel === "boolean"
                      ? order.can_cancel
                      : canCancelStatus(statusUpper);

                  return (
                    <article key={id} className="order-card">
                      <div className="order-card-header">
                        <div>
                          <strong>
                            {order.restaurant_name ?? `Order #${id.slice(0, 8)}`}
                          </strong>
                          <div className="muted-xs">
                            #{id.slice(0, 8)}
                            {order.created_at
                              ? ` · ${formatTime(order.created_at)}`
                              : ""}
                          </div>
                        </div>
                        <span
                          className={`order-status-badge order-status-${statusUpper.toLowerCase()}`}
                        >
                          {formatOrderStatus(statusUpper)}
                        </span>
                      </div>

                      {statusUpper !== "CANCELLED" && (
                        <div
                          className="order-stepper"
                          aria-label={`Order progress: ${formatOrderStatus(statusUpper)}`}
                        >
                          {[
                            { key: "PLACED", label: "Placed" },
                            { key: "CONFIRMED", label: "Confirmed" },
                            { key: "PREPARING", label: "Preparing" },
                            { key: "OUT_FOR_DELIVERY", label: "On way" },
                            { key: "DELIVERED", label: "Delivered" },
                          ].map((step, idx, arr) => {
                            const activeIdx = arr.findIndex(
                              (s) => s.key === statusUpper,
                            );
                            const isDone = activeIdx >= 0 && idx < activeIdx;
                            const isActive = idx === activeIdx;
                            return (
                              <div
                                key={step.key}
                                className={`order-step ${isDone ? "order-step-done" : ""} ${isActive ? "order-step-active" : ""}`}
                              >
                                <span className="order-step-bar" aria-hidden="true" />
                                <span>{step.label}</span>
                              </div>
                            );
                          })}
                        </div>
                      )}

                      {order.address && (
                        <p className="order-address-line">
                          Delivering to: {order.address}
                        </p>
                      )}

                      {order.items && order.items.length > 0 && (
                        <ul className="order-items-list">
                          {order.items.map((item, idx) => (
                            <li key={item.dish_id ?? `${item.name}-${idx}`}>
                              <span>
                                {item.quantity} × {item.name}
                              </span>
                              <span>
                                {formatINR(
                                  item.line_total ?? item.price * item.quantity,
                                )}
                              </span>
                            </li>
                          ))}
                        </ul>
                      )}

                      <div className="order-card-footer">
                        <div>
                          <strong>{formatINR(order.total)}</strong>
                          {order.eta_minutes != null &&
                            statusUpper !== "DELIVERED" &&
                            statusUpper !== "CANCELLED" && (
                              <span className="muted-xs">
                                {" "}
                                · ETA {order.eta_minutes}m
                              </span>
                            )}
                        </div>
                        {statusUpper === "DELIVERED" ||
                        statusUpper === "CANCELLED" ? null : confirmCancelOrderId ===
                            id && cancellable ? (
                          <div className="inline-confirm" role="group" aria-label={`Confirm cancelling order ${id.slice(0, 8)}`}>
                            <button
                              type="button"
                              className="btn btn-danger btn-sm"
                              onClick={() => {
                                setConfirmCancelOrderId(null);
                                onCancelOrder(id);
                              }}
                            >
                              Yes, cancel
                            </button>
                            <button
                              type="button"
                              className="btn btn-ghost btn-sm"
                              onClick={() => setConfirmCancelOrderId(null)}
                            >
                              Keep
                            </button>
                          </div>
                        ) : cancellable ? (
                          <button
                            type="button"
                            className="btn btn-outline-danger btn-sm"
                            onClick={() => setConfirmCancelOrderId(id)}
                          >
                            Cancel Order
                          </button>
                        ) : (
                          <span className="cancel-lock-note">
                            Cancellation closed once preparing
                          </span>
                        )}
                      </div>
                    </article>
                  );
                })}
              </div>
            )}
          </div>
        )}

        {activeTab === "browse" && (
          <div
            id="side-panel-browse"
            role="tabpanel"
            aria-labelledby="side-tab-browse"
          >
            <BrowseTab
              onCartChanged={onCartChanged}
              onViewCart={() => onTabChange("cart")}
            />
          </div>
        )}
      </div>
    </aside>
  );
}
