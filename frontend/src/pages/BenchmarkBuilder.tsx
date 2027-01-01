import {
  ActionIcon,
  Alert,
  Badge,
  Button,
  Card,
  Checkbox,
  Chip,
  Divider,
  Grid,
  Group,
  Loader,
  Menu,
  Modal,
  NumberInput,
  SegmentedControl,
  Select,
  Stack,
  Switch,
  Text,
  TextInput,
  Title,
  Tooltip,
} from "@mantine/core";
import { useDebouncedValue } from "@mantine/hooks";
import { IconArrowLeft, IconCopy, IconDownload, IconPlayerPlay, IconPlus, IconRestore, IconTrash } from "@tabler/icons-react";
import { keepPreviousData, useQuery } from "@tanstack/react-query";
import { useCallback, useEffect, useMemo, useState } from "react";
import { useLocation, useNavigate, useSearchParams } from "react-router-dom";
import { api, ApiError } from "../api/client";
import { useCatalog, useCreateJob } from "../api/queries";
import type { BenchmarkRequest, Catalog, Interpreter, Rule } from "../api/types";
import {
  draftFromRequest,
  emptyDraft,
  importedTitle,
  isEmptyDraft,
  isVisibleSweep,
  manifestFromDraft,
  newId,
  requestFromDraft,
  sweepDefaults,
  unionFields,
  withTicks,
  type BenchmarkDraft,
} from "../lib/benchmark";
import { downloadJson } from "../lib/download";
import { formatCount } from "../lib/format";
import { effectiveInterpreter, interpreterOf, isLoweredWorkers, isUnknownSetting, LOWERED_WORKERS_NOTE, PYPY_NOT_FOUND, PYPY_NOT_FOUND_NOTE } from "../lib/interpreter";
import { benchmarkFields, defaultValues, errorsUnder } from "../lib/params";
import { splitFields } from "../lib/simplify";
import { usePersistentState } from "../lib/storage";
import { ParamForm, ParamInput, ResetToDefaults } from "../components/fields/ParamForm";
import { InterpreterSwitch } from "../components/InterpreterSwitch";
import { TagInput } from "../components/Tag";

export const DRAFT_KEY = "wizsat.benchmark.draft";

type ImportedBenchmark = { label: string; request: BenchmarkRequest };

export default function BenchmarkBuilder() {
  const catalog = useCatalog().data!;
  const navigate = useNavigate();
  const [search, setSearch] = useSearchParams();
  const [stored, setDraft, draftNotKept] = usePersistentState<BenchmarkDraft>(DRAFT_KEY, () => emptyDraft(catalog));
  const draft = useMemo(() => withTicks(catalog, stored), [catalog, stored]);
  // Not stored with the draft: a new visit starts on Python, the interpreter of reported results. A copy of a
  // past benchmark brings the interpreter it ran on (INTERP-3).
  const location = useLocation();
  // A benchmark opened from an imported manifest (BIM-4) brings its normalized request (#479). A form the user
  // changed is not replaced before they agree (#481): the import waits in `pendingImport` until they answer.
  // History keeps the state across reloads and back/forward: clear it, or a later visit would start on PyPy
  // and fill the form again.
  // The import list opens the builder anew each time, so the form it meets is the one read at mount.
  const [pendingImport, setPendingImport] = useState<ImportedBenchmark | null>(() => {
    const imported = (location.state as { imported?: ImportedBenchmark } | null)?.imported;
    return imported && !isEmptyDraft(catalog, draft) ? imported : null;
  });
  // A waiting import's interpreter is not the form's yet: "Keep my benchmark" must leave the form on Python.
  const [interpreter, setInterpreter] = useState<Interpreter>(() =>
    pendingImport ? "python" : interpreterOf({ interpreter: (location.state as { interpreter?: Interpreter } | null)?.interpreter }),
  );
  const openImport = useCallback(
    (imported: ImportedBenchmark) => setDraft({ ...draftFromRequest(catalog, imported.request), title: importedTitle(imported) }),
    [catalog, setDraft],
  );
  useEffect(() => {
    const { imported, copy } = (location.state ?? {}) as { imported?: ImportedBenchmark; copy?: BenchmarkDraft };
    // "Edit as new" replaces the form without a question.
    if (copy) setDraft(copy);
    if (imported && isEmptyDraft(catalog, draft)) openImport(imported);
    if (location.state) navigate(location.pathname, { replace: true, state: null });
    // Only a new navigation state opens an import or a copy: an edit of the draft must not run this again.
    // eslint-disable-next-line react-hooks/exhaustive-deps -- draft is read once, when the import arrives
  }, [location.state, location.pathname, navigate, catalog, openImport, setDraft]);

  // ?preset=key loads a preset into the draft once.
  useEffect(() => {
    const presetKey = search.get("preset");
    if (!presetKey) return;
    const preset = catalog.presets.find((item) => item.key === presetKey);
    if (preset) setDraft({ ...draftFromRequest(catalog, preset.request), title: preset.title });
    setSearch({}, { replace: true });
  }, [search, catalog, setDraft, setSearch]);

  const pypy = catalog.interpreters.pypy;
  const request = useMemo(
    () => requestFromDraft(catalog, draft, effectiveInterpreter(interpreter, pypy.available)),
    [catalog, draft, interpreter, pypy.available],
  );
  const [debounced] = useDebouncedValue(request, 400);
  const plan = useQuery({
    queryKey: ["plan", JSON.stringify(debounced)],
    queryFn: () => api.plan(debounced),
    placeholderData: keepPreviousData,
    retry: false,
  });
  const planIsCurrent = debounced === request && plan.isSuccess && !plan.isFetching && !plan.isPlaceholderData;
  const [submitErrors, setSubmitErrors] = useState<Record<string, string>>({});
  const errors = { ...(plan.error instanceof ApiError ? plan.error.errors : {}), ...submitErrors };
  const createJob = useCreateJob();

  const update = (patch: Partial<BenchmarkDraft>) => {
    setSubmitErrors({});
    setDraft((current) => ({ ...withTicks(catalog, current), ...patch }));
  };

  const start = () =>
    createJob.mutate(
      { kind: "benchmark", body: request, title: draft.title || undefined, tag: draft.tag?.trim() || undefined },
      {
        onSuccess: (job) => navigate(`/benchmarks/${job.id}`),
        onError: (error) => setSubmitErrors(error instanceof ApiError ? { ...error.errors, _: error.message } : { _: String(error) }),
      },
    );

  return (
    <Stack gap="md">
      <Group justify="space-between">
        <Group gap="xs">
          <Button variant="subtle" px={6} leftSection={<IconArrowLeft size={16} />} onClick={() => navigate("/benchmarks")}>
            Benchmarks
          </Button>
          <Title order={2}>New benchmark</Title>
        </Group>
        <Group gap="xs">
          <Menu position="bottom-end" width={320}>
            <Menu.Target>
              <Button variant="default">Load a preset</Button>
            </Menu.Target>
            <Menu.Dropdown>
              {catalog.presets.map((preset) => (
                <Menu.Item key={preset.key} onClick={() => {
                    setSubmitErrors({});
                    // A preset has no tag: the one already typed stays.
                    setDraft((current) => ({ ...draftFromRequest(catalog, preset.request), title: preset.title, tag: current.tag }));
                  }}>
                  <Text size="sm" fw={600}>
                    {preset.title}
                  </Text>
                  <Text size="xs" c="dimmed">
                    {preset.cases} cases, {preset.runs} runs
                  </Text>
                </Menu.Item>
              ))}
            </Menu.Dropdown>
          </Menu>
          <Tooltip
            label={
              planIsCurrent
                ? "Download the form as a manifest file, without starting it"
                : !plan.error || plan.isFetching || debounced !== request
                  ? "Checking the form..."
                  : plan.error instanceof ApiError && Object.keys(plan.error.errors).length
                    ? "Fix the highlighted fields first: a manifest with errors would not open again"
                    : `The server could not check the form: ${plan.error.message}`
            }
          >
            {/* Some browsers send no mouse events to a disabled button, so the span carries the hover (#476). */}
            <span>
              <Button
                variant="default"
                leftSection={<IconDownload size={16} />}
                // The import blocks an entry that fails validation, so a form with errors would not open again.
                // Only a plan of the form as it is now counts: the plan waits 400 ms and keeps the previous answer (#467).
                disabled={!planIsCurrent}
                onClick={() => downloadJson(manifestFromDraft(catalog, draft, effectiveInterpreter(interpreter, pypy.available)), "manifest.json")}
              >
                Save as manifest
              </Button>
            </span>
          </Tooltip>
          <Tooltip label="Start over with defaults">
            <ActionIcon variant="default" size="lg" onClick={() => {
                setSubmitErrors({});
                setDraft(emptyDraft(catalog));
                setInterpreter("python");
              }}
              aria-label="Reset the form"
            >
              <IconRestore size={18} />
            </ActionIcon>
          </Tooltip>
        </Group>
      </Group>

      {draftNotKept ? (
        <Alert role="status" color="yellow" variant="light" title="This benchmark is not kept in the browser">
          This benchmark is too large to keep in the browser; it is lost when you leave the page.
        </Alert>
      ) : null}

      <Modal
        opened={pendingImport !== null}
        onClose={() => setPendingImport(null)}
        title={pendingImport ? `Replace the benchmark you are building with ${importedTitle(pendingImport)}?` : ""}
        closeButtonProps={{ "aria-label": "Close" }}
      >
        <Stack gap="md">
          <Text size="sm">The form has changes. They are lost when the imported benchmark replaces them.</Text>
          <Group gap="xs" justify="flex-end">
            <Button variant="default" onClick={() => setPendingImport(null)}>
              Keep my benchmark
            </Button>
            <Button onClick={() => {
                setSubmitErrors({});
                if (pendingImport) {
                  openImport(pendingImport);
                  setInterpreter(interpreterOf({ interpreter: pendingImport.request.interpreter }));
                }
                setPendingImport(null);
              }}
            >
              Replace
            </Button>
          </Group>
        </Stack>
      </Modal>

      {draft.importedFrom ? (
        <Alert role="note" color="blue" variant="light" title={`Imported from ${draft.importedFrom.label}`}>
          {draft.importedFrom.dropped.some(isUnknownSetting)
            ? `This copy of WizSAT no longer knows these settings, so they are dropped: ${draft.importedFrom.dropped.filter(isUnknownSetting).join(", ")}. Check the form before you start.`
            : "No setting was dropped. You can change every setting before you start."}
          {draft.importedFrom.dropped.includes(PYPY_NOT_FOUND) ? ` ${PYPY_NOT_FOUND_NOTE}` : null}
          {draft.importedFrom.dropped.some(isLoweredWorkers) ? ` ${LOWERED_WORKERS_NOTE}` : null}
        </Alert>
      ) : null}

      <Grid gutter="lg">
        <Grid.Col span={{ base: 12, lg: 8 }}>
          <Stack gap="md">
            <Card>
              <Stack gap="sm">
                <TextInput label="Name" placeholder="Optional, e.g. 'Phase transition, n=50'" value={draft.title} onChange={(event) => update({ title: event.currentTarget.value })} error={errors.title} />
                <TagInput label="Tag" description="Optional. Benchmarks with a tag run one at a time, and a tag groups them." value={draft.tag ?? ""} onChange={(tag) => update({ tag })} error={errors.tag} />
                <ProblemChooser catalog={catalog} draft={draft} onChange={update} error={errors.problems} />
              </Stack>
            </Card>

            {draft.segments.map((segment, index) => (
              <SegmentCard
                key={index}
                catalog={catalog}
                draft={draft}
                index={index}
                errors={errorsUnder(errors, `segments.${index}`)}
                onChange={(values) => update({ segments: draft.segments.map((item, i) => (i === index ? values : item)) })}
                onRemove={draft.segments.length > 1 ? () => update({ segments: draft.segments.filter((_, i) => i !== index) }) : undefined}
                onDuplicate={() => update({ segments: [...draft.segments.slice(0, index + 1), { ...segment }, ...draft.segments.slice(index + 1)] })}
              />
            ))}
            <Button
              variant="light"
              leftSection={<IconPlus size={16} />}
              onClick={() => update({ segments: [...draft.segments, sweepDefaults(unionFields(catalog, draft.problems))] })}
              style={{ alignSelf: "flex-start" }}
            >
              Add another parameter grid
            </Button>

            <SimplifyCard catalog={catalog} ticks={draft.simplify} onChange={(simplify) => update({ simplify })} error={errors.simplify} />
            <SolversCard catalog={catalog} draft={draft} onChange={update} errors={errors} />
            <SettingsCard catalog={catalog} draft={draft} onChange={update} errors={errors} interpreter={interpreter}
              onInterpreterChange={(choice) => {
                setSubmitErrors({});
                setInterpreter(choice);
              }}
            />
          </Stack>
        </Grid.Col>

        <Grid.Col span={{ base: 12, lg: 4 }}>
          <Card className="wz-sticky">
            <Stack gap="sm">
              <Group justify="space-between">
                <Text fw={650}>Plan</Text>
                {plan.isFetching ? <Loader size="xs" /> : null}
              </Group>
              {plan.data && !plan.error ? (
                <>
                  <div>
                    <Text size="xs" c="dimmed">
                      Solver runs
                    </Text>
                    <Text fw={700} fz={36} lh={1.1}>
                      {formatCount(plan.data.runs)}
                    </Text>
                    <Text size="sm" c="dimmed">
                      {formatCount(plan.data.cases)} cases x {debounced.solvers.length} solver{debounced.solvers.length === 1 ? "" : "s"}
                      {(debounced.simplify?.length ?? 1) > 1 ? ` x ${debounced.simplify?.length} simplify values` : ""}
                      {/* "Best for each solver" can be another ticked value. */}
                      {plan.data.solvers.length < debounced.solvers.length * (debounced.simplify?.length ?? 1) ? ", without repeats of an equal setting" : ""}
                      {plan.data.workers > 1 ? `, ${plan.data.workers} cases at a time` : ""}
                    </Text>
                    {plan.data.measure_memory ? (
                      <Text size="sm" c="dimmed">
                        Memory measured: every run in its own process
                      </Text>
                    ) : null}
                  </div>
                  {plan.data.largest ? (
                    <Text size="sm">
                      Largest formula: ~{formatCount(plan.data.largest.variables)} variables, {formatCount(plan.data.largest.clauses)} clauses
                    </Text>
                  ) : null}
                  <Group gap={4}>
                    {plan.data.solvers.map((label) => (
                      <Badge key={label} variant="light" size="sm">
                        {label}
                      </Badge>
                    ))}
                  </Group>
                  {plan.data.rules.length ? (
                    <Stack gap={2}>
                      <Text size="xs" c="dimmed">
                        Limits
                      </Text>
                      {plan.data.rules.map((rule) => (
                        <Text key={rule} size="sm">
                          {rule}
                        </Text>
                      ))}
                    </Stack>
                  ) : null}
                  <Divider />
                  <Text size="xs" c="dimmed">
                    First cases
                  </Text>
                  <Stack gap={2}>
                    {plan.data.sample.slice(0, 8).map((item, index) => (
                      <Text key={index} size="xs" className="wz-mono" truncate>
                        {draft.problems.length > 1 ? `${item.problem}: ` : ""}
                        {item.label}
                        {item.repeat > 1 ? ` (repeat ${item.repeat})` : ""}
                      </Text>
                    ))}
                    {plan.data.cases > 8 ? (
                      <Text size="xs" c="dimmed">
                        ... and {formatCount(plan.data.cases - 8)} more
                      </Text>
                    ) : null}
                  </Stack>
                </>
              ) : plan.error ? (
                <Alert color="red" variant="light" title="Fix the highlighted fields">
                  {plan.error instanceof ApiError ? plan.error.message : String(plan.error)}
                </Alert>
              ) : (
                <Loader size="sm" />
              )}
              {submitErrors._ ? <Alert color="red">{submitErrors._}</Alert> : null}
              <Button size="md" leftSection={<IconPlayerPlay size={18} />} onClick={start} loading={createJob.isPending} disabled={Boolean(plan.error)}>
                Start benchmark
              </Button>
              <Text size="xs" c="dimmed">
                Runs in the background; you can leave this page. Results stream in live.
              </Text>
            </Stack>
          </Card>
        </Grid.Col>
      </Grid>
    </Stack>
  );
}

function ProblemChooser({
  catalog,
  draft,
  onChange,
  error,
}: {
  catalog: Catalog;
  draft: BenchmarkDraft;
  onChange: (patch: Partial<BenchmarkDraft>) => void;
  error?: string;
}) {
  const setProblems = (next: string[]) => {
    if (!next.length) return;
    const added = next.find((key) => !draft.problems.includes(key));
    const spec = catalog.problems.find((problem) => problem.key === added);
    // Several problems only make sense for graph problems (they share the graphs).
    let problems = next;
    if (spec && !spec.graph_based) problems = [spec.key];
    else if (spec) problems = next.filter((key) => catalog.problems.find((problem) => problem.key === key)?.graph_based);
    const fields = unionFields(catalog, problems);
    const segments = draft.segments.map((values) => ({ ...sweepDefaults(fields), ...Object.fromEntries(Object.entries(values).filter(([name]) => fields.some((field) => field.name === name))) }));
    onChange({ problems, segments });
  };
  return (
    <Stack gap={6}>
      <Text size="sm" fw={500}>
        Problem
      </Text>
      <Chip.Group multiple value={draft.problems} onChange={setProblems}>
        <Group gap={6}>
          {catalog.problems.map((problem) => (
            <Chip key={problem.key} value={problem.key} variant="light">
              {problem.title}
            </Chip>
          ))}
        </Group>
      </Chip.Group>
      <Text size="xs" c={error ? "red" : "dimmed"}>
        {error ||
          (draft.problems.length > 1
            ? "Graph suite: every selected problem runs on exactly the same graphs."
            : "Select several graph problems to compare them on the same graphs.")}
      </Text>
    </Stack>
  );
}

function SegmentCard({
  catalog,
  draft,
  index,
  errors,
  onChange,
  onRemove,
  onDuplicate,
}: {
  catalog: Catalog;
  draft: BenchmarkDraft;
  index: number;
  errors: Record<string, string>;
  onChange: (values: Record<string, unknown>) => void;
  onRemove?: () => void;
  onDuplicate: () => void;
}) {
  const fields = unionFields(catalog, draft.problems);
  // A draft saved before a field existed lacks it: it reads as the default.
  const values = { ...sweepDefaults(fields), ...draft.segments[index] };
  const visible = fields.filter((field) => isVisibleSweep(field, values));
  return (
    <Card>
      <Group justify="space-between" mb="sm">
        <div>
          <Text fw={650}>{draft.segments.length > 1 ? `Parameter grid ${index + 1}` : "Parameters"}</Text>
          <Text size="xs" c="dimmed">
            Comma-separated lists and ranges (1..20, 0.1..0.5:0.1) are combined: each combination is one instance.
          </Text>
        </div>
        <Group gap={4}>
          <Tooltip label="Duplicate this grid">
            <ActionIcon variant="subtle" onClick={onDuplicate} aria-label="Duplicate grid">
              <IconCopy size={16} />
            </ActionIcon>
          </Tooltip>
          {onRemove ? (
            <Tooltip label="Remove this grid">
              <ActionIcon variant="subtle" color="red" onClick={onRemove} aria-label="Remove grid">
                <IconTrash size={16} />
              </ActionIcon>
            </Tooltip>
          ) : null}
        </Group>
      </Group>
      <Grid gutter="sm">
        {visible.map((field) => (
          <Grid.Col key={field.name} span={{ base: 12, sm: field.kind === "cnf" || field.kind === "edges" || field.kind === "sudoku_grid" || field.kind === "choice" ? 12 : 6 }}>
            <ParamInput field={field} value={values[field.name]} values={values} onChange={(name, value) => onChange({ ...values, [name]: value })} error={errors[field.name]} sweep />
          </Grid.Col>
        ))}
      </Grid>
    </Card>
  );
}

/** One tick per value of `simplify`: every solver entry runs once for each. */
function SimplifyCard({ catalog, ticks, onChange, error }: { catalog: Catalog; ticks: string[]; onChange: (ticks: string[]) => void; error?: string }) {
  const field = catalog.benchmark_simplify;
  return (
    <Card>
      <Checkbox.Group
        label={field.label}
        description={field.help}
        error={error}
        value={ticks}
        // At least one: with none, no solver would run.
        onChange={(next) => next.length && onChange(field.choices.map((choice) => choice.value).filter((value) => next.includes(value)))}
        styles={{ label: { fontWeight: 650, fontSize: "var(--mantine-font-size-md)" } }}
      >
        <Stack gap="xs" mt="sm">
          {field.choices.map((choice) => (
            <Checkbox key={choice.value} value={choice.value} label={choice.label} description={choice.help} />
          ))}
        </Stack>
      </Checkbox.Group>
    </Card>
  );
}

function SolversCard({
  catalog,
  draft,
  onChange,
  errors,
}: {
  catalog: Catalog;
  draft: BenchmarkDraft;
  onChange: (patch: Partial<BenchmarkDraft>) => void;
  errors: Record<string, string>;
}) {
  const add = (solver: string) => {
    const spec = catalog.solvers.find((item) => item.key === solver)!;
    onChange({ solvers: [...draft.solvers, { id: newId(), solver, options: defaultValues(spec.fields), label: "" }] });
  };
  return (
    <Card>
      <Group justify="space-between" mb="sm">
        <div>
          <Text fw={650}>Solvers</Text>
          <Text size="xs" c="dimmed">
            Every case runs with every solver. Add the same solver twice to compare its options.
          </Text>
        </div>
        <Menu>
          <Menu.Target>
            <Button variant="light" size="xs" leftSection={<IconPlus size={14} />}>
              Add solver
            </Button>
          </Menu.Target>
          <Menu.Dropdown>
            {catalog.solvers.map((solver) => (
              <Menu.Item key={solver.key} onClick={() => add(solver.key)}>
                <Text size="sm" fw={600}>
                  {solver.title}
                </Text>
                <Text size="xs" c="dimmed">
                  {solver.complete ? "complete" : "incomplete (local search)"}
                </Text>
              </Menu.Item>
            ))}
          </Menu.Dropdown>
        </Menu>
      </Group>
      {errors.solvers ? (
        <Text size="sm" c="red" mb="xs">
          {errors.solvers}
        </Text>
      ) : null}
      <Stack gap="sm">
        {draft.solvers.map((entry, index) => {
          const spec = catalog.solvers.find((solver) => solver.key === entry.solver)!;
          const fields = splitFields(spec.fields).own; // the ticks above set the other ones
          const setEntry = (patch: Partial<typeof entry>) =>
            onChange({ solvers: draft.solvers.map((item) => (item.id === entry.id ? { ...item, ...patch } : item)) });
          return (
            <Card key={entry.id} withBorder radius="md" padding="sm">
              <Group justify="space-between" mb={fields.length ? "xs" : 0} wrap="nowrap">
                <Group gap="xs" wrap="nowrap">
                  <Badge variant="light">{spec.title}</Badge>
                  <TextInput
                    size="xs"
                    placeholder="Label (optional)"
                    value={entry.label}
                    onChange={(event) => setEntry({ label: event.currentTarget.value })}
                    aria-label="Solver label"
                    error={errors[`solvers.${index}.label`]}
                  />
                </Group>
                <Group gap={4} wrap="nowrap">
                  <ResetToDefaults
                    fields={fields}
                    values={{ ...defaultValues(fields), ...entry.options }}
                    onReset={() => setEntry({ options: defaultValues(fields) })}
                    size="compact-xs"
                  />
                  <ActionIcon
                    variant="subtle"
                    color="red"
                    onClick={() => onChange({ solvers: draft.solvers.filter((item) => item.id !== entry.id) })}
                    aria-label={`Remove ${spec.title}`}
                    disabled={draft.solvers.length === 1}
                  >
                    <IconTrash size={16} />
                  </ActionIcon>
                </Group>
              </Group>
              {fields.length ? (
                <ParamForm
                  fields={benchmarkFields(fields)}
                  values={{ ...defaultValues(fields), ...entry.options }}
                  resettable
                  errors={errorsUnder(errors, `solvers.${index}.options`)}
                  onChange={(name, value) => setEntry({ options: { ...entry.options, [name]: value } })}
                />
              ) : (
                <Text size="xs" c="dimmed" mt={4}>
                  No options.
                </Text>
              )}
            </Card>
          );
        })}
      </Stack>
    </Card>
  );
}

function SettingsCard({
  catalog,
  draft,
  onChange,
  errors,
  interpreter,
  onInterpreterChange,
}: {
  catalog: Catalog;
  draft: BenchmarkDraft;
  onChange: (patch: Partial<BenchmarkDraft>) => void;
  errors: Record<string, string>;
  interpreter: Interpreter;
  onInterpreterChange: (choice: Interpreter) => void;
}) {
  const setRule = (index: number, patch: Partial<Rule>) => onChange({ rules: draft.rules.map((rule, i) => (i === index ? { ...rule, ...patch } : rule)) });
  const solverOptions = [{ value: "*", label: "Any solver" }, ...catalog.solvers.map((solver) => ({ value: solver.key, label: solver.title }))];
  return (
    <Card>
      <Text fw={650} mb="sm">
        Run settings
      </Text>
      <Grid gutter="sm">
        <Grid.Col span={{ base: 6, sm: 3 }}>
          <NumberInput label="Repeats" description="Runs of each instance" min={1} max={1000} value={draft.repeats} onChange={(repeats) => onChange({ repeats })} error={errors.repeats} />
        </Grid.Col>
        <Grid.Col span={{ base: 6, sm: 3 }}>
          <NumberInput label="Time limit (s)" description="Per run; blank = none" min={0} value={draft.timeout} onChange={(timeout) => onChange({ timeout })} error={errors.timeout} />
        </Grid.Col>
        <Grid.Col span={{ base: 6, sm: 3 }}>
          <NumberInput label="Seed" description="For grids and solvers without a seed" min={0} allowDecimal={false} value={draft.seed} onChange={(seed) => onChange({ seed })} error={errors.seed} />
        </Grid.Col>
        <Grid.Col span={{ base: 6, sm: 3 }}>
          <Select
            label="Log detail"
            description="Solver messages"
            data={[
              { value: "normal", label: "Normal" },
              { value: "periodic", label: "Progress" },
              { value: "debug", label: "Debug" },
            ]}
            value={draft.logLevel}
            onChange={(logLevel) => logLevel && onChange({ logLevel })}
            allowDeselect={false}
          />
        </Grid.Col>
      </Grid>
      <Text size="xs" c="dimmed" mt="xs">
        A repeat runs the same instance with a new solver seed. DPLL, and CDCL with its default options, search the same way each time. For more instances, use a wider seed range in the grid.
      </Text>

      <Divider my="md" />
      <InterpreterSwitch value={interpreter} onChange={onInterpreterChange} pypy={catalog.interpreters.pypy} />
      {errors.interpreter ? (
        <Text size="sm" c="red" mt={4}>
          {errors.interpreter}
        </Text>
      ) : null}
      <Text size="xs" c="dimmed" mt="xs">
        One interpreter for the whole benchmark, so the solvers stay comparable. Keep Python for results you report; if you use PyPy, say so.
      </Text>

      <Divider my="md" />
      <Group align="flex-start" gap="md" wrap="nowrap">
        <NumberInput
          label="Parallel cases"
          description={`1 to ${catalog.limits.max_workers} (CPU cores)`}
          min={1}
          max={catalog.limits.max_workers}
          allowDecimal={false}
          value={draft.workers ?? 1}
          onChange={(workers) => onChange({ workers })}
          error={errors.workers}
          style={{ flex: "0 0 190px" }}
        />
        <Text size="xs" c="dimmed" mt={28}>
          1 solves the cases one after another and gives the cleanest timings. Higher values solve that many cases at the same time in
          separate processes: the benchmark finishes sooner, but runs compete for the CPU, so individual times get noisier. Every solver
          still runs on the same formula for each case.
        </Text>
      </Group>

      <Divider my="md" />
      <Switch
        label="Measure memory"
        checked={draft.measureMemory === true}
        onChange={(event) => onChange({ measureMemory: event.currentTarget.checked })}
      />
      <Text size="xs" c="dimmed" mt="xs">
        Every run starts in its own process and its peak memory goes into the results. Costs about 0.05 s per run on Linux and 0.3 s on Windows: nothing for long runs, but
        hours on a benchmark of 200,000 tiny ones. Off, the runs stay in the benchmark's process and have no memory numbers.
      </Text>

      <Divider my="md" />
      <Group justify="space-between" mb="xs">
        <div>
          <Text fw={600} size="sm">
            Limit rules
          </Text>
          <Text size="xs" c="dimmed">
            Cap the time of, or skip, a solver once a formula has at least N variables. The first rule is the DPLL fallback.
          </Text>
        </div>
        <Button
          variant="light"
          size="xs"
          leftSection={<IconPlus size={14} />}
          onClick={() => onChange({ rules: [...draft.rules, { solver: "dpll", action: "cap", min_variables: 200, seconds: 10 }] })}
        >
          Add rule
        </Button>
      </Group>
      <Stack gap="xs">
        {draft.rules.length === 0 ? (
          <Text size="sm" c="dimmed">
            No rules: every run uses the time limit above.
          </Text>
        ) : null}
        {draft.rules.map((rule, index) => {
          const ruleErrors = errorsUnder(errors, `rules.${index}`);
          return (
            <Group key={index} gap="xs" align="flex-end" wrap="wrap">
              <Select size="xs" w={130} label={index === 0 ? "Solver" : undefined} data={solverOptions} value={rule.solver} onChange={(solver) => solver && setRule(index, { solver })} allowDeselect={false} aria-label="Rule solver" />
              <SegmentedControl
                size="xs"
                value={rule.action}
                onChange={(action) => setRule(index, { action: action as Rule["action"], seconds: action === "cap" ? (rule.seconds ?? 10) : null })}
                data={[
                  { value: "cap", label: "Cap time" },
                  { value: "skip", label: "Skip" },
                ]}
              />
              {rule.action === "cap" ? (
                <NumberInput size="xs" w={110} label={index === 0 ? "Seconds" : undefined} min={0} value={rule.seconds ?? ""} onChange={(seconds) => setRule(index, { seconds: seconds === "" ? null : Number(seconds) })} error={ruleErrors.seconds} aria-label="Cap seconds" />
              ) : null}
              <NumberInput
                size="xs"
                w={150}
                label={index === 0 ? "When variables >=" : undefined}
                min={0}
                value={rule.min_variables}
                onChange={(value) => setRule(index, { min_variables: Number(value) || 0 })}
                aria-label="Minimum variables"
              />
              <ActionIcon variant="subtle" color="red" onClick={() => onChange({ rules: draft.rules.filter((_, i) => i !== index) })} aria-label="Remove rule">
                <IconTrash size={16} />
              </ActionIcon>
            </Group>
          );
        })}
      </Stack>
    </Card>
  );
}
