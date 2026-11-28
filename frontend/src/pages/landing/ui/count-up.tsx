import { useEffect, useRef } from "react";

const easeOutCubic = (t: number) => 1 - (1 - t) ** 3;

/**
 * A number that counts up from 0 each time it comes into view (it resets to 0 once fully
 * out of view). It writes the text node directly, so counting never re-renders React.
 */
export function CountUp({ value, duration = 1400, delay = 0 }: { value: number; duration?: number; delay?: number }) {
  const ref = useRef<HTMLSpanElement>(null);

  useEffect(() => {
    const el = ref.current;
    if (!el) return;
    if (window.matchMedia("(prefers-reduced-motion: reduce)").matches) return;
    el.textContent = "0";
    let frame = 0;
    let timer = 0;
    const run = () => {
      const start = performance.now();
      const tick = (now: number) => {
        const t = Math.min(1, (now - start) / duration);
        el.textContent = String(Math.round(value * easeOutCubic(t)));
        if (t < 1) frame = requestAnimationFrame(tick);
      };
      frame = requestAnimationFrame(tick);
    };
    let counting = false;
    const io = new IntersectionObserver(
      ([entry]) => {
        if (!entry) return;
        if (entry.intersectionRatio >= 0.6 && !counting) {
          counting = true;
          timer = window.setTimeout(run, delay);
        } else if (!entry.isIntersecting && counting) {
          counting = false;
          window.clearTimeout(timer);
          cancelAnimationFrame(frame);
          el.textContent = "0";
        }
      },
      { threshold: [0, 0.6] },
    );
    io.observe(el);
    return () => {
      io.disconnect();
      window.clearTimeout(timer);
      cancelAnimationFrame(frame);
      el.textContent = String(value);
    };
  }, [value, duration, delay]);

  return (
    <span aria-label={String(value)}>
      <span ref={ref} aria-hidden="true">
        {value}
      </span>
    </span>
  );
}
