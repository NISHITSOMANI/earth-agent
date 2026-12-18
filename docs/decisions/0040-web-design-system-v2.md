# 40. Web design system v2: violet, custom components, separate account pages

- **Status:** Accepted — requested by the owner on 2026-12-19
- **Date:** 2026-12-19
- **Phase:** P4 follow-up (no plan task)
- **Builds on:** [ADR 0008](0008-hosting-and-commercial-posture.md), [ADR 0032](0032-authentication-self-built-password-and-server-sessions.md)

## Context

The owner asked for a professional, modern, custom UI: purple buttons, dropdowns, nothing left as a
browser default, and separate pages for signing in, signing up and signing out. The P4 web app was
deliberately plain: a blue accent, native controls, sign-in and sign-out as links in the header.

## Decision

- **One brand hue, violet.** Buttons and links use `#6d28d9` (7.1:1 against white text). Neutrals carry
  a trace of violet. Every text colour pair still meets WCAG 2.2 AA, and status still has a word and an
  icon besides its colour.
- **Charts are violet too.** The series colour `#7c3aed` was checked with the dataviz palette
  validator: lightness band, chroma, contrast ≥ 3:1 on white, and a colour-blind difference of 23.2
  against the context gray `#8a96a3`, which is unchanged.
- **Custom components** (`components/ui.tsx`, `components/icons.tsx`):
  - **Account dropdown:** a menu button built to the WAI-ARIA Authoring Practices pattern. Arrow keys
    move, Escape closes and returns focus, and a click outside closes it.
  - **History filter:** a select-only combobox, also to the WAI-ARIA pattern. It replaces a native
    `<select>`, whose popup cannot be styled.
  - **Other components:** a password field with a show/hide toggle, badges with a status dot, notices
    with icons, a vertical progress stepper, example questions as chips, and an inline SVG icon set
    (no icon library).
- **Separate account pages** in a layout of their own, with a brand panel beside one focused form:
  - `/login` to sign in and `/signup` to create an account.
  - `/logout` asks before signing out, then confirms it has happened.
  - `/signin`, `/register` and `/signout` redirect to these. The header's account dropdown links to
    `/logout`; it no longer signs out in one click.
- **Inter, self-hosted** (`@fontsource-variable/inter`, OFL-1.1), so no request goes to a font CDN.
- **The header shows neither signed-in nor signed-out controls until the session check answers**, so
  a signed-in visitor never sees "Create account" flash first.

## Checked

- **Tests:** 71 web tests, including new ones for the dropdown's keyboard behaviour, the select, the
  password toggle and the sign-out page.
- **Screenshots** at 1366 px and 390 px of every page, signed out and signed in (a throwaway account,
  deleted afterwards), taken with Playwright driving the installed Edge.
- **Fixed from those screenshots:**
  - Logos lost their fill when they shared one gradient id with a copy in a hidden panel; each
    instance now gets its own id.
  - Long emails broke mid-word in the dropdown; they are now cut short with an ellipsis.

## Consequences

- The answer, refusal and provenance components keep their structure and text, so every test of what
  an answer *says* is unchanged; only their styling moved.
- A new dependency (the font, about 300 KB of woff2, served from the app's own origin).
