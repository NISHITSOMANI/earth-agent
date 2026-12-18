/**
 * The design system's components, all custom: nothing here is a browser
 * default left unstyled, and the two interactive pickers - the dropdown menu
 * and the select - are built from buttons and ARIA roles rather than native
 * ``<select>`` popups, so they look the same everywhere and still work from
 * the keyboard and with a screen reader (WAI-ARIA Authoring Practices: menu
 * button, listbox).
 *
 * Status is always written in words as well as colour.
 */
import {
  useCallback,
  useEffect,
  useId,
  useRef,
  useState,
  type ButtonHTMLAttributes,
  type InputHTMLAttributes,
  type KeyboardEvent,
  type ReactNode,
  type RefObject,
} from "react";
import { Link, type LinkProps } from "react-router-dom";

import {
  IconAlert,
  IconCheck,
  IconCheckCircle,
  IconChevronDown,
  IconEye,
  IconEyeOff,
  IconInfo,
  IconStop,
} from "./icons";

export type Tone = "ok" | "warn" | "stop" | "info";
type Variant = "primary" | "secondary" | "ghost" | "danger" | "link";
type Size = "sm" | "md" | "lg";

function cx(...names: (string | false | null | undefined)[]): string {
  return names.filter(Boolean).join(" ");
}

// --- surfaces -----------------------------------------------------------------------

export function Card({
  children,
  as: Tag = "section",
  className,
  ...rest
}: {
  children: ReactNode;
  as?: "section" | "article" | "div";
  className?: string;
  "aria-label"?: string;
  "aria-labelledby"?: string;
}) {
  return (
    <Tag className={cx("card", className)} {...rest}>
      {children}
    </Tag>
  );
}

export function PageHeader({
  title,
  eyebrow,
  description,
  actions,
}: {
  title: ReactNode;
  eyebrow?: ReactNode;
  description?: ReactNode;
  actions?: ReactNode;
}) {
  return (
    <header className="page-header">
      <div className="page-header-text">
        {eyebrow ? <p className="eyebrow">{eyebrow}</p> : null}
        <h1>{title}</h1>
        {description ? <p className="page-description">{description}</p> : null}
      </div>
      {actions ? <div className="page-header-actions">{actions}</div> : null}
    </header>
  );
}

export function EmptyState({ icon, title, children }: { icon: ReactNode; title: string; children?: ReactNode }) {
  return (
    <div className="empty-state">
      <span className="empty-state-icon">{icon}</span>
      <h2>{title}</h2>
      {children}
    </div>
  );
}

// --- actions ---------------------------------------------------------------------------

export function Button({
  variant = "primary",
  size = "md",
  className,
  ...rest
}: ButtonHTMLAttributes<HTMLButtonElement> & { variant?: Variant; size?: Size }) {
  return <button type="button" className={cx("btn", `btn-${variant}`, `btn-${size}`, className)} {...rest} />;
}

/** A link that looks like a button: navigation, not an action. */
export function ButtonLink({
  variant = "primary",
  size = "md",
  className,
  ...rest
}: LinkProps & { variant?: Variant; size?: Size }) {
  return <Link className={cx("btn", `btn-${variant}`, `btn-${size}`, className)} {...rest} />;
}

// --- status ------------------------------------------------------------------------------

export function Badge({ tone, children }: { tone: Tone; children: ReactNode }) {
  return (
    <span className={`badge badge-${tone}`}>
      <span className="badge-dot" aria-hidden="true" />
      {children}
    </span>
  );
}

const NOTICE_ICON: Record<Tone, ReactNode> = {
  ok: <IconCheckCircle />,
  warn: <IconAlert />,
  stop: <IconStop />,
  info: <IconInfo />,
};

export function Notice({ tone, children, role }: { tone: Tone; children: ReactNode; role?: "alert" | "status" }) {
  return (
    <div className={`notice notice-${tone}`} role={role}>
      <span className="notice-icon">{NOTICE_ICON[tone]}</span>
      <div className="notice-body">{children}</div>
    </div>
  );
}

export function Spinner({ label }: { label: string }) {
  return (
    <span className="row spinner-row" role="status">
      <span className="spinner" aria-hidden="true" />
      <span>{label}</span>
    </span>
  );
}

// --- forms ----------------------------------------------------------------------------------

export function Field({
  label,
  hint,
  error,
  ...input
}: InputHTMLAttributes<HTMLInputElement> & { label: string; hint?: ReactNode; error?: string }) {
  const id = useId();
  const hintId = `${id}-hint`;
  return (
    <div className={cx("field", error && "field-invalid")}>
      <label htmlFor={id}>{label}</label>
      <input
        id={id}
        className="input"
        aria-describedby={hint ? hintId : undefined}
        aria-invalid={error ? true : undefined}
        {...input}
      />
      {hint ? (
        <span id={hintId} className="hint">
          {hint}
        </span>
      ) : null}
    </div>
  );
}

/** A password input with a show/hide toggle. */
export function PasswordField({
  label,
  hint,
  ...input
}: Omit<InputHTMLAttributes<HTMLInputElement>, "type"> & { label: string; hint?: ReactNode }) {
  const id = useId();
  const hintId = `${id}-hint`;
  const [visible, setVisible] = useState(false);
  return (
    <div className="field">
      <label htmlFor={id}>{label}</label>
      <div className="input-group">
        <input
          id={id}
          className="input"
          type={visible ? "text" : "password"}
          aria-describedby={hint ? hintId : undefined}
          {...input}
        />
        <button
          type="button"
          className="input-addon"
          aria-label={visible ? "Hide password" : "Show password"}
          aria-pressed={visible}
          onClick={() => setVisible((v) => !v)}
        >
          {visible ? <IconEyeOff size={18} /> : <IconEye size={18} />}
        </button>
      </div>
      {hint ? (
        <span id={hintId} className="hint">
          {hint}
        </span>
      ) : null}
    </div>
  );
}

// --- popovers: shared behaviour --------------------------------------------------------------

/** Close ``onClose`` on a pointer press outside ``ref``. */
function useDismiss(open: boolean, ref: RefObject<HTMLElement | null>, onClose: () => void) {
  useEffect(() => {
    if (!open) return;
    function onPointer(event: MouseEvent | TouchEvent) {
      if (ref.current && !ref.current.contains(event.target as Node)) onClose();
    }
    document.addEventListener("mousedown", onPointer);
    document.addEventListener("touchstart", onPointer);
    return () => {
      document.removeEventListener("mousedown", onPointer);
      document.removeEventListener("touchstart", onPointer);
    };
  }, [open, ref, onClose]);
}

// --- dropdown menu ----------------------------------------------------------------------------

export interface MenuItem {
  key: string;
  label: string;
  icon?: ReactNode;
  onSelect: () => void;
  tone?: "danger";
  /** Marks the item for the current page. */
  current?: boolean;
}

/**
 * A menu button (WAI-ARIA APG "menu button"): the trigger opens a list of
 * actions; arrow keys move, Enter or Space chooses, Escape closes and returns
 * focus to the trigger, Tab or a click outside closes.
 */
export function Menu({
  label,
  trigger,
  items,
  header,
  align = "end",
  className,
}: {
  /** The trigger's accessible name. */
  label: string;
  trigger: ReactNode;
  items: (MenuItem | "separator")[];
  header?: ReactNode;
  align?: "start" | "end";
  className?: string;
}) {
  const [open, setOpen] = useState(false);
  const rootRef = useRef<HTMLDivElement>(null);
  const triggerRef = useRef<HTMLButtonElement>(null);
  const itemRefs = useRef<(HTMLButtonElement | null)[]>([]);
  const menuId = useId();
  const actions = items.filter((item): item is MenuItem => item !== "separator");
  const close = useCallback(() => setOpen(false), []);
  useDismiss(open, rootRef, close);

  const focusItem = (index: number) => {
    const count = actions.length;
    itemRefs.current[(index + count) % count]?.focus();
  };

  useEffect(() => {
    if (open) itemRefs.current[0]?.focus();
  }, [open]);

  function onTriggerKey(event: KeyboardEvent) {
    if (event.key === "ArrowDown" || event.key === "ArrowUp") {
      event.preventDefault();
      setOpen(true);
    }
  }

  function onMenuKey(event: KeyboardEvent) {
    const index = itemRefs.current.findIndex((el) => el === document.activeElement);
    switch (event.key) {
      case "ArrowDown":
        event.preventDefault();
        focusItem(index + 1);
        break;
      case "ArrowUp":
        event.preventDefault();
        focusItem(index - 1);
        break;
      case "Home":
        event.preventDefault();
        focusItem(0);
        break;
      case "End":
        event.preventDefault();
        focusItem(actions.length - 1);
        break;
      case "Escape":
        event.preventDefault();
        setOpen(false);
        triggerRef.current?.focus();
        break;
      case "Tab":
        setOpen(false);
        break;
    }
  }

  let actionIndex = -1;
  return (
    <div className={cx("menu", className)} ref={rootRef}>
      <button
        ref={triggerRef}
        type="button"
        className={cx("menu-trigger", open && "is-open")}
        aria-label={label}
        aria-haspopup="menu"
        aria-expanded={open}
        aria-controls={open ? menuId : undefined}
        onClick={() => setOpen((v) => !v)}
        onKeyDown={onTriggerKey}
      >
        {trigger}
      </button>
      {open ? (
        <div className={cx("menu-popover", `menu-${align}`)}>
          {header ? <div className="menu-header">{header}</div> : null}
          <ul id={menuId} role="menu" aria-label={label} onKeyDown={onMenuKey}>
            {items.map((item, i) => {
              if (item === "separator") return <li key={`sep-${i}`} role="separator" className="menu-separator" />;
              actionIndex += 1;
              const index = actionIndex;
              return (
                <li key={item.key} role="none">
                  <button
                    ref={(el) => {
                      itemRefs.current[index] = el;
                    }}
                    type="button"
                    role="menuitem"
                    tabIndex={-1}
                    className={cx("menu-item", item.tone === "danger" && "menu-item-danger", item.current && "is-current")}
                    aria-current={item.current ? "page" : undefined}
                    onClick={() => {
                      setOpen(false);
                      item.onSelect();
                    }}
                  >
                    {item.icon ? <span className="menu-item-icon">{item.icon}</span> : null}
                    {item.label}
                  </button>
                </li>
              );
            })}
          </ul>
        </div>
      ) : null}
    </div>
  );
}

// --- select (listbox) --------------------------------------------------------------------------

export interface SelectOption<T extends string> {
  value: T;
  label: string;
}

/**
 * A custom single select (WAI-ARIA APG "select-only combobox"): a button
 * showing the chosen option opens a listbox; arrow keys move the highlight,
 * Enter or Space chooses, Escape closes, typing a letter jumps to the first
 * option starting with it.
 */
export function Select<T extends string>({
  label,
  value,
  options,
  onChange,
  icon,
}: {
  label: string;
  value: T;
  options: SelectOption<T>[];
  onChange: (value: T) => void;
  icon?: ReactNode;
}) {
  const [open, setOpen] = useState(false);
  const [active, setActive] = useState(0);
  const rootRef = useRef<HTMLDivElement>(null);
  const buttonRef = useRef<HTMLButtonElement>(null);
  const id = useId();
  const labelId = `${id}-label`;
  const listId = `${id}-list`;
  const selectedIndex = Math.max(
    0,
    options.findIndex((o) => o.value === value),
  );
  const close = useCallback(() => setOpen(false), []);
  useDismiss(open, rootRef, close);

  function openList() {
    setActive(selectedIndex);
    setOpen(true);
  }

  function choose(index: number) {
    const option = options[index];
    if (option) onChange(option.value);
    setOpen(false);
    buttonRef.current?.focus();
  }

  function onKey(event: KeyboardEvent) {
    if (!open) {
      if (["ArrowDown", "ArrowUp", "Enter", " "].includes(event.key)) {
        event.preventDefault();
        openList();
      }
      return;
    }
    switch (event.key) {
      case "ArrowDown":
        event.preventDefault();
        setActive((a) => Math.min(options.length - 1, a + 1));
        break;
      case "ArrowUp":
        event.preventDefault();
        setActive((a) => Math.max(0, a - 1));
        break;
      case "Home":
        event.preventDefault();
        setActive(0);
        break;
      case "End":
        event.preventDefault();
        setActive(options.length - 1);
        break;
      case "Enter":
      case " ":
        event.preventDefault();
        choose(active);
        break;
      case "Escape":
        event.preventDefault();
        setOpen(false);
        break;
      case "Tab":
        setOpen(false);
        break;
      default:
        if (event.key.length === 1) {
          const found = options.findIndex((o) => o.label.toLowerCase().startsWith(event.key.toLowerCase()));
          if (found >= 0) setActive(found);
        }
    }
  }

  const current = options[selectedIndex];
  return (
    <div className="select" ref={rootRef}>
      <span id={labelId} className="select-label">
        {label}
      </span>
      <button
        ref={buttonRef}
        type="button"
        role="combobox"
        className={cx("select-trigger", open && "is-open")}
        aria-labelledby={labelId}
        aria-haspopup="listbox"
        aria-expanded={open}
        aria-controls={listId}
        aria-activedescendant={open ? `${id}-opt-${active}` : undefined}
        onClick={() => (open ? setOpen(false) : openList())}
        onKeyDown={onKey}
      >
        {icon ? <span className="select-icon">{icon}</span> : null}
        <span className="select-value">{current?.label}</span>
        <IconChevronDown size={18} className="select-chevron" />
      </button>
      <ul id={listId} role="listbox" aria-labelledby={labelId} className="select-list" hidden={!open}>
        {options.map((option, index) => (
          <li
            key={option.value}
            id={`${id}-opt-${index}`}
            role="option"
            aria-selected={option.value === value}
            className={cx("select-option", index === active && "is-active")}
            onMouseEnter={() => setActive(index)}
            onMouseDown={(event) => event.preventDefault()}
            onClick={() => choose(index)}
          >
            <span>{option.label}</span>
            {option.value === value ? <IconCheck size={16} /> : null}
          </li>
        ))}
      </ul>
    </div>
  );
}

// --- identity -----------------------------------------------------------------------------------

export function Avatar({ email }: { email: string }) {
  const initial = email.trim().charAt(0).toUpperCase() || "?";
  return (
    <span className="avatar" aria-hidden="true">
      {initial}
    </span>
  );
}
