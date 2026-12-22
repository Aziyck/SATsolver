import { Alert, Badge, Button, Drawer, Group, Loader, Paper, Stack, Text } from "@mantine/core";
import { IconDownload, IconInfoCircle, IconWand } from "@tabler/icons-react";
import { useQuery } from "@tanstack/react-query";
import { useNavigate } from "react-router-dom";
import { api, urls } from "../api/client";
import type { BenchmarkRequest, BenchmarkRow, Catalog } from "../api/types";
import { entryForRow } from "../lib/benchmark";
import { formatSeconds } from "../lib/format";
import { formatValue } from "../lib/params";
import { RunStatusBadge } from "../lib/status";
import { CnfFeaturesSection } from "./CnfFeaturesSection";
import { FactsList } from "./Display";
import { SolverSettingsTable, StatsTable } from "./SolverSettingsTable";
import { AnswerView } from "./views/ProblemViews";

/** The details of one benchmark run: its facts, checks, solver settings and the answer drawn on its problem. */
export function RowDrawer({ row, missing, jobId, request, catalog, onClose }: { row: BenchmarkRow | null; missing: string[]; jobId: number; request: BenchmarkRequest; catalog: Catalog; onClose: () => void }) {
  const navigate = useNavigate();
  const sourceJob = row?.job_id ?? jobId;
  const own = row !== null && sourceJob === jobId;
  const caseQuery = useQuery({
    queryKey: ["case", sourceJob, row?.index],
    queryFn: () => api.rowCase(sourceJob, row!.index),
    enabled: row !== null,
    staleTime: Infinity,
    retry: false, // a refused row stays refused: show the reason at once
  });
  const problem = catalog.problems.find((item) => item.key === row?.problem);
  const solverSpec = catalog.solvers.find((item) => item.key === row?.solver);
  const entry = row && own ? entryForRow(request, row.index) : undefined;

  return (
    <Drawer opened={row !== null} onClose={onClose} position="right" size="xl" title={row ? <Text fw={650}>{row.case_label}</Text> : null}>
      {row && problem ? (
        <Stack gap="md">
          <Group gap="xs">
            <RunStatusBadge status={row.status} size="lg" />
            <Badge variant="default">{row.solver_label}</Badge>
            <Badge variant="default">{formatSeconds(row.elapsed)}</Badge>
            {row.verified ? (
              <Badge color="green" variant="light">
                verified
              </Badge>
            ) : null}
            {row.expected ? <Badge variant="outline">expected {row.expected}</Badge> : null}
          </Group>
          {row.error ? <Alert color="red">{row.error}</Alert> : null}
          {missing.length ? (
            <Alert color="blue" title="Incomplete run" icon={<IconInfoCircle />}>
              <Text size="sm">This run lacks: {missing.join(", ")}.</Text>
            </Alert>
          ) : null}
          {row.check_errors.length ? (
            <Alert color="red" title="Checks failed">
              {row.check_errors.map((error) => (
                <Text key={error} size="sm">
                  {error}
                </Text>
              ))}
            </Alert>
          ) : null}
          {row.rule ? (
            <Text size="sm" c="dimmed">
              Limit applied: {row.rule}
            </Text>
          ) : null}
          <FactsList
            facts={[
              { label: "Problem", value: problem.title },
              ...Object.entries(row.params)
                .filter(([name]) => name !== "problem" && name !== "benchmark")
                .map(([name, value]) => ({ label: name, value: formatValue(value) })),
              { label: "Repeat", value: row.repeat },
              // As text: a seed is typed on the Solve page without thousands separators.
              ...(row.solver_seed == null ? [] : [{ label: "Solver seed", value: String(row.solver_seed) }]),
              { label: "CNF variables", value: row.variables },
              { label: "CNF clauses", value: row.clauses },
              { label: "Time limit", value: row.timeout === null ? "none" : formatSeconds(row.timeout) },
            ]}
          />
          <CnfFeaturesSection instance={row} />
          {Object.keys(row.stats).length ? <StatsTable stats={row.stats} /> : null}
          {solverSpec ? (
            <Paper withBorder p="md" radius="md">
              <Text fw={600} size="sm" mb="xs">
                Solver settings
              </Text>
              {entry && entry.solver === row.solver ? (
                <SolverSettingsTable spec={solverSpec} options={entry.options} used={{ random_seed: row.solver_seed }} />
              ) : (
                <Text size="sm" c="dimmed">
                  This run belongs to {row.benchmark_label}; open that benchmark's Setup tab for its settings.
                </Text>
              )}
            </Paper>
          ) : null}
          <Group gap="xs">
            <Button
              leftSection={<IconWand size={16} />}
              variant="light"
              disabled={!caseQuery.data}
              onClick={() => navigate(`/solve/${row.problem}`, { state: { params: caseQuery.data?.params } })}
            >
              Open in Solve
            </Button>
            <Button component="a" href={urls.rowCnf(sourceJob, row.index)} variant="default" leftSection={<IconDownload size={16} />}>
              Download CNF
            </Button>
          </Group>
          <Paper withBorder p="md" radius="md">
            <Text fw={600} size="sm" mb="xs">
              {row.decoded ? "Answer" : "Input"}
            </Text>
            {/* A SAT run decodes unless its decoder raised (judge_answer records "decoding failed" in the checks above);
                otherwise no answer means the server dropped a large one (MAX_ROW_DECODED_CHARS) or the benchmark predates them. */}
            {row.status === "SAT" && !row.decoded && !row.check_errors.some((error) => error.startsWith("decoding failed")) ? (
              <Text size="sm" c="dimmed" mb="xs">
                This run has no stored answer: it was too large to keep, or the benchmark is older than stored answers.
              </Text>
            ) : null}
            {caseQuery.isLoading ? (
              <Loader size="sm" />
            ) : caseQuery.data ? (
              <AnswerView view={problem.result_view} visual={caseQuery.data.instance.visual} decoded={row.decoded} />
            ) : (
              <Text size="sm" c="dimmed">
                Could not rebuild this case{own ? "" : " (it belongs to another run)"}.{caseQuery.error ? ` ${caseQuery.error.message}` : ""}
              </Text>
            )}
          </Paper>
        </Stack>
      ) : null}
    </Drawer>
  );
}
