import { onlineManager, QueryClient, QueryObserver } from "@tanstack/react-query";
import { afterEach, describe, expect, it, vi } from "vitest";
import { api } from "./client";
import { applyEvents, useLive, watchQueryCache } from "./live";
import { createQueryClient, jobOptions, rowsOptions } from "./queries";
import type { BenchmarkRow } from "./types";

type RowsReply = Awaited<ReturnType<typeof api.rows>>;

const row = (index: number) => ({ index }) as BenchmarkRow;

describe("rowsOptions", () => {
  afterEach(() => vi.restoreAllMocks());

  // A run compared on the results page is fetched through rowsOptions (finding A22).
  it("keeps a row streamed while the row list is being fetched", async () => {
    let reply!: (value: RowsReply) => void;
    vi.spyOn(api, "rows").mockReturnValue(new Promise<RowsReply>((done) => (reply = done)));
    const client = new QueryClient();
    watchQueryCache(client);

    const fetched = client.fetchQuery(rowsOptions(7));
    // The server took its snapshot before row 2 finished; the row event overtakes the reply.
    applyEvents([{ type: "row", job_id: 7, row: row(2) }], client);
    reply({ job_id: 7, label: "J7", rows: [row(0), row(1)] });
    await fetched;

    expect(client.getQueryData<RowsReply>(["rows", 7])?.rows.map((item) => item.index)).toEqual([0, 1, 2]);
  });
});

describe("the app's query client", () => {
  afterEach(() => onlineManager.setOnline(true));

  // #758: the server is on this machine, so "offline" must not pause a request.
  it("runs a query and a mutation while the browser is offline", async () => {
    onlineManager.setOnline(false);
    const client = createQueryClient();
    const query = vi.fn().mockResolvedValue(1);
    const mutation = vi.fn().mockResolvedValue(1);

    void client.prefetchQuery({ queryKey: ["any"], queryFn: query });
    void client.getMutationCache().build(client, { mutationFn: mutation }).execute(undefined);

    await vi.waitFor(() => {
      expect(query).toHaveBeenCalled();
      expect(mutation).toHaveBeenCalled();
    });
  });

  // With --host the server is on another computer, so a query that failed must run again.
  it("refetches a mounted query when the browser comes back online", async () => {
    const client = createQueryClient();
    client.mount();
    const query = vi.fn().mockResolvedValue(1);
    const unsubscribe = new QueryObserver(client, { queryKey: ["any"], queryFn: query }).subscribe(() => {});
    await vi.waitFor(() => expect(client.getQueryData(["any"])).toBe(1));

    onlineManager.setOnline(false);
    onlineManager.setOnline(true);

    await vi.waitFor(() => expect(query).toHaveBeenCalledTimes(2));
    unsubscribe();
    client.unmount();
  });
});

describe("a deleted job", () => {
  afterEach(() => {
    vi.restoreAllMocks();
    useLive.setState({ deleted: {} });
  });

  // #363: a page still open after the delete fetches the job again; that fetch must not reach the server.
  it("fails its job and row fetches without a request", async () => {
    const job = vi.spyOn(api, "job");
    const rows = vi.spyOn(api, "rows");
    const client = new QueryClient({ defaultOptions: { queries: { retry: false } } });
    applyEvents([{ type: "deleted", job_id: 7 }], client);

    await expect(client.fetchQuery(jobOptions(7))).rejects.toMatchObject({ status: 404 });
    await expect(client.fetchQuery(rowsOptions(7))).rejects.toMatchObject({ status: 404 });
    expect(job).not.toHaveBeenCalled();
    expect(rows).not.toHaveBeenCalled();
  });
});
