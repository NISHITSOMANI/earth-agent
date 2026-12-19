import { screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { afterEach, describe, expect, it, vi } from "vitest";

import { App } from "../App";
import { ANSWER, fakeApi, job, renderAt, result, signedIn, signedInUnlimited, signedOut, steps } from "../test/helpers";

afterEach(() => vi.unstubAllGlobals());

async function askQuestion(text = "How much rain fell in Surat district during the 2023 monsoon?") {
  // Pasted, not typed key by key: typing 60-odd characters ran close to the
  // 5 s test timeout on a busy machine, and what is under test is the ask.
  await userEvent.click(await screen.findByLabelText("Your question"));
  await userEvent.paste(text);
  await userEvent.click(screen.getByRole("button", { name: "Ask" }));
}

describe("the chat UI (P4-06)", () => {
  it("asks a question and shows the composed answer verbatim, with its steps done", async () => {
    const { calls } = fakeApi((method, url) => {
      if (url === "/api/auth/me") return signedIn;
      if (method === "POST" && url === "/api/jobs") return { status: 202, body: job({}) };
      return undefined;
    });
    renderAt("/", <App />);
    await askQuestion();
    const card = await screen.findByRole("article", { name: /Surat district/ });
    // The server's prose, character for character - the number guard checked this text.
    expect(within(card).getByText(ANSWER.prose)).toBeInTheDocument();
    const progress = within(card).getByRole("list", { name: "Progress" });
    expect(within(progress).getAllByText(/Done in 120 ms/)).toHaveLength(2);
    expect(within(card).getByText("Confidence: high")).toBeInTheDocument();
    expect(within(card).getByText(/covers a UTC day/)).toBeInTheDocument();
    expect(calls.find((c) => c.method === "POST")?.body).toEqual({
      question: "How much rain fell in Surat district during the 2023 monsoon?",
      client_request_id: expect.any(String),
    });
  });

  it("shows each real step as it progresses while polling", async () => {
    const sequence = [
      job({ status: "running", steps: steps("running", "pending"), result: null, poll_after_ms: 5, answer_id: null }),
      job({ status: "running", steps: steps("done", "running"), result: null, poll_after_ms: 5, answer_id: null }),
      job({}),
    ];
    let polls = 0;
    fakeApi((method, url) => {
      if (url === "/api/auth/me") return signedIn;
      if (method === "POST" && url === "/api/jobs")
        return { status: 202, body: job({ status: "queued", steps: steps("pending", "pending"), result: null, poll_after_ms: 5, answer_id: null }) };
      if (method === "GET" && url === "/api/jobs/job-1") return { status: 200, body: sequence[Math.min(polls++, 2)] };
      return undefined;
    });
    renderAt("/", <App />);
    await askQuestion();
    expect(await screen.findByText("In progress")).toBeInTheDocument();
    expect(await screen.findByText(ANSWER.prose)).toBeInTheDocument();
    expect(polls).toBeGreaterThanOrEqual(3);
  });

  it("asks which place was meant, and resumes the same job with the choice", async () => {
    const paused = job({
      status: "needs_clarification",
      steps: steps("waiting", "skipped"),
      result: result({
        status: "needs_clarification",
        clarification: {
          question: "'Aurangabad' matches more than one district. Which one?",
          options: [
            { index: 0, label: "Aurangabad (Bihar)", name: "Aurangabad", type: "district", state: "Bihar" },
            { index: 1, label: "Chhatrapati Sambhajinagar (formerly Aurangabad) (Maharashtra)", name: "x", type: "district", state: "Maharashtra" },
          ],
        },
      }),
      answer_id: "job-1.1",
    });
    const { calls } = fakeApi((method, url) => {
      if (url === "/api/auth/me") return signedIn;
      if (method === "POST" && url === "/api/jobs") return { status: 202, body: paused };
      if (method === "POST" && url === "/api/jobs/job-1/clarify") return { status: 202, body: job({ turns: 2, answer_id: "job-1.2" }) };
      return undefined;
    });
    renderAt("/", <App />);
    await askQuestion("Rainfall in Aurangabad during the 2023 monsoon?");
    expect(await screen.findByText("Waiting for your choice")).toBeInTheDocument();
    expect(screen.getByText(/We ask instead of guessing/)).toBeInTheDocument();
    await userEvent.click(screen.getByRole("button", { name: /Maharashtra/ }));
    expect(await screen.findByText(ANSWER.prose)).toBeInTheDocument();
    expect(calls.find((c) => c.url.endsWith("/clarify"))?.body).toEqual({ choice: 1 });
  });

  it("shows the AI's rewording for confirmation, and says which wording the answer is for (ADR 0037)", async () => {
    const rewrite = "What was the rainfall in Pune during the 2023 monsoon?";
    const paused = job({
      status: "needs_clarification",
      steps: steps("done", "skipped"),
      result: result({
        status: "needs_clarification",
        reason_code: "confirm_rewrite",
        clarification: {
          kind: "rewrite",
          question: `Did you mean: "${rewrite}"?`,
          rewritten_question: rewrite,
          options: [
            { index: 0, label: "Yes, answer this", name: "yes", type: "confirm", state: null },
            { index: 1, label: "No, I'll rephrase", name: "no", type: "confirm", state: null },
          ],
        },
      }),
    });
    const answered = job({ turns: 2, answer_id: "job-1.2", result: result({ answer: ANSWER, rewritten_question: rewrite }) });
    const { calls } = fakeApi((method, url) => {
      if (url === "/api/auth/me") return signedIn;
      if (method === "POST" && url === "/api/jobs") return { status: 202, body: paused };
      if (method === "POST" && url === "/api/jobs/job-1/clarify") return { status: 202, body: answered };
      return undefined;
    });
    renderAt("/", <App />);
    await askQuestion("railfall in pune during the 2023 monsoon");
    expect(await screen.findByText("Did we read your question right?")).toBeInTheDocument();
    expect(screen.getByText(rewrite)).toBeInTheDocument();
    expect(screen.getByText(/Nothing is computed until you say yes/)).toBeInTheDocument();
    expect(screen.queryByText(/Which place did you mean/)).not.toBeInTheDocument();
    await userEvent.click(screen.getByRole("button", { name: "Yes, answer this" }));
    expect(await screen.findByText(ANSWER.prose)).toBeInTheDocument();
    expect(screen.getByText("Answered as (you confirmed):")).toBeInTheDocument();
    expect(calls.find((c) => c.url.endsWith("/clarify"))?.body).toEqual({ choice: 0 });
  });

  it("shows the quota message when the month's answers are used up", async () => {
    fakeApi((method, url) => {
      if (url === "/api/auth/me") return signedIn;
      if (method === "POST" && url === "/api/jobs")
        return {
          status: 429,
          body: {
            error: {
              code: "quota_exceeded",
              message: "you have used all 20 answers included this month. Your allowance resets on 01 January 2027 (00:00 UTC).",
              request_id: "r",
            },
          },
        };
      return undefined;
    });
    renderAt("/", <App />);
    await askQuestion();
    expect(await screen.findByRole("alert")).toHaveTextContent("you have used all 20 answers");
  });

  it("reports a server fault without pretending to have an answer", async () => {
    fakeApi((method, url) => {
      if (url === "/api/auth/me") return signedIn;
      if (method === "POST" && url === "/api/jobs")
        return {
          status: 202,
          body: job({
            status: "failed",
            steps: steps("running", "pending"),
            result: null,
            error: { code: "internal_error", message: "the question could not be processed because of a server-side fault" },
            answer_id: null,
          }),
        };
      return undefined;
    });
    renderAt("/", <App />);
    await askQuestion();
    const alert = await screen.findByRole("alert");
    expect(alert).toHaveTextContent("Something went wrong on our side");
    expect(alert).toHaveTextContent("Reference: job job-1");
    expect(screen.queryByText(/Confidence/)).not.toBeInTheDocument();
  });

  it("opens every question on its own page, never stacked under an earlier one", async () => {
    const second = "Average temperature in Jaipur in May 2024?";
    let submits = 0;
    fakeApi((method, url, body) => {
      if (url === "/api/auth/me") return signedIn;
      if (method === "POST" && url === "/api/jobs") {
        submits += 1;
        const question = (body as { question: string }).question;
        return { status: 202, body: job({ id: `job-${submits}`, question, answer_id: `job-${submits}.1` }) };
      }
      return undefined;
    });
    renderAt("/", <App />);
    await askQuestion();
    expect(await screen.findByRole("article", { name: /Surat district/ })).toBeInTheDocument();
    // The question page has no composer: a new question starts on a fresh page.
    expect(screen.queryByLabelText("Your question")).not.toBeInTheDocument();
    await userEvent.click(screen.getByRole("link", { name: /Ask a new question/ }));
    expect(await screen.findByLabelText("Your question")).toHaveValue("");
    expect(screen.queryByRole("article", { name: /Surat district/ })).not.toBeInTheDocument();
    await askQuestion(second);
    expect(await screen.findByRole("article", { name: /Jaipur/ })).toBeInTheDocument();
    expect(screen.getAllByRole("article", { name: /^Question:/ })).toHaveLength(1);
    expect(screen.queryByText(/Surat district/)).not.toBeInTheDocument();
  });

  it("reopens a question from its own address, as it is now", async () => {
    const { calls } = fakeApi((method, url) => {
      if (url === "/api/auth/me") return signedIn;
      if (method === "GET" && url === "/api/jobs/job-7") return { status: 200, body: job({ id: "job-7" }) };
      return undefined;
    });
    renderAt("/questions/job-7", <App />);
    expect(await screen.findByText(ANSWER.prose)).toBeInTheDocument();
    expect(calls.some((c) => c.method === "GET" && c.url === "/api/jobs/job-7")).toBe(true);
  });

  it("shows the remaining quota and invites a signed-out visitor to sign in", async () => {
    fakeApi((_method, url) => (url === "/api/auth/me" ? signedIn : undefined));
    const { unmount } = renderAt("/", <App />);
    expect(await screen.findByText(/17 of 20 answers left this month/)).toBeInTheDocument();
    unmount();
    vi.unstubAllGlobals();
    fakeApi((_method, url) => (url === "/api/auth/me" ? signedOut : undefined));
    renderAt("/", <App />);
    expect(await screen.findByRole("heading", { name: "Sign in to ask" })).toBeInTheDocument();
  });

  it("shows no count of answers left when answers are unlimited (ADR 0044)", async () => {
    fakeApi((_method, url) => (url === "/api/auth/me" ? signedInUnlimited : undefined));
    renderAt("/", <App />);
    expect(await screen.findByLabelText("Your question")).toBeInTheDocument();
    expect(screen.queryByText(/answers left/)).not.toBeInTheDocument();
  });

  it("fills the box from an example question", async () => {
    fakeApi((_method, url) => (url === "/api/auth/me" ? signedIn : undefined));
    renderAt("/", <App />);
    await userEvent.click(await screen.findByRole("button", { name: /Minimum temperature in Shimla/ }));
    await waitFor(() =>
      expect(screen.getByLabelText("Your question")).toHaveValue("Minimum temperature in Shimla in January 2023."),
    );
  });
});
