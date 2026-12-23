import { useRef, useState, type FormEvent, type KeyboardEvent } from "react";
import { createEvalToken, loginUser, registerUser } from "../api";
import {
  DIET_OPTIONS,
  SUPPORTED_CITIES,
  type Profile,
  type UserInfo,
} from "../types";
import AllergenSelector from "./AllergenSelector";
import DietMark from "./DietMark";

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
  const [budgetError, setBudgetError] = useState<string | null>(null);
  const tabRefs = useRef<Record<AuthTab, HTMLButtonElement | null>>({
    demo: null,
    login: null,
    register: null,
  });

  const [city, setCity] = useState<string>(SUPPORTED_CITIES[0]);
  const [diet, setDiet] = useState<string>("veg");
  const [allergens, setAllergens] = useState<string[]>([]);
  const [budget, setBudget] = useState<string>("");

  const [email, setEmail] = useState("");
  const [password, setPassword] = useState("");
  const [address, setAddress] = useState("");

  function switchTab(next: AuthTab, focusTab = false) {
    setTab(next);
    setError(null);
    setBudgetError(null);
    if (focusTab) {
      window.setTimeout(() => tabRefs.current[next]?.focus(), 0);
    }
  }

  function handleTabKeyDown(e: KeyboardEvent<HTMLDivElement>) {
    const order: AuthTab[] = ["demo", "login", "register"];
    const idx = order.indexOf(tab);
    if (e.key === "ArrowRight") {
      e.preventDefault();
      switchTab(order[(idx + 1) % order.length], true);
    } else if (e.key === "ArrowLeft") {
      e.preventDefault();
      switchTab(order[(idx - 1 + order.length) % order.length], true);
    } else if (e.key === "Home") {
      e.preventDefault();
      switchTab(order[0], true);
    } else if (e.key === "End") {
      e.preventDefault();
      switchTab(order[order.length - 1], true);
    }
  }

  function validateBudget():
    | { ok: true; value: number | null }
    | { ok: false; message: string } {
    const trimmed = budget.trim();
    if (!trimmed) return { ok: true, value: null };
    const n = Number(trimmed);
    if (!Number.isFinite(n) || n <= 0) {
      return { ok: false, message: "Default budget must be a positive number." };
    }
    return { ok: true, value: Math.round(n) };
  }

  async function handleDemoSubmit(e: FormEvent) {
    e.preventDefault();
    setError(null);
    const check = validateBudget();
    if (!check.ok) {
      setBudgetError(check.message);
      setError(check.message);
      return;
    }
    setBudgetError(null);
    setBusy(true);
    try {
      const res = await createEvalToken({
        city,
        diet,
        allergens,
        default_budget: check.value,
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
      onAuthenticated({ token: res.token, profile: res.profile, user: res.user });
    } catch (err) {
      setError(err instanceof Error ? err.message : "Sign in failed.");
    } finally {
      setBusy(false);
    }
  }

  async function handleRegisterSubmit(e: FormEvent) {
    e.preventDefault();
    setError(null);
    const check = validateBudget();
    if (!check.ok) {
      setBudgetError(check.message);
      setError(check.message);
      return;
    }
    setBudgetError(null);
    setBusy(true);
    try {
      const res = await registerUser({
        email: email.trim(),
        password,
        city,
        diet,
        allergens,
        address: address.trim() || null,
        default_budget: check.value,
      });
      onAuthenticated({ token: res.token, profile: res.profile, user: res.user });
    } catch (err) {
      setError(err instanceof Error ? err.message : "Registration failed.");
    } finally {
      setBusy(false);
    }
  }

  return (
    <div className="auth-split">
      {/* Editorial left brand showcase */}
      <section className="auth-showcase" aria-label="About Twiggy Genie">
        <div className="showcase-wordmark">
          <span>twiggy</span>
          <span className="showcase-wordmark-light">genie</span>
          <span className="wordmark-dot" aria-hidden="true" />
        </div>

        <div className="showcase-body">
          <h1>Order dinner through chat—without risking your diet.</h1>
          <p>
            Twiggy Genie searches 120 kitchens and 3,000 dishes across 6 Indian
            cities, blocks unsafe ingredients in server code, and never places
            an order until you confirm.
          </p>

          <ul className="showcase-facts">
            <li>
              <strong>Filtered before you see it</strong>
              <span>Veg, egg, Jain, and allergen rules run on every search and cart edit</span>
            </li>
            <li>
              <strong>You press confirm</strong>
              <span>AI prepares the cart; orders over ₹2,000 ask twice</span>
            </li>
            <li>
              <strong>Works over MCP</strong>
              <span>Connect Claude or Cursor to <code>/mcp</code> with your Bearer token</span>
            </li>
          </ul>
        </div>

        <div className="showcase-cities">
          {SUPPORTED_CITIES.join(" · ")}
        </div>
      </section>

      {/* Clean auth form surface */}
      <section className="auth-form-pane">
        <div className="auth-form-inner">
          <div className="auth-form-head">
            <h2>Start ordering safely</h2>
            <p>Jump straight into an isolated sandbox or sign in with your account.</p>
          </div>

          <div
            className="tabs tabs-fill"
            role="tablist"
            aria-label="Authentication mode"
            onKeyDown={handleTabKeyDown}
          >
            <button
              ref={(el) => { tabRefs.current.demo = el; }}
              type="button"
              id="auth-tab-demo"
              role="tab"
              aria-selected={tab === "demo"}
              aria-controls="auth-panel-demo"
              tabIndex={tab === "demo" ? 0 : -1}
              className={`tab-btn ${tab === "demo" ? "tab-active" : ""}`}
              onClick={() => switchTab("demo")}
            >
              Quick Demo
            </button>
            <button
              ref={(el) => { tabRefs.current.login = el; }}
              type="button"
              id="auth-tab-login"
              role="tab"
              aria-selected={tab === "login"}
              aria-controls="auth-panel-login"
              tabIndex={tab === "login" ? 0 : -1}
              className={`tab-btn ${tab === "login" ? "tab-active" : ""}`}
              onClick={() => switchTab("login")}
            >
              Sign In
            </button>
            <button
              ref={(el) => { tabRefs.current.register = el; }}
              type="button"
              id="auth-tab-register"
              role="tab"
              aria-selected={tab === "register"}
              aria-controls="auth-panel-register"
              tabIndex={tab === "register" ? 0 : -1}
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
            <form
              id="auth-panel-demo"
              role="tabpanel"
              aria-labelledby="auth-tab-demo"
              className="auth-form"
              onSubmit={handleDemoSubmit}
            >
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
                  <label htmlFor="demo-budget">Default budget (₹)</label>
                  <input
                    id="demo-budget"
                    type="number"
                    min={1}
                    step={10}
                    className="field-input"
                    aria-invalid={Boolean(budgetError)}
                    placeholder="Optional, e.g. 400"
                    value={budget}
                    onChange={(e) => {
                      setBudget(e.target.value);
                      if (budgetError) setBudgetError(null);
                    }}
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
                      <div className="diet-pill-top">
                        <DietMark vegType={opt.value} size={12} />
                        <strong>{opt.label}</strong>
                      </div>
                      <span>{opt.hint}</span>
                    </button>
                  ))}
                </div>
              </div>

              <div className="field">
                <span className="field-label">Exclude allergens</span>
                <AllergenSelector
                  selected={allergens}
                  onChange={setAllergens}
                  idPrefix="demo-allergen"
                />
              </div>

              <button
                type="submit"
                className="btn btn-primary btn-block btn-lg"
                disabled={busy}
              >
                {busy ? "Creating demo session…" : "Create demo session & open chat"}
              </button>

              <details className="auth-dev-note">
                <summary>Developer / Evaluator note</summary>
                <p>
                  Creates an isolated sandbox user with a Bearer token via{" "}
                  <code>POST /api/eval/token</code> using your chosen city centre
                  for ETA calculations.
                </p>
              </details>
            </form>
          )}

          {tab === "login" && (
            <form
              id="auth-panel-login"
              role="tabpanel"
              aria-labelledby="auth-tab-login"
              className="auth-form"
              onSubmit={handleLoginSubmit}
            >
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
                className="btn btn-primary btn-block btn-lg"
                disabled={busy}
              >
                {busy ? "Signing in…" : "Sign in"}
              </button>
            </form>
          )}

          {tab === "register" && (
            <form
              id="auth-panel-register"
              role="tabpanel"
              aria-labelledby="auth-tab-register"
              className="auth-form"
              onSubmit={handleRegisterSubmit}
            >
              <fieldset className="form-section">
                <legend className="form-section-legend">Account</legend>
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
                    <label htmlFor="reg-password">Password (min 6)</label>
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
              </fieldset>

              <fieldset className="form-section">
                <legend className="form-section-legend">Delivery</legend>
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
                    <label htmlFor="reg-budget">Default budget (₹)</label>
                    <input
                      id="reg-budget"
                      type="number"
                      min={1}
                      step={10}
                      className="field-input"
                      placeholder="Optional"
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
                    placeholder="Flat, street, landmark"
                    value={address}
                    onChange={(e) => setAddress(e.target.value)}
                  />
                </div>
              </fieldset>

              <fieldset className="form-section">
                <legend className="form-section-legend">Safety preferences</legend>
                <div className="diet-grid" role="group" aria-label="Diet preference">
                  {DIET_OPTIONS.map((opt) => (
                    <button
                      key={opt.value}
                      type="button"
                      className={`diet-pill ${diet === opt.value ? "diet-pill-active" : ""}`}
                      onClick={() => setDiet(opt.value)}
                      aria-pressed={diet === opt.value}
                    >
                      <div className="diet-pill-top">
                        <DietMark vegType={opt.value} size={12} />
                        <strong>{opt.label}</strong>
                      </div>
                      <span>{opt.hint}</span>
                    </button>
                  ))}
                </div>
                <AllergenSelector
                  selected={allergens}
                  onChange={setAllergens}
                  idPrefix="reg-allergen"
                />
              </fieldset>

              <button
                type="submit"
                className="btn btn-primary btn-block btn-lg"
                disabled={busy}
              >
                {busy ? "Creating account…" : "Create account"}
              </button>
            </form>
          )}
        </div>
      </section>
    </div>
  );
}
