import { Alert, Button, Group, SimpleGrid, Stack, Text, Title, Tooltip } from "@mantine/core";
import { IconDownload, IconPlayerStop, IconRefresh } from "@tabler/icons-react";
import { useId } from "react";
import { Link, useNavigate } from "react-router-dom";
import { ApiError } from "../api/client";
import { useGroupAction } from "../api/queries";
import type { JobSummary } from "../api/types";
import { doneOfTag } from "../lib/benchmark";
import { isActive } from "../lib/status";
import { JobCard } from "./JobsDrawer";

/** The benchmarks of one tag in "Your benchmarks", or the untagged ones (tag null). */
export function BenchmarkGroup({ tag, jobs, heading }: { tag: string | null; jobs: JobSummary[]; heading: boolean }) {
  const navigate = useNavigate();
  const titleId = useId();
  const run = useGroupAction();
  const done = jobs.filter((job) => job.status === "done").length;
  const running = (action: "stopGroup" | "rerunGroup") => run.isPending && run.variables.action === action;
  const statuses = jobs.map((job) => job.status);
  const first = tag === null ? undefined : doneOfTag(jobs, tag).done[0];
  // The server refuses a rerun while one is still being stopped.
  const stopping = statuses.includes("cancelling");
  // Status 0: no reply came, and the server may have done the action.
  const noReply = run.error instanceof ApiError && run.error.status === 0;

  return (
    <Stack gap="xs" component="section" aria-labelledby={heading ? titleId : undefined}>
      {heading && (
        <Group justify="space-between">
          <Group gap="sm" miw={0}>
            {/* A tag of 60 characters can have no space to break at. */}
            <Title order={5} id={titleId} miw={0} style={{ overflowWrap: "anywhere" }}>
              {tag ?? "Without a tag"}
            </Title>
            {tag !== null && (
              <Text size="sm" c="dimmed">
                {done} of {jobs.length} done
              </Text>
            )}
          </Group>
          {tag !== null && (
            <Group gap="xs">
              {first ? (
                <Button component={Link} to={`/benchmarks/${first.id}?tag=${encodeURIComponent(tag)}`} size="xs" variant="default" leftSection={<IconDownload size={14} />}>
                  Export
                </Button>
              ) : (
                <Tooltip label="No benchmark of this tag is done yet" events={{ hover: true, focus: true, touch: true }}>
                  <Button size="xs" variant="default" leftSection={<IconDownload size={14} />} data-disabled aria-disabled onClick={(event) => event.preventDefault()}>
                    Export
                  </Button>
                </Tooltip>
              )}
              <Button
                size="xs"
                variant="light"
                color="red"
                leftSection={<IconPlayerStop size={14} />}
                // One action at a time: a second one would hide the reply of the first.
                disabled={run.isPending || !statuses.some((status) => status === "queued" || status === "running")}
                loading={running("stopGroup")}
                onClick={() => run.mutate({ action: "stopGroup", tag })}
              >
                Stop all
              </Button>
              <Button
                size="xs"
                variant="light"
                leftSection={<IconRefresh size={14} />}
                disabled={run.isPending || stopping || !statuses.some((status) => !isActive(status) && status !== "done")}
                loading={running("rerunGroup")}
                onClick={() => run.mutate({ action: "rerunGroup", tag })}
              >
                Rerun unfinished
              </Button>
            </Group>
          )}
        </Group>
      )}
      {run.isError && (
        <Alert color="red" title={noReply ? "No answer from the server" : run.variables.action === "stopGroup" ? "Could not stop" : "Could not rerun"} withCloseButton closeButtonLabel="Close" onClose={run.reset}>
          {run.error.message}
          {noReply && " The action may have happened. Look at the benchmarks of this tag before you try again."}
        </Alert>
      )}
      <SimpleGrid cols={{ base: 1, md: 2 }} spacing="sm">
        {jobs.map((job) => (
          <JobCard key={job.id} job={job} onOpen={() => navigate(`/benchmarks/${job.id}`)} />
        ))}
      </SimpleGrid>
    </Stack>
  );
}
