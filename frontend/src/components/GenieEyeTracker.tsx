import { useEffect, useRef, useState } from "react";

interface GenieEyeTrackerProps {
  /** Pixel width of the character pill */
  size?: number;
  /** Subtle focused/thinking expression while Genie is streaming */
  thinking?: boolean;
  /** Visual surface variant matching Twiggy Genie's palette */
  variant?: "espresso" | "terracotta";
  className?: string;
}

/**
 * Interactive cursor-following eye-tracker companion for Twiggy Genie.
 * Inspired by bencho.dev/blocks/eye-tracker (MIT). Zero extra dependencies,
 * respects prefers-reduced-motion, and softly blinks at natural intervals.
 */
export default function GenieEyeTracker({
  size = 64,
  thinking = false,
  variant = "espresso",
  className = "",
}: GenieEyeTrackerProps) {
  const rootRef = useRef<HTMLDivElement | null>(null);
  const [offset, setOffset] = useState({ x: 0, y: 0 });
  const [blink, setBlink] = useState(false);

  // Respect prefers-reduced-motion
  const reducedMotionRef = useRef(false);
  useEffect(() => {
    if (typeof window === "undefined" || !window.matchMedia) return;
    const mq = window.matchMedia("(prefers-reduced-motion: reduce)");
    reducedMotionRef.current = mq.matches;
    const onChange = (e: MediaQueryListEvent) => {
      reducedMotionRef.current = e.matches;
      if (e.matches) setOffset({ x: 0, y: 0 });
    };
    mq.addEventListener?.("change", onChange);
    return () => mq.removeEventListener?.("change", onChange);
  }, []);

  // Track pointer smoothly relative to character center
  useEffect(() => {
    let rafId: number | null = null;
    let targetX = 0;
    let targetY = 0;

    function handleMove(e: PointerEvent) {
      if (reducedMotionRef.current || !rootRef.current) return;
      const rect = rootRef.current.getBoundingClientRect();
      const cx = rect.left + rect.width / 2;
      const cy = rect.top + rect.height / 2;
      const dx = e.clientX - cx;
      const dy = e.clientY - cy;
      const dist = Math.hypot(dx, dy) || 1;
      const maxOffset = Math.min(1, dist / 220);
      targetX = (dx / dist) * maxOffset;
      targetY = (dy / dist) * maxOffset;

      if (rafId === null) {
        rafId = window.requestAnimationFrame(() => {
          setOffset({ x: targetX, y: targetY });
          rafId = null;
        });
      }
    }

    function handleLeave() {
      if (rafId !== null) {
        window.cancelAnimationFrame(rafId);
        rafId = null;
      }
      setOffset({ x: 0, y: 0 });
    }

    window.addEventListener("pointermove", handleMove, { passive: true });
    document.addEventListener("mouseleave", handleLeave);
    return () => {
      window.removeEventListener("pointermove", handleMove);
      document.removeEventListener("mouseleave", handleLeave);
      if (rafId !== null) window.cancelAnimationFrame(rafId);
    };
  }, []);

  // Occasional natural blink
  useEffect(() => {
    let timer: number;
    function scheduleBlink() {
      const delay = 2600 + Math.random() * 3400;
      timer = window.setTimeout(() => {
        if (!reducedMotionRef.current) {
          setBlink(true);
          window.setTimeout(() => setBlink(false), 130);
        }
        scheduleBlink();
      }, delay);
    }
    scheduleBlink();
    return () => window.clearTimeout(timer);
  }, []);

  const height = Math.round(size * 0.72);
  const eyeRx = size * 0.085;
  const eyeRy = blink ? size * 0.015 : thinking ? size * 0.075 : size * 0.115;
  const maxShiftX = size * 0.11;
  const maxShiftY = size * 0.075;
  const shiftX = thinking ? Math.sin(Date.now() / 400) * 0.1 : offset.x * maxShiftX;
  const shiftY = thinking ? -size * 0.02 : offset.y * maxShiftY;

  const bg = variant === "terracotta" ? "#d94f1c" : "#1a1614";
  const highlight = variant === "terracotta" ? "#f47b4a" : "#38302b";

  return (
    <div
      ref={rootRef}
      className={`genie-eye-tracker ${thinking ? "is-thinking" : ""} ${className}`}
      style={{ width: size, height }}
      aria-hidden="true"
    >
      <svg
        width={size}
        height={height}
        viewBox={`0 0 ${size} ${height}`}
        fill="none"
      >
        <defs>
          <radialGradient id={`genie-eye-bg-${variant}-${size}`} cx="35%" cy="22%" r="85%">
            <stop offset="0%" stopColor={highlight} />
            <stop offset="100%" stopColor={bg} />
          </radialGradient>
        </defs>
        <rect
          x="0.5"
          y="0.5"
          width={size - 1}
          height={height - 1}
          rx={height * 0.44}
          fill={`url(#genie-eye-bg-${variant}-${size})`}
        />
        <g
          className="genie-eyes-group"
          style={{
            transform: `translate(${shiftX.toFixed(2)}px, ${shiftY.toFixed(2)}px)`,
          }}
        >
          <ellipse
            cx={size * 0.37}
            cy={height * 0.5}
            rx={eyeRx}
            ry={eyeRy}
            fill="#f8f5f0"
          />
          <ellipse
            cx={size * 0.63}
            cy={height * 0.5}
            rx={eyeRx}
            ry={eyeRy}
            fill="#f8f5f0"
          />
        </g>
      </svg>
    </div>
  );
}
