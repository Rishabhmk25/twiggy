import { useState, type KeyboardEvent } from "react";
import { COMMON_ALLERGENS, formatAllergenLabel } from "../types";

interface AllergenSelectorProps {
  selected: string[];
  onChange: (next: string[]) => void;
  idPrefix?: string;
}

export default function AllergenSelector({
  selected,
  onChange,
  idPrefix = "allergen",
}: AllergenSelectorProps) {
  const [custom, setCustom] = useState("");

  function toggle(item: string) {
    const norm = item.trim().toLowerCase();
    if (!norm) return;
    if (selected.includes(norm)) {
      onChange(selected.filter((a) => a !== norm));
    } else {
      onChange([...selected, norm]);
    }
  }

  function addCustom() {
    const norm = custom.trim().toLowerCase();
    if (!norm) return;
    if (!selected.includes(norm)) {
      onChange([...selected, norm]);
    }
    setCustom("");
  }

  function onKeyDown(e: KeyboardEvent<HTMLInputElement>) {
    if (e.key === "Enter") {
      e.preventDefault();
      addCustom();
    }
  }

  const customSelected = selected.filter(
    (a) => !(COMMON_ALLERGENS as readonly string[]).includes(a),
  );

  return (
    <div className="allergen-selector">
      <div className="chip-grid" role="group" aria-label="Allergens">
        {COMMON_ALLERGENS.map((allergen) => {
          const active = selected.includes(allergen);
          return (
            <button
              key={allergen}
              type="button"
              id={`${idPrefix}-${allergen}`}
              className={`chip ${active ? "chip-active chip-danger" : ""}`}
              onClick={() => toggle(allergen)}
              aria-pressed={active}
            >
              {active
                ? `No ${formatAllergenLabel(allergen)}`
                : formatAllergenLabel(allergen)}
            </button>
          );
        })}
        {customSelected.map((allergen) => (
          <button
            key={allergen}
            type="button"
            className="chip chip-active chip-danger"
            onClick={() => toggle(allergen)}
            title="Click to remove"
            aria-label={`Remove ${formatAllergenLabel(allergen)} allergen exclusion`}
          >
            No {formatAllergenLabel(allergen)} ×
          </button>
        ))}
      </div>

      <div className="custom-allergen-row">
        <input
          type="text"
          className="field-input field-input-sm"
          aria-label="Add other allergen to exclude"
          placeholder="Add other allergen (e.g. mustard)"
          value={custom}
          onChange={(e) => setCustom(e.target.value)}
          onKeyDown={onKeyDown}
        />
        <button
          type="button"
          className="btn btn-secondary btn-sm"
          onClick={addCustom}
          disabled={!custom.trim()}
        >
          Add
        </button>
      </div>
    </div>
  );
}
