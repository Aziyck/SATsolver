import { afterEach, describe, expect, it, vi } from "vitest";
import { api } from "./client";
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
