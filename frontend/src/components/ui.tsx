/**
 * Design-system primitives. Deliberately few: a card, a button, a badge, a
 * notice and a labelled field cover every screen. Status is always written in
 * words as well as colour.
 */
import type { ButtonHTMLAttributes, InputHTMLAttributes, ReactNode } from "react";
import { useId } from "react";

type Tone = "ok" | "warn" | "stop" | "info";

export function Card({ children, as: Tag = "section", ...rest }: { children: ReactNode; as?: "section" | "article" | "div"; "aria-label"?: string; "aria-labelledby"?: string }) {
  return (
    <Tag className="card" {...rest}>
      {children}
    </Tag>
  );
}

export function Button({
  variant = "primary",
  className = "",
  ...rest
}: ButtonHTMLAttributes<HTMLButtonElement> & { variant?: "primary" | "secondary" | "link" }) {
  const variantClass = variant === "primary" ? "" : ` btn-${variant}`;
  return <button type="button" className={`btn${variantClass} ${className}`.trim()} {...rest} />;
}

export function Badge({ tone, children }: { tone: Tone; children: ReactNode }) {
  return <span className={`badge badge-${tone}`}>{children}</span>;
}

export function Notice({ tone, children, role }: { tone: Tone; children: ReactNode; role?: "alert" | "status" }) {
  return (
    <div className={`notice notice-${tone}`} role={role}>
      {children}
    </div>
  );
}

export function Field({
  label,
  hint,
  ...input
}: InputHTMLAttributes<HTMLInputElement> & { label: string; hint?: string }) {
  const id = useId();
  const hintId = `${id}-hint`;
  return (
    <div className="field">
      <label htmlFor={id}>{label}</label>
      <input id={id} className="input" aria-describedby={hint ? hintId : undefined} {...input} />
      {hint ? (
        <span id={hintId} className="hint">
          {hint}
        </span>
      ) : null}
    </div>
  );
}

export function Spinner({ label }: { label: string }) {
  return (
    <span className="row" role="status">
      <span className="spinner" aria-hidden="true" />
      <span>{label}</span>
    </span>
  );
}
