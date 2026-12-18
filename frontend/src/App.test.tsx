import { screen } from "@testing-library/react";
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

  it("shows History and Sign out once signed in", async () => {
    fakeApi((_method, url) => (url === "/api/auth/me" ? signedIn : undefined));
    renderAt("/status", <App />);
    expect(await screen.findByRole("button", { name: "Sign out" })).toBeInTheDocument();
    expect(screen.getByRole("link", { name: "History" })).toBeInTheDocument();
  });

  it("routes an unknown path to a not-found page", async () => {
    fakeApi((_method, url) => (url === "/api/auth/me" ? signedOut : undefined));
    renderAt("/no/such/page", <App />);
    expect(await screen.findByRole("heading", { name: "Page not found" })).toBeInTheDocument();
  });
});
