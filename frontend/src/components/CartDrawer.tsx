import { useEffect, useRef, useState } from "react";
import { ShoppingBag, X } from "lucide-react";
import { formatINR } from "../api";
import { formatAllergenLabel, type Cart, type OrderPreview, type Profile } from "../types";
import DietMark from "./DietMark";
import HoldToConfirmButton from "./HoldToConfirmButton";

interface CartDrawerProps {
  cart: Cart | null;
  profile: Profile;
  preview: OrderPreview | null;
  cartLoading: boolean;
  actionError: string | null;
  actionNotice: string | null;
  onDismissError: () => void;
  onDismissNotice: () => void;
  onUpdateQty: (dishId: string, quantity: number) => void;
  onClearCart: () => void;
  onPreviewOrder: () => void;
  onDismissPreview: () => void;
  onConfirmOrder: (confirmationId: string, confirmHighValue: boolean) => void;
  onExplore: () => void;
  mobileOpen: boolean;
  onCloseMobile: () => void;
}

function formatTime(iso?: string | null): string {
  if (!iso) return "";
  const d = new Date(iso);
  if (Number.isNaN(d.getTime())) return iso;
  return d.toLocaleTimeString([], { hour: "2-digit", minute: "2-digit" });
}

function computeRemaining(expiresAt?: string | null): number | null {
  if (!expiresAt) return null;
  const ms = new Date(expiresAt).getTime();
  if (Number.isNaN(ms)) return null;
  return Math.floor((ms - Date.now()) / 1000);
}

function getItemName(item: { dish_name?: string; name?: string }): string {
  return item.dish_name || item.name || "Item";
}

function getItemUnitPrice(item: { unit_price?: number; price?: number }): number {
  return item.unit_price ?? item.price ?? 0;
}

function formatCountdown(secs: number): string {
  const c = Math.max(0, Math.floor(secs));
  return `${Math.floor(c / 60)}:${String(c % 60).padStart(2, "0")}`;
}

export default function CartDrawer({
  cart,
  profile,
  preview,
  cartLoading,
  actionError,
  actionNotice,
  onDismissError,
  onDismissNotice,
  onUpdateQty,
  onClearCart,
  onPreviewOrder,
  onDismissPreview,
  onConfirmOrder,
  onExplore,
  mobileOpen,
  onCloseMobile,
}: CartDrawerProps) {
  const [highValueChecked, setHighValueChecked] = useState(false);
  const [checkedForId, setCheckedForId] = useState<string | null>(null);
  const [confirmClear, setConfirmClear] = useState(false);
  const closeBtnRef = useRef<HTMLButtonElement | null>(null);
  const [remaining, setRemaining] = useState<number | null>(() =>
    computeRemaining(preview?.expires_at),
  );

  useEffect(() => {
    setRemaining(computeRemaining(preview?.expires_at));
    if (!preview?.expires_at) return;
    const id = window.setInterval(() => {
      setRemaining(computeRemaining(preview.expires_at));
    }, 1000);
    return () => window.clearInterval(id);
  }, [preview?.confirmation_id, preview?.expires_at]);

  const onCloseMobileRef = useRef(onCloseMobile);
  useEffect(() => {
    onCloseMobileRef.current = onCloseMobile;
  }, [onCloseMobile]);

  useEffect(() => {
    if (!mobileOpen) return;
    const prev = document.activeElement as HTMLElement | null;
    closeBtnRef.current?.focus();
    function onKey(e: KeyboardEvent) {
      if (e.key === "Escape") {
        e.preventDefault();
        onCloseMobileRef.current();
      }
    }
    document.addEventListener("keydown", onKey);
    return () => {
      document.removeEventListener("keydown", onKey);
      prev?.focus();
    };
  }, [mobileOpen]);

  const itemCount =
    cart?.items.reduce((sum, item) => sum + item.quantity, 0) ?? 0;
  const isHighValue = Boolean(
    preview && (preview.is_high_value || preview.requires_high_value_confirm),
  );
  const isExpired = remaining !== null && remaining <= 0;
  const isExpiringSoon = remaining !== null && remaining > 0 && remaining <= 120;
  const effectiveChecked =
    Boolean(preview) && highValueChecked && checkedForId === preview?.confirmation_id;

  const budgetCap = cart?.max_budget ?? profile.default_budget ?? null;
  const isHardBudget = cart?.max_budget != null;
  const cartTotal = cart?.total ?? 0;
  const budgetPct =
    budgetCap && budgetCap > 0 ? Math.min(100, Math.round((cartTotal / budgetCap) * 100)) : 0;
  const overBudget = Boolean(budgetCap && cartTotal > budgetCap);

  return (
    <>
      {mobileOpen && (
        <div
          className="drawer-backdrop"
          onClick={onCloseMobile}
          aria-hidden="true"
        />
      )}
      <aside
        className={`tg-cart-panel ${mobileOpen ? "tg-cart-panel-open" : ""}`}
        aria-label="Live cart and order preview"
      >
        <div className="cart-panel-head">
          <div className="cart-panel-title">
            <h2>Your order</h2>
            {itemCount > 0 && (
              <span className="cart-count-pill tabular" aria-live="polite">
                {itemCount}
              </span>
            )}
          </div>
          <button
            ref={closeBtnRef}
            type="button"
            className="btn-icon cart-mobile-close"
            onClick={onCloseMobile}
            aria-label="Close cart"
          >
            <X size={18} strokeWidth={1.8} />
          </button>
        </div>

        <div className="cart-panel-body">
          {actionError && (
            <div className="alert alert-error alert-dismissible" role="alert">
              <span>{actionError}</span>
              <button
                type="button"
                className="alert-close"
                aria-label="Dismiss error"
                onClick={onDismissError}
              >
                ×
              </button>
            </div>
          )}
          {actionNotice && (
            <div className="alert alert-success alert-dismissible" role="status">
              <span>{actionNotice}</span>
              <button
                type="button"
                className="alert-close"
                aria-label="Dismiss notice"
                onClick={onDismissNotice}
              >
                ×
              </button>
            </div>
          )}

          {/* Active Order Preview (elevated focal surface) */}
          {preview && (
            <section
              className={`preview-sheet ${isHighValue ? "preview-sheet-hv" : ""}`}
              aria-label="Order confirmation preview"
            >
              <div className="preview-sheet-head">
                <div>
                  <span className="preview-label">Ready for your confirmation</span>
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
                  <X size={16} strokeWidth={1.9} />
                </button>
              </div>

              <ul className="preview-sheet-items">
                {preview.items.map((item, idx) => (
                  <li key={item.dish_id ?? `${getItemName(item)}-${idx}`}>
                    <span>
                      <span className="qty-badge">{item.quantity}×</span>{" "}
                      {getItemName(item)}
                    </span>
                    <strong className="tabular">
                      {formatINR(
                        item.line_total ??
                          getItemUnitPrice(item) * item.quantity,
                      )}
                    </strong>
                  </li>
                ))}
              </ul>

              <div className="preview-sheet-meta">
                <div className="preview-row-total">
                  <span>Total to pay</span>
                  <strong className="tabular">{formatINR(preview.total)}</strong>
                </div>
                {preview.eta_minutes != null && (
                  <div className="preview-row">
                    <span>Estimated arrival</span>
                    <span className="tabular">{preview.eta_minutes} mins</span>
                  </div>
                )}
                {preview.address && (
                  <div className="preview-row">
                    <span>Delivering to</span>
                    <span className="preview-address">{preview.address}</span>
                  </div>
                )}
                {preview.expires_at && (
                  <div className="preview-row">
                    <span>{isExpired ? "Preview status" : "Expires in"}</span>
                    <span
                      className={`tabular ${
                        isExpired ? "expiry-expired" : isExpiringSoon ? "expiry-soon" : ""
                      }`}
                    >
                      {isExpired
                        ? `Expired (${formatTime(preview.expires_at)})`
                        : remaining !== null
                          ? `${formatCountdown(remaining)} left`
                          : formatTime(preview.expires_at)}
                    </span>
                  </div>
                )}
              </div>

              {preview.warnings && preview.warnings.length > 0 && (
                <div className="preview-warnings">
                  {preview.warnings.map((w, i) => (
                    <div key={i} className="warning-line">
                      {w}
                    </div>
                  ))}
                </div>
              )}

              {isExpired && (
                <div className="alert alert-error" role="alert">
                  This 10-minute confirmation expired to protect against stale
                  prices or closed kitchens. Refresh to verify and confirm.
                </div>
              )}

              {isHighValue && !isExpired && (
                <div className="hv-box" role="alert">
                  <strong>Extra confirmation (&gt; ₹2,000)</strong>
                  <p>Review items and total carefully before placing this high-value order.</p>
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

              <div className="preview-sheet-actions">
                {isExpired ? (
                  <button
                    type="button"
                    className="btn btn-primary btn-block"
                    disabled={cartLoading}
                    onClick={() => {
                      setHighValueChecked(false);
                      setCheckedForId(null);
                      onPreviewOrder();
                    }}
                  >
                    Refresh preview
                  </button>
                ) : (
                  <HoldToConfirmButton
                    className={`btn ${isHighValue ? "btn-danger" : "btn-primary"} btn-block`}
                    disabled={cartLoading || (isHighValue && !effectiveChecked)}
                    label={
                      isHighValue
                        ? `Hold to confirm high-value · ${formatINR(preview.total)}`
                        : `Hold to confirm order · ${formatINR(preview.total)}`
                    }
                    onConfirm={() => {
                      setHighValueChecked(false);
                      setCheckedForId(null);
                      onConfirmOrder(preview.confirmation_id, isHighValue);
                    }}
                  />
                )}

                <button
                  type="button"
                  className="btn btn-ghost btn-block btn-sm"
                  onClick={() => onDismissPreview()}
                >
                  Edit cart (re-preview required)
                </button>
              </div>
              <p className="cart-safety-caption">
                Allergen checks use Twiggy&apos;s listed allergen data; dishes with
                empty allergen lists are not verified allergen-free.
              </p>
            </section>
          )}

          {/* Live Cart */}
          {preview && cart && !cart.is_empty ? null : cartLoading &&
            !cart ? (
            <div className="cart-empty">
              <p className="muted-sm">Loading cart…</p>
            </div>
          ) : !cart || cart.is_empty || cart.items.length === 0 ? (
            <div className="cart-empty">
              <div className="empty-state-mark" aria-hidden="true">
                <ShoppingBag size={20} strokeWidth={1.65} />
              </div>
              <h3>Your cart is empty</h3>
              <p>
                Ask Genie for a meal or browse open kitchens to start building
                your order.
              </p>
              <button
                type="button"
                className="btn btn-secondary btn-sm"
                onClick={() => {
                  onExplore();
                  onCloseMobile();
                }}
              >
                Explore restaurants
              </button>
            </div>
          ) : (
            <div className="cart-live">
              <div className="cart-rest-header">
                <div>
                  <span className="cart-rest-label">Kitchen</span>
                  <h3>{cart.restaurant_name ?? "Selected restaurant"}</h3>
                </div>
                {confirmClear ? (
                  <div className="inline-confirm" role="group" aria-label="Confirm clear cart">
                    <button
                      type="button"
                      className="btn btn-danger btn-sm"
                      onClick={() => {
                        setConfirmClear(false);
                        onClearCart();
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
                    onClick={() => setConfirmClear(true)}
                  >
                    Clear
                  </button>
                )}
              </div>

              {/* Guardrail strip */}
              <div className="cart-guardrail-strip">
                <DietMark vegType={profile.diet} size={12} />
                <span className="capitalize">{profile.diet}</span>
                {cart.extra_allergens.map((a) => (
                  <span key={a} className="allergen-tag">
                    No {formatAllergenLabel(a)}
                  </span>
                ))}
                {profile.allergens.map((a) => (
                  <span key={`p-${a}`} className="allergen-tag">
                    No {formatAllergenLabel(a)}
                  </span>
                ))}
              </div>

              <ul className="cart-line-list">
                {cart.items.map((item) => (
                  <li key={item.dish_id} className="cart-line">
                    <div className="cart-line-info">
                      <div className="cart-line-title">
                        <DietMark vegType={item.veg_type} size={12} />
                        <strong>{getItemName(item)}</strong>
                      </div>
                      <span className="cart-line-price tabular">
                        {formatINR(getItemUnitPrice(item))} each
                      </span>
                      {item.allergens && item.allergens.length > 0 && (
                        <div className="cart-line-allergens">
                          {item.allergens.map((a) => (
                            <span key={a} className="allergen-tag">
                              {formatAllergenLabel(a)}
                            </span>
                          ))}
                        </div>
                      )}
                    </div>

                    <div className="cart-line-actions">
                      <div className="qty-stepper">
                        <button
                          type="button"
                          className="qty-btn"
                          aria-label={`Decrease quantity of ${getItemName(item)}`}
                          disabled={cartLoading}
                          onClick={() => onUpdateQty(item.dish_id, item.quantity - 1)}
                        >
                          −
                        </button>
                        <span className="qty-val tabular">{item.quantity}</span>
                        <button
                          type="button"
                          className="qty-btn"
                          aria-label={`Increase quantity of ${getItemName(item)}`}
                          disabled={cartLoading}
                          onClick={() => onUpdateQty(item.dish_id, item.quantity + 1)}
                        >
                          +
                        </button>
                      </div>
                      <button
                        type="button"
                        className="btn-remove"
                        aria-label={`Remove ${getItemName(item)}`}
                        disabled={cartLoading}
                        onClick={() => onUpdateQty(item.dish_id, 0)}
                      >
                        <X size={14} strokeWidth={2} />
                      </button>
                    </div>
                  </li>
                ))}
              </ul>

              {/* Budget progress */}
              {budgetCap && budgetCap > 0 && (
                <div className="budget-meter">
                  <div className="budget-meter-labels">
                    <span>
                      {isHardBudget ? "Cart budget limit" : "Default budget (soft)"}
                    </span>
                    <span className={`tabular ${overBudget ? "budget-over" : ""}`}>
                      {formatINR(cartTotal)} / {formatINR(budgetCap)}
                    </span>
                  </div>
                  <div className="budget-track">
                    <div
                      className={`budget-fill ${overBudget ? "budget-fill-over" : ""}`}
                      style={{ width: `${budgetPct}%` }}
                    />
                  </div>
                </div>
              )}

              <div className="cart-totals">
                <div className="cart-total-row">
                  <span>Subtotal</span>
                  <span className="tabular">{formatINR(cart.subtotal)}</span>
                </div>
                <div className="cart-total-row cart-total-strong">
                  <span>Total</span>
                  <strong className="tabular">{formatINR(cart.total)}</strong>
                </div>
              </div>

              <button
                type="button"
                className="btn btn-primary btn-block"
                disabled={cartLoading}
                onClick={onPreviewOrder}
              >
                {cartLoading ? "Checking rules…" : "Review & preview order"}
              </button>
              <p className="cart-safety-caption">
                Rechecks open hours, diet, and allergens before generating a
                single-use confirmation ID.
              </p>
            </div>
          )}
        </div>
      </aside>
    </>
  );
}
