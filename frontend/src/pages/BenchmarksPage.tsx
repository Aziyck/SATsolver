import { Alert, Badge, Button, Card, Checkbox, FileButton, Group, SimpleGrid, Stack, Text, Title } from "@mantine/core";
import { IconChartDots, IconFileImport, IconPlayerPlay, IconPlus } from "@tabler/icons-react";
import { skipToken, useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { useMemo, useRef, useState } from "react";
import { useNavigate } from "react-router-dom";
import { api } from "../api/client";
import { sortedJobs, useLive } from "../api/live";
import { useCatalog } from "../api/queries";
import type { ManifestBenchmark, ManifestImport } from "../api/types";
import { BenchmarkGroup } from "../components/BenchmarkGroup";
import { RunSelectedDialog } from "../components/RunSelectedDialog";
import { groupByTag, importedTitle, nextFreeTag, tagsInUse } from "../lib/benchmark";
import { formatCount } from "../lib/format";
import { interpreterOf, isLoweredWorkers, LOWERED_WORKERS_NOTE, PYPY_NOT_FOUND, PYPY_NOT_FOUND_NOTE } from "../lib/interpreter";
import { parseJson } from "../lib/json";

// FileReader, not File.text(): jsdom (the component tests) has no File.text().
function readText(file: File) {
  return new Promise<string>((resolve, reject) => {
    const reader = new FileReader();
    reader.onload = () => resolve(String(reader.result));
    reader.onerror = () => reject(new Error(`Cannot read ${file.name}.`));
    reader.readAsText(file);
  });
}

/** Read a manifest file in the browser and post its JSON; the server never receives the file itself. */
async function importFile(file: File) {
  const text = await readText(file);
  let manifest: unknown;
  try {
    manifest = parseJson(text);
  } catch {
    throw new Error(`${file.name} is not valid JSON, so it is not a manifest.`);
  }
  return api.importManifest(manifest);
}

/**
 * The imported list lives in the query cache, not in the page: the builder is another route, and the list must
 * still be there when the user comes back for the next benchmark. A reload clears it (nothing was stored).
 */
const MANIFEST_KEY = ["manifestImport"];

function RunSelectedButton({ count, disabled, onClick }: { count: number; disabled: boolean; onClick: () => void }) {
  return (
    // `disabled` is for a job list that is not there yet: a tag in use would look free.
    <Button size="xs" leftSection={<IconPlayerPlay size={14} />} disabled={disabled || count === 0} onClick={onClick}>
      Run selected{count > 0 ? ` (${count})` : ""}
    </Button>
  );
}

export default function BenchmarksPage() {
  const catalog = useCatalog().data!;
  const navigate = useNavigate();
  const jobs = useLive((state) => state.jobs);
  const jobsLoaded = useLive((state) => state.loaded);
  const queryClient = useQueryClient();
  const manifest = useMutation({
    mutationFn: importFile,
    // A failed file shows its message alone: the list of an earlier file goes first.
    onMutate: () => {
      queryClient.removeQueries({ queryKey: MANIFEST_KEY });
      setTickedEntries(new Set());
    },
    onSuccess: (data) => queryClient.setQueryData(MANIFEST_KEY, data),
  });
  const imported = useQuery<ManifestImport>({ queryKey: MANIFEST_KEY, queryFn: skipToken, staleTime: Infinity, gcTime: Infinity }).data;
  const open = (entry: ManifestBenchmark & { blocked: null }) =>
    navigate("/benchmarks/new", { state: { imported: { label: entry.label, request: entry.request }, interpreter: interpreterOf({ interpreter: entry.request.interpreter }) } });
  // The browser fires no change event when the same file is picked again (a fixed hand-written manifest): clear the input.
  const resetFile = useRef<() => void>(null);
  // The ticked benchmarks of the imported list, by their place in it.
  const [tickedEntries, setTickedEntries] = useState<ReadonlySet<number>>(new Set());
  const [manifestDialog, setManifestDialog] = useState(false);
  // A blocked benchmark cannot be ticked.
  const openEntries = (imported?.benchmarks ?? []).flatMap((entry, index) => (entry.blocked === null ? [{ entry, index }] : []));
  const selectedEntries = openEntries.filter(({ index }) => tickedEntries.has(index));
  const allEntriesTicked = openEntries.length > 0 && selectedEntries.length === openEntries.length;
  const tickEntry = (index: number, on: boolean) => {
    const next = new Set(tickedEntries);
    if (on) next.add(index);
    else next.delete(index);
    setTickedEntries(next);
  };
  const groups = useMemo(() => groupByTag(sortedJobs(jobs).filter((job) => job.kind === "benchmark")), [jobs]);

  const [ticked, setTicked] = useState<ReadonlySet<string>>(new Set());
  // The clicked preset labels that a ticked preset still has: the dialog offers the last one as the tag.
  const [clickedLabels, setClickedLabels] = useState<string[]>([]);
  // The tag the open dialog starts with; null while it is closed.
  const [dialogTag, setDialogTag] = useState<string | null>(null);
  const selected = catalog.presets.filter((preset) => ticked.has(preset.key));
  const withLabel = (label: string) => catalog.presets.filter((preset) => preset.labels.includes(label));
  const allTicked = (label: string) => withLabel(label).every((preset) => ticked.has(preset.key));

  const setTicks = (keys: string[], on: boolean, labels = clickedLabels) => {
    const next = new Set(ticked);
    for (const key of keys) {
      if (on) next.add(key);
      else next.delete(key);
    }
    setTicked(next);
    setClickedLabels(labels.filter((label) => withLabel(label).some((preset) => next.has(preset.key))));
  };
  const clickLabel = (label: string) => {
    const on = !allTicked(label);
    const others = clickedLabels.filter((other) => other !== label);
    setTicks(withLabel(label).map((preset) => preset.key), on, on ? [...others, label] : others);
  };

  return (
    <Stack gap="lg">
      <Group justify="space-between">
        <div>
          <Title order={2}>Benchmarks</Title>
          <Text c="dimmed">Sweep problem parameters, run several solvers on every instance, and compare them.</Text>
        </div>
        <Group gap="xs">
          <FileButton
            resetRef={resetFile}
            accept="application/json,.json"
            onChange={(file) => {
              if (file) manifest.mutate(file);
              resetFile.current?.();
            }}
          >
            {(props) => (
              <Button {...props} variant="default" leftSection={<IconFileImport size={16} />} loading={manifest.isPending}>
                Import manifest
              </Button>
            )}
          </FileButton>
          <Button leftSection={<IconPlus size={16} />} onClick={() => navigate("/benchmarks/new")}>
            New benchmark
          </Button>
        </Group>
      </Group>

      {manifest.isError && (
        <Alert color="red" title="Cannot import this file">
          {manifest.error.message}
        </Alert>
      )}
      {imported && (
        <Stack gap="xs" component="section" aria-labelledby="imported-benchmarks">
          <Group justify="space-between">
            <Group gap="md">
              <Title order={4} id="imported-benchmarks">
                Imported benchmarks
              </Title>
              {openEntries.length > 0 && (
                <Checkbox
                  size="xs"
                  label="Select all"
                  checked={allEntriesTicked}
                  indeterminate={!allEntriesTicked && selectedEntries.length > 0}
                  onChange={(event) => setTickedEntries(new Set(event.currentTarget.checked ? openEntries.map(({ index }) => index) : []))}
                />
              )}
            </Group>
            {openEntries.length > 0 && <RunSelectedButton count={selectedEntries.length} disabled={!jobsLoaded} onClick={() => setManifestDialog(true)} />}
          </Group>
          {imported.benchmarks.length === 0 && <Text c="dimmed">This manifest lists no benchmarks.</Text>}
          <SimpleGrid cols={{ base: 1, md: 2 }} spacing="sm">
            {imported.benchmarks.map((entry, index) => (
              <Card key={index} padding="md" data-manifest-entry data-blocked={entry.blocked !== null}>
                <Stack gap={4}>
                  <Group gap={6} wrap="nowrap" align="flex-start">
                    {entry.blocked === null && (
                      <Checkbox
                        size="xs"
                        aria-label={`Select ${entry.label}`}
                        checked={tickedEntries.has(index)}
                        onChange={(event) => tickEntry(index, event.currentTarget.checked)}
                      />
                    )}
                    <Text fw={650}>{entry.label}</Text>
                  </Group>
                  {entry.blocked !== null && (
                    <Text size="sm" c="red">
                      {entry.blocked}
                    </Text>
                  )}
                  {entry.dropped.length > 0 && (
                    <Text size="sm" c="dimmed">
                      Dropped settings: {entry.dropped.join(", ")}
                    </Text>
                  )}
                  {entry.dropped.includes(PYPY_NOT_FOUND) && (
                    <Text size="sm" c="dimmed">
                      {PYPY_NOT_FOUND_NOTE}
                    </Text>
                  )}
                  {entry.blocked === null && entry.dropped.some(isLoweredWorkers) && (
                    <Text size="sm" c="dimmed">
                      {LOWERED_WORKERS_NOTE}
                    </Text>
                  )}
                  {entry.blocked === null && (
                    <Button variant="light" size="xs" onClick={() => open(entry)} style={{ alignSelf: "flex-start" }}>
                      Open in builder
                    </Button>
                  )}
                </Stack>
              </Card>
            ))}
          </SimpleGrid>
        </Stack>
      )}

      <Stack gap="xs">
        <Group justify="space-between">
          <Title order={4}>Start from a preset</Title>
          <RunSelectedButton
            count={selected.length}
            disabled={!jobsLoaded}
            onClick={() => {
              const label = clickedLabels.at(-1);
              setDialogTag(label === undefined ? "" : nextFreeTag(label, tagsInUse(Object.values(jobs))));
            }}
          />
        </Group>
        <SimpleGrid cols={{ base: 1, sm: 2, lg: 4 }} spacing="md">
          {catalog.presets.map((preset) => (
            <Card key={preset.key} padding="md">
              <Stack gap={6} h="100%">
                <Group gap={6} wrap="nowrap" align="flex-start">
                  <Checkbox
                    size="xs"
                    aria-label={`Select ${preset.title}`}
                    checked={ticked.has(preset.key)}
                    onChange={(event) => setTicks([preset.key], event.currentTarget.checked)}
                  />
                  <Group gap={6}>
                    {preset.labels.map((label) => (
                      <Badge
                        key={label}
                        component="button"
                        type="button"
                        variant="light"
                        size="xs"
                        color={label === "report" ? "gold" : "wizard"}
                        style={{ cursor: "pointer" }}
                        title={`Tick or untick every preset with the label ${label}`}
                        aria-pressed={allTicked(label)}
                        onClick={() => clickLabel(label)}
                      >
                        {label}
                      </Badge>
                    ))}
                  </Group>
                </Group>
                <Text fw={650}>{preset.title}</Text>
                <Text size="sm" c="dimmed" style={{ flex: 1 }}>
                  {preset.description}
                </Text>
                <Text size="xs" c="dimmed">
                  {formatCount(preset.cases)} cases · {formatCount(preset.runs)} runs
                </Text>
                <Button variant="light" size="xs" onClick={() => navigate(`/benchmarks/new?preset=${preset.key}`)}>
                  Use this preset
                </Button>
              </Stack>
            </Card>
          ))}
        </SimpleGrid>
      </Stack>
      {dialogTag !== null && (
        <RunSelectedDialog
          benchmarks={selected.map(({ title, request }) => ({ title, request }))}
          initialTag={dialogTag}
          onClose={() => setDialogTag(null)}
          onStarted={() => {
            setDialogTag(null);
            setTicked(new Set());
            setClickedLabels([]);
          }}
        />
      )}

      {manifestDialog && imported && (
        <RunSelectedDialog
          benchmarks={selectedEntries.map(({ entry }) => ({ title: importedTitle(entry), request: entry.request }))}
          initialTag=""
          file={imported}
          onClose={() => setManifestDialog(false)}
          onStarted={() => {
            setManifestDialog(false);
            setTickedEntries(new Set());
          }}
        />
      )}

      <Stack gap="md">
        <Title order={4}>Your benchmarks</Title>
        {groups.length === 0 ? (
          <Card padding="xl">
            <Stack align="center" gap="xs">
              <IconChartDots size={40} stroke={1.3} />
              <Text c="dimmed">No benchmarks yet. Start one from a preset or build your own.</Text>
            </Stack>
          </Card>
        ) : (
          groups.map((group) => (
            // Without any tag, the one group needs no heading.
            <BenchmarkGroup key={group.tag ?? ""} tag={group.tag} jobs={group.jobs} heading={group.tag !== null || groups.length > 1} />
          ))
        )}
      </Stack>
    </Stack>
  );
}
