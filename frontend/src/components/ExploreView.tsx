import { useEffect, useRef, useState } from "react";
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
import { formatAllergenLabel } from "../types";
import DietMark, { SpiceMeter } from "./DietMark";

type ExploreMode = "restaurants" | "dishes";

const CUISINES = [
  "All",
  "South Indian",
  "North Indian",
  "Biryani",
  "Chinese",
  "Street Food",
  "Healthy",
  "Seafood",
  "Desserts",
];

function getCuisinePlateClass(cuisine: string): string {
  const c = cuisine.toLowerCase();
  if (c.includes("biryani")) return "plate-biryani";
  if (c.includes("south")) return "plate-south";
  if (c.includes("north")) return "plate-north";
  if (c.includes("chinese")) return "plate-chinese";
  if (c.includes("street")) return "plate-street";
  if (c.includes("healthy")) return "plate-healthy";
  if (c.includes("seafood")) return "plate-seafood";
  if (c.includes("dessert")) return "plate-dessert";
  return "plate-default";
}

function formatPriceBand(band: number): string {
  const count = Math.max(1, Math.min(4, Math.round(band || 1)));
  return "₹".repeat(count);
}

interface ExploreViewProps {
  city: string;
  diet: string;
  allergens: string[];
  onCartChanged: (message?: string) => void;
  onOpenCart: () => void;
}

export default function ExploreView({
  city,
  diet,
  allergens,
  onCartChanged,
  onOpenCart,
}: ExploreViewProps) {
  const [mode, setMode] = useState<ExploreMode>("restaurants");
  const [selectedCuisine, setSelectedCuisine] = useState("All");
  const [query, setQuery] = useState("");
  const [openOnly, setOpenOnly] = useState(true);
  const [showFilters, setShowFilters] = useState(false);
  const [maxPrice, setMaxPrice] = useState("");
  const [maxEta, setMaxEta] = useState("");
  const [maxSpice, setMaxSpice] = useState("");

  const [loading, setLoading] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [notice, setNotice] = useState<string | null>(null);

  useEffect(() => {
    if (!notice) return;
    const t = window.setTimeout(() => setNotice(null), 4000);
    return () => window.clearTimeout(t);
  }, [notice]);

  const activeFilterCount =
    (maxPrice.trim() ? 1 : 0) +
    (maxEta.trim() ? 1 : 0) +
    (mode === "dishes" && maxSpice.trim() ? 1 : 0);

  function resetAllFilters() {
    setQuery("");
    setSelectedCuisine("All");
    setMaxPrice("");
    setMaxEta("");
    setMaxSpice("");
    setOpenOnly(false);
    void loadResults({
      query: "",
      cuisine: "All",
      maxPrice: "",
      maxEta: "",
      maxSpice: "",
      openOnly: false,
    });
  }

  const [restaurants, setRestaurants] = useState<RestaurantSummary[]>([]);
  const [dishes, setDishes] = useState<DishSearchItem[]>([]);
  const [selectedMenu, setSelectedMenu] = useState<MenuResponse | null>(null);
  const [menuLoading, setMenuLoading] = useState(false);
  const [addingDishId, setAddingDishId] = useState<string | null>(null);
  const requestSeqRef = useRef(0);

  useEffect(() => {
    void loadResults();
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [mode, openOnly, selectedCuisine, city, diet]);

  async function loadResults(overrides?: {
    query?: string;
    cuisine?: string;
    maxPrice?: string;
    maxEta?: string;
    maxSpice?: string;
    openOnly?: boolean;
  }) {
    const reqId = ++requestSeqRef.current;
    const rawQuery = overrides?.query !== undefined ? overrides.query : query;
    const rawCuisine = overrides?.cuisine !== undefined ? overrides.cuisine : selectedCuisine;
    const rawMaxPrice = overrides?.maxPrice !== undefined ? overrides.maxPrice : maxPrice;
    const rawMaxEta = overrides?.maxEta !== undefined ? overrides.maxEta : maxEta;
    const rawMaxSpice = overrides?.maxSpice !== undefined ? overrides.maxSpice : maxSpice;
    const effectiveOpenOnly = overrides?.openOnly !== undefined ? overrides.openOnly : openOnly;

    const q = rawQuery.trim() || undefined;
    const c = rawCuisine === "All" ? undefined : rawCuisine;
    const priceVal = rawMaxPrice.trim() ? Number(rawMaxPrice) : undefined;
    const etaVal = rawMaxEta.trim() ? Number(rawMaxEta) : undefined;
    const spiceVal = rawMaxSpice.trim() ? Number(rawMaxSpice) : undefined;

    setLoading(true);
    setError(null);
    setNotice(null);
    try {
      if (mode === "restaurants") {
        const res = await fetchRestaurants({
          query: q,
          cuisine: c,
          max_price: priceVal && priceVal > 0 ? priceVal : undefined,
          max_eta: etaVal && etaVal > 0 ? etaVal : undefined,
          open_now_only: effectiveOpenOnly,
        });
        if (reqId !== requestSeqRef.current) return;
        setRestaurants(res.restaurants);
      } else {
        const res = await fetchDishes({
          query: q,
          cuisine: c,
          max_price: priceVal && priceVal > 0 ? priceVal : undefined,
          max_eta: etaVal && etaVal > 0 ? etaVal : undefined,
          max_spice:
            spiceVal !== undefined && Number.isFinite(spiceVal) && spiceVal >= 0
              ? spiceVal
              : undefined,
          open_now_only: effectiveOpenOnly,
        });
        if (reqId !== requestSeqRef.current) return;
        setDishes(res.dishes);
      }
    } catch (err) {
      if (reqId !== requestSeqRef.current) return;
      setError(err instanceof Error ? err.message : "Could not load results.");
    } finally {
      if (reqId === requestSeqRef.current) {
        setLoading(false);
      }
    }
  }

  async function openMenu(restaurantId: string) {
    setMenuLoading(true);
    setError(null);
    setNotice(null);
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
      setNotice(`Added ${dishName} to your cart.`);
      onCartChanged();
    } catch (err) {
      setError(err instanceof Error ? err.message : "Could not add dish.");
    } finally {
      setAddingDishId(null);
    }
  }

  if (selectedMenu) {
    const rest = selectedMenu.restaurant;
    return (
      <div className="page-scroll">
        <button
          type="button"
          className="back-link"
          onClick={() => setSelectedMenu(null)}
        >
          ← Back to {city} kitchens
        </button>

        <div className={`menu-hero ${getCuisinePlateClass(rest.cuisine)}`}>
          <div className="menu-hero-content">
            <span className="menu-hero-cuisine">{rest.cuisine}</span>
            <h1 className="menu-hero-title">{rest.name}</h1>
            <div className="menu-hero-meta">
              <span>{rest.rating.toFixed(1)} rating</span>
              <span aria-hidden="true">·</span>
              <span>{formatPriceBand(rest.price_band)}</span>
              {rest.eta_minutes != null && (
                <>
                  <span aria-hidden="true">·</span>
                  <span>{rest.eta_minutes} min ETA</span>
                </>
              )}
              <span aria-hidden="true">·</span>
              <span>Hours {rest.open_hours}</span>
            </div>
          </div>
          <span
            className={`availability-pill ${rest.is_open_now ? "avail-open" : "avail-closed"}`}
          >
            {rest.is_open_now ? "Open now" : "Closed"}
          </span>
        </div>

        {selectedMenu.hidden_unsafe_count > 0 && (
          <div className="safety-strip" role="note">
            <strong>Safety filter active:</strong>{" "}
            {selectedMenu.hidden_unsafe_count}{" "}
            {selectedMenu.hidden_unsafe_count === 1 ? "dish" : "dishes"} hidden
            to match your {diet} diet
            {allergens.length > 0 ? ` and ${allergens.join(", ")} exclusions` : ""}.
          </div>
        )}

        {error && (
          <div className="alert alert-error alert-dismissible" role="alert">
            <span>{error}</span>
            <button
              type="button"
              className="alert-close"
              aria-label="Dismiss error"
              onClick={() => setError(null)}
            >
              ×
            </button>
          </div>
        )}
        {notice && (
          <div className="alert alert-success alert-with-action" role="status">
            <span>{notice}</span>
            <button type="button" className="btn-link-inline" onClick={onOpenCart}>
              View cart →
            </button>
          </div>
        )}

        {selectedMenu.dishes.length === 0 ? (
          <div className="editorial-empty">
            <h3>No safe matching dishes here</h3>
            <p>Try exploring another open kitchen or adjusting your preferences.</p>
          </div>
        ) : (
          <div className="dish-grid">
            {selectedMenu.dishes.map((d) => (
              <article key={d.id} className="dish-row-card">
                <div className="dish-row-main">
                  <div className="dish-row-title-line">
                    <DietMark vegType={d.veg_type} />
                    <h3>{d.name}</h3>
                    {d.jain_friendly && (
                      <span className="tag-jain">Jain</span>
                    )}
                  </div>
                  <div className="dish-row-details">
                    <strong className="dish-price tabular">{formatINR(d.price)}</strong>
                    <span aria-hidden="true">·</span>
                    <span>{d.prep_minutes}m prep</span>
                    <span aria-hidden="true">·</span>
                    <SpiceMeter level={d.spice_level} />
                  </div>
                  {d.allergens.length > 0 && (
                    <div className="allergen-pill-row">
                      {d.allergens.map((a) => (
                        <span key={a} className="allergen-tag">
                          Contains {formatAllergenLabel(a)}
                        </span>
                      ))}
                    </div>
                  )}
                </div>
                <button
                  type="button"
                  className="btn btn-primary btn-sm dish-add-btn"
                  disabled={addingDishId === d.id || !rest.is_open_now}
                  onClick={() => void handleAdd(d.id, d.name)}
                >
                  {!rest.is_open_now
                    ? "Closed"
                    : addingDishId === d.id
                      ? "Adding…"
                      : "Add"}
                </button>
              </article>
            ))}
          </div>
        )}
      </div>
    );
  }

  return (
    <div className="page-scroll">
      <div className="explore-hero">
        <div className="explore-hero-copy">
          <h1 className="page-title">Explore {city}</h1>
          <p className="page-subtitle">
            Every menu is pre-filtered for your{" "}
            <strong className="capitalize">{diet}</strong> diet
            {allergens.length > 0
              ? ` · blocking ${allergens.map(formatAllergenLabel).join(", ")}`
              : ""}.
          </p>
        </div>

        <div className="explore-mode-switch" role="group" aria-label="Explore mode">
          <button
            type="button"
            aria-pressed={mode === "restaurants"}
            className={`mode-tab ${mode === "restaurants" ? "mode-tab-active" : ""}`}
            onClick={() => setMode("restaurants")}
          >
            Restaurants
          </button>
          <button
            type="button"
            aria-pressed={mode === "dishes"}
            className={`mode-tab ${mode === "dishes" ? "mode-tab-active" : ""}`}
            onClick={() => setMode("dishes")}
          >
            Dishes
          </button>
        </div>
      </div>

      <div className="explore-controls-bar">
        <form
          className="explore-search-form"
          onSubmit={(e) => {
            e.preventDefault();
            void loadResults();
          }}
        >
          <input
            type="text"
            className="field-input explore-search-input"
            aria-label={mode === "restaurants" ? "Search restaurants" : "Search dishes"}
            placeholder={
              mode === "restaurants"
                ? "Search kitchens or cuisines…"
                : "Search dishes (e.g. biryani, dosa, brownie)…"
            }
            value={query}
            onChange={(e) => setQuery(e.target.value)}
          />
          <button type="submit" className="btn btn-primary btn-sm">
            Search
          </button>
          <button
            type="button"
            className="btn btn-secondary btn-sm"
            aria-expanded={showFilters}
            onClick={() => setShowFilters((v) => !v)}
          >
            {showFilters
              ? "Hide filters"
              : activeFilterCount > 0
                ? `Filters (${activeFilterCount})`
                : "Filters"}
          </button>
        </form>

        <label className="checkbox-inline">
          <input
            type="checkbox"
            checked={openOnly}
            onChange={(e) => setOpenOnly(e.target.checked)}
          />
          <span>Open now only</span>
        </label>
      </div>

      {showFilters && (
        <form
          className="explore-filters-row"
          onSubmit={(e) => {
            e.preventDefault();
            void loadResults();
          }}
        >
          <input
            type="number"
            min={1}
            className="field-input field-input-sm"
            aria-label="Maximum price in rupees"
            placeholder="Max price (₹)"
            value={maxPrice}
            onChange={(e) => setMaxPrice(e.target.value)}
          />
          <input
            type="number"
            min={1}
            className="field-input field-input-sm"
            aria-label="Maximum delivery ETA in minutes"
            placeholder="Max ETA (mins)"
            value={maxEta}
            onChange={(e) => setMaxEta(e.target.value)}
          />
          {mode === "dishes" && (
            <input
              type="number"
              min={0}
              max={5}
              className="field-input field-input-sm"
              aria-label="Maximum spice level (0 to 5)"
              placeholder="Max spice (0–5)"
              value={maxSpice}
              onChange={(e) => setMaxSpice(e.target.value)}
            />
          )}
          <button type="submit" className="btn btn-primary btn-sm">
            Apply
          </button>
          {activeFilterCount > 0 && (
            <button
              type="button"
              className="btn btn-ghost btn-sm"
              onClick={() => {
                setMaxPrice("");
                setMaxEta("");
                setMaxSpice("");
              }}
            >
              Clear
            </button>
          )}
        </form>
      )}

      <div className="cuisine-strip" role="group" aria-label="Filter by cuisine">
        {CUISINES.map((c) => (
          <button
            key={c}
            type="button"
            className={`cuisine-chip ${selectedCuisine === c ? "cuisine-chip-active" : ""}`}
            onClick={() => setSelectedCuisine(c)}
            aria-pressed={selectedCuisine === c}
          >
            {c}
          </button>
        ))}
      </div>

      {error && (
          <div className="alert alert-error alert-dismissible" role="alert">
            <span>{error}</span>
            <button
              type="button"
              className="alert-close"
              aria-label="Dismiss error"
              onClick={() => setError(null)}
            >
              ×
            </button>
          </div>
        )}
      {notice && (
        <div className="alert alert-success alert-with-action" role="status">
          <span>{notice}</span>
          <button type="button" className="btn-link-inline" onClick={onOpenCart}>
            View cart →
          </button>
        </div>
      )}

      {loading || menuLoading ? (
        <div className="skeleton-grid" aria-label="Loading results">
          {[1, 2, 3, 4].map((n) => (
            <div key={n} className="skeleton-card" />
          ))}
        </div>
      ) : mode === "restaurants" ? (
        restaurants.length === 0 ? (
          <div className="editorial-empty">
            <h3>No kitchens matched your filters</h3>
            <p>Try widening your search, clearing cuisine, or including closed restaurants.</p>
            <div className="empty-recovery-actions">
              {query.trim() && (
                <button
                  type="button"
                  className="btn btn-secondary btn-sm"
                  onClick={() => {
                    setQuery("");
                    void loadResults({ query: "" });
                  }}
                >
                  Clear search
                </button>
              )}
              {selectedCuisine !== "All" && (
                <button
                  type="button"
                  className="btn btn-secondary btn-sm"
                  onClick={() => setSelectedCuisine("All")}
                >
                  All cuisines
                </button>
              )}
              {openOnly && (
                <button
                  type="button"
                  className="btn btn-secondary btn-sm"
                  onClick={() => setOpenOnly(false)}
                >
                  Include closed
                </button>
              )}
            </div>
          </div>
        ) : (
          <div className="restaurant-grid">
            {restaurants.map((r) => (
              <button
                key={r.id}
                type="button"
                className="rest-card"
                onClick={() => void openMenu(r.id)}
              >
                <div className={`rest-plate ${getCuisinePlateClass(r.cuisine)}`}>
                  <span className="rest-plate-cuisine">{r.cuisine}</span>
                  <span
                    className={`rest-plate-status ${r.is_open_now ? "status-dot-open" : "status-dot-closed"}`}
                  >
                    {r.is_open_now ? "Open" : "Closed"}
                  </span>
                  <span className="rest-plate-eta tabular">{r.eta_minutes}m</span>
                </div>
                <div className="rest-card-body">
                  <div className="rest-card-top">
                    <h3>{r.name}</h3>
                    <span className="rest-rating tabular">{r.rating.toFixed(1)}</span>
                  </div>
                  <p className="rest-card-meta">
                    {formatPriceBand(r.price_band)} · {r.matching_dish_count} safe{" "}
                    {r.matching_dish_count === 1 ? "dish" : "dishes"} from{" "}
                    <strong className="tabular">{formatINR(r.min_dish_price)}</strong>
                  </p>
                </div>
              </button>
            ))}
          </div>
        )
      ) : dishes.length === 0 ? (
        <div className="editorial-empty">
          <h3>No safe dishes matched</h3>
          <p>
            Active filter: <strong>{diet}</strong>
            {allergens.length > 0
              ? ` · excluding ${allergens.map(formatAllergenLabel).join(", ")}`
              : ""}{" "}
            in {city}.
          </p>
          <div className="empty-recovery-actions">
            {query.trim() && (
              <button
                type="button"
                className="btn btn-secondary btn-sm"
                onClick={() => {
                  setQuery("");
                  void loadResults({ query: "" });
                }}
              >
                Clear search
              </button>
            )}
            {selectedCuisine !== "All" && (
              <button
                type="button"
                className="btn btn-secondary btn-sm"
                onClick={() => setSelectedCuisine("All")}
              >
                All cuisines
              </button>
            )}
            {activeFilterCount > 0 && (
              <button
                type="button"
                className="btn btn-secondary btn-sm"
                onClick={resetAllFilters}
              >
                Reset filters
              </button>
            )}
            {openOnly && (
              <button
                type="button"
                className="btn btn-secondary btn-sm"
                onClick={() => setOpenOnly(false)}
              >
                Include closed
              </button>
            )}
          </div>
        </div>
      ) : (
        <div className="dish-grid">
          {dishes.map((d) => (
            <article key={d.id} className="dish-row-card">
              <div className="dish-row-main">
                <div className="dish-row-title-line">
                  <DietMark vegType={d.veg_type} />
                  <h3>{d.name}</h3>
                  {d.jain_friendly && <span className="tag-jain">Jain</span>}
                </div>
                <div className="dish-row-details">
                  <span className="dish-rest-name">{d.restaurant_name}</span>
                  <span aria-hidden="true">·</span>
                  <strong className="dish-price tabular">{formatINR(d.price)}</strong>
                  <span aria-hidden="true">·</span>
                  <span className="tabular">{d.eta_minutes}m</span>
                  <span aria-hidden="true">·</span>
                  <SpiceMeter level={d.spice_level} />
                </div>
                {d.allergens.length > 0 && (
                  <div className="allergen-pill-row">
                    {d.allergens.map((a) => (
                      <span key={a} className="allergen-tag">
                        Contains {a}
                      </span>
                    ))}
                  </div>
                )}
              </div>
              <button
                type="button"
                className="btn btn-primary btn-sm dish-add-btn"
                disabled={addingDishId === d.id || !d.is_open_now}
                onClick={() => void handleAdd(d.id, d.name)}
              >
                {!d.is_open_now
                  ? "Closed"
                  : addingDishId === d.id
                    ? "Adding…"
                    : "Add"}
              </button>
            </article>
          ))}
        </div>
      )}
    </div>
  );
}
