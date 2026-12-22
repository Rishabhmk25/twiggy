import { useState, type FormEvent } from "react";
import { Check, Copy, Eye, EyeOff } from "lucide-react";
import { updateProfile } from "../api";
import { DIET_OPTIONS, SUPPORTED_CITIES, type Profile } from "../types";
import AllergenSelector from "./AllergenSelector";
import DietMark from "./DietMark";

interface PreferencesViewProps {
  profile: Profile;
  token: string | null;
  hasActivePreview: boolean;
  onSaved: (updated: Profile) => void;
}

export default function PreferencesView({
  profile,
  token,
  hasActivePreview,
  onSaved,
}: PreferencesViewProps) {
  const [city, setCity] = useState(profile.city);
  const [diet, setDiet] = useState(profile.diet);
  const [allergens, setAllergens] = useState<string[]>(profile.allergens);
  const [address, setAddress] = useState(profile.address ?? "");
  const [budget, setBudget] = useState(
    profile.default_budget != null ? String(profile.default_budget) : "",
  );
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [savedMsg, setSavedMsg] = useState<string | null>(null);
  const [showToken, setShowToken] = useState(false);
  const [copiedKey, setCopiedKey] = useState<string | null>(null);

  const isDirty =
    city !== profile.city ||
    diet !== profile.diet ||
    (address.trim() || null) !== (profile.address || null) ||
    (budget.trim() === "" ? null : Math.round(Number(budget.trim()))) !==
      (profile.default_budget ?? null) ||
    JSON.stringify([...allergens].sort()) !==
      JSON.stringify([...profile.allergens].sort());

  const mcpUrl =
    typeof window !== "undefined"
      ? `${window.location.origin}/mcp/`
      : "http://localhost:8000/mcp/";

  function handleReset() {
    setCity(profile.city);
    setDiet(profile.diet);
    setAllergens(profile.allergens);
    setAddress(profile.address ?? "");
    setBudget(profile.default_budget != null ? String(profile.default_budget) : "");
    setError(null);
    setSavedMsg(null);
  }

  async function copyText(key: string, value: string) {
    try {
      await navigator.clipboard.writeText(value);
      setCopiedKey(key);
      window.setTimeout(() => setCopiedKey(null), 2000);
    } catch {
      // ignore clipboard errors
    }
  }

  async function handleSubmit(e: FormEvent) {
    e.preventDefault();
    setError(null);
    setSavedMsg(null);

    const trimmed = budget.trim();
    const parsedBudget = trimmed === "" ? null : Math.round(Number(trimmed));
    if (
      parsedBudget !== null &&
      (!Number.isFinite(parsedBudget) || parsedBudget <= 0)
    ) {
      setError("Default budget must be a positive number.");
      return;
    }

    setBusy(true);
    try {
      const updated = await updateProfile({
        city,
        diet,
        allergens,
        address: address.trim() || null,
        default_budget: parsedBudget,
      });
      onSaved(updated);
      setSavedMsg("Preferences saved and applied across search, cart, and Genie.");
    } catch (err) {
      setError(err instanceof Error ? err.message : "Failed to save preferences.");
    } finally {
      setBusy(false);
    }
  }

  return (
    <div className="page-scroll">
      <div className="page-header-row">
        <div>
          <h1 className="page-title">Saved preferences</h1>
          <p className="page-subtitle">
            Every rule here is enforced in server code across chat, browse, cart, and MCP.
          </p>
        </div>
      </div>

      <div className="prefs-layout">
        <form className="prefs-form" onSubmit={handleSubmit}>
          {hasActivePreview && (
            <div className="alert alert-info" role="note">
              Changing preferences clears your active order preview so totals
              and safety checks stay accurate.
            </div>
          )}
          {error && (
            <div className="alert alert-error" role="alert">
              {error}
            </div>
          )}
          {savedMsg && (
            <div className="alert alert-success" role="status">
              {savedMsg}
            </div>
          )}

          <section className="prefs-section">
            <h2 className="prefs-heading">Delivery location</h2>
            <div className="field-row">
              <div className="field">
                <label htmlFor="pv-city">City</label>
                <select
                  id="pv-city"
                  className="field-input"
                  value={city}
                  onChange={(e) => setCity(e.target.value)}
                >
                  {SUPPORTED_CITIES.map((c) => (
                    <option key={c} value={c}>
                      {c}
                    </option>
                  ))}
                </select>
              </div>
              <div className="field">
                <label htmlFor="pv-budget">Default budget (₹, soft warning)</label>
                <input
                  id="pv-budget"
                  type="number"
                  min={1}
                  step={10}
                  className="field-input"
                  placeholder="No default limit"
                  value={budget}
                  onChange={(e) => setBudget(e.target.value)}
                />
              </div>
            </div>

            <div className="field">
              <label htmlFor="pv-address">Delivery address</label>
              <input
                id="pv-address"
                type="text"
                className="field-input"
                placeholder="Flat, street, area, landmark"
                value={address}
                onChange={(e) => setAddress(e.target.value)}
              />
            </div>
          </section>

          <section className="prefs-section">
            <h2 className="prefs-heading">Dietary preference</h2>
            <div className="diet-grid" role="group" aria-label="Dietary preference">
              {DIET_OPTIONS.map((opt) => (
                <button
                  key={opt.value}
                  type="button"
                  className={`diet-pill ${diet === opt.value ? "diet-pill-active" : ""}`}
                  onClick={() => setDiet(opt.value)}
                  aria-pressed={diet === opt.value}
                >
                  <div className="diet-pill-top">
                    <DietMark vegType={opt.value} size={13} />
                    <strong>{opt.label}</strong>
                  </div>
                  <span>{opt.hint}</span>
                </button>
              ))}
            </div>
          </section>

          <section className="prefs-section">
            <h2 className="prefs-heading">Strict allergen exclusions</h2>
            <p className="prefs-note">
              Matching dishes are hidden from search and blocked at add, preview,
              and order placement.
            </p>
            <AllergenSelector
              selected={allergens}
              onChange={setAllergens}
              idPrefix="pv-allergen"
            />
          </section>

          <div className="prefs-actions">
            <button
              type="submit"
              className="btn btn-primary"
              disabled={busy || !isDirty}
            >
              {busy ? "Saving…" : "Save preferences"}
            </button>
            {isDirty && (
              <>
                <button
                  type="button"
                  className="btn btn-secondary"
                  disabled={busy}
                  onClick={handleReset}
                >
                  Reset
                </button>
                <span className="prefs-dirty-note">Unsaved changes</span>
              </>
            )}
          </div>
        </form>

        <aside className="prefs-trust-rail" aria-label="Safety guarantees and MCP">
          <h3>How your guardrails work</h3>
          <ul className="trust-list">
            <li>
              <strong>Fail-closed filtering</strong>
              <span>Unknown diets, missing allergen lists, or closed kitchens are always blocked.</span>
            </li>
            <li>
              <strong>Explicit consent only</strong>
              <span>Genie never gets the order-placement tool. Only your button click or exact confirmation places an order.</span>
            </li>
            <li>
              <strong>High-value double confirm</strong>
              <span>Orders above ₹2,000 require an extra review acknowledgement before placing.</span>
            </li>
            <li>
              <strong>Shared across MCP</strong>
              <span>External assistants connecting to <code>/mcp/</code> obey these exact same commerce rules.</span>
            </li>
          </ul>

          {token && (
            <details className="mcp-connect-card">
              <summary>Connect external AI (MCP)</summary>
              <p className="mcp-connect-note">
                Use this endpoint and Bearer token in Claude Desktop, Cursor, or
                MCP Inspector.
              </p>

              <div className="mcp-copy-group">
                <span className="mcp-copy-label">Streamable HTTP endpoint</span>
                <div className="mcp-copy-row">
                  <code className="mcp-code">{mcpUrl}</code>
                  <button
                    type="button"
                    className="btn btn-secondary btn-sm"
                    onClick={() => void copyText("url", mcpUrl)}
                    aria-label="Copy MCP endpoint URL"
                  >
                    {copiedKey === "url" ? <Check size={13} /> : <Copy size={13} />}
                  </button>
                </div>
              </div>

              <div className="mcp-copy-group">
                <span className="mcp-copy-label">Bearer token</span>
                <div className="mcp-copy-row">
                  <code className="mcp-code">
                    {showToken ? token : `${token.slice(0, 6)}••••••••${token.slice(-4)}`}
                  </code>
                  <button
                    type="button"
                    className="btn btn-secondary btn-sm"
                    onClick={() => setShowToken((v) => !v)}
                    aria-label={showToken ? "Hide token" : "Reveal token"}
                  >
                    {showToken ? <EyeOff size={13} /> : <Eye size={13} />}
                  </button>
                  <button
                    type="button"
                    className="btn btn-secondary btn-sm"
                    onClick={() => void copyText("tok", token)}
                    aria-label="Copy Bearer token"
                  >
                    {copiedKey === "tok" ? <Check size={13} /> : <Copy size={13} />}
                  </button>
                </div>
              </div>
            </details>
          )}
        </aside>
      </div>
    </div>
  );
}
