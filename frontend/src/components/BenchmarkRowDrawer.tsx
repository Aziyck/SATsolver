import { Alert, Badge, Button, Drawer, Group, Loader, Paper, Stack, Text } from "@mantine/core";
import { IconDownload, IconInfoCircle, IconWand } from "@tabler/icons-react";
import { useMutation, useQuery } from "@tanstack/react-query";
import { useNavigate } from "react-router-dom";
import { api, ApiError } from "../api/client";
import type { BenchmarkRequest, BenchmarkRow, Catalog, FormulaVersion } from "../api/types";
import { entryForRow } from "../lib/benchmark";
import { downloadBlob } from "../lib/download";
import { formatCount, formatSeconds } from "../lib/format";
import { benchmarkFields, formatValue } from "../lib/params";
import { simplifiedFacts, simplifiedRow } from "../lib/simplify";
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
  const simplified = row && simplifiedRow(row);
  // A refused row stays refused: show the reason at once. Any other failure gets the app's one retry.
  const retry = (failures: number, error: Error) => failures < 1 && !(error instanceof ApiError && error.status >= 400 && error.status < 500);
  const caseQuery = useQuery({
    queryKey: ["case", sourceJob, row?.index],
    queryFn: () => api.rowCase(sourceJob, row!.index),
    enabled: row !== null,
    staleTime: Infinity,
    retry,
  });
  const again = useQuery({
    // Under the key of its case, so that live.ts drops both when the job numbers start again.
    queryKey: ["case", sourceJob, row?.index, "simplified"],
    queryFn: ({ signal }) => api.rowSimplified(sourceJob, row!.index, signal),
    enabled: simplified !== null,
    staleTime: Infinity,
    retry,
  });
  const problem = catalog.problems.find((item) => item.key === row?.problem);
  const solverSpec = catalog.solvers.find((item) => item.key === row?.solver);
  // The run's own seed, under the name that the solver gives its seed option.
  const usedSeed = Object.fromEntries((solverSpec?.fields ?? []).filter((field) => field.kind === "seed").map((field) => [field.name, row?.solver_seed]));
  const entry = row && own ? entryForRow(request, row.index) : undefined;
  const options = row?.solver_options ?? (entry && entry.solver === row?.solver ? (entry.options ?? {}) : undefined);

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
              ...simplifiedFacts({ simplified }),
              { label: "Time limit", value: row.timeout === null ? "none" : formatSeconds(row.timeout) },
            ]}
          />
          {simplified && again.data && !again.data.matches ? (
            <Alert color="yellow" title="The simplified formula is not the one that ran" icon={<IconInfoCircle />}>
              <Text size="sm">
                Made again, it has another size: {formatCount(again.data.variables)} variables and {formatCount(again.data.clauses)} clauses. This run solved one with{" "}
                {formatCount(simplified.variables)} variables and {formatCount(simplified.clauses)} clauses, made by another version of WizSAT. The original formula is still offered below.
              </Text>
            </Alert>
          ) : null}
          <CnfFeaturesSection instance={row} note={row.stats.simplify_seconds == null ? undefined : "These are the features of the original formula, not of the simplified one."} />
          {Object.keys(row.stats).length ? <StatsTable stats={row.stats} /> : null}
          {solverSpec ? (
            <Paper withBorder p="md" radius="md">
              <Text fw={600} size="sm" mb="xs">
                Solver settings
              </Text>
              {options ? (
                <SolverSettingsTable
                  // A row without the key is from before runs had a solver seed (ADR 0019): a blank seed was random then.
                  spec={row.solver_seed === undefined ? solverSpec : { ...solverSpec, fields: benchmarkFields(solverSpec.fields) }}
                  options={options}
                  used={usedSeed}
                />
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
            <DownloadCnf key={`${sourceJob}-${row.index}`} jobId={sourceJob} index={row.index} label={simplified ? "Download original CNF" : "Download CNF"} />
            {simplified ? (
              <DownloadCnf
                key={`${sourceJob}-${row.index}-simplified`}
                jobId={sourceJob}
                index={row.index}
                version="simplified"
                label="Download simplified CNF"
                loading={again.isFetching}
                disabled={!again.data?.matches}
              />
            ) : null}
            {again.error ? (
              <Text size="sm" c="dimmed" w="100%">
                Could not make the simplified formula again. {again.error.message}
              </Text>
            ) : null}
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

/** Fetches the file instead of linking to it: the server can refuse the row, and a link would then open its raw JSON answer. */
function DownloadCnf({ jobId, index, version = "original", label, loading = false, disabled = false }: { jobId: number; index: number; version?: FormulaVersion; label: string; loading?: boolean; disabled?: boolean }) {
  const file = useMutation({
    mutationFn: () => api.rowCnf(jobId, index, version),
    onSuccess: (blob) => downloadBlob(blob, `J${jobId}_case${index + 1}${version === "simplified" ? ".simplified" : ""}.cnf`), // the name the server gives it
  });
  return (
    <>
      <Button variant="default" leftSection={<IconDownload size={16} />} loading={loading || file.isPending} disabled={disabled} onClick={() => file.mutate()}>
        {label}
      </Button>
      {file.error ? (
        <Text size="sm" c="red" w="100%" role="alert">
          {file.error.message}
        </Text>
      ) : null}
    </>
  );
}
