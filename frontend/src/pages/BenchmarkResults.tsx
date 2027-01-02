import {
  Alert,
  Button,
  Card,
  Group,
  Loader,
  MultiSelect,
  Paper,
  Progress,
  Select,
  SimpleGrid,
  Stack,
  Switch,
  Tabs,
  Text,
  TextInput,
  Title,
  Tooltip,
  UnstyledButton,
} from "@mantine/core";
import {
  IconAlertTriangle,
  IconArrowLeft,
  IconChartLine,
  IconChevronDown,
  IconChevronUp,
  IconCopy,
  IconInfoCircle,
  IconListDetails,
  IconSettings,
  IconPlayerSkipForward,
  IconPlayerStop,
  IconRefresh,
  IconSearch,
  IconTable,
  IconTrash,
} from "@tabler/icons-react";
import { notifications } from "@mantine/notifications";
import { useQueries } from "@tanstack/react-query";
import { useVirtualizer } from "@tanstack/react-virtual";
import { type PointerEvent as ReactPointerEvent, type KeyboardEvent as ReactKeyboardEvent, type ReactNode, useCallback, useEffect, useMemo, useRef, useState } from "react";
import { Navigate, useNavigate, useParams, useSearchParams } from "react-router-dom";
import { api, ApiError } from "../api/client";
import { sortedJobs, useLive } from "../api/live";
import { jobOptions, rowsOptions, useCatalog, useJob, useJobActions, useRows } from "../api/queries";
import type { BenchmarkRequest, BenchmarkRow, Catalog, JobDetail, JobSummary } from "../api/types";
import {
  AggregateTable,
  FacetedCharts,
  StatusLegendNote,
  StatusShareChart,
  type ChartSettings,
} from "../components/charts/BenchmarkCharts";
import { MeasureSelect } from "../components/charts/MeasureSelect";
import { BenchmarkSetup } from "../components/BenchmarkSetup";
import { ExportButtons } from "../components/ExportButtons";
import { LogViewer, StatTile } from "../components/Display";
import { ImportOrigin } from "../components/ImportOrigin";
import { RowDrawer } from "../components/BenchmarkRowDrawer";
import { TagBadge, TagInput } from "../components/Tag";
import { doneOfTag, draftForCopy, isGraphSuite, mergeBenchmarks } from "../lib/benchmark";
import { gridTemplate, leastWidth, parseWidths, resized, type ColumnDef, type Widths } from "../lib/columns";
import { duration, formatCount, formatSeconds } from "../lib/format";
import { incompleteRuns, missingInformation } from "../lib/incomplete";
import { interpreterOf } from "../lib/interpreter";
import { CASE_X, defaultAxes, filterRows, runNumbers, sortByNumber, sortRows, statusCounts, suspiciousRows, formatMetric, TIME_METRIC, varyingParams, type Aggregate, type RepeatPlan, type SortKey } from "../lib/stats";
import { isActive, JobStatusBadge, RunStatusBadge } from "../lib/status";
import { usePersistentState } from "../lib/storage";

// Module level: React Query reruns a combine whose reference is stable only when a result
// changes, and shares the structure of its output, so `rows` below is rebuilt only then.
function loadedBenchmarks(results: { data?: { job_id: number; label: string; rows: BenchmarkRow[] } }[]) {
  return results.flatMap((query) => (query.data ? [{ jobId: query.data.job_id, label: query.data.label, rows: query.data.rows }] : []));
}

function loadedPlans(results: { data?: JobDetail }[]) {
  return results.flatMap(({ data }) => (data?.kind === "benchmark" ? [{ label: data.label, repeats: data.request.repeats, problems: data.request.problems }] : []));
}

// A picked benchmark is named by its number and creation time: a deleted one leaves the
// live list, and a new job that takes its number after a numbering reset has another time (#133).
const compareKey = (job: JobSummary) => `${job.id}@${job.created_at}`;

export default function BenchmarkResults() {
  const { id } = useParams();
  const jobId = Number(id);
  const navigate = useNavigate();
  const catalog = useCatalog().data!;
  const { data: job, isLoading, isError } = useJob(jobId);
  const rowsQuery = useRows(jobId);
  const actions = useJobActions();
  const liveJobs = useLive((state) => state.jobs);
  const [compare, setCompare] = useState<string[]>([]);
  const [tab, setTab] = useState<string | null>("charts");
  const [selectedRow, setSelectedRow] = useState<BenchmarkRow | null>(null);

  const otherBenchmarks = useMemo(
    () => sortedJobs(liveJobs).filter((item) => item.kind === "benchmark" && item.id !== jobId),
    [liveJobs, jobId],
  );
  const compareOptions = otherBenchmarks.map((item) => ({ value: compareKey(item), label: `${item.label}: ${item.title}` }));
  const shownCompare = compare.filter((key) => compareOptions.some((option) => option.value === key));
  const compareIds = shownCompare.map((key) => Number(key.split("@")[0]));

  // "Export" on a tag opens this page at ?tag=<tag>. It chooses the compared benchmarks once, when
  // the job list is there; after that the choice is the user's.
  const [search] = useSearchParams();
  const listLoaded = useLive((state) => state.loaded);
  const [openTag, setOpenTag] = useState(() => search.get("tag"));
  // The tag that chose them, and the benchmark whose page it did that on: the route keeps this
  // component for another benchmark.
  const [chosen, setChosen] = useState<{ tag: string; jobId: number } | null>(null);
  if (openTag !== null && listLoaded) {
    setOpenTag(null);
    // An old address: this benchmark lost the tag, for example to its rerun.
    if (liveJobs[jobId]?.tag === openTag) {
      setCompare(doneOfTag(otherBenchmarks, openTag).done.map(compareKey));
      setChosen({ tag: openTag, jobId });
    }
  }
  const leftOut =
    chosen?.jobId === jobId
      ? otherBenchmarks.filter((item) => item.tag === chosen.tag && !shownCompare.includes(compareKey(item))).sort((x, y) => x.id - y.id)
      : [];
  const compareBenchmarks = useQueries({
    queries: compareIds.map((compareId) => rowsOptions(compareId)),
    combine: loadedBenchmarks,
  });

  // The request of each benchmark in the table: the run numbers need its repeats.
  const planList = useQueries({ queries: [jobId, ...compareIds].map((planId) => jobOptions(planId)), combine: loadedPlans });
  const plans = useMemo(() => new Map<string | undefined, RepeatPlan>(planList.map((plan) => [plan.label, plan])), [planList]);

  const ownRows = useMemo(() => rowsQuery.data?.rows ?? [], [rowsQuery.data]);
  const comparing = compareIds.length > 0;
  const exportIds = [jobId, ...compareIds];
  const rows = useMemo(
    () =>
      mergeBenchmarks(
        { jobId, label: job?.label ?? "", rows: ownRows },
        compareBenchmarks,
      ),
    [jobId, job?.label, ownRows, compareBenchmarks],
  );

  // Over the merged rows, as mergeBenchmarks decides it: a compared suite shows the Problem column too.
  const suite = isGraphSuite(rows);
  const selectedMissing = useMemo(() => (selectedRow ? missingInformation(selectedRow, rows) : []), [selectedRow, rows]);

  if (isLoading) return <Loader />;
  if (job && job.kind !== "benchmark") return <Navigate to={`/jobs/${job.id}`} replace />;
  if (isError || !job) {
    return (
      <Alert color="gray" title="Benchmark not found">
        It may have been deleted.
      </Alert>
    );
  }

  const active = isActive(job.status);
  const total = job.progress.total ?? 0;
  const done = job.row_count;
  const counts = statusCounts(ownRows);
  const suspicious = suspiciousRows(ownRows);
  const runTime = ownRows.reduce((sum, row) => sum + row.elapsed, 0);

  const editAsNew = async () => {
    // The job detail carries each CNF file's length only (#255): the copy needs the full request.
    let request: BenchmarkRequest;
    try {
      request = await api.jobRequest(job);
    } catch (error) {
      notifications.show({ color: "red", title: `Could not copy ${job.label}`, message: error instanceof Error ? error.message : String(error) });
      return;
    }
    // The copy goes in the navigation state: the storage can refuse a large one, and an older draft would show (#842).
    const copy = { ...draftForCopy(catalog, request, `${job.title} (copy)`), tag: job.tag ?? undefined };
    navigate("/benchmarks/new", { state: { copy, interpreter: interpreterOf(job) } });
  };

  return (
    <Stack gap="md">
      <Group justify="space-between" align="flex-start">
        <Stack gap={4}>
          <Group gap="xs">
            <Button variant="subtle" px={6} leftSection={<IconArrowLeft size={16} />} onClick={() => navigate("/benchmarks")}>
              Benchmarks
            </Button>
            <Text c="dimmed" fw={600}>
              {job.label}
            </Text>
            <JobStatusBadge status={job.status} />
            {active ? <TagBadge tag={job.tag} /> : null}
          </Group>
          <Title order={2}>{job.title}</Title>
          <ImportOrigin origin={job.request.imported_from} />
          {active ? null : <TagEditor key={job.id} id={job.id} tag={job.tag} />}
        </Stack>
        <Group gap="xs">
          {active ? (
            <>
              <Tooltip label="Skip the unfinished runs of every case that runs now, and continue">
                <Button variant="default" leftSection={<IconPlayerSkipForward size={16} />} onClick={() => actions.skip.mutate(job.id)}>
                  Skip case
                </Button>
              </Tooltip>
              <Button color="red" variant="light" leftSection={<IconPlayerStop size={16} />} onClick={() => actions.cancel.mutate(job.id)}>
                Stop
              </Button>
            </>
          ) : (
            <>
              <Button variant="default" leftSection={<IconRefresh size={16} />} onClick={() => actions.rerun.mutate(job.id, { onSuccess: (next) => navigate(`/benchmarks/${next.id}`) })}>
                Rerun
              </Button>
              <Button variant="default" leftSection={<IconCopy size={16} />} onClick={editAsNew}>
                Edit as new
              </Button>
            </>
          )}
          <ExportButtons jobIds={exportIds} hasRows={done > 0} />
          {!active ? (
            <Tooltip label="Delete this benchmark and its results">
              <Button variant="subtle" color="red" aria-label="Delete benchmark" onClick={() => actions.remove.mutate(job.id, { onSuccess: () => navigate("/benchmarks") })}>
                <IconTrash size={16} />
              </Button>
            </Tooltip>
          ) : null}
        </Group>
      </Group>

      {active ? (
        <Card padding="md">
          <Group justify="space-between" mb={6}>
            <Text size="sm">
              {job.status !== "queued"
                ? `${formatCount(done)} of ${formatCount(total)} runs`
                : job.tag
                  ? "Waiting for a free worker, or for another tagged benchmark to end..."
                  : "Waiting for a free worker..."}
            </Text>
            <Text size="sm" c="dimmed">
              {formatSeconds(duration(job.started_at, null))}
            </Text>
          </Group>
          <Progress value={total ? (done / total) * 100 : 0} size="lg" animated striped />
        </Card>
      ) : null}
      {job.status === "failed" ? (
        <Alert color="red" title="The benchmark failed" icon={<IconAlertTriangle />}>
          {job.error}
        </Alert>
      ) : null}

      <SimpleGrid cols={{ base: 2, sm: 3, lg: 6 }} spacing="sm">
        <StatTile label="Runs" value={`${formatCount(done)}${total ? ` / ${formatCount(total)}` : ""}`} />
        <StatTile label="SAT" value={formatCount(counts.SAT ?? 0)} />
        <StatTile label="UNSAT" value={formatCount(counts.UNSAT ?? 0)} />
        <StatTile label="No answer" value={formatCount((counts.UNKNOWN ?? 0) + (counts.TIMEOUT ?? 0))} hint="UNKNOWN + TIMEOUT" />
        <StatTile label="Skipped / errors" value={`${formatCount(counts.SKIPPED ?? 0)} / ${formatCount(counts.ERROR ?? 0)}`} />
        <StatTile label="Run time" value={formatSeconds(runTime)} />
      </SimpleGrid>

      {suspicious.length ? (
        <Alert color="red" icon={<IconAlertTriangle />} title={`${suspicious.length} suspicious result${suspicious.length > 1 ? "s" : ""}`}>
          A model failed verification or an answer contradicts the generator's guarantee (for example UNSAT on a planted SAT formula).
          Open them in the Runs tab.
        </Alert>
      ) : null}

      <Group gap="xs" align="flex-end">
        <MultiSelect
          label="Compare with other benchmarks"
          placeholder={otherBenchmarks.length ? "Add benchmarks to overlay" : "No other benchmarks yet"}
          data={compareOptions}
          value={shownCompare}
          onChange={setCompare}
          clearable
          searchable
          style={{ flex: 1, maxWidth: 560 }}
        />
      </Group>
      {chosen && leftOut.length ? (
        <Alert color="yellow" icon={<IconInfoCircle />}>
          Left out of the tag "{chosen.tag}": {leftOut.map((item) => `${item.label} (${item.status})`).join(", ")}.
        </Alert>
      ) : null}

      <Tabs value={tab} onChange={setTab} keepMounted={false}>
        <Tabs.List>
          <Tabs.Tab value="charts" leftSection={<IconChartLine size={16} />}>
            Charts
          </Tabs.Tab>
          <Tabs.Tab value="runs" leftSection={<IconTable size={16} />}>
            Runs ({formatCount(rows.length)})
          </Tabs.Tab>
          <Tabs.Tab value="setup" leftSection={<IconSettings size={16} />}>
            Setup
          </Tabs.Tab>
          <Tabs.Tab value="log" leftSection={<IconListDetails size={16} />}>
            Log
          </Tabs.Tab>
        </Tabs.List>
        <Tabs.Panel value="charts" pt="md">
          {rows.length ? <ChartsPanel rows={rows} comparing={comparing} /> : <EmptyRows active={active} />}
        </Tabs.Panel>
        <Tabs.Panel value="runs" pt="md">
          {rows.length ? <RunsTable rows={rows} plans={plans} catalog={catalog} showBenchmark={comparing} showProblem={suite} onSelect={setSelectedRow} /> : <EmptyRows active={active} />}
        </Tabs.Panel>
        <Tabs.Panel value="setup" pt="md">
          {/* Only the rows tell whether the runs had a solver seed, so the tab waits for them. */}
          {rowsQuery.isPending ? (
            <Loader size="sm" />
          ) : (
            <BenchmarkSetup
              request={job.request}
              catalog={catalog}
              environment={job.environment}
              interpreter={job.interpreter}
              hasSolverSeeds={ownRows.every((row) => row.solver_seed !== undefined)}
            />
          )}
        </Tabs.Panel>
        <Tabs.Panel value="log" pt="md">
          <LogViewer jobId={jobId} initial={job.logs} height={480} />
        </Tabs.Panel>
      </Tabs>

      <RowDrawer row={selectedRow} missing={selectedMissing} jobId={jobId} request={job.request} catalog={catalog} onClose={() => setSelectedRow(null)} />
    </Stack>
  );
}

/** Set, change or remove the tag of a finished benchmark: an empty field removes it. */
function TagEditor({ id, tag }: { id: number; tag: string | null }) {
  const { setTag } = useJobActions();
  // null: nothing typed, so the field follows the saved tag, also when another tab changes it.
  const [typed, setTyped] = useState<string | null>(null);
  const value = typed ?? tag ?? "";
  const next = value.trim() || null;
  const { error, isPending } = setTag;
  return (
    <form
      onSubmit={(event) => {
        event.preventDefault();
        if (next !== tag && !isPending) setTag.mutate({ id, tag: next }, { onSuccess: () => setTyped(null) });
      }}
    >
      <Group gap="xs" align="flex-start">
        <TagInput
          size="xs"
          aria-label="Tag"
          placeholder="No tag"
          w={260}
          value={value}
          readOnly={isPending}
          onChange={(text) => {
            setTag.reset();
            setTyped(text);
          }}
          error={error ? (error instanceof ApiError && error.errors.tag) || error.message : undefined}
        />
        <Button type="submit" size="xs" variant="default" disabled={next === tag} loading={isPending}>
          Save tag
        </Button>
      </Group>
    </form>
  );
}

function EmptyRows({ active }: { active: boolean }) {
  return (
    <Paper withBorder p="xl" radius="md">
      <Text c="dimmed" ta="center">
        {active ? "Results appear here as soon as the first run finishes." : "This benchmark produced no rows."}
      </Text>
    </Paper>
  );
}

function ChartsPanel({ rows, comparing }: { rows: BenchmarkRow[]; comparing: boolean }) {
  const varying = useMemo(() => varyingParams(rows), [rows]);
  const { x: defaultX, facet: defaultFacet } = useMemo(() => defaultAxes(varying), [varying]);
  const [settings, setSettings] = useState<ChartSettings>({ x: defaultX, facet: defaultFacet, metric: TIME_METRIC, aggregate: "median", log: false });
  const [shareSeries, setShareSeries] = useState<string | null>(null);

  useEffect(() => {
    // Rows stream in live: adopt sensible defaults until the chosen axis exists.
    // eslint-disable-next-line react-hooks/set-state-in-effect -- rows stream in: defaults are adopted until the chosen axis exists
    setSettings((current) =>
      current.x !== CASE_X && varying.some((item) => item.name === current.x) ? current : { ...current, x: defaultX, facet: defaultFacet },
    );
  }, [defaultX, defaultFacet, varying]);

  const seriesOf = useCallback((row: BenchmarkRow) => (comparing ? `${row.benchmark_label} ${row.solver_label}` : row.solver_label), [comparing]);
  const seriesOrder = useMemo(() => {
    const order: string[] = [];
    rows.forEach((row) => {
      const key = seriesOf(row);
      if (!order.includes(key)) order.push(key);
    });
    return order;
  }, [rows, seriesOf]);
  const shareKey = shareSeries && seriesOrder.includes(shareSeries) ? shareSeries : seriesOrder[0];
  const shareRows = rows.filter((row) => seriesOf(row) === shareKey);

  const xOptions = [
    ...varying.filter((item) => item.name !== "seed").map((item) => ({ value: item.name, label: item.name })),
    { value: CASE_X, label: "each case" },
  ];
  const facetOptions = varying
    .filter((item) => item.name !== settings.x && item.name !== "seed" && item.values.length <= 6)
    .map((item) => ({ value: item.name, label: `${item.name} (${item.values.length})` }));

  return (
    <Stack gap="md">
      <Group gap="sm" align="flex-end" wrap="wrap">
        <Select label="X axis" data={xOptions} value={settings.x} onChange={(x) => x && setSettings({ ...settings, x, facet: settings.facet === x ? null : settings.facet })} allowDeselect={false} w={170} />
        <Select label="Split into panels by" placeholder="none" data={facetOptions} value={settings.facet} onChange={(facet) => setSettings({ ...settings, facet })} clearable w={200} />
        <MeasureSelect value={settings.metric} onChange={(metric) => setSettings({ ...settings, metric })} />
        <Select
          label="Summary"
          data={[
            { value: "median", label: "Median" },
            { value: "mean", label: "Mean" },
            { value: "min", label: "Minimum" },
            { value: "max", label: "Maximum" },
          ]}
          value={settings.aggregate}
          onChange={(aggregate) => aggregate && setSettings({ ...settings, aggregate: aggregate as Aggregate })}
          allowDeselect={false}
          w={130}
        />
        <Switch label="Log scale" checked={settings.log} onChange={(event) => setSettings({ ...settings, log: event.currentTarget.checked })} mb={8} />
      </Group>
      {settings.x !== CASE_X && varying.filter((item) => item.name !== settings.x && item.name !== settings.facet && item.name !== "seed").length ? (
        <Text size="xs" c="dimmed">
          Each point summarises all runs that share the X value
          {settings.facet ? " and panel" : ""}; other parameters (
          {varying
            .filter((item) => item.name !== settings.x && item.name !== settings.facet && item.name !== "seed")
            .map((item) => item.name)
            .join(", ")}
          ) are pooled. Split into panels to separate them.
        </Text>
      ) : null}
      <FacetedCharts rows={rows} settings={settings} seriesOf={seriesOf} seriesOrder={seriesOrder} />

      <Paper withBorder p="md" radius="md">
        <Group justify="space-between" mb="xs">
          <Text fw={600} size="sm">
            Answers by {settings.x === CASE_X ? "case" : settings.x}
          </Text>
          <Select size="xs" data={seriesOrder} value={shareKey} onChange={setShareSeries} allowDeselect={false} w={220} aria-label="Solver for the answer chart" />
        </Group>
        <StatusShareChart rows={shareRows} x={settings.x} title="" />
        <StatusLegendNote />
      </Paper>

      <Paper withBorder p="md" radius="md">
        <Text fw={600} size="sm" mb="xs">
          Table view
        </Text>
        <AggregateTable rows={rows} settings={settings} seriesOf={seriesOf} />
      </Paper>
    </Stack>
  );
}

const COLUMN_WIDTHS_KEY = "wizsat.runsTable.columnWidths";
const COLUMN_GAP = 8;

function RunsTable({
  rows,
  plans,
  catalog,
  showBenchmark,
  showProblem,
  onSelect,
}: {
  rows: BenchmarkRow[];
  plans: ReadonlyMap<string | undefined, RepeatPlan>;
  catalog: Catalog;
  showBenchmark: boolean;
  showProblem: boolean;
  onSelect: (row: BenchmarkRow) => void;
}) {
  const [statusFilter, setStatusFilter] = useState<string[]>([]);
  const [solverFilter, setSolverFilter] = useState<string[]>([]);
  const [query, setQuery] = useState("");
  const [onlySuspicious, setOnlySuspicious] = useState(false);
  const [sort, setSort] = useState<{ key: SortKey; desc: boolean }>({ key: "index", desc: false });
  const suspicious = useMemo(() => new Set(suspiciousRows(rows)), [rows]);
  const numbers = useMemo(() => runNumbers(rows, plans), [rows, plans]);
  const hasRepeats = useMemo(() => [...numbers.values()].some((number) => number.repeat > 0), [numbers]);
  const incomplete = useMemo(() => incompleteRuns(rows), [rows]);
  const solvers = useMemo(() => [...new Set(rows.map((row) => row.solver_label))], [rows]);
  const statuses = useMemo(() => [...new Set(rows.map((row) => row.status))], [rows]);

  const filtered = useMemo(
    () => {
      const kept = filterRows(rows, { statuses: statusFilter, solvers: solverFilter, query, onlySuspicious });
      return sort.key === "index" ? sortByNumber(kept, numbers, sort.desc) : sortRows(kept, sort.key, sort.desc);
    },
    [rows, numbers, statusFilter, solverFilter, query, onlySuspicious, sort],
  );

  const parent = useRef<HTMLDivElement | null>(null);
  const virtualizer = useVirtualizer({ count: filtered.length, getScrollElement: () => parent.current, estimateSize: () => 37, overscan: 12 });
  const problemTitle = (key: string) => catalog.problems.find((problem) => problem.key === key)?.title ?? key;
  const statColumns = useMemo(() => catalog.stats.filter((spec) => spec.chart), [catalog.stats]);

  const columnDefs = useMemo<ColumnDef[]>(
    () => [
      { id: "index", track: "60px", width: 60 },
      ...(showBenchmark ? [{ id: "benchmark", track: "90px", width: 90 }] : []),
      ...(showProblem ? [{ id: "problem", track: "130px", width: 130 }] : []),
      { id: "case_label", track: "minmax(180px, 2fr)", width: 240 },
      { id: "solver_label", track: "minmax(110px, 1fr)", width: 130 },
      { id: "status", track: "90px", width: 90 },
      { id: "elapsed", track: "90px", width: 90 },
      ...statColumns.map((spec) => ({ id: spec.key, track: "minmax(72px, 100px)", width: 100 })),
    ],
    [showBenchmark, showProblem, statColumns],
  );
  const [storedWidths, setStoredWidths] = usePersistentState<unknown>(COLUMN_WIDTHS_KEY, () => ({}));
  const widths = parseWidths(storedWidths);
  const columns = gridTemplate(columnDefs, widths);
  // Once a column has a width in pixels, the rows are as wide as the columns, and the table scrolls sideways.
  const spacing = COLUMN_GAP * (columnDefs.length - 1) + 24;
  const isResized = columnDefs.some((column) => widths[column.id] !== undefined);
  const rowWidth = isResized ? columnDefs.reduce((total, column) => total + (widths[column.id] ?? column.width), 0) + spacing : undefined;
  // Before that, on a narrow page: without it the cells run past the end of the row, and its line stops early.
  const rowMinWidth = isResized ? "100%" : `max(100%, ${leastWidth(columnDefs) + spacing}px)`;
  const headerRow = useRef<HTMLDivElement | null>(null);

  // Measure every header first, so the columns that were "fr" keep the width the user sees.
  const measuredWidths = (): Widths => {
    const cells = headerRow.current ? [...headerRow.current.children] : [];
    return Object.fromEntries(columnDefs.map((column, index) => [column.id, cells[index]?.getBoundingClientRect().width ?? column.width]));
  };
  const startDrag = (id: string, event: ReactPointerEvent<HTMLDivElement>) => {
    event.preventDefault();
    const base = measuredWidths();
    const startX = event.clientX;
    const move = (moveEvent: PointerEvent) => setStoredWidths(resized(base, id, base[id] + moveEvent.clientX - startX));
    const stop = () => {
      window.removeEventListener("pointermove", move);
      window.removeEventListener("pointerup", stop);
    };
    window.addEventListener("pointermove", move);
    window.addEventListener("pointerup", stop);
  };
  const resizeByKey = (id: string, event: ReactKeyboardEvent<HTMLDivElement>) => {
    const step = event.key === "ArrowRight" ? 16 : event.key === "ArrowLeft" ? -16 : 0;
    if (!step) return;
    event.preventDefault();
    const base = measuredWidths();
    setStoredWidths(resized(base, id, base[id] + step));
  };

  const columnHeader = (id: string, label: string, content: ReactNode, sortable: boolean) => (
    <div
      role="columnheader"
      key={id}
      title={label}
      aria-sort={!sortable ? undefined : sort.key === id ? (sort.desc ? "descending" : "ascending") : "none"}
      style={{ position: "relative", minWidth: 0 }}
    >
      {content}
      <div
        role="separator"
        aria-orientation="vertical"
        aria-label={`Resize the ${label} column`}
        tabIndex={0}
        className="wz-col-resize"
        onPointerDown={(event) => startDrag(id, event)}
        onKeyDown={(event) => resizeByKey(id, event)}
        onDoubleClick={() => setStoredWidths({})}
      />
    </div>
  );
  const header = (key: SortKey, label: string, align: "left" | "right" = "left") =>
    columnHeader(
      key,
      label,
      <UnstyledButton onClick={() => setSort({ key, desc: sort.key === key ? !sort.desc : key !== "index" && key !== "case_label" })} style={{ display: "block", fontWeight: 600, fontSize: 13, textAlign: align, width: "100%" }}>
        <Group gap={2} justify={align === "right" ? "flex-end" : "flex-start"} wrap="nowrap">
          <span className="wz-ellipsis">{label}</span>
          {sort.key === key ? sort.desc ? <IconChevronDown size={12} style={{ flexShrink: 0 }} /> : <IconChevronUp size={12} style={{ flexShrink: 0 }} /> : null}
        </Group>
      </UnstyledButton>,
      true,
    );
  const plainHeader = (id: string, label: string) =>
    columnHeader(
      id,
      label,
      <div className="wz-ellipsis" style={{ fontWeight: 600, fontSize: 13 }}>
        {label}
      </div>,
      false,
    );

  return (
    <Stack gap="sm">
      <Group gap="sm" align="flex-end">
        <TextInput placeholder="Search cases" leftSection={<IconSearch size={14} />} value={query} onChange={(event) => setQuery(event.currentTarget.value)} w={220} aria-label="Search cases" />
        <MultiSelect placeholder="Status" data={statuses} value={statusFilter} onChange={setStatusFilter} clearable w={220} />
        <MultiSelect placeholder="Solver" data={solvers} value={solverFilter} onChange={setSolverFilter} clearable w={260} />
        <Switch label="Only suspicious" checked={onlySuspicious} onChange={(event) => setOnlySuspicious(event.currentTarget.checked)} mb={8} disabled={!suspicious.size} />
        <Text size="sm" c="dimmed" ml="auto">
          {formatCount(filtered.length)} runs
        </Text>
      </Group>
      {hasRepeats ? (
        <Text size="xs" c="dimmed">
          In the # column, 1.2 means instance 1, repeat 2. The repeats of an instance run the same formula.
        </Text>
      ) : null}
      {/* A virtualised list styled as a table; the ARIA roles give it table semantics. */}
      <Paper withBorder radius="md" style={{ overflow: "hidden" }} role="table" aria-label="Solver runs" aria-rowcount={filtered.length + 1}>
        <div ref={parent} style={{ height: 520, overflow: "auto" }}>
          <div ref={headerRow} role="row" aria-rowindex={1} style={{ position: "sticky", top: 0, zIndex: 2, background: "var(--mantine-color-body)", display: "grid", gridTemplateColumns: columns, gap: COLUMN_GAP, padding: "8px 12px", borderBottom: "1px solid var(--wz-hairline)", width: rowWidth, minWidth: rowMinWidth }} className="wz-num">
            {header("index", "#")}
            {showBenchmark ? plainHeader("benchmark", "Benchmark") : null}
            {showProblem ? plainHeader("problem", "Problem") : null}
            {header("case_label", "Case")}
            {header("solver_label", "Solver")}
            {header("status", "Answer")}
            {header("elapsed", "Time", "right")}
            {statColumns.map((spec) => header(spec.key, spec.label, "right"))}
          </div>
          <div role="rowgroup" style={{ height: virtualizer.getTotalSize(), position: "relative", width: rowWidth, minWidth: rowMinWidth }}>
            {virtualizer.getVirtualItems().map((item) => {
              const row = filtered[item.index];
              const flag = suspicious.has(row);
              const missing = incomplete.get(row);
              const number = numbers.get(row)!;
              return (
                <div
                  key={item.key}
                  className="wz-table-row wz-num"
                  onClick={() => onSelect(row)}
                  role="row"
                  aria-rowindex={item.index + 2}
                  aria-label={`Run ${number.text}: ${row.case_label}, ${row.solver_label}, ${row.status}. Press Enter for details.`}
                  tabIndex={0}
                  onKeyDown={(event) => event.key === "Enter" && onSelect(row)}
                  style={{
                    position: "absolute",
                    top: 0,
                    left: 0,
                    right: 0,
                    height: 37,
                    transform: `translateY(${item.start}px)`,
                    display: "grid",
                    gridTemplateColumns: columns,
                    gap: COLUMN_GAP,
                    alignItems: "center",
                    padding: "0 12px",
                    borderBottom: "1px solid var(--wz-hairline)",
                    fontSize: 13,
                  }}
                >
                  <Cell>
                    <span title={number.title}>{number.text}</span>
                  </Cell>
                  {showBenchmark ? <Cell>{row.benchmark_label}</Cell> : null}
                  {showProblem ? (
                    <Cell>
                      <Text size="sm" truncate>
                        {problemTitle(row.problem)}
                      </Text>
                    </Cell>
                  ) : null}
                  <Cell>
                    <Text size="sm" truncate title={row.case_label}>
                      {row.case_label}
                    </Text>
                  </Cell>
                  <Cell>
                    <Text size="sm" truncate>
                      {row.solver_label}
                    </Text>
                  </Cell>
                  <Cell>
                    <Group gap={4} wrap="nowrap">
                      <RunStatusBadge status={row.status} size="xs" />
                      {flag ? <IconAlertTriangle size={14} color="var(--mantine-color-red-6)" aria-label="Suspicious answer" /> : null}
                      {missing ? (
                        <Tooltip label={`Missing: ${missing.join(", ")}`} withArrow>
                          <IconInfoCircle size={14} color="var(--mantine-color-blue-6)" aria-label={`Incomplete run, missing: ${missing.join(", ")}`} />
                        </Tooltip>
                      ) : null}
                    </Group>
                  </Cell>
                  <Cell right>{formatSeconds(row.elapsed)}</Cell>
                  {statColumns.map((spec) => (
                    <Cell key={spec.key} right>
                      {formatMetric(catalog.stats, spec.key, typeof row.stats[spec.key] === "number" ? (row.stats[spec.key] as number) : null)}
                    </Cell>
                  ))}
                </div>
              );
            })}
          </div>
        </div>
      </Paper>
    </Stack>
  );
}

function Cell({ children, right = false }: { children: ReactNode; right?: boolean }) {
  return (
    <div role="cell" style={{ minWidth: 0, textAlign: right ? "right" : undefined, whiteSpace: "nowrap", overflow: "hidden", textOverflow: "ellipsis" }}>
      {children}
    </div>
  );
}
