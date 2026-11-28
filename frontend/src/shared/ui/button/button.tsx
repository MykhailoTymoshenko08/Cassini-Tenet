import type { ButtonHTMLAttributes } from "react";
import styles from "./button.module.css";

export type ButtonVariant = "primary" | "friendly" | "hostile" | "ghost";

type ButtonProps = ButtonHTMLAttributes<HTMLButtonElement> & {
  variant?: ButtonVariant;
  /** Hug the content instead of filling the row. */
  compact?: boolean;
};

export function Button({ variant = "primary", compact = false, className, type = "button", ...rest }: ButtonProps) {
  const cls = [styles.button, styles[variant], compact ? styles.compact : "", className ?? ""].join(" ");
  return <button type={type} className={cls} {...rest} />;
}

/** The same look for links that act as buttons. */
export function buttonClass(variant: ButtonVariant = "primary", compact = false): string {
  return [styles.button, styles[variant], compact ? styles.compact : ""].join(" ");
}
