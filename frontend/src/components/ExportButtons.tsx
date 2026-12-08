import { Alert, Anchor, Badge, Button, Checkbox, Group, Loader, Modal, Popover, Progress, Stack, Table, Text, Tooltip } from "@mantine/core";
import { IconAlertTriangle, IconDownload, IconFileZip, IconPlayerStop } from "@tabler/icons-react";
import { useQueries, useQuery } from "@tanstack/react-query";
import { Fragment, useEffect, useRef, useState } from "react";
import { Link } from "react-router-dom";
import { api, ApiError, urls } from "../api/client";
import { sortedJobs, useLive } from "../api/live";
import { jobOptions, useCreateJob, useJob, useJobActions } from "../api/queries";
import type { ExportEstimate, ExportFile, JobSummary } from "../api/types";
import { defaultChoices, exportGroups, exportRequest, exportTotal, extendedExportBlocker, featuresVersion, sameExports } from "../lib/export";
import { formatBytes, formatCount } from "../lib/format";
import { isActive } from "../lib/status";

/** Starts a download of `href` without leaving the page. */
function download(href: string) {
  const link = document.createElement("a");
  link.href = href;
  link.setAttribute("download", "");
  document.body.appendChild(link);
  link.click();
  link.remove();
}

/**
 * "Export" on the Results page: a click shows "Benchmark CSV" and "Extended export" (plan benchmark-export, MUST 1).
 * `jobIds` are the benchmark and the ones compared with it, in the order of the CSV.
 */
export function ExportButtons({ jobIds, hasRows }: { jobIds: number[]; hasRows: boolean }) {
  const [opened, setOpened] = useState(false);
  const [dialog, setDialog] = useState(false);
  // The export this page started; kept here, not in the dialog, so closing the dialog loses neither its progress nor its zip.
  const [started, setStarted] = useState<{ id: number; reused: boolean } | null>(null);
  const downloaded = useRef<number | null>(null);
  const details = useQueries({ queries: jobIds.map((id) => jobOptions(id)) });
  const liveJobs = useLive((state) => state.jobs);
  const blocker = extendedExportBlocker(
    jobIds.map((id, index) => {
      const { data: detail, isError } = details[index];
      return {
        label: detail?.label ?? liveJobs[id]?.label ?? `J${id}`,
        status: detail?.status ?? "queued",
        cnfFeaturesVersion: detail ? featuresVersion(detail.result) : undefined,
        failed: isError,
      };
    }),
  );
  const job = started === null ? undefined : liveJobs[started.id];

  // A new export job downloads its zip once, when it is done.
  useEffect(() => {
    if (job?.status === "done" && downloaded.current !== job.id) {
      downloaded.current = job.id;
      download(urls.exportZip(job.id));
    }
  }, [job?.status, job?.id]);

  const onStarted = (next: JobSummary) => {
    const reused = next.status === "done";
    setStarted({ id: next.id, reused });
    if (reused) {
      // The server named a done export of the same data (MUST 14): its zip is there now, and each click downloads it.
      downloaded.current = next.id;
      download(urls.exportZip(next.id));
    }
  };

  return (
    <>
      <Popover opened={opened} onChange={setOpened} position="bottom-end" shadow="md">
        <Popover.Target>
          <Button variant="light" leftSection={<IconDownload size={16} />} onClick={() => setOpened((open) => !open)}>
            Export
          </Button>
        </Popover.Target>
        <Popover.Dropdown p="xs">
          <Group gap="xs" wrap="nowrap">
            <Button
              component="a"
              href={jobIds.length > 1 ? urls.exportMany(jobIds) : urls.exportCsv(jobIds[0])}
              variant="default"
              size="xs"
              disabled={!hasRows}
              onClick={() => setOpened(false)}
            >
              Benchmark CSV
            </Button>
            {blocker ? (
              <Tooltip label={blocker} multiline maw={280}>
                <Button variant="default" size="xs" leftSection={<IconFileZip size={14} />} data-disabled aria-disabled onClick={(event) => event.preventDefault()}>
                  Extended export
                </Button>
              </Tooltip>
            ) : (
              <Button
                variant="default"
                size="xs"
                leftSection={<IconFileZip size={14} />}
                onClick={() => {
                  setOpened(false);
                  setDialog(true);
                }}
              >
                Extended export
              </Button>
            )}
          </Group>
        </Popover.Dropdown>
      </Popover>
      <Modal opened={dialog} onClose={() => setDialog(false)} title="Extended export" size="lg" closeButtonProps={{ "aria-label": "Close" }}>
        {dialog ? <ExtendedExportDialog jobIds={jobIds} job={job} reused={started?.reused ?? false} onStarted={onStarted} /> : null}
      </Modal>
    </>
  );
}

interface StartedExport {
  /** The export job this page started, as the live job list has it. */
  job: JobSummary | undefined;
  reused: boolean;
  onStarted: (job: JobSummary) => void;
}

function ExtendedExportDialog({ jobIds, ...started }: { jobIds: number[] } & StartedExport) {
  const estimate = useQuery({
    queryKey: ["export-estimate", jobIds],
    // `files` changes only which files count in the server's total; the dialog adds its own.
    queryFn: () => api.exportEstimate({ jobs: jobIds, files: [] }),
  });
  if (estimate.isError) {
    return (
      <Alert color="red" icon={<IconAlertTriangle />} title="The sizes could not be estimated">
        {errorText(estimate.error)}
      </Alert>
    );
  }
  if (!estimate.data) return <Loader size="sm" />;
  return <ExportChoices jobIds={jobIds} estimate={estimate.data} {...started} />;
}

function errorText(error: unknown): string {
  if (error instanceof ApiError) return Object.values(error.errors).join("; ") || error.message;
  return String(error);
}

function ExportChoices({ jobIds, estimate, job, reused, onStarted }: { jobIds: number[]; estimate: ExportEstimate } & StartedExport) {
  const [chosen, setChosen] = useState(() => defaultChoices(estimate.files));
  const create = useCreateJob();
  const liveJobs = useLive((state) => state.jobs);
  const actions = useJobActions();
  const detail = useJob(job?.status === "done" ? job.id : null).data;

  const request = exportRequest(jobIds, estimate.files, chosen);
  const earlier = sameExports(sortedJobs(liveJobs), request).filter((item) => item.id !== job?.id);
  const running = job !== undefined && isActive(job.status);
  const mismatched = detail?.kind === "export" && detail.result && "mismatched_cases" in detail.result ? detail.result.mismatched_cases : 0;

  const start = () => create.mutate({ kind: "export", body: request }, { onSuccess: onStarted });

  return (
    <Stack gap="md">
      <Text size="sm" c="dimmed">
        {formatCount(estimate.runs)} runs, {formatCount(estimate.formulas)} distinct formulas. The sizes are estimates, before the zip compresses them.
      </Text>
      <Table verticalSpacing={6}>
        <Table.Tbody>
          {exportGroups(estimate.files).map((group) =>
            group.files.map((item, index) => (
              <Table.Tr key={item.name}>
                {index === 0 ? (
                  <Table.Td rowSpan={group.files.length} w={36}>
                    {group.choice === null ? null : (
                      <Checkbox
                        aria-label={group.files.map((member) => member.name).join(" ")}
                        checked={chosen.includes(group.choice)}
                        disabled={running}
                        onChange={(event) => {
                          const choice = group.choice as string;
                          const checked = event.currentTarget.checked;
                          setChosen((current) => (checked ? [...current, choice] : current.filter((key) => key !== choice)));
                        }}
                      />
                    )}
                  </Table.Td>
                ) : null}
                <Table.Td>
                  <FileName file={item} />
                  {group.choice === null ? (
                    <Text span size="xs" c="dimmed" ml="xs">
                      always included
                    </Text>
                  ) : null}
                </Table.Td>
                <Table.Td ta="right" c="dimmed">
                  <Text size="sm">{formatBytes(item.bytes)}</Text>
                </Table.Td>
              </Table.Tr>
            )),
          )}
          <Table.Tr>
            <Table.Td />
            <Table.Td fw={600}>Total</Table.Td>
            <Table.Td ta="right" fw={600} data-testid="export-total">
              {formatBytes(exportTotal(estimate.files, chosen))}
            </Table.Td>
          </Table.Tr>
        </Table.Tbody>
      </Table>

      {earlier.length ? (
        <Text size="sm">
          Earlier exports of this choice:{" "}
          {earlier.map((item, index) => (
            <Fragment key={item.id}>
              {index ? ", " : null}
              <Anchor component={Link} to={`/jobs/${item.id}`}>
                {item.label}
              </Anchor>
              {item.outdated ? (
                <Tooltip label="Its benchmarks or their CNF features changed after it was made">
                  <Badge color="yellow" variant="light" size="sm" ml={4}>
                    outdated
                  </Badge>
                </Tooltip>
              ) : null}
            </Fragment>
          ))}
        </Text>
      ) : null}

      {create.isError ? (
        <Alert color="red" icon={<IconAlertTriangle />} title="The export could not start">
          {errorText(create.error)}
        </Alert>
      ) : null}

      {job ? <ExportProgress job={job} reused={reused} mismatched={mismatched} onStop={() => actions.cancel.mutate(job.id)} /> : null}

      <Group justify="flex-end">
        <Button leftSection={<IconFileZip size={16} />} onClick={start} loading={create.isPending} disabled={running}>
          Start export
        </Button>
      </Group>
    </Stack>
  );
}

/** A file's name, underlined; hovering it shows what the file holds (the server's text). */
function FileName({ file }: { file: ExportFile }) {
  return (
    <Tooltip label={file.holds} multiline maw={360} position="top-start">
      <Text span size="sm" td="underline" ff="monospace" style={{ textDecorationStyle: "dotted", cursor: "help" }}>
        {file.name}
      </Text>
    </Tooltip>
  );
}

function ExportProgress({
  job,
  reused,
  mismatched,
  onStop,
}: {
  job: { id: number; label: string; status: string; progress: { current: number | null; total: number | null } };
  reused: boolean;
  mismatched: number;
  onStop: () => void;
}) {
  const link = (
    <Anchor component={Link} to={`/jobs/${job.id}`}>
      {job.label}
    </Anchor>
  );
  if (job.status === "queued" || job.status === "running" || job.status === "cancelling") {
    const { current, total } = job.progress;
    return (
      <Stack gap={6}>
        <Group justify="space-between">
          <Text size="sm">
            {link}: {job.status === "queued" ? "waiting for a free worker..." : total ? `${formatCount(current ?? 0)} of ${formatCount(total)} cases` : "starting..."}
          </Text>
          <Button size="xs" color="red" variant="light" leftSection={<IconPlayerStop size={14} />} onClick={onStop} disabled={job.status === "cancelling"}>
            Stop
          </Button>
        </Group>
        <Progress value={total ? ((current ?? 0) / total) * 100 : 0} animated striped />
      </Stack>
    );
  }
  if (job.status === "done") {
    return (
      <Alert color={mismatched ? "yellow" : "green"} icon={mismatched ? <IconAlertTriangle /> : <IconDownload />}>
        <Text size="sm">
          {reused ? (
            <>The same data was exported before, as {link}: its zip is downloading.</>
          ) : (
            <>{link} is done: its zip is downloading.</>
          )}
        </Text>
        {mismatched ? (
          <Text size="sm" mt={4}>
            {formatCount(mismatched)} {mismatched === 1 ? "case does" : "cases did"} not match the stored formula; the manifest lists them, and their CNF files are left out.
          </Text>
        ) : null}
      </Alert>
    );
  }
  return (
    <Alert color={job.status === "failed" ? "red" : "gray"} icon={<IconAlertTriangle />}>
      <Text size="sm">
        {link} ended {job.status}. Its page has the log.
      </Text>
    </Alert>
  );
}
