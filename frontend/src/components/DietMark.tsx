interface DietMarkProps {
  vegType?: string | null;
  size?: number;
}

export function getDietLabel(vegType?: string | null): string {
  if (vegType === "jain") return "Jain-friendly vegetarian";
  if (vegType === "egg") return "Contains egg";
  if (vegType === "nonveg" || vegType === "non_veg") return "Non-vegetarian";
  return "Vegetarian";
}

export default function DietMark({ vegType, size = 14 }: DietMarkProps) {
  const isNonVeg = vegType === "nonveg" || vegType === "non_veg";
  const isEgg = vegType === "egg";
  const isJain = vegType === "jain";
  const color = isNonVeg
    ? "var(--err)"
    : isEgg
      ? "var(--warn)"
      : isJain
        ? "var(--jain)"
        : "var(--ok)";
  const label = getDietLabel(vegType);

  return (
    <span className="diet-mark" role="img" aria-label={label} title={label}>
      <svg width={size} height={size} viewBox="0 0 14 14" aria-hidden="true">
        <rect
          x="1"
          y="1"
          width="12"
          height="12"
          rx="2"
          fill="#fff"
          stroke={color}
          strokeWidth="1.4"
        />
        {isNonVeg ? (
          <polygon points="7,3.5 10.5,10 3.5,10" fill={color} />
        ) : isJain ? (
          <polygon points="7,3.2 10.6,7 7,10.8 3.4,7" fill={color} />
        ) : (
          <circle cx="7" cy="7" r="3" fill={color} />
        )}
      </svg>
    </span>
  );
}

export function SpiceMeter({ level }: { level: number }) {
  const clamped = Math.max(0, Math.min(5, Math.round(level)));
  const label =
    clamped === 0 ? "Mild / not spicy" : `Spice level ${clamped} out of 5`;

  return (
    <span className="spice-meter" role="img" aria-label={label} title={label}>
      {[1, 2, 3, 4, 5].map((n) => (
        <span
          key={n}
          className={`spice-pip ${n <= clamped ? (clamped >= 4 ? "spice-hot" : "spice-on") : ""}`}
        />
      ))}
    </span>
  );
}
