import { screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { afterEach, describe, expect, it, vi } from "vitest";

import { App } from "../App";
import { fakeApi, renderAt, signedIn, signedOut } from "../test/helpers";

afterEach(() => vi.unstubAllGlobals());

describe("sign-up and sign-in (P4-02's UI)", () => {
  it("signs up, then shows the signed-in navigation", async () => {
    let created = false;
    const { calls } = fakeApi((method, url) => {
      if (url === "/api/auth/me") return created ? signedIn : signedOut;
      if (method === "POST" && url === "/api/auth/signup") {
        created = true;
        return { status: 201, body: { user: signedIn.body.user } };
      }
      return undefined;
    });
    renderAt("/signup", <App />);
    await userEvent.type(await screen.findByLabelText("Email"), "tester@example.org");
    await userEvent.type(screen.getByLabelText("Password"), "a long passphrase");
    await userEvent.click(screen.getByRole("button", { name: "Create account" }));
    await waitFor(() => expect(screen.getByRole("button", { name: "Account menu" })).toBeInTheDocument());
    expect(calls.find((c) => c.url === "/api/auth/signup")?.body).toEqual({
      email: "tester@example.org",
      password: "a long passphrase",
    });
  });

  it("shows and hides the password", async () => {
    fakeApi((_method, url) => (url === "/api/auth/me" ? signedOut : undefined));
    renderAt("/login", <App />);
    const password = await screen.findByLabelText("Password");
    expect(password).toHaveAttribute("type", "password");
    await userEvent.click(screen.getByRole("button", { name: "Show password" }));
    expect(password).toHaveAttribute("type", "text");
    await userEvent.click(screen.getByRole("button", { name: "Hide password" }));
    expect(password).toHaveAttribute("type", "password");
  });

  it("signs out on its own page: asks first, then says so", async () => {
    let signedOutNow = false;
    const { calls } = fakeApi((method, url) => {
      if (url === "/api/auth/me") return signedOutNow ? signedOut : signedIn;
      if (method === "POST" && url === "/api/auth/logout") {
        signedOutNow = true;
        return { status: 204, body: null };
      }
      return undefined;
    });
    renderAt("/status", <App />);
    await userEvent.click(await screen.findByRole("button", { name: "Account menu" }));
    await userEvent.click(screen.getByRole("menuitem", { name: "Sign out" }));
    expect(await screen.findByRole("heading", { name: "Sign out?" })).toBeInTheDocument();
    expect(calls.some((c) => c.url === "/api/auth/logout")).toBe(false);
    await userEvent.click(screen.getByRole("button", { name: "Sign out" }));
    expect(await screen.findByRole("heading", { name: "You're signed out" })).toBeInTheDocument();
    expect(calls.some((c) => c.url === "/api/auth/logout")).toBe(true);
    expect(screen.getByRole("link", { name: "Sign in again" })).toHaveAttribute("href", "/login");
  });

  it("shows the server's own message when sign-in fails", async () => {
    fakeApi((_method, url) => {
      if (url === "/api/auth/me") return signedOut;
      if (url === "/api/auth/login")
        return {
          status: 401,
          body: { error: { code: "invalid_credentials", message: "that email and password do not match", request_id: "r" } },
        };
      return undefined;
    });
    renderAt("/login", <App />);
    await userEvent.type(await screen.findByLabelText("Email"), "x@example.org");
    await userEvent.type(screen.getByLabelText("Password"), "wrong password");
    await userEvent.click(screen.getByRole("button", { name: "Sign in" }));
    expect(await screen.findByRole("alert")).toHaveTextContent("that email and password do not match");
  });
});
