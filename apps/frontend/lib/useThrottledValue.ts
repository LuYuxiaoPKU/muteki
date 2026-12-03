"use client";

import { useEffect, useRef, useState } from "react";

/**
 * Latest value sampled at most once per interval (leading edge, then trailing).
 * High-frequency state (for example a streaming run deck) stays cheap for
 * expensive consumers while the rest of the page keeps its own cadence.
 */
export function useThrottledValue<T>(value: T, intervalMs: number): T {
  const [throttled, setThrottled] = useState(value);
  const latest = useRef(value);
  const lastAt = useRef<number | null>(null);
  const timer = useRef<number | null>(null);
  latest.current = value;

  useEffect(() => {
    if (Object.is(value, throttled) || timer.current !== null) return;
    if (typeof window === "undefined") return;
    const elapsed = lastAt.current === null ? intervalMs : performance.now() - lastAt.current;
    const wait = Math.max(0, intervalMs - elapsed);
    timer.current = window.setTimeout(() => {
      timer.current = null;
      lastAt.current = performance.now();
      setThrottled(latest.current);
    }, wait);
  }, [intervalMs, throttled, value]);

  useEffect(() => () => {
    if (timer.current !== null) window.clearTimeout(timer.current);
    timer.current = null;
  }, []);

  return throttled;
}
