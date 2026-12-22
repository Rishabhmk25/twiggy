import { useEffect, useState } from "react";
import {
  addCartItem,
  fetchDishes,
  fetchRestaurantMenu,
  fetchRestaurants,
  formatINR,
} from "../api";
import type {
  DishSearchItem,
  MenuResponse,
  RestaurantSummary,
} from "../types";

type BrowseMode = "restaurants" | "dishes";

interface BrowseTabProps {
  onCartChanged: () => void;
  onViewCart?: () => void;
}

function getDietMarkMeta(vegType: string): { label: string; className: string } {
  if (vegType === "egg") {
    return { label: "Contains egg", className: "diet-mark-egg" };
  }
  if (vegType === "nonveg" || vegType === "non_veg") {
    return { label: "Non-vegetarian", className: "diet-mark-nonveg" };
  }
  return { label: "Vegetarian", className: "diet-mark-veg" };
}

function DietMark({ vegType }: { vegType: string }) {
  const meta = getDietMarkMeta(vegType);
  const isNonVeg = vegType === "nonveg" || vegType === "non_veg";
  const color = isNonVeg
    ? "var(--err)"
    : vegType === "egg"
      ? "#b45309"
      : "var(--ok)";
  return (
    <span
      className={`diet-mark ${meta.className}`}
      role="img"
      aria-label={meta.label}
      title={meta.label}
    >
      <svg width="13" height="13" viewBox="0 0 14 14" aria-hidden="true">
        <rect
          x="1"
          y="1"
          width="12"
          height="12"
          rx="2"
          fill="#fff"
          stroke={color}
          strokeWidth="1.5"
        />
        {isNonVeg ? (
          <polygon points="7,3.5 10.5,10 3.5,10" fill={color} />
        ) : (
          <circle cx="7" cy="7" r="3" fill={color} />
        )}
      </svg>
    </span>
  );
}

export default function BrowseTab({ onCartChanged, onViewCart }: BrowseTabProps) {
  const [mode, setMode] = useState<BrowseMode>("restaurants");
  const [query, setQuery] = useState("");
  const [openOnly, setOpenOnly] = useState(true);
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [notice, setNotice] = useState<string | null>(null);

  const [restaurants, setRestaurants] = useState<RestaurantSummary[]>([]);
  const [dishes, setDishes] = useState<DishSearchItem[]>([]);
  const [selectedMenu, setSelectedMenu] = useState<MenuResponse | null>(null);
  const [menuLoading, setMenuLoading] = useState(false);
  const [addingDishId, setAddingDishId] = useState<string | null>(null);

  useEffect(() => {
    void loadBrowse();
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [mode, openOnly]);

  async function loadBrowse(searchText?: string) {
    const q = (searchText ?? query).trim() || undefined;
    setLoading(true);
    setError(null);
    setNotice(null);
    try {
      if (mode === "restaurants") {
        const res = await fetchRestaurants({
          query: q,
          open_now_only: openOnly,
        });
        setRestaurants(res.restaurants);
      } else {
        const res = await fetchDishes({
          query: q,
          open_now_only: openOnly,
        });
        setDishes(res.dishes);
      }
    } catch (err) {
      setError(err instanceof Error ? err.message : "Search failed.");
    } finally {
      setLoading(false);
    }
  }

  async function openMenu(restaurantId: string) {
    setMenuLoading(true);
    setError(null);
    try {
      const menu = await fetchRestaurantMenu(restaurantId);
      setSelectedMenu(menu);
    } catch (err) {
      setError(err instanceof Error ? err.message : "Failed to load menu.");
    } finally {
      setMenuLoading(false);
    }
  }

  async function handleAdd(dishId: string, dishName: string) {
    setAddingDishId(dishId);
    setError(null);
    setNotice(null);
    try {
      await addCartItem({ dish_id: dishId, quantity: 1 });
      setNotice(`Added ${dishName} to cart.`);
      onCartChanged();
    } catch (err) {
      setError(err instanceof Error ? err.message : "Could not add dish.");
    } finally {
      setAddingDishId(null);
    }
  }

  if (selectedMenu) {
    return (
      <div className="browse-wrap">
        <button
          type="button"
          className="btn btn-ghost btn-sm"
          onClick={() => setSelectedMenu(null)}
        >
          ← Back to restaurants
        </button>

        <div className="menu-header-card">
          <div>
            <h3>{selectedMenu.restaurant.name}</h3>
            <p className="muted-sm">
              {selectedMenu.restaurant.cuisine} · ⭐{" "}
              {selectedMenu.restaurant.rating.toFixed(1)}
              {selectedMenu.restaurant.eta_minutes != null
                ? ` · ${selectedMenu.restaurant.eta_minutes} min`
                : ""}
              {selectedMenu.restaurant.open_hours
                ? ` · Hours ${selectedMenu.restaurant.open_hours}`
                : ""}
            </p>
          </div>
          <span
            className={`mini-pill ${selectedMenu.restaurant.is_open_now ? "mini-ok" : "mini-closed"}`}
          >
            {selectedMenu.restaurant.is_open_now ? "Open" : "Closed"}
          </span>
        </div>

        {selectedMenu.hidden_unsafe_count > 0 && (
          <div className="alert alert-info">
            {selectedMenu.hidden_unsafe_count} unsafe{" "}
            {selectedMenu.hidden_unsafe_count === 1 ? "dish" : "dishes"} hidden
            by your diet/allergen profile.
          </div>
        )}

        {error && <div className="alert alert-error">{error}</div>}
        {notice && (
          <div className="alert alert-success alert-with-action" role="status">
            <span>{notice}</span>
            {onViewCart && (
              <button
                type="button"
                className="btn-link-inline"
                onClick={onViewCart}
              >
                View Cart →
              </button>
            )}
          </div>
        )}

        <div className="browse-list">
          {selectedMenu.dishes.length === 0 ? (
            <p className="empty-inline">
              No matching safe dishes available on this menu.
            </p>
          ) : (
            selectedMenu.dishes.map((d) => (
              <div key={d.id} className="browse-item">
                <div className="browse-item-info">
                  <div className="browse-item-title">
                    <DietMark vegType={d.veg_type} />
                    <strong>{d.name}</strong>
                    {d.jain_friendly && (
                      <span className="mini-tag mini-jain">Jain</span>
                    )}
                  </div>
                  <div className="muted-sm">
                    {formatINR(d.price)} · {d.prep_minutes}m prep · Spice{" "}
                    {d.spice_level}/5
                    {d.allergens.length > 0
                      ? ` · Contains: ${d.allergens.join(", ")}`
                      : ""}
                  </div>
                </div>
                <button
                  type="button"
                  className="btn btn-primary btn-sm"
                  disabled={
                    addingDishId === d.id || !selectedMenu.restaurant.is_open_now
                  }
                  onClick={() => void handleAdd(d.id, d.name)}
                >
                  {!selectedMenu.restaurant.is_open_now
                    ? "Closed"
                    : addingDishId === d.id
                      ? "Adding…"
                      : "+ Add"}
                </button>
              </div>
            ))
          )}
        </div>
      </div>
    );
  }

  return (
    <div className="browse-wrap">
      <div className="browse-controls">
        <div className="segmented" role="group" aria-label="Browse mode">
          <button
            type="button"
            className={`seg-btn ${mode === "restaurants" ? "seg-active" : ""}`}
            onClick={() => setMode("restaurants")}
          >
            Restaurants
          </button>
          <button
            type="button"
            className={`seg-btn ${mode === "dishes" ? "seg-active" : ""}`}
            onClick={() => setMode("dishes")}
          >
            Dishes
          </button>
        </div>

        <label className="checkbox-inline">
          <input
            type="checkbox"
            checked={openOnly}
            onChange={(e) => setOpenOnly(e.target.checked)}
          />
          <span>Open now</span>
        </label>
      </div>

      <form
        className="browse-search"
        onSubmit={(e) => {
          e.preventDefault();
          void loadBrowse();
        }}
      >
        <input
          type="text"
          className="field-input field-input-sm"
          aria-label={
            mode === "restaurants"
              ? "Search restaurants or cuisines"
              : "Search dishes"
          }
          placeholder={
            mode === "restaurants"
              ? "Search restaurants or cuisines…"
              : "Search dishes (e.g. biryani, paneer)…"
          }
          value={query}
          onChange={(e) => setQuery(e.target.value)}
        />
        <button type="submit" className="btn btn-secondary btn-sm">
          Search
        </button>
      </form>

      {error && <div className="alert alert-error">{error}</div>}
      {notice && (
        <div className="alert alert-success alert-with-action" role="status">
          <span>{notice}</span>
          {onViewCart && (
            <button
              type="button"
              className="btn-link-inline"
              onClick={onViewCart}
            >
              View Cart →
            </button>
          )}
        </div>
      )}

      {loading || menuLoading ? (
        <p className="empty-inline">Loading…</p>
      ) : mode === "restaurants" ? (
        <div className="browse-list">
          {restaurants.length === 0 ? (
            <p className="empty-inline">
              No restaurants matched your filters.
            </p>
          ) : (
            restaurants.map((r) => (
              <div key={r.id} className="browse-item">
                <div className="browse-item-info">
                  <div className="browse-item-title">
                    <strong>{r.name}</strong>
                    <span
                      className={`mini-pill ${r.is_open_now ? "mini-ok" : "mini-closed"}`}
                    >
                      {r.is_open_now ? "Open" : "Closed"}
                    </span>
                  </div>
                  <div className="muted-sm">
                    {r.cuisine} · ⭐ {r.rating.toFixed(1)} · {r.eta_minutes}m ·{" "}
                    {r.matching_dish_count} safe dishes from{" "}
                    {formatINR(r.min_dish_price)}
                  </div>
                </div>
                <button
                  type="button"
                  className="btn btn-secondary btn-sm"
                  onClick={() => void openMenu(r.id)}
                >
                  Menu
                </button>
              </div>
            ))
          )}
        </div>
      ) : (
        <div className="browse-list">
          {dishes.length === 0 ? (
            <p className="empty-inline">No dishes matched your filters.</p>
          ) : (
            dishes.map((d) => (
              <div key={d.id} className="browse-item">
                <div className="browse-item-info">
                  <div className="browse-item-title">
                    <DietMark vegType={d.veg_type} />
                    <strong>{d.name}</strong>
                    {d.jain_friendly && (
                      <span className="mini-tag mini-jain">Jain</span>
                    )}
                  </div>
                  <div className="muted-sm">
                    {d.restaurant_name} · {formatINR(d.price)} ·{" "}
                    {d.eta_minutes}m · Spice {d.spice_level}/5
                    {d.allergens.length > 0
                      ? ` · Contains: ${d.allergens.join(", ")}`
                      : ""}
                  </div>
                </div>
                <button
                  type="button"
                  className="btn btn-primary btn-sm"
                  disabled={addingDishId === d.id || !d.is_open_now}
                  onClick={() => void handleAdd(d.id, d.name)}
                >
                  {!d.is_open_now
                    ? "Closed"
                    : addingDishId === d.id
                      ? "Adding…"
                      : "+ Add"}
                </button>
              </div>
            ))
          )}
        </div>
      )}
    </div>
  );
}
