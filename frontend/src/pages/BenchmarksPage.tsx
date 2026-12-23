import { Alert, Badge, Button, Card, FileButton, Group, SimpleGrid, Stack, Text, Title } from "@mantine/core";
import { IconChartDots, IconFileImport, IconPlus } from "@tabler/icons-react";
import { skipToken, useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { useMemo, useRef } from "react";
import { useNavigate } from "react-router-dom";
import { api } from "../api/client";
import { sortedJobs, useLive } from "../api/live";
import { useCatalog } from "../api/queries";
import type { ManifestBenchmark, ManifestImport } from "../api/types";
import { JobCard } from "../components/JobsDrawer";
import { formatCount } from "../lib/format";
import { interpreterOf, PYPY_NOT_FOUND, PYPY_NOT_FOUND_NOTE } from "../lib/interpreter";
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

export default function BenchmarksPage() {
  const catalog = useCatalog().data!;
  const navigate = useNavigate();
  const jobs = useLive((state) => state.jobs);
  const queryClient = useQueryClient();
  const manifest = useMutation({
    mutationFn: importFile,
    // A failed file shows its message alone: the list of an earlier file goes first.
    onMutate: () => queryClient.removeQueries({ queryKey: MANIFEST_KEY }),
    onSuccess: (data) => queryClient.setQueryData(MANIFEST_KEY, data),
  });
  const imported = useQuery<ManifestImport>({ queryKey: MANIFEST_KEY, queryFn: skipToken, staleTime: Infinity, gcTime: Infinity }).data;
  const open = (entry: ManifestBenchmark & { blocked: null }) =>
    navigate("/benchmarks/new", { state: { imported: { label: entry.label, request: entry.request }, interpreter: interpreterOf({ interpreter: entry.request.interpreter }) } });
  // The browser fires no change event when the same file is picked again (a fixed hand-written manifest): clear the input.
  const resetFile = useRef<() => void>(null);
  const benchmarks = useMemo(() => sortedJobs(jobs).filter((job) => job.kind === "benchmark"), [jobs]);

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
        <Stack gap="xs">
          <Title order={4}>Imported benchmarks</Title>
          {imported.benchmarks.length === 0 && <Text c="dimmed">This manifest lists no benchmarks.</Text>}
          <SimpleGrid cols={{ base: 1, md: 2 }} spacing="sm">
            {imported.benchmarks.map((entry, index) => (
              <Card key={index} padding="md" data-manifest-entry data-blocked={entry.blocked !== null}>
                <Stack gap={4}>
                  <Text fw={650}>{entry.label}</Text>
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
        <Title order={4}>Start from a preset</Title>
        <SimpleGrid cols={{ base: 1, sm: 2, lg: 4 }} spacing="md">
          {catalog.presets.map((preset) => (
            <Card key={preset.key} padding="md">
              <Stack gap={6} h="100%">
                <Group gap={6}>
                  {preset.tags.map((tag) => (
                    <Badge key={tag} variant="light" size="xs" color={tag === "report" ? "gold" : "wizard"}>
                      {tag}
                    </Badge>
                  ))}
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

      <Stack gap="xs">
        <Title order={4}>Your benchmarks</Title>
        {benchmarks.length === 0 ? (
          <Card padding="xl">
            <Stack align="center" gap="xs">
              <IconChartDots size={40} stroke={1.3} />
              <Text c="dimmed">No benchmarks yet. Start one from a preset or build your own.</Text>
            </Stack>
          </Card>
        ) : (
          <SimpleGrid cols={{ base: 1, md: 2 }} spacing="sm">
            {benchmarks.map((job) => (
              <JobCard key={job.id} job={job} onOpen={() => navigate(`/benchmarks/${job.id}`)} />
            ))}
          </SimpleGrid>
        )}
      </Stack>
    </Stack>
  );
}
