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
    await waitFor(() => expect(screen.getByRole("button", { name: "Sign out" })).toBeInTheDocument());
    expect(calls.find((c) => c.url === "/api/auth/signup")?.body).toEqual({
      email: "tester@example.org",
      password: "a long passphrase",
    });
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
