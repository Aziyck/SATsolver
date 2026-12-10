import { Alert, Badge, Button, Card, FileButton, Group, SimpleGrid, Stack, Text, Title } from "@mantine/core";
import { IconChartDots, IconFileImport, IconPlus } from "@tabler/icons-react";
import { useMutation } from "@tanstack/react-query";
import { useMemo, useRef } from "react";
import { useNavigate } from "react-router-dom";
import { api } from "../api/client";
import { sortedJobs, useLive } from "../api/live";
import { useCatalog } from "../api/queries";
import { JobCard } from "../components/JobsDrawer";
import { formatCount } from "../lib/format";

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
    manifest = JSON.parse(text);
  } catch {
    throw new Error(`${file.name} is not valid JSON, so it is not a manifest.`);
  }
  return api.importManifest(manifest);
}

export default function BenchmarksPage() {
  const catalog = useCatalog().data!;
  const navigate = useNavigate();
  const jobs = useLive((state) => state.jobs);
  const manifest = useMutation({ mutationFn: importFile });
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
      {manifest.data && (
        <Stack gap="xs">
          <Title order={4}>Imported benchmarks</Title>
          {manifest.data.benchmarks.length === 0 && <Text c="dimmed">This manifest lists no benchmarks.</Text>}
          <SimpleGrid cols={{ base: 1, md: 2 }} spacing="sm">
            {manifest.data.benchmarks.map((entry, index) => (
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
