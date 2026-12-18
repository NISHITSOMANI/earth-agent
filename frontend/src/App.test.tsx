import { screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { afterEach, describe, expect, it, vi } from "vitest";

import { App } from "./App";
import { fakeApi, renderAt, signedIn, signedOut } from "./test/helpers";

afterEach(() => vi.unstubAllGlobals());

describe("app shell (P4-05)", () => {
  it("shows navigation, sign-in for an anonymous visitor, and the non-commercial notice", async () => {
    fakeApi((_method, url) => (url === "/api/auth/me" ? signedOut : undefined));
    renderAt("/status", <App />);
    expect(await screen.findByRole("link", { name: "Sign in" })).toBeInTheDocument();
    expect(screen.getByRole("navigation", { name: "Main" })).toBeInTheDocument();
    expect(screen.getByText(/non-commercial research tool/)).toBeInTheDocument();
    expect(screen.getByText(/never by a language model/)).toBeInTheDocument();
  });

  it("shows History and an account menu with Sign out once signed in", async () => {
    fakeApi((_method, url) => (url === "/api/auth/me" ? signedIn : undefined));
    renderAt("/status", <App />);
    const account = await screen.findByRole("button", { name: "Account menu" });
    expect(screen.getByRole("link", { name: "History" })).toBeInTheDocument();
    expect(account).toHaveAttribute("aria-expanded", "false");
    await userEvent.click(account);
    expect(account).toHaveAttribute("aria-expanded", "true");
    expect(screen.getByRole("menuitem", { name: "Sign out" })).toBeInTheDocument();
    expect(screen.getByRole("menuitem", { name: "Your answers" })).toBeInTheDocument();
  });

  it("drives the account menu from the keyboard", async () => {
    fakeApi((_method, url) => (url === "/api/auth/me" ? signedIn : undefined));
    renderAt("/status", <App />);
    const account = await screen.findByRole("button", { name: "Account menu" });
    account.focus();
    await userEvent.keyboard("{ArrowDown}");
    expect(screen.getByRole("menuitem", { name: "Ask a question" })).toHaveFocus();
    await userEvent.keyboard("{ArrowDown}");
    expect(screen.getByRole("menuitem", { name: "Your answers" })).toHaveFocus();
    await userEvent.keyboard("{End}");
    expect(screen.getByRole("menuitem", { name: "Sign out" })).toHaveFocus();
    await userEvent.keyboard("{Escape}");
    expect(screen.queryByRole("menu")).not.toBeInTheDocument();
    expect(account).toHaveFocus();
  });

  it("sends the other names for the sign-in pages to the real ones", async () => {
    fakeApi((_method, url) => (url === "/api/auth/me" ? signedOut : undefined));
    renderAt("/signin", <App />);
    expect(await screen.findByRole("heading", { name: "Sign in" })).toBeInTheDocument();
  });

  it("routes an unknown path to a not-found page", async () => {
    fakeApi((_method, url) => (url === "/api/auth/me" ? signedOut : undefined));
    renderAt("/no/such/page", <App />);
    expect(await screen.findByRole("heading", { name: "Page not found" })).toBeInTheDocument();
  });
});
