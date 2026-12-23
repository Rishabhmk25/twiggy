import { useCallback, useEffect, useRef, useState } from "react";

interface HoldToConfirmButtonProps {
  label: string;
  holdingLabel?: string;
  durationMs?: number;
  disabled?: boolean;
  className?: string;
  onConfirm: () => void;
}

export default function HoldToConfirmButton({
  label,
  holdingLabel = "Keep holding…",
  durationMs = 1500,
  disabled = false,
  className = "btn btn-primary btn-block",
  onConfirm,
}: HoldToConfirmButtonProps) {
  const [holding, setHolding] = useState(false);
  const [progress, setProgress] = useState(0);
  const rafRef = useRef<number | null>(null);
  const startRef = useRef<number | null>(null);
  const confirmedRef = useRef(false);

  const cancel = useCallback(() => {
    if (rafRef.current !== null) {
      window.cancelAnimationFrame(rafRef.current);
      rafRef.current = null;
    }
    startRef.current = null;
    setHolding(false);
    setProgress(0);
  }, []);

  useEffect(() => {
    return () => {
      if (rafRef.current !== null) {
        window.cancelAnimationFrame(rafRef.current);
      }
    };
  }, []);

  useEffect(() => {
    if (disabled && holding) {
      cancel();
    }
  }, [disabled, holding, cancel]);

  const startHold = useCallback(() => {
    if (disabled || startRef.current !== null) return;
    confirmedRef.current = false;
    startRef.current = performance.now();
    setHolding(true);

    const tick = (now: number) => {
      if (startRef.current === null) return;
      const elapsed = now - startRef.current;
      const pct = Math.min(1, elapsed / durationMs);
      setProgress(pct);
      if (pct >= 1) {
        rafRef.current = null;
        startRef.current = null;
        setHolding(false);
        setProgress(0);
        if (!confirmedRef.current) {
          confirmedRef.current = true;
          onConfirm();
        }
        return;
      }
      rafRef.current = window.requestAnimationFrame(tick);
    };

    rafRef.current = window.requestAnimationFrame(tick);
  }, [disabled, durationMs, onConfirm]);

  return (
    <button
      type="button"
      className={`hold-confirm-btn ${className} ${holding ? "is-holding" : ""}`}
      disabled={disabled}
      aria-label={`${label}. Press and hold for ${(durationMs / 1000).toFixed(1)} seconds to confirm.`}
      onPointerDown={(e) => {
        if (e.button !== 0 && e.pointerType === "mouse") return;
        startHold();
      }}
      onPointerUp={cancel}
      onPointerLeave={cancel}
      onPointerCancel={cancel}
      onKeyDown={(e) => {
        if (e.repeat) return;
        if (e.key === " " || e.key === "Enter") {
          e.preventDefault();
          startHold();
        }
      }}
      onKeyUp={(e) => {
        if (e.key === " " || e.key === "Enter") {
          e.preventDefault();
          cancel();
        }
      }}
      onBlur={cancel}
    >
      <span
        className="hold-confirm-fill"
        style={{ transform: `scaleX(${progress})` }}
        aria-hidden="true"
      />
      <span className="hold-confirm-label">{holding ? holdingLabel : label}</span>
    </button>
  );
}
