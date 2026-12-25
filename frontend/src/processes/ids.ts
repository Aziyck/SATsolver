// The ids a scenario may name, as types: a typo in scenarios.ts is a type error.
// ids.test.ts checks that these lists match the catalogue exactly, both ways.

export const PART_IDS = [
  "browser", "page", "live", "cache", "server", "event-loop", "endpoint-pool", "reader", "stop-timer", "start-retry-timer", "console-writer",
  "lock", "job", "job-main", "job-writer", "job-reader-out", "job-reader-err", "job-feeder", "job-watchdog",
  "job-mirror", "job-pool", "child-job", "cj-main", "cj-lifeline", "worker-1", "w1-main", "w1-watchdog",
  "w1-writer", "w1-reader-out", "w1-reader-err", "child-1", "c1-main", "c1-lifeline", "worker-2", "w2-main",
  "w2-watchdog", "w2-writer", "w2-reader-out", "w2-reader-err", "child-2", "c2-main", "c2-lifeline", "db",
  "job-folder",
] as const;

export const CHANNEL_IDS = [
  "threadpool",
  "spawn-child-job", "pipe-stdin-job", "pipe-stdout-job", "pipe-stderr-job", "lifeline-job", "lines-job",
  "stderr-tail-job", "spawn-worker-1", "tasks-1", "results-1", "cancel-event-1", "skip-counter-1",
  "watch-worker-1", "spawn-child-1", "pipe-stdin-1", "pipe-stdout-1", "pipe-stderr-1", "lifeline-1",
  "lines-1", "stderr-tail-1", "spawn-worker-2", "tasks-2", "results-2", "cancel-event-2", "skip-counter-2",
  "watch-worker-2", "spawn-child-2", "pipe-stdin-2", "pipe-stdout-2", "pipe-stderr-2", "lifeline-2",
  "lines-2", "stderr-tail-2", "http", "websocket", "cache-patch", "cache-read", "spawn-job", "cancel-flag",
  "skip-flag", "terminate", "event-queue", "watch-job", "lock-loop", "lock-pool", "lock-reader",
  "lock-timer", "lock-retry", "db-save", "db-pool", "put", "token", "write-files", "download", "folder-pool",
] as const;

export type PartId = (typeof PART_IDS)[number];
export type ChannelId = (typeof CHANNEL_IDS)[number];
/** Anything a step can spawn, light or fade: a part or a channel. */
export type Id = PartId | ChannelId;
