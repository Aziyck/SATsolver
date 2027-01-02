import { Group, NumberInput, SegmentedControl, Select, Stack, Text } from "@mantine/core";
import { changedOptions, withDefaults, type Values } from "../lib/params";
import { splitFields } from "../lib/simplify";
import type { Catalog, Interpreter, SolverSpec } from "../api/types";
import { FieldLabel, ParamForm, ResetToDefaults, useHelpLine } from "./fields/ParamForm";
import { InterpreterSwitch } from "./InterpreterSwitch";

export interface SolverSettings {
  solver: string;
  /** The changed own options of each solver, by solver key. Untouched options take the catalog default. */
  options: Record<string, Values>;
  /** The switches of SimplifyPanel that the user touched. They hold for every solver. */
  simplify?: Values;
  timeout: number | string;
  logLevel: string;
}

const LOG_LABELS: Record<string, string> = {
  normal: "Normal: start, finish and statistics",
  periodic: "Progress: periodic search statistics",
  debug: "Debug: every decision (capped)",
};

export function SolverPanel({
  solvers,
  settings,
  onChange,
  errors,
  interpreter,
  onInterpreterChange,
  pypy,
}: {
  solvers: SolverSpec[];
  settings: SolverSettings;
  onChange: (settings: SolverSettings) => void;
  errors: Record<string, string>;
  /** Where this solve runs; kept by the page for one visit, not stored with the settings. */
  interpreter: Interpreter;
  onInterpreterChange: (choice: Interpreter) => void;
  pypy: Catalog["interpreters"]["pypy"];
}) {
  const spec = solvers.find((solver) => solver.key === settings.solver) ?? solvers[0];
  const helpLine = useHelpLine();
  const fields = splitFields(spec.fields).own;
  const options = settings.options[spec.key] ?? {};
  const values = withDefaults(fields, options);
  const setOptions = (next: Values) => {
    const kept = changedOptions(fields, next);
    const all = { ...settings.options };
    if (Object.keys(kept).length) all[spec.key] = kept;
    else delete all[spec.key];
    onChange({ ...settings, options: all });
  };
  const optionErrors = Object.fromEntries(
    Object.entries(errors)
      .filter(([key]) => key.startsWith("options."))
      .map(([key, message]) => [key.slice(8), message]),
  );

  return (
    <Stack gap="sm">
      <SegmentedControl
        fullWidth
        value={spec.key}
        onChange={(solver) => onChange({ ...settings, solver })}
        data={solvers.map((solver) => ({ value: solver.key, label: solver.title }))}
        aria-label="Solver"
      />
      <InterpreterSwitch value={interpreter} onChange={onInterpreterChange} pypy={pypy} />
      {errors.interpreter ? (
        <Text size="sm" c="red">
          {errors.interpreter}
        </Text>
      ) : null}
      <Group grow align="flex-start">
        <NumberInput
          label={<FieldLabel text="Time limit (s)" help="The run stops with TIMEOUT after this long. Blank means no limit." />}
          description={helpLine("Blank means no limit")}
          value={settings.timeout}
          onChange={(timeout) => onChange({ ...settings, timeout })}
          min={0}
          step={5}
          error={errors.timeout}
        />
        <Select
          label={<FieldLabel text="Log detail" help="What the solver writes to the log. Progress and Debug slow the solver down." />}
          description={helpLine("What the solver writes to the log")}
          value={settings.logLevel}
          onChange={(logLevel) => logLevel && onChange({ ...settings, logLevel })}
          data={Object.entries(LOG_LABELS).map(([value, label]) => ({ value, label: label.split(":")[0] }))}
          allowDeselect={false}
        />
      </Group>
      <Group justify="space-between" align="flex-start" wrap="nowrap" gap="xs">
        <Text size="sm" c="dimmed">
          {spec.summary}
        </Text>
        <ResetToDefaults fields={fields} values={values} onReset={() => setOptions({})} />
      </Group>
      {fields.length ? (
        <ParamForm
          fields={fields}
          values={values}
          errors={optionErrors}
          resettable
          onChange={(name, value) => setOptions({ ...options, [name]: value })}
          onReset={(name) => setOptions(Object.fromEntries(Object.entries(options).filter(([key]) => key !== name)))}
        />
      ) : null}
    </Stack>
  );
}
