import { Alert, Anchor, Badge, Button, Card, Group, Loader, Progress, SimpleGrid, Stack, Text, Title, Tooltip } from "@mantine/core";
import { IconAlertTriangle, IconDownload, IconPlayerStop, IconRefresh, IconTrash } from "@tabler/icons-react";
import { Fragment, type ReactNode } from "react";
import { Link, useNavigate } from "react-router-dom";
import { urls } from "../api/client";
import { useLive } from "../api/live";
import { useJob, useJobActions } from "../api/queries";
import { formatCount } from "../lib/format";
import { isActive, JobStatusBadge } from "../lib/status";
import { LogViewer } from "./Display";

/**
 * The page of an export job (/jobs/:id, plan benchmark-export, MUST 13): the benchmarks it came from,
 * the files chosen, its progress and log, and its zip. The job runs on the server, so a closed browser
 * finds the zip here again.
 */
export function ExportJobPanel({ jobId, onDeleted }: { jobId: number; onDeleted: () => void }) {
  const { data: job, isLoading, isError } = useJob(jobId);
  const listed = useLive((state) => state.jobs);
  const listLoaded = useLive((state) => state.loaded);
  const actions = useJobActions();
  const navigate = useNavigate();

  if (isLoading) return <Loader />;
  if (isError || !job || job.kind !== "export") {
    return (
      <Alert color="gray" title="Job not found">
        This job was deleted.
      </Alert>
    );
  }

  // The delete drops this job from the cache, and the page unmounts this panel before a per-call
  // onSuccess could run; the promise still resolves. A failure is shown by useJobActions.
  const remove = (id: number) => actions.remove.mutateAsync(id).then(onDeleted, () => undefined);
  const active = isActive(job.status);
  const result = job.result && "mismatched_cases" in job.result ? job.result : null;
  // Only a loaded job list tells a deleted source from one not listed yet.
  const deleted = listLoaded ? job.request.jobs.filter((id) => !(id in listed)) : [];
  return (
    <Card>
      <Stack gap="md">
        <Group justify="space-between" align="flex-start">
          <Stack gap={4} style={{ minWidth: 0, flex: "1 1 220px" }}>
            <Group gap="xs">
              <Text c="dimmed" size="sm" fw={600}>
                {job.label}
              </Text>
              <JobStatusBadge status={job.status} />
              {job.outdated ? (
                <Tooltip label="Its benchmarks, their CNF features or the export format changed after it was made.">
                  <Badge color="yellow" variant="light">
                    outdated
                  </Badge>
                </Tooltip>
              ) : null}
            </Group>
            <Title order={2} lineClamp={2}>
              {job.title}
            </Title>
          </Stack>
          <Group gap={6} wrap="nowrap">
            {active ? (
              <Button color="red" variant="light" size="xs" leftSection={<IconPlayerStop size={14} />} onClick={() => actions.cancel.mutate(job.id)} disabled={job.status === "cancelling"}>
                Stop
              </Button>
            ) : (
              <>
                {job.status === "done" ? (
                  <Button component="a" href={urls.exportZip(job.id)} download size="xs" leftSection={<IconDownload size={14} />}>
                    Download zip
                  </Button>
                ) : null}
                {deleted.length ? (
                  // The server refuses to export a deleted benchmark, so Rerun says why instead of failing.
                  <Tooltip label={`${deleted.map((id) => `J${id}`).join(", ")} was deleted: this export cannot be made again`} multiline maw={280}>
                    <Button variant="default" size="xs" leftSection={<IconRefresh size={14} />} data-disabled aria-disabled onClick={(event) => event.preventDefault()}>
                      Rerun
                    </Button>
                  </Tooltip>
                ) : (
                  <Tooltip label="Make the same export again, with the same benchmarks and files">
                    <Button
                      variant="default"
                      size="xs"
                      leftSection={<IconRefresh size={14} />}
                      onClick={() => actions.rerun.mutate(job.id, { onSuccess: (next) => navigate(`/jobs/${next.id}`) })}
                    >
                      Rerun
                    </Button>
                  </Tooltip>
                )}
                <Tooltip label="Delete this job and its zip">
                  <Button variant="subtle" color="red" size="xs" aria-label="Delete job" onClick={() => remove(job.id)}>
                    <IconTrash size={14} />
                  </Button>
                </Tooltip>
              </>
            )}
          </Group>
        </Group>

        {active ? <ExportProgressLine job={job} /> : null}

        {job.status === "failed" ? (
          <Alert color="red" icon={<IconAlertTriangle />} title="The export failed">
            <Text size="sm">{job.error}</Text>
          </Alert>
        ) : null}

        <SimpleGrid cols={{ base: 1, sm: 2 }} spacing="sm">
          <Fact label="From">
            {job.request.jobs.map((id, index) => (
              <Fragment key={id}>
                {index ? ", " : null}
                {!deleted.includes(id) ? (
                  <Anchor component={Link} to={`/benchmarks/${id}`}>
                    J{id}
                  </Anchor>
                ) : (
                  <Text span c="dimmed">
                    J{id} (deleted)
                  </Text>
                )}
              </Fragment>
            ))}
          </Fact>
          {result ? (
            <Fact label="Files in the zip">{result.files.join(", ")}</Fact>
          ) : (
            <Fact label="Files chosen">{job.request.files.length ? job.request.files.join(", ") : "only the files always included"}</Fact>
          )}
          {result ? (
            <Fact label="Runs">
              {formatCount(result.runs)} runs of {formatCount(result.cases)} cases
            </Fact>
          ) : null}
        </SimpleGrid>

        {result?.mismatched_cases ? (
          <Alert color="yellow" icon={<IconAlertTriangle />}>
            <MismatchedCases count={result.mismatched_cases} />
          </Alert>
        ) : null}

        <LogViewer jobId={job.id} initial={job.logs} height={360} />
      </Stack>
    </Card>
  );
}

/**
 * How far an export job is: what it does now, then a bar. The export dialog on the Results page
 * puts the job's link before the text (`before`) and Stop beside it (`action`).
 */
export function ExportProgressLine({
  job,
  before,
  action,
}: {
  job: { status: string; progress: { current: number | null; total: number | null } };
  before?: ReactNode;
  action?: ReactNode;
}) {
  const { current, total } = job.progress;
  const now = job.status === "queued" ? "Waiting for a free worker..." : total ? `${formatCount(current ?? 0)} of ${formatCount(total)} cases` : "Starting...";
  return (
    <Stack gap={6}>
      <Group justify="space-between">
        <Text size="sm">
          {before ? <>{before}: </> : null}
          {now}
        </Text>
        {action}
      </Group>
      <Progress value={total ? ((current ?? 0) / total) * 100 : 0} animated striped />
    </Stack>
  );
}

/** The warning of an export that left out the CNF files of cases that did not match the stored formula or were not rebuilt. */
export function MismatchedCases({ count, mt }: { count: number; mt?: number }) {
  return (
    <Text size="sm" mt={mt}>
      {formatCount(count)} {count === 1 ? "case" : "cases"} did not match the stored formula or could not be rebuilt; the manifest lists them, and their CNF files are left out.
    </Text>
  );
}

function Fact({ label, children }: { label: string; children: ReactNode }) {
  return (
    <div>
      <Text size="xs" c="dimmed">
        {label}
      </Text>
      <Text size="sm" fw={600}>
        {children}
      </Text>
    </div>
  );
}
