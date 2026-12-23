import { afterEach, describe, expect, it, vi } from "vitest";
import { api, ApiError } from "./client";
import { benchmarkJobDetail, jobDetail } from "./wireSamples";
import type { BenchmarkRequest } from "./types";

afterEach(() => vi.unstubAllGlobals());

describe("api.jobRequest", () => {
  it("asks for the request of the job it is given and types it by the job's kind", async () => {
    const fetchMock = vi.fn<(path: string) => Promise<Response>>(async () => new Response(JSON.stringify(jobDetail.request)));
    vi.stubGlobal("fetch", fetchMock);

    const request = await api.jobRequest(jobDetail);

    expect(fetchMock.mock.calls[0][0]).toBe("/api/jobs/7/request");
    expect(request.problem).toBe("sudoku");
    // A solve job's request is no benchmark request: the compiler must refuse this (typecheck fails on an unused directive).
    // @ts-expect-error a SolveRequest has no `problems`, `segments`, `solvers`, `repeats` or `rules`
    const asBenchmark: BenchmarkRequest = request;
    expect(asBenchmark).toBe(request);
  });

  it("types a benchmark job's request as a BenchmarkRequest", async () => {
    vi.stubGlobal("fetch", vi.fn(async () => new Response(JSON.stringify(benchmarkJobDetail.request))));

    const request = await api.jobRequest(benchmarkJobDetail);

    expect(request.problems).toEqual(["n_queens"]);
  });
});

describe("a reply with a seed too large for a JavaScript number", () => {
  it("keeps all its digits (#649)", async () => {
    vi.stubGlobal("fetch", vi.fn(async () => new Response('{"job_id": 1, "label": "J1", "rows": [{"index": 0, "solver_seed": 9007199254740993}]}')));

    expect((await api.rows(1)).rows[0].solver_seed).toBe("9007199254740993");
  });
});

describe("a reply cut in the middle of its body", () => {
  const cut = (status: number) =>
    new Response(new ReadableStream({ start: (controller) => controller.error(new TypeError("terminated")) }), { status });

  it.each([
    ["a reply", () => cut(200), () => api.jobs()],
    ["an error reply", () => cut(500), () => api.jobs()],
    ["a file", () => cut(200), () => api.rowCnf(1, 0)],
  ])("says that the server cannot be reached, for %s", async (_name, reply, call) => {
    vi.stubGlobal("fetch", vi.fn(async () => reply()));

    const error = await call().catch((caught: unknown) => caught);

    expect(error).toBeInstanceOf(ApiError);
    expect((error as ApiError).message).toBe("Cannot reach the WizSAT server. Is it still running?");
  });
});
