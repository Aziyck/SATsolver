import { Paper, SimpleGrid, Stack, Text, Title } from "@mantine/core";
import type { BenchmarkRequest, Catalog, Interpreter, RunEnvironment } from "../api/types";
import { ruleText } from "../lib/benchmark";
import { formatSeconds } from "../lib/format";
import { splitFields } from "../lib/simplify";
import { interpreterOf } from "../lib/interpreter";
import { benchmarkFields } from "../lib/params";
import { FactsList } from "./Display";
import { MachineBlock, SolverSettingsTable } from "./SolverSettingsTable";

/** Everything a benchmark ran with: run-wide settings, limit rules, the machine and each solver's options. */
export function BenchmarkSetup({
  request,
  catalog,
  environment,
  interpreter = null,
  hasSolverSeeds = true,
}: {
  request: BenchmarkRequest;
  catalog: Catalog;
  environment: RunEnvironment | null;
  /** The job summary's `interpreter`; absent or null shows Python. */
  interpreter?: Interpreter | null;
  /** False for a benchmark from before each run had a solver seed (ADR 0019): a blank seed was random then. */
  hasSolverSeeds?: boolean;
}) {
  const problems = (request.problems ?? []).map((key) => catalog.problems.find((item) => item.key === key)?.title ?? key);
  const rules = request.rules ?? [];
  const { simplify } = request;
  const simplifyLabel = (value: string) => catalog.benchmark_simplify.choices.find((choice) => choice.value === value)?.label ?? value;

  return (
    <Stack gap="lg">
      <FactsList
        facts={[
          { label: problems.length > 1 ? "Problems" : "Problem", value: problems.join(", ") },
          { label: "Segments", value: (request.segments ?? []).length },
          // The ticks of the whole benchmark; without them, each solver below shows its own switches.
          ...(simplify ? [{ label: catalog.benchmark_simplify.label, value: simplify.map(simplifyLabel).join("; ") }] : []),
          { label: "Repeats", value: request.repeats ?? 1 },
          { label: "Time limit per run", value: request.timeout === null || request.timeout === undefined ? "none" : formatSeconds(request.timeout) },
          { label: "Parallel workers", value: request.workers ?? 1 },
          { label: "Measure memory", value: request.measure_memory ? "yes, every run in its own process" : "no" },
          { label: "Run with", value: interpreterOf({ interpreter }) === "pypy" ? "PyPy" : "Python" },
          { label: "Benchmark seed", value: request.seed === null || request.seed === undefined || request.seed === "" ? "none" : String(request.seed) },
          { label: "Log level", value: request.log_level ?? "normal" },
        ]}
      />
      <div>
        <Text fw={600} size="sm" mb={4}>
          Limit rules
        </Text>
        {rules.length ? (
          rules.map((rule, index) => (
            <Text key={index} size="sm">
              {ruleText(rule, catalog)}
            </Text>
          ))
        ) : (
          <Text size="sm" c="dimmed">
            None: every solver ran every case with the time limit above.
          </Text>
        )}
      </div>
      <MachineBlock environment={environment} />
      <div>
        <Title order={4} mb="xs">
          Solvers
        </Title>
        <SimpleGrid cols={{ base: 1, lg: 2 }} spacing="md">
          {(request.solvers ?? []).map((entry, index) => {
            const known = catalog.solvers.find((item) => item.key === entry.solver);
            const spec = known && simplify ? { ...known, fields: splitFields(known.fields).own } : known;
            return (
              <Paper key={index} withBorder p="md" radius="md">
                <Text fw={650} mb="xs">
                  {entry.label || spec?.title || entry.solver}
                </Text>
                {spec ? (
                  <SolverSettingsTable spec={hasSolverSeeds ? { ...spec, fields: benchmarkFields(spec.fields) } : spec} options={entry.options} />
                ) : (
                  <Text size="sm" c="dimmed">
                    This solver is no longer available.
                  </Text>
                )}
              </Paper>
            );
          })}
        </SimpleGrid>
      </div>
    </Stack>
  );
}
