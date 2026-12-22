import { useState, type FormEvent } from "react";
import { createEvalToken, loginUser, registerUser } from "../api";
import {
  DIET_OPTIONS,
  SUPPORTED_CITIES,
  type Profile,
  type UserInfo,
} from "../types";
import AllergenSelector from "./AllergenSelector";

type AuthTab = "demo" | "login" | "register";

interface AuthGateProps {
  onAuthenticated: (payload: {
    token: string;
    profile: Profile;
    user?: UserInfo | null;
  }) => void;
}

export default function AuthGate({ onAuthenticated }: AuthGateProps) {
  const [tab, setTab] = useState<AuthTab>("demo");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);

  // Shared preference fields (demo & register)
  const [city, setCity] = useState<string>(SUPPORTED_CITIES[0]);
  const [diet, setDiet] = useState<string>("veg");
  const [allergens, setAllergens] = useState<string[]>([]);
  const [budget, setBudget] = useState<string>("");

  // Account fields
  const [email, setEmail] = useState("");
  const [password, setPassword] = useState("");
  const [address, setAddress] = useState("");

  function switchTab(next: AuthTab) {
    setTab(next);
    setError(null);
  }

  function parsedBudget(): number | null {
    const trimmed = budget.trim();
    if (!trimmed) return null;
    const n = Number(trimmed);
    if (!Number.isFinite(n) || n <= 0) return null;
    return Math.round(n);
  }

  async function handleDemoSubmit(e: FormEvent) {
    e.preventDefault();
    setBusy(true);
    setError(null);
    try {
      const res = await createEvalToken({
        city,
        diet,
        allergens,
        default_budget: parsedBudget(),
      });
      onAuthenticated({
        token: res.token,
        profile: res.profile,
        user: { id: res.user_id, email: "Quick Demo", created_at: "" },
      });
    } catch (err) {
      setError(err instanceof Error ? err.message : "Could not start demo.");
    } finally {
      setBusy(false);
    }
  }

  async function handleLoginSubmit(e: FormEvent) {
    e.preventDefault();
    setBusy(true);
    setError(null);
    try {
      const res = await loginUser({ email: email.trim(), password });
      onAuthenticated({
        token: res.token,
        profile: res.profile,
        user: res.user,
      });
    } catch (err) {
      setError(err instanceof Error ? err.message : "Sign in failed.");
    } finally {
      setBusy(false);
    }
  }

  async function handleRegisterSubmit(e: FormEvent) {
    e.preventDefault();
    setBusy(true);
    setError(null);
    try {
      const res = await registerUser({
        email: email.trim(),
        password,
        city,
        diet,
        allergens,
        address: address.trim() || null,
        default_budget: parsedBudget(),
      });
      onAuthenticated({
        token: res.token,
        profile: res.profile,
        user: res.user,
      });
    } catch (err) {
      setError(err instanceof Error ? err.message : "Registration failed.");
    } finally {
      setBusy(false);
    }
  }

  return (
    <div className="auth-stage">
      <div className="auth-card">
        <div className="auth-hero">
          <div className="brand-mark brand-mark-lg" aria-hidden="true">
            TG
          </div>
          <h2>Welcome to Twiggy Genie</h2>
          <p>
            Safety-first conversational food discovery &amp; ordering across 6
            Indian cities. Every recommendation respects your diet and allergens.
          </p>
        </div>

        <div className="tabs tabs-fill" role="tablist" aria-label="Authentication mode">
          <button
            type="button"
            role="tab"
            aria-selected={tab === "demo"}
            className={`tab-btn ${tab === "demo" ? "tab-active" : ""}`}
            onClick={() => switchTab("demo")}
          >
            Quick Demo
          </button>
          <button
            type="button"
            role="tab"
            aria-selected={tab === "login"}
            className={`tab-btn ${tab === "login" ? "tab-active" : ""}`}
            onClick={() => switchTab("login")}
          >
            Sign In
          </button>
          <button
            type="button"
            role="tab"
            aria-selected={tab === "register"}
            className={`tab-btn ${tab === "register" ? "tab-active" : ""}`}
            onClick={() => switchTab("register")}
          >
            Register
          </button>
        </div>

        {error && (
          <div className="alert alert-error" role="alert">
            {error}
          </div>
        )}

        {tab === "demo" && (
          <form className="auth-form" onSubmit={handleDemoSubmit}>
            <div className="field-row">
              <div className="field">
                <label htmlFor="demo-city">City</label>
                <select
                  id="demo-city"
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
                <label htmlFor="demo-budget">Default budget (₹, optional)</label>
                <input
                  id="demo-budget"
                  type="number"
                  min={1}
                  step={10}
                  className="field-input"
                  placeholder="e.g. 400"
                  value={budget}
                  onChange={(e) => setBudget(e.target.value)}
                />
              </div>
            </div>

            <div className="field">
              <span className="field-label">Diet preference</span>
              <div className="diet-grid" role="group" aria-label="Diet preference">
                {DIET_OPTIONS.map((opt) => (
                  <button
                    key={opt.value}
                    type="button"
                    className={`diet-pill ${diet === opt.value ? "diet-pill-active" : ""}`}
                    onClick={() => setDiet(opt.value)}
                    aria-pressed={diet === opt.value}
                  >
                    <strong>{opt.label}</strong>
                    <span>{opt.hint}</span>
                  </button>
                ))}
              </div>
            </div>

            <div className="field">
              <span className="field-label">Allergens to strictly exclude</span>
              <AllergenSelector
                selected={allergens}
                onChange={setAllergens}
                idPrefix="demo-allergen"
              />
            </div>

            <button
              type="submit"
              className="btn btn-primary btn-block"
              disabled={busy}
            >
              {busy ? "Starting demo session…" : "Start Exploring with Genie →"}
            </button>
            <p className="auth-footnote">
              Creates an isolated sandbox session via <code>/api/eval/token</code>.
            </p>
          </form>
        )}

        {tab === "login" && (
          <form className="auth-form" onSubmit={handleLoginSubmit}>
            <div className="field">
              <label htmlFor="login-email">Email</label>
              <input
                id="login-email"
                type="email"
                required
                autoComplete="email"
                className="field-input"
                placeholder="you@example.com"
                value={email}
                onChange={(e) => setEmail(e.target.value)}
              />
            </div>
            <div className="field">
              <label htmlFor="login-password">Password</label>
              <input
                id="login-password"
                type="password"
                required
                autoComplete="current-password"
                className="field-input"
                placeholder="Enter your password"
                value={password}
                onChange={(e) => setPassword(e.target.value)}
              />
            </div>
            <button
              type="submit"
              className="btn btn-primary btn-block"
              disabled={busy}
            >
              {busy ? "Signing in…" : "Sign In"}
            </button>
          </form>
        )}

        {tab === "register" && (
          <form className="auth-form" onSubmit={handleRegisterSubmit}>
            <div className="field-row">
              <div className="field">
                <label htmlFor="reg-email">Email</label>
                <input
                  id="reg-email"
                  type="email"
                  required
                  autoComplete="email"
                  className="field-input"
                  placeholder="you@example.com"
                  value={email}
                  onChange={(e) => setEmail(e.target.value)}
                />
              </div>
              <div className="field">
                <label htmlFor="reg-password">Password (min 6 chars)</label>
                <input
                  id="reg-password"
                  type="password"
                  required
                  minLength={6}
                  autoComplete="new-password"
                  className="field-input"
                  placeholder="••••••"
                  value={password}
                  onChange={(e) => setPassword(e.target.value)}
                />
              </div>
            </div>

            <div className="field-row">
              <div className="field">
                <label htmlFor="reg-city">City</label>
                <select
                  id="reg-city"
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
                <label htmlFor="reg-budget">Default budget (₹, optional)</label>
                <input
                  id="reg-budget"
                  type="number"
                  min={1}
                  step={10}
                  className="field-input"
                  placeholder="e.g. 500"
                  value={budget}
                  onChange={(e) => setBudget(e.target.value)}
                />
              </div>
            </div>

            <div className="field">
              <label htmlFor="reg-address">Delivery address (optional)</label>
              <input
                id="reg-address"
                type="text"
                className="field-input"
                placeholder="Flat, street, landmark…"
                value={address}
                onChange={(e) => setAddress(e.target.value)}
              />
            </div>

            <div className="field">
              <span className="field-label">Diet preference</span>
              <div className="diet-grid" role="group" aria-label="Diet preference">
                {DIET_OPTIONS.map((opt) => (
                  <button
                    key={opt.value}
                    type="button"
                    className={`diet-pill ${diet === opt.value ? "diet-pill-active" : ""}`}
                    onClick={() => setDiet(opt.value)}
                    aria-pressed={diet === opt.value}
                  >
                    <strong>{opt.label}</strong>
                    <span>{opt.hint}</span>
                  </button>
                ))}
              </div>
            </div>

            <div className="field">
              <span className="field-label">Allergens to strictly exclude</span>
              <AllergenSelector
                selected={allergens}
                onChange={setAllergens}
                idPrefix="reg-allergen"
              />
            </div>

            <button
              type="submit"
              className="btn btn-primary btn-block"
              disabled={busy}
            >
              {busy ? "Creating account…" : "Create Account"}
            </button>
          </form>
        )}
      </div>
    </div>
  );
}
