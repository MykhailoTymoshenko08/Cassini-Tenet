import { useCallback, useEffect, useRef } from "react";

/** Wheel distance (px) to collect before the page moves on to the next screen. */
const STEP_THRESHOLD = 160;
/** How far the page follows the wheel before it commits, as a hint that it is moving. */
const PULL_MAX = 70;
const PULL_RATIO = 0.35;
/** No wheel input for this long = the gesture is over. */
const IDLE_MS = 180;
const STEP_DURATION = 900;
const SETTLE_DURATION = 380;

const easeInOutCubic = (t: number) => (t < 0.5 ? 4 * t * t * t : 1 - (-2 * t + 2) ** 3 / 2);
const easeOutCubic = (t: number) => 1 - (1 - t) ** 3;

function prefersReducedMotion(): boolean {
  return window.matchMedia("(prefers-reduced-motion: reduce)").matches;
}

/** Wheel delta in pixels, whatever unit the browser reports. */
function wheelPixels(e: WheelEvent): number {
  if (e.deltaMode === WheelEvent.DOM_DELTA_LINE) return e.deltaY * 16;
  if (e.deltaMode === WheelEvent.DOM_DELTA_PAGE) return e.deltaY * window.innerHeight;
  return e.deltaY;
}

function isTyping(target: EventTarget | null): boolean {
  return target instanceof HTMLElement && (target.isContentEditable || /^(INPUT|TEXTAREA|SELECT)$/.test(target.tagName));
}

type Layout = { tops: number[]; heights: number[]; viewport: number; pad: number };

/**
 * Full-screen sections inside one scroll container, moved by the wheel one at a time.
 *
 * - Wheel input is collected; the page follows it a little ("pull"), and once enough
 *   has been scrolled it glides to the next or previous screen. A short flick springs back.
 * - A screen taller than the window scrolls normally until its edge. Touch keeps native scrolling.
 * - The current screen gets `data-active`, its dot `aria-current`. A screen coming into view
 *   gets `data-visible` (its entrance animations play); once it is completely out of view the
 *   attribute is removed again, so they play again on every visit, from below or from above,
 *   and the reset is never seen. All of it is set on the DOM directly, so scrolling never
 *   re-renders React.
 * - Section positions are measured once and again only when something resizes,
 *   never on every wheel event.
 *
 * Mark the dots with `data-dot="<section id>"`.
 */
export function useSectionScroll(ids: readonly string[]) {
  const scrollerRef = useRef<HTMLDivElement>(null);
  const key = ids.join("|");

  const layout = useRef<Layout | null>(null);
  const anim = useRef<{ frame: number; resolve: () => void } | null>(null);
  const animating = useRef(false);

  const sections = useCallback((): HTMLElement[] => {
    const root = scrollerRef.current;
    if (!root) return [];
    return ids
      .map((id) => root.querySelector<HTMLElement>(`#${CSS.escape(id)}`))
      .filter((el): el is HTMLElement => el !== null);
    // `key` stands for the ids' contents.
  }, [key]);

  const measure = useCallback((): Layout => {
    if (layout.current) return layout.current;
    const root = scrollerRef.current;
    const list = sections();
    const pad = root ? parseFloat(getComputedStyle(root).scrollPaddingTop) || 0 : 0;
    const viewport = root?.clientHeight ?? 0;
    const max = root ? root.scrollHeight - viewport : 0;
    layout.current = {
      tops: list.map((el) => Math.max(0, Math.min(el.offsetTop - pad, max))),
      heights: list.map((el) => el.offsetHeight),
      viewport,
      pad,
    };
    return layout.current;
  }, [sections]);

  /** Index of the screen covering the middle of the viewport (robust to the small "pull"). */
  const indexAt = useCallback(
    (scrollTop: number) => {
      const { tops, viewport } = measure();
      let index = 0;
      for (let i = 0; i < tops.length; i += 1) if ((tops[i] ?? 0) <= scrollTop + viewport / 2) index = i;
      return index;
    },
    [measure],
  );

  /** True when screen `i` is taller than the window and has room to scroll inside. */
  const isTall = useCallback(
    (i: number) => {
      const L = measure();
      return (L.heights[i] ?? 0) + L.pad - L.viewport > 2;
    },
    [measure],
  );

  const animateTo = useCallback((to: number, duration: number, ease = easeInOutCubic) => {
    const root = scrollerRef.current;
    if (!root) return Promise.resolve();
    if (anim.current) {
      cancelAnimationFrame(anim.current.frame);
      anim.current.resolve();
      anim.current = null;
    }
    const from = root.scrollTop;
    if (prefersReducedMotion() || duration <= 0 || Math.abs(to - from) < 1) {
      root.scrollTop = to;
      return Promise.resolve();
    }
    return new Promise<void>((resolve) => {
      const start = performance.now();
      const tick = (now: number) => {
        const t = Math.min(1, (now - start) / duration);
        root.scrollTop = from + (to - from) * ease(t);
        if (t < 1) anim.current = { frame: requestAnimationFrame(tick), resolve };
        else {
          anim.current = null;
          resolve();
        }
      };
      anim.current = { frame: requestAnimationFrame(tick), resolve };
    });
  }, []);

  const goToIndex = useCallback(
    async (index: number, duration = STEP_DURATION) => {
      const { tops } = measure();
      const target = tops[Math.max(0, Math.min(index, tops.length - 1))];
      if (target === undefined) return;
      animating.current = true;
      await animateTo(target, duration);
      animating.current = false;
    },
    [animateTo, measure],
  );

  const scrollTo = useCallback(
    (id: string) => {
      const index = ids.indexOf(id);
      const root = scrollerRef.current;
      if (index < 0 || !root) return;
      const distance = Math.abs(index - indexAt(root.scrollTop));
      void goToIndex(index, STEP_DURATION + Math.min(Math.max(distance - 1, 0), 4) * 120);
    },
    // `key` stands for the ids' contents.
    [key, goToIndex, indexAt],
  );

  // Re-measure when the window or any screen changes size.
  useEffect(() => {
    const root = scrollerRef.current;
    if (!root) return;
    const ro = new ResizeObserver(() => {
      layout.current = null;
    });
    ro.observe(root);
    for (const s of sections()) ro.observe(s);
    return () => ro.disconnect();
  }, [sections]);

  // Current screen (dot + data-active) and the entrance on every visit (data-visible).
  useEffect(() => {
    const root = scrollerRef.current;
    if (!root) return;
    const list = sections();
    const dots = new Map<string, Element>();
    for (const d of Array.from(root.querySelectorAll("[data-dot]"))) dots.set(d.getAttribute("data-dot") ?? "", d);

    let current: Element | null = null;
    const setCurrent = (el: Element) => {
      if (el === current) return;
      if (current) {
        current.removeAttribute("data-active");
        dots.get(current.id)?.removeAttribute("aria-current");
      }
      current = el;
      el.setAttribute("data-active", "true");
      dots.get(el.id)?.setAttribute("aria-current", "true");
    };
    if (list[0]) setCurrent(list[0]);

    const middle = new IntersectionObserver(
      (entries) => {
        for (const e of entries) if (e.isIntersecting) setCurrent(e.target);
      },
      { root, rootMargin: "-50% 0px -50% 0px", threshold: 0 },
    );
    const reveal = new IntersectionObserver(
      (entries) => {
        for (const e of entries) {
          if (e.intersectionRatio >= 0.15) e.target.setAttribute("data-visible", "true");
          // Fully out of view: reset, so the entrance plays again next time.
          else if (!e.isIntersecting) e.target.removeAttribute("data-visible");
        }
      },
      { root, threshold: [0, 0.15] },
    );
    for (const s of list) {
      middle.observe(s);
      reveal.observe(s);
    }
    return () => {
      middle.disconnect();
      reveal.disconnect();
    };
  }, [sections]);

  // Wheel and keyboard.
  useEffect(() => {
    const root = scrollerRef.current;
    if (!root) return;

    let acc = 0;
    /** Scroll position and screen at the start of the gesture. */
    let base: number | null = null;
    let startIndex = 0;
    let idle: number | undefined;
    /** After a move, ignore the rest of the gesture (trackpad momentum) until the wheel goes quiet. */
    let swallow = false;
    /** Pull offset for the next frame; wheel events can fire faster than the screen refreshes. */
    let pending: number | null = null;
    let pullFrame = 0;

    const flushPull = () => {
      pullFrame = 0;
      if (pending !== null && !anim.current && !animating.current) root.scrollTop = pending;
      pending = null;
    };

    const endGesture = () => {
      idle = undefined;
      if (swallow) {
        swallow = false;
        return;
      }
      // Not far enough: spring back to the screen we started on.
      if (base !== null && !animating.current) void animateTo(base, SETTLE_DURATION, easeOutCubic);
      acc = 0;
      base = null;
    };

    const onWheel = (e: WheelEvent) => {
      if (e.ctrlKey) return; // pinch zoom
      const delta = wheelPixels(e);
      if (delta === 0) return;

      const L = measure();
      // A screen taller than the window scrolls normally until its edge.
      if (!animating.current && base === null) {
        const i = indexAt(root.scrollTop);
        if (isTall(i)) {
          const top = L.tops[i] ?? 0;
          const bottom = top + (L.heights[i] ?? 0) + L.pad - L.viewport;
          const st = root.scrollTop;
          if ((delta > 0 && st < bottom - 2) || (delta < 0 && st > top + 2)) return;
        }
      }

      e.preventDefault();
      window.clearTimeout(idle);
      idle = window.setTimeout(endGesture, IDLE_MS);
      if (swallow || animating.current) return;

      if (base === null) {
        startIndex = indexAt(root.scrollTop);
        // Pull from the screen's resting position, even if a spring-back is still running.
        base = isTall(startIndex) ? root.scrollTop : (L.tops[startIndex] ?? root.scrollTop);
      }
      // Reversing direction starts over instead of cancelling out.
      if (acc !== 0 && Math.sign(delta) !== Math.sign(acc)) acc = 0;
      acc += delta;

      const next = startIndex + Math.sign(acc);
      const atEdge = next < 0 || next >= L.tops.length;
      if (!atEdge && Math.abs(acc) >= STEP_THRESHOLD) {
        acc = 0;
        base = null;
        pending = null;
        swallow = true;
        void goToIndex(next);
        return;
      }
      if (anim.current) return; // let a spring-back finish
      pending = base + Math.sign(acc) * Math.min(Math.abs(acc) * PULL_RATIO, atEdge ? PULL_MAX / 3 : PULL_MAX);
      if (!pullFrame) pullFrame = requestAnimationFrame(flushPull);
    };

    const onKey = (e: KeyboardEvent) => {
      if (e.defaultPrevented || e.altKey || e.ctrlKey || e.metaKey || isTyping(e.target)) return;
      const index = indexAt(root.scrollTop);
      const last = measure().tops.length - 1;
      let to: number | null = null;
      if (e.key === "PageDown" || e.key === "ArrowDown" || (e.key === " " && !e.shiftKey)) to = index + 1;
      else if (e.key === "PageUp" || e.key === "ArrowUp" || (e.key === " " && e.shiftKey)) to = index - 1;
      else if (e.key === "Home") to = 0;
      else if (e.key === "End") to = last;
      if (to === null) return;
      e.preventDefault();
      if (!animating.current) void goToIndex(to);
    };

    root.addEventListener("wheel", onWheel, { passive: false });
    window.addEventListener("keydown", onKey);
    return () => {
      window.clearTimeout(idle);
      cancelAnimationFrame(pullFrame);
      root.removeEventListener("wheel", onWheel);
      window.removeEventListener("keydown", onKey);
      if (anim.current) cancelAnimationFrame(anim.current.frame);
    };
  }, [animateTo, goToIndex, indexAt, isTall, measure]);

  return { scrollerRef, scrollTo };
}
