# 33. Answer storage is a record, not a recomputation

- **Status:** Accepted
- **Date:** 2026-12-18
- **Phase:** P4-04
- **Builds on:** [ADR 0031](0031-api-job-model-and-the-one-door-into-the-agent.md), [ADR 0032](0032-authentication-self-built-password-and-server-sessions.md)

## Context

The plan asks that "every answer [be] saved with inputs, outputs, versions and timings". ADR 0031
also left an open problem: P4-01's in-memory job store cannot survive a serverless host, where a
job's submit, its polls and its clarification may land on different instances.

## Decisions

**Jobs live in the database.** `SqlJobStore` implements the same `JobStore` interface as the in-memory
store, so `JobService` is unchanged. A job is stored as its own JSON document plus a few indexed
columns (owner, status, timestamps). Updates are read-modify-write under `SELECT … FOR UPDATE` on
Postgres. On SQLite, which ignores row locks and whose in-memory test database is one shared
connection, every transaction is serialised by a process lock instead. A test submits through one
app instance and polls through a second that shares only the database file.

**One `answers` row per finished turn, holding exactly what the client received.**
- *Inputs:* the question as typed, the UTC date relative terms were anchored to, the account.
- *Outputs:* the whole `TurnResult` (resolved spec, prose, facts, chart points, provenance, or the
  refusal with its alternative), byte-identical to the job's result (tested).
- *Versions:* package version, deployment commit (`VERCEL_GIT_COMMIT_SHA`), and the dataset facts
  the answer read: short name, collection version, DOI, run, processing version tokens, data
  cut-off, boundary vintage.
- *Timings:* each graph step's duration, time queued, total.

A stored answer is **what was said at the time**, not something recomputed on read. If the store
is later rebuilt, or Final data replaces Late, the record still shows the number the user was
given and the versions that produced it. Recomputing on read would quietly rewrite history. The
notebook (P4-09) is where a reader re-runs the computation against today's data and sees whether it
still matches.

**Refusals and clarification pauses are stored too.** What we declined to answer, and why, is part
of the record, and P4-03's quota has to tell an answer from a refusal. Each turn of a clarified job
is its own row (`{job}.1` paused, `{job}.2` answered).

**The audit log is append-only and written inside the transaction it describes** (`user.signup`,
`user.login`, `user.login_failed`, `job.submitted`, `job.finished`, `job.failed`). It records *what
happened*, never a password, a token or a second copy of an answer.

**A failure to record does not withhold the answer.** If writing the `answers` row fails after the
job succeeded, the user still gets the answer and the fault is logged. If the database itself is
down, the job store fails first and the job fails outright, so this only covers a recording bug.

**Schema management is `create_all` on first use**, which creates missing tables and never alters
existing ones. The first change to an existing column must bring in a real migration tool rather
than hand-edit a production table.

## Consequences

- History (`GET /api/answers`, `GET /api/answers/{id}`) is owner-only. Another user's answer is a
  404, as with jobs.
- **Still open for staging:** LangGraph's checkpointer (needed to resume a clarification) is still
  `memory` or SQLite. On a multi-instance host it needs a shared Postgres saver; P4-13 adds it.
