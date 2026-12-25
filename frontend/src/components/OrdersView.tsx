import { useState } from "react";
import { Receipt } from "lucide-react";
import { canCancelStatus, formatINR, formatOrderStatus } from "../api";
import type { Order } from "../types";

interface OrdersViewProps {
  orders: Order[];
  loading: boolean;
  error: string | null;
  lastUpdated: string | null;
  autoRefresh: boolean;
  onToggleAutoRefresh: () => void;
  onRefresh: () => void;
  onCancelOrder: (orderId: string) => void;
  onExplore: () => void;
}

const LIFECYCLE_STEPS = [
  { key: "PLACED", label: "Placed", desc: "Order received" },
  { key: "CONFIRMED", label: "Confirmed", desc: "Kitchen accepted" },
  { key: "PREPARING", label: "Preparing", desc: "Cancellation locked" },
  { key: "OUT_FOR_DELIVERY", label: "On the way", desc: "Dispatched" },
  { key: "DELIVERED", label: "Delivered", desc: "Enjoy your meal" },
];

function formatTime(iso?: string | null): string {
  if (!iso) return "";
  const d = new Date(iso);
  if (Number.isNaN(d.getTime())) return iso;
  return d.toLocaleTimeString([], { hour: "2-digit", minute: "2-digit" });
}

export default function OrdersView({
  orders,
  loading,
  error,
  lastUpdated,
  autoRefresh,
  onToggleAutoRefresh,
  onRefresh,
  onCancelOrder,
  onExplore,
}: OrdersViewProps) {
  const [confirmCancelId, setConfirmCancelId] = useState<string | null>(null);

  return (
    <div className="page-scroll">
      <div className="page-header-row">
        <div>
          <h1 className="page-title">Your orders</h1>
          <p className="page-subtitle">
            Live time-derived status from placement time. No simulated GPS map.
            {lastUpdated ? ` · Updated ${lastUpdated}` : ""}
          </p>
        </div>

        <div className="page-header-actions">
          <label className="checkbox-inline">
            <input
              type="checkbox"
              checked={autoRefresh}
              onChange={onToggleAutoRefresh}
            />
            <span>Auto-refresh (10s)</span>
          </label>
          <button
            type="button"
            className="btn btn-secondary btn-sm"
            onClick={onRefresh}
            disabled={loading}
          >
            {loading ? "Refreshing…" : "Refresh"}
          </button>
        </div>
      </div>

      {error && (
        <div className="alert alert-error alert-dismissible" role="alert">
          <span>{error}</span>
          <button
            type="button"
            className="btn btn-secondary btn-sm"
            onClick={onRefresh}
          >
            Retry
          </button>
        </div>
      )}

      {loading && orders.length === 0 ? (
        <div className="skeleton-stack" aria-label="Loading orders">
          {[1, 2].map((n) => (
            <div key={n} className="skeleton-order" />
          ))}
        </div>
      ) : orders.length === 0 ? (
        <div className="editorial-empty">
          <div className="empty-state-mark" aria-hidden="true">
            <Receipt size={20} strokeWidth={1.65} />
          </div>
          <h3>No orders yet</h3>
          <p>
            Once you confirm an order preview in Genie or your cart, tracking
            progress and receipts will appear here.
          </p>
          <button type="button" className="btn btn-primary" onClick={onExplore}>
            Explore restaurants
          </button>
        </div>
      ) : (
        <div className="orders-feed">
          {orders.map((order) => {
            const id = order.order_id || order.id || "";
            const placedAt = order.placed_at || order.created_at;
            const statusUpper = String(order.status || "PLACED").toUpperCase();
            const cancellable =
              typeof order.can_cancel === "boolean"
                ? order.can_cancel
                : canCancelStatus(statusUpper);
            const activeIdx = LIFECYCLE_STEPS.findIndex(
              (s) => s.key === statusUpper,
            );

            return (
              <article key={id} className="order-sheet">
                <div className="order-sheet-head">
                  <div>
                    <h2 className="order-sheet-title">
                      {order.restaurant_name ?? `Order #${id.slice(0, 8)}`}
                    </h2>
                    <p className="order-sheet-meta">
                      ID <code>#{id.slice(0, 8)}</code>
                      {placedAt ? ` · Placed ${formatTime(placedAt)}` : ""}
                      {order.eta_minutes != null &&
                      statusUpper !== "DELIVERED" &&
                      statusUpper !== "CANCELLED"
                        ? ` · ETA ${order.eta_minutes} mins`
                        : ""}
                    </p>
                  </div>
                  <span
                    className={`order-status-badge order-status-${statusUpper.toLowerCase()}`}
                  >
                    {formatOrderStatus(statusUpper)}
                  </span>
                </div>

                {statusUpper !== "CANCELLED" && (
                  <div
                    className="lifecycle-timeline"
                    aria-label={`Order progress: ${formatOrderStatus(statusUpper)}`}
                  >
                    {LIFECYCLE_STEPS.map((step, idx) => {
                      const done = activeIdx >= 0 && idx < activeIdx;
                      const active = idx === activeIdx;
                      return (
                        <div
                          key={step.key}
                          className={`lc-step ${done ? "lc-done" : ""} ${active ? "lc-active" : ""}`}
                        >
                          <div className="lc-bar" aria-hidden="true" />
                          <span className="lc-label">{step.label}</span>
                          <span className="lc-desc">{step.desc}</span>
                        </div>
                      );
                    })}
                  </div>
                )}

                {order.address && (
                  <p className="order-sheet-addr">
                    Delivering to <strong>{order.address}</strong>
                  </p>
                )}

                {order.items && order.items.length > 0 && (
                  <ul className="order-sheet-items">
                    {order.items.map((item, idx) => {
                      const raw = item as {
                        dish_id?: string;
                        dish_name?: string;
                        name?: string;
                        quantity: number;
                        unit_price?: number;
                        price?: number;
                        line_total?: number;
                      };
                      const label = raw.dish_name || raw.name || "Item";
                      const unit = raw.unit_price ?? raw.price ?? 0;
                      return (
                        <li key={raw.dish_id ?? `${label}-${idx}`}>
                          <span>
                            <span className="qty-badge">{raw.quantity}×</span>{" "}
                            {label}
                          </span>
                          <span className="tabular">
                            {formatINR(raw.line_total ?? unit * raw.quantity)}
                          </span>
                        </li>
                      );
                    })}
                  </ul>
                )}

                <div className="order-sheet-foot">
                  <div className="order-sheet-total">
                    <span>Total paid</span>
                    <strong className="tabular">{formatINR(order.total)}</strong>
                  </div>

                  {statusUpper === "DELIVERED" || statusUpper === "CANCELLED" ? null : confirmCancelId ===
                      id && cancellable ? (
                    <div className="inline-confirm" role="group" aria-label="Confirm cancel">
                      <button
                        type="button"
                        className="btn btn-danger btn-sm"
                        onClick={() => {
                          setConfirmCancelId(null);
                          onCancelOrder(id);
                        }}
                      >
                        Yes, cancel order
                      </button>
                      <button
                        type="button"
                        className="btn btn-ghost btn-sm"
                        onClick={() => setConfirmCancelId(null)}
                      >
                        Keep order
                      </button>
                    </div>
                  ) : cancellable ? (
                    <button
                      type="button"
                      className="btn btn-outline-danger btn-sm"
                      onClick={() => setConfirmCancelId(id)}
                    >
                      Cancel order
                    </button>
                  ) : (
                    <span className="cancel-lock-note">
                      Preparing has started — cancellation is now locked
                    </span>
                  )}
                </div>
              </article>
            );
          })}
        </div>
      )}
    </div>
  );
}
