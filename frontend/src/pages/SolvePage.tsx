import {
  Alert,
  Badge,
  Box,
  Button,
  Card,
  Grid,
  Group,
  Loader,
  SegmentedControl,
  Stack,
  Text,
  Title,
  Tooltip,
} from "@mantine/core";
import { useDebouncedValue, useElementSize, useHotkeys } from "@mantine/hooks";
import { notifications } from "@mantine/notifications";
import { IconArrowLeft, IconCirclePlus, IconDice5, IconFileCode, IconPlayerPlay } from "@tabler/icons-react";
import { keepPreviousData, useQuery } from "@tanstack/react-query";
import { useEffect, useMemo, useRef, useState, type CSSProperties } from "react";
import { useLocation, useNavigate, useParams, useSearchParams } from "react-router-dom";
import { api, ApiError } from "../api/client";
import { sortedJobs, useLive } from "../api/live";
import { useCatalog, useCreateJob, useJob } from "../api/queries";
import type { Interpreter, JobDetail, ProblemSpec, SolveRequest } from "../api/types";
import { EstimateBadge } from "../components/Display";
import { CompactHelp, ParamForm } from "../components/fields/ParamForm";
import { JobCard } from "../components/JobsDrawer";
import { ProblemCards, ProblemInfo } from "../components/ProblemPicker";
import { SimplifyPanel } from "../components/SimplifyPanel";
import { SolveResultPanel } from "../components/SolveResultPanel";
import { SolverPanel, type SolverSettings } from "../components/SolverPanel";
import { AnswerView } from "../components/views/ProblemViews";
import { GraphView } from "../components/views/GraphView";
import { edgesAsText, formatEdges, parseEdges, toggleEdge } from "../lib/edges";
import { effectiveInterpreter, interpreterOf } from "../lib/interpreter";
import { changedOptions, visibleValues, withDefaults, withStoredValues, type Values } from "../lib/params";
import { allOff, chosenIn, sentSwitches, simplifyValues, splitFields } from "../lib/simplify";
import { usePersistentState } from "../lib/storage";

const SHORTCUT = /Mac|iPhone|iPad/.test(navigator.platform) ? "Cmd+Enter" : "Ctrl+Enter";
// New key (#973): the old "wizsat.solve.solver" stored every solver's defaults and cannot tell them from user choices.
export const SOLVER_SETTINGS_KEY = "wizsat.solve.solver.v2";

function initialSolverSettings(timeout: number): SolverSettings {
  return {
    solver: "cdcl",
    options: {},
    timeout,
    logLevel: "normal",
  };
}

function withKey(record: Record<string, Values>, key: string, values: Values): Record<string, Values> {
  const next = { ...record };
  if (Object.keys(values).length) next[key] = values;
  else delete next[key];
  return next;
}

export default function SolvePage() {
  const { problem: problemKey } = useParams();
  const [search, setSearch] = useSearchParams();
  const navigate = useNavigate();
  const catalog = useCatalog().data!;
  const problem = catalog.problems.find((item) => item.key === problemKey);
  const jobParam = Number(search.get("job")) || null;

  // Not stored with the other settings: a new visit starts on Python, the interpreter of reported results (INTERP-3).
  const [interpreter, setInterpreter] = useState<Interpreter>("python");
  const [allValues, setAllValues, valuesNotKept] = usePersistentState<Record<string, Values>>("wizsat.solve.values", () => ({}));
  const [settings, setSettings] = usePersistentState<SolverSettings>(SOLVER_SETTINGS_KEY, () =>
    initialSolverSettings(catalog.defaults.solve_timeout),
  );
  const solverSpec = catalog.solvers.find((solver) => solver.key === settings.solver) ?? catalog.solvers[0];
  const values = useMemo(() => (problem ? withDefaults(problem.fields, allValues[problem.key]) : {}), [problem, allValues]);
  const setValue = (name: string, value: unknown) => {
    if (!problem) return;
    setAllValues((current) => withKey(current, problem.key, changedOptions(problem.fields, { ...current[problem.key], [name]: value })));
    setSubmitErrors({});
  };

  const [submitErrors, setSubmitErrors] = useState<Record<string, string>>({});
  const [view, setView] = useState<"preview" | "result">(jobParam ? "result" : "preview");

  // "Open in Solve" from a benchmark row passes the case parameters as router state.
  const location = useLocation();
  useEffect(() => {
    const state = location.state as { params?: Record<string, unknown> } | null;
    if (!problem || !state?.params) return;
    setAllValues((current) =>
      withKey(current, problem.key, changedOptions(problem.fields, withStoredValues(problem.fields, current[problem.key], state.params ?? {}))),
    );
    // eslint-disable-next-line react-hooks/set-state-in-effect -- router state from "Open in Solve" is applied once, then cleared
    setView("preview");
    navigate(location.pathname, { replace: true, state: null });
  }, [location.state, location.pathname, problem, setAllValues, navigate]);
  useEffect(() => {
    // eslint-disable-next-line react-hooks/set-state-in-effect -- a job id in the address switches to its result
    if (jobParam) setView("result");
  }, [jobParam]);

  const payload = useMemo(() => (problem ? visibleValues(problem.fields, values) : {}), [problem, values]);
  const [debouncedPayload] = useDebouncedValue(payload, 350);
  const preview = useQuery({
    queryKey: ["preview", problem?.key, JSON.stringify(debouncedPayload)],
    queryFn: () => api.preview(problem!.key, debouncedPayload),
    enabled: Boolean(problem),
    placeholderData: keepPreviousData,
    retry: false,
  });
  const previewErrors = preview.error instanceof ApiError ? preview.error.errors : {};
  const errors = { ...previewErrors, ...submitErrors };

  const createJob = useCreateJob();
  const resultColumn = useRef<HTMLDivElement>(null);
  const submit = (kind: "solve" | "generate") => {
    if (!problem) return;
    const body =
      kind === "solve"
        ? {
            problem: problem.key,
            params: payload,
            solver: solverSpec.key,
            options: visibleValues(solverSpec.fields, {
              ...withDefaults(splitFields(solverSpec.fields).own, settings.options[solverSpec.key]),
              ...simplifyValues(solverSpec.fields, settings.simplify),
            }),
            timeout: settings.timeout === "" ? null : settings.timeout,
            log_level: settings.logLevel,
            interpreter: effectiveInterpreter(interpreter, catalog.interpreters.pypy.available),
          }
        : { problem: problem.key, params: payload, simplify: sentSwitches(solverSpec.fields, settings.simplify) };
    createJob.mutate(
      { kind, body },
      {
        onSuccess: (job) => {
          setSubmitErrors({});
          setSearch({ job: String(job.id) });
          setView("result");
          // One column (phones, narrow windows): the result is below the form, so bring it into view.
          if (window.matchMedia("(max-width: 61.99em)").matches) {
            window.setTimeout(() => resultColumn.current?.scrollIntoView({ behavior: "smooth", block: "start" }), 50);
          }
        },
        onError: (error) => setSubmitErrors(error instanceof ApiError ? { ...error.errors, _: Object.keys(error.errors).length ? "" : error.message } : { _: String(error) }),
      },
    );
  };

  const loadValues = (key: string, params: Values) => {
    const fields = catalog.problems.find((item) => item.key === key)?.fields ?? [];
    setAllValues((current) => withKey(current, key, changedOptions(fields, withStoredValues(fields, current[key], params))));
  };

  const editFromJob = async (job: JobDetail) => {
    const key = job.problems[0];
    if (!key || (job.kind !== "solve" && job.kind !== "generate")) return;
    // The job detail carries a CNF text's length only (A4): the full request comes from its own endpoint.
    let request: SolveRequest;
    try {
      request = await api.jobRequest(job);
    } catch (error) {
      notifications.show({ color: "red", title: `Could not load ${job.label} for editing`, message: error instanceof Error ? error.message : String(error) });
      return;
    }
    loadValues(key, request.params);
    setInterpreter(interpreterOf(job));
    if (request.solver) {
      const solver = request.solver;
      const fields = catalog.solvers.find((item) => item.key === solver)?.fields ?? [];
      const own = splitFields(fields).own;
      setSettings((current) => ({
        ...current,
        solver,
        options: withKey(current.options, solver, changedOptions(own, withStoredValues(own, current.options[solver], request.options ?? {}))),
        simplify: chosenIn(fields, request.options ?? {}),
        timeout: request.timeout ?? "",
        logLevel: request.log_level ?? current.logLevel,
      }));
    } else {
      // An encode job names no solver: its switches go to the selected one.
      setSettings((current) => {
        const fields = catalog.solvers.find((item) => item.key === current.solver)?.fields ?? [];
        return { ...current, simplify: chosenIn(fields, request.simplify ?? allOff(fields)) };
      });
    }
    setView("preview");
  };

  const openAs = (key: string, params: Record<string, unknown>) => {
    loadValues(key, params);
    navigate(`/solve/${key}`);
    setView("preview");
  };

  // "Edit" on the full job page (/jobs/:id) sends the job id as router state.
  const editJobId = (location.state as { editJob?: number } | null)?.editJob ?? null;
  const editJob = useJob(editJobId);
  useEffect(() => {
    if (!editJobId || !editJob.data) return;
    // eslint-disable-next-line react-hooks/set-state-in-effect -- the job to edit arrives through a query; applied once, then cleared
    void editFromJob(editJob.data);
    navigate(location.pathname, { replace: true, state: null });
  }, [editJobId, editJob.data]); // eslint-disable-line react-hooks/exhaustive-deps

  // Ctrl/Cmd+Enter solves from anywhere on the page, including inside inputs.
  useHotkeys([["mod+Enter", () => problem && !createJob.isPending && !preview.data?.too_large && submit("solve")]], []);
  const { ref: barRef, height: barHeight } = useElementSize();

  const jobs = useLive((state) => state.jobs);
  const recent = useMemo(
    () => sortedJobs(jobs).filter((job) => (job.kind === "solve" || job.kind === "generate") && (!problem || job.problems[0] === problem.key)).slice(0, 6),
    [jobs, problem],
  );

  if (!problem) {
    return (
      <Stack gap="lg">
        <div>
          <Title order={2}>What do you want to solve?</Title>
          <Text c="dimmed">
            Pick a problem. WizSAT encodes it as a CNF formula, runs a SAT solver, checks the answer and draws it.
          </Text>
        </div>
        <ProblemCards problems={catalog.problems} onSelect={(key) => navigate(`/solve/${key}`)} />
        {recent.length ? (
          <Stack gap="xs">
            <Title order={4}>Recent runs</Title>
            {recent.map((job) => (
              <JobCard key={job.id} job={job} onOpen={() => navigate(`/solve/${job.problems[0]}?job=${job.id}`)} />
            ))}
          </Stack>
        ) : null}
      </Stack>
    );
  }

  const selectedJob = view === "result" ? jobParam : null;

  return (
    <Stack gap="md" style={{ "--wz-actionbar-height": `${barHeight}px` } as CSSProperties}>
      {/* Title and actions stay at the top while the form scrolls. */}
      <div className="wz-actionbar">
        <Group ref={barRef} justify="space-between" gap="xs">
          <Group gap="xs" wrap="nowrap" style={{ minWidth: 0 }}>
            <Button variant="subtle" px={6} onClick={() => navigate("/solve")} aria-label="All problems" leftSection={<IconArrowLeft size={16} />}>
              Problems
            </Button>
            <Title order={2} lineClamp={1}>
              {problem.title}
            </Title>
            <ProblemInfo problem={problem} />
          </Group>
          <Group gap="xs" wrap="nowrap">
            <Box visibleFrom="sm">
              <EstimateBadge estimate={preview.data?.estimate} tooLarge={preview.data?.too_large} maxClauses={catalog.limits.max_clauses} />
            </Box>
            <Tooltip label="Only build the CNF formula, without solving it">
              <Button variant="default" leftSection={<IconFileCode size={16} />} onClick={() => submit("generate")} disabled={preview.data?.too_large}>
                Encode only
              </Button>
            </Tooltip>
            <Tooltip label={`Run ${solverSpec.title} (${SHORTCUT})`}>
              <Button leftSection={<IconPlayerPlay size={16} />} onClick={() => submit("solve")} loading={createJob.isPending} disabled={preview.data?.too_large}>
                Solve
              </Button>
            </Tooltip>
          </Group>
        </Group>
      </div>
      <Text c="dimmed" mt={-8}>
        {problem.summary}
      </Text>
      {errors._ ? <Alert color="red">{errors._}</Alert> : null}
      {valuesNotKept ? (
        <Alert role="status" color="yellow" variant="light" title="This formula is not kept in the browser">
          This formula is too large to keep in the browser; it is lost when you leave the page.
        </Alert>
      ) : null}

      <Grid gutter="lg">
        <Grid.Col span={{ base: 12, md: 5 }}>
          <CompactHelp.Provider value>
            <Stack gap="md">
              <Card>
                <Text fw={650} mb="sm">
                  Input
                </Text>
                <ParamForm fields={problem.fields} values={values} onChange={setValue} errors={errors} />
              </Card>
              <SimplifyPanel spec={solverSpec} chosen={settings.simplify} onChange={(simplify) => setSettings({ ...settings, simplify })} errors={submitErrors} />
              <Card>
                <Text fw={650} mb="sm">
                  Solver
                </Text>
                <SolverPanel
                  solvers={catalog.solvers}
                  settings={settings}
                  onChange={setSettings}
                  errors={submitErrors}
                  interpreter={interpreter}
                  onInterpreterChange={(choice) => {
                    setSubmitErrors({});
                    setInterpreter(choice);
                  }}
                  pypy={catalog.interpreters.pypy}
                />
              </Card>
            </Stack>
          </CompactHelp.Provider>
        </Grid.Col>

        <Grid.Col span={{ base: 12, md: 7 }}>
          <Stack gap="md" className="wz-pinned" ref={resultColumn} style={{ scrollMarginTop: "calc(var(--app-shell-header-height, 60px) + var(--wz-actionbar-height, 40px) + 32px)" }}>
            <SegmentedControl
              value={view}
              onChange={(next) => setView(next as "preview" | "result")}
              data={[
                { value: "preview", label: "Input preview" },
                { value: "result", label: jobParam ? `Result (J${jobParam})` : "Result", disabled: !jobParam },
              ]}
            />
            {selectedJob ? (
              <SolveResultPanel
                jobId={selectedJob}
                onEdit={editFromJob}
                onOpenAs={openAs}
                onDeleted={() => {
                  setSearch({});
                  setView("preview");
                }}
              />
            ) : (
              <InputPreview problem={problem} values={values} setValue={setValue} preview={preview.data?.preview} loading={preview.isFetching} failed={Boolean(preview.error)} />
            )}
            {recent.length ? (
              <Stack gap="xs">
                <Text fw={650} size="sm">
                  Recent {problem.title} runs
                </Text>
                {recent.map((job) => (
                  <JobCard key={job.id} job={job} onOpen={() => setSearch({ job: String(job.id) })} />
                ))}
              </Stack>
            ) : null}
          </Stack>
        </Grid.Col>
      </Grid>
    </Stack>
  );
}

function InputPreview({
  problem,
  values,
  setValue,
  preview,
  loading,
  failed,
}: {
  problem: ProblemSpec;
  values: Values;
  setValue: (name: string, value: unknown) => void;
  // eslint-disable-next-line @typescript-eslint/no-explicit-any -- the shape depends on the problem; that problem's view reads it
  preview: any;
  loading: boolean;
  failed: boolean;
}) {
  const manualGraph = problem.graph_based && values.graph_mode === "manual";
  const randomGraph = problem.graph_based && !manualGraph;
  const edges = manualGraph ? parseEdges(edgesAsText(values.edges)).edges : [];

  return (
    <Card>
      <Group justify="space-between" mb="sm">
        <Group gap="xs">
          <Text fw={650}>Input preview</Text>
          {loading ? <Loader size="xs" /> : null}
        </Group>
        {randomGraph ? (
          <Group gap="xs">
            {preview?.seed !== undefined && values.seed === null ? (
              <Badge variant="light" color="gray">
                random seed {preview.seed}
              </Badge>
            ) : null}
            <Button size="compact-sm" variant="default" leftSection={<IconDice5 size={14} />} onClick={() => setValue("seed", Math.floor(Math.random() * 100000))}>
              New graph
            </Button>
          </Group>
        ) : null}
        {manualGraph ? (
          <Button size="compact-sm" variant="default" leftSection={<IconCirclePlus size={14} />} onClick={() => setValue("nodes", Number(values.nodes) + 1)}>
            Add node
          </Button>
        ) : null}
        {problem.key === "sudoku" && values.source === "generated" ? (
          <Button size="compact-sm" variant="default" leftSection={<IconDice5 size={14} />} onClick={() => setValue("seed", Math.floor(Math.random() * 100000))}>
            New puzzle
          </Button>
        ) : null}
      </Group>
      {manualGraph ? (
        <GraphView
          nodes={Number(values.nodes) || 1}
          edges={edges}
          editable
          onToggleEdge={(u, v) => setValue("edges", formatEdges(toggleEdge(edges, u, v)))}
          height={400}
        />
      ) : failed && !preview ? (
        <Text size="sm" c="dimmed">
          Fix the highlighted inputs to see a preview.
        </Text>
      ) : preview === null ? (
        <Text size="sm" c="dimmed">
          No preview for this problem.
        </Text>
      ) : preview ? (
        problem.key === "n_queens" ? (
          <Stack gap="xs">
            <AnswerView view="queens" visual={preview} decoded={null} />
            <Text size="sm" c="dimmed">
              Place {preview.size} queens so that none shares a row, column or diagonal.
            </Text>
          </Stack>
        ) : (
          <AnswerView view={problem.result_view} visual={preview} decoded={null} />
        )
      ) : (
        <Loader size="sm" />
      )}
      {problem.key === "random_3sat" && preview ? (
        <Text size="sm" c="dimmed" mt="sm">
          {preview.variables} variables, {preview.clauses} clauses, ratio {(preview.clauses / preview.variables).toFixed(2)}.
          Random formulas are hardest near ratio 4.26.
        </Text>
      ) : null}
    </Card>
  );
}
