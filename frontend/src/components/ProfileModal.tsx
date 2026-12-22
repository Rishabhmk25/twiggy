import { useEffect, useRef, useState, type FormEvent } from "react";
import { updateProfile } from "../api";
import { DIET_OPTIONS, SUPPORTED_CITIES, type Profile } from "../types";
import AllergenSelector from "./AllergenSelector";

interface ProfileModalProps {
  profile: Profile;
  hasActivePreview?: boolean;
  onClose: () => void;
  onSaved: (updated: Profile) => void;
}

export default function ProfileModal({
  profile,
  hasActivePreview = false,
  onClose,
  onSaved,
}: ProfileModalProps) {
  const modalRef = useRef<HTMLDivElement | null>(null);
  const previousFocusRef = useRef<HTMLElement | null>(null);
  const [city, setCity] = useState(profile.city);
  const [diet, setDiet] = useState(profile.diet);
  const [allergens, setAllergens] = useState<string[]>(profile.allergens);
  const [address, setAddress] = useState(profile.address ?? "");
  const [budget, setBudget] = useState(
    profile.default_budget != null ? String(profile.default_budget) : "",
  );
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    previousFocusRef.current = document.activeElement as HTMLElement | null;
    const container = modalRef.current;
    const firstFocusable = container?.querySelector<HTMLElement>(
      'button:not([disabled]), input:not([disabled]), select:not([disabled]), textarea:not([disabled]), [tabindex]:not([tabindex="-1"])',
    );
    firstFocusable?.focus();

    function handleKeyDown(e: KeyboardEvent) {
      if (e.key === "Escape") {
        e.preventDefault();
        onClose();
        return;
      }
      if (e.key !== "Tab" || !modalRef.current) return;
      const focusables = Array.from(
        modalRef.current.querySelectorAll<HTMLElement>(
          'button:not([disabled]), input:not([disabled]), select:not([disabled]), textarea:not([disabled]), a[href], [tabindex]:not([tabindex="-1"])',
        ),
      );
      if (focusables.length === 0) return;
      const first = focusables[0];
      const last = focusables[focusables.length - 1];
      if (e.shiftKey && document.activeElement === first) {
        e.preventDefault();
        last.focus();
      } else if (!e.shiftKey && document.activeElement === last) {
        e.preventDefault();
        first.focus();
      }
    }

    document.addEventListener("keydown", handleKeyDown);
    return () => {
      document.removeEventListener("keydown", handleKeyDown);
      previousFocusRef.current?.focus();
    };
  }, [onClose]);

  async function handleSubmit(e: FormEvent) {
    e.preventDefault();
    setBusy(true);
    setError(null);

    const parsedBudget =
      budget.trim() === "" ? null : Math.round(Number(budget.trim()));
    if (parsedBudget !== null && (!Number.isFinite(parsedBudget) || parsedBudget <= 0)) {
      setError("Default budget must be a positive number.");
      setBusy(false);
      return;
    }

    try {
      const updated = await updateProfile({
        city,
        diet,
        allergens,
        address: address.trim() || null,
        default_budget: parsedBudget,
      });
      onSaved(updated);
      onClose();
    } catch (err) {
      setError(err instanceof Error ? err.message : "Failed to save profile.");
    } finally {
      setBusy(false);
    }
  }

  return (
    <div
      className="modal-backdrop"
      role="dialog"
      aria-modal="true"
      aria-labelledby="profile-modal-title"
      onClick={(e) => {
        if (e.target === e.currentTarget) onClose();
      }}
    >
      <div className="modal-card" ref={modalRef}>
        <div className="modal-header">
          <div>
            <h2 id="profile-modal-title">Edit Preferences</h2>
            <p className="modal-subtitle">
              Changes apply immediately to search safety filters &amp; Genie chat.
            </p>
          </div>
          <button
            type="button"
            className="btn-icon"
            onClick={onClose}
            aria-label="Close profile editor"
          >
            ✕
          </button>
        </div>

        {hasActivePreview && (
          <div className="alert alert-info" role="note">
            Saving preference changes clears your active order preview so you can
            review a freshly validated total.
          </div>
        )}

        {error && (
          <div className="alert alert-error" role="alert">
            {error}
          </div>
        )}

        <form className="modal-form" onSubmit={handleSubmit}>
          <div className="field-row">
            <div className="field">
              <label htmlFor="prof-city">City</label>
              <select
                id="prof-city"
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
              <label htmlFor="prof-budget">Default budget (₹)</label>
              <input
                id="prof-budget"
                type="number"
                min={1}
                step={10}
                className="field-input"
                placeholder="No limit"
                value={budget}
                onChange={(e) => setBudget(e.target.value)}
              />
            </div>
          </div>

          <div className="field">
            <label htmlFor="prof-address">Delivery address</label>
            <input
              id="prof-address"
              type="text"
              className="field-input"
              placeholder="Flat, street, area, landmark"
              value={address}
              onChange={(e) => setAddress(e.target.value)}
            />
          </div>

          <div className="field">
            <span className="field-label">Diet preference</span>
            <div className="diet-grid">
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
              idPrefix="prof-allergen"
            />
          </div>

          <div className="modal-actions">
            <button
              type="button"
              className="btn btn-secondary"
              onClick={onClose}
              disabled={busy}
            >
              Cancel
            </button>
            <button type="submit" className="btn btn-primary" disabled={busy}>
              {busy ? "Saving…" : "Save Preferences"}
            </button>
          </div>
        </form>
      </div>
    </div>
  );
}
