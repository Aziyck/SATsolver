import { Card, Group, Text } from "@mantine/core";
import type { SolverSpec } from "../api/types";
import { errorsUnder, type Values } from "../lib/params";
import { SIMPLIFY_TITLE, simplifyValues, splitFields } from "../lib/simplify";
import { ParamForm, ResetToDefaults } from "./fields/ParamForm";

/**
 * The switches that simplify the formula, apart from the solver's own options. `chosen` holds only what the user
 * touched: it stays when the solver changes. The rest, also after a reset, shows the default of the selected solver.
 */
export function SimplifyPanel({
  spec,
  chosen = {},
  onChange,
  errors,
}: {
  spec: SolverSpec;
  chosen?: Values;
  onChange: (chosen: Values) => void;
  errors: Record<string, string>;
}) {
  const fields = splitFields(spec.fields).simplify;
  if (!fields.length) return null;
  const values = simplifyValues(spec.fields, chosen);
  return (
    <Card>
      <Group justify="space-between" mb="sm" gap="xs">
        <Text fw={650}>{SIMPLIFY_TITLE}</Text>
        <ResetToDefaults fields={fields} values={values} onReset={() => onChange({})} size="compact-xs" />
      </Group>
      <ParamForm
        fields={fields}
        values={values}
        errors={errorsUnder(errors, "options")}
        resettable
        onChange={(name, value) => onChange({ ...chosen, [name]: value })}
        onReset={(name) => onChange(Object.fromEntries(Object.entries(chosen).filter(([key]) => key !== name)))}
      />
    </Card>
  );
}
