import { useEffect, useId, useRef, useState, type KeyboardEvent } from "react";
import { useScenarios } from "@/entities/scenario";
import { useSession } from "@/entities/session";
import { formatNightRange } from "@/shared/lib/format";
import styles from "./night-select.module.css";

/** The selected night; picks the first scenario night when none is chosen yet. */
export function useActiveNight(): string | null {
  const { data } = useScenarios();
  const night = useSession((s) => s.night);
  const setNight = useSession((s) => s.setNight);
  const first = data?.nights[0]?.night;

  useEffect(() => {
    if (!night && first) setNight(first);
  }, [night, first, setNight]);

  return night ?? first ?? null;
}

function Chevron({ open }: { open: boolean }) {
  return (
    <svg
      className={open ? `${styles.chevron} ${styles.chevronOpen}` : styles.chevron}
      width="12"
      height="12"
      viewBox="0 0 12 12"
      aria-hidden="true"
    >
      <path d="M2.5 4.5 6 8l3.5-3.5" fill="none" stroke="currentColor" strokeWidth="1.6" />
    </svg>
  );
}

function Check() {
  return (
    <svg width="14" height="14" viewBox="0 0 14 14" aria-hidden="true">
      <path d="M2.5 7.5 5.5 10.5 11.5 3.5" fill="none" stroke="currentColor" strokeWidth="1.8" />
    </svg>
  );
}

/**
 * Night picker: a button that opens a list of the demo nights, each with its dates and
 * what happened. A listbox in the ARIA sense: arrows, Home/End, Enter/Space to pick,
 * Escape or Tab to close.
 */
export function NightSelect() {
  const { data, isError } = useScenarios();
  const night = useActiveNight();
  const setNight = useSession((s) => s.setNight);
  const nights = data?.nights ?? [];

  const [open, setOpen] = useState(false);
  const [active, setActive] = useState(0);
  const rootRef = useRef<HTMLDivElement>(null);
  const buttonRef = useRef<HTMLButtonElement>(null);
  const listRef = useRef<HTMLUListElement>(null);
  const id = useId();

  const selectedIndex = Math.max(
    0,
    nights.findIndex((n) => n.night === night),
  );
  const selected = nights.find((n) => n.night === night);

  // Close on a click or tap outside.
  useEffect(() => {
    if (!open) return;
    const onDown = (e: PointerEvent) => {
      if (!rootRef.current?.contains(e.target as Node)) setOpen(false);
    };
    document.addEventListener("pointerdown", onDown);
    return () => document.removeEventListener("pointerdown", onDown);
  }, [open]);

  // Focus the list when it opens, and keep the active option in view.
  useEffect(() => {
    if (open) listRef.current?.focus();
  }, [open]);
  useEffect(() => {
    if (!open) return;
    listRef.current?.querySelector(`[data-index="${active}"]`)?.scrollIntoView({ block: "nearest" });
  }, [open, active]);

  const openList = () => {
    if (nights.length === 0) return;
    setActive(selectedIndex);
    setOpen(true);
  };

  const close = (refocus = true) => {
    setOpen(false);
    if (refocus) buttonRef.current?.focus();
  };

  const pick = (index: number) => {
    const n = nights[index];
    if (n) setNight(n.night);
    close();
  };

  const onButtonKey = (e: KeyboardEvent<HTMLButtonElement>) => {
    if (e.key === "ArrowDown" || e.key === "ArrowUp") {
      e.preventDefault();
      openList();
    }
  };

  const onListKey = (e: KeyboardEvent<HTMLUListElement>) => {
    const last = nights.length - 1;
    switch (e.key) {
      case "ArrowDown":
        e.preventDefault();
        setActive((i) => Math.min(i + 1, last));
        break;
      case "ArrowUp":
        e.preventDefault();
        setActive((i) => Math.max(i - 1, 0));
        break;
      case "Home":
        e.preventDefault();
        setActive(0);
        break;
      case "End":
        e.preventDefault();
        setActive(last);
        break;
      case "Enter":
      case " ":
        e.preventDefault();
        pick(active);
        break;
      case "Escape":
        e.preventDefault();
        close();
        break;
      case "Tab":
        close(false);
        break;
    }
  };

  const buttonText = selected
    ? formatNightRange(selected.night)
    : isError
      ? "Couldn’t load nights"
      : "Loading…";

  return (
    <div ref={rootRef} className={styles.root}>
      <span id={`${id}-label`} className={styles.label}>
        Night
      </span>
      <button
        ref={buttonRef}
        type="button"
        className={styles.trigger}
        aria-haspopup="listbox"
        aria-expanded={open}
        aria-labelledby={`${id}-label ${id}-value`}
        disabled={nights.length === 0}
        title={selected?.label}
        onClick={() => (open ? close() : openList())}
        onKeyDown={onButtonKey}
      >
        <span id={`${id}-value`} className={styles.value}>
          {buttonText}
        </span>
        <Chevron open={open} />
      </button>

      {open && (
        <ul
          ref={listRef}
          className={styles.list}
          role="listbox"
          tabIndex={-1}
          aria-labelledby={`${id}-label`}
          aria-activedescendant={`${id}-opt-${active}`}
          onKeyDown={onListKey}
        >
          {nights.map((n, i) => {
            const isSelected = n.night === night;
            const cls = [styles.option, i === active ? styles.optionActive : "", isSelected ? styles.optionSelected : ""]
              .filter(Boolean)
              .join(" ");
            return (
              <li
                key={n.night}
                id={`${id}-opt-${i}`}
                data-index={i}
                role="option"
                aria-selected={isSelected}
                className={cls}
                onPointerEnter={() => setActive(i)}
                onClick={() => pick(i)}
              >
                <span className={styles.optionText}>
                  <span className={styles.optionDate}>{formatNightRange(n.night)}</span>
                  <span className={styles.optionLabel}>{n.label}</span>
                </span>
                <span className={styles.optionCheck}>{isSelected && <Check />}</span>
              </li>
            );
          })}
        </ul>
      )}
    </div>
  );
}
