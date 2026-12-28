import { Stack, Table, Text, Tooltip } from "@mantine/core";
import { useStatSpecs } from "../api/queries";
import type { Field, RunEnvironment, SolverSpec, Stats } from "../api/types";
import { machineFacts } from "../lib/environment";
import { formatSeconds, formatStat, statHelp, statLabel } from "../lib/format";
import { defaultValues, displayValue, isBlank, isDefaultValue, isVisible, type Values } from "../lib/params";
import { SIMPLIFY_TITLE, splitFields } from "../lib/simplify";
import { FactsList } from "./Display";

/** A setting that is not a solver option (time limit, log level), shown in the same table. */
export interface ExtraSetting {
  label: string;
  help: string;
  value: string;
  default?: string;
}

/**
 * The options a solver ran with, one row per option: what it means, the value
 * used and the default, with changed values marked. Options hidden by another
 * option (the restart schedule and interval while restarts are off) are left out
 * because the solver ignored them. `used` holds values the run itself was given in place of
 * the options, such as a derived seed: they are shown, but are not changes the user made.
 */
export function SolverSettingsTable({ spec, options, used = {}, extra = [] }: { spec: SolverSpec; options: Record<string, unknown> | undefined; used?: Record<string, unknown>; extra?: ExtraSetting[] }) {
  const values: Values = { ...defaultValues(spec.fields), ...(options ?? {}) };
  const fields = spec.fields.filter((field) => isVisible(field, values));
  const { simplify, own } = splitFields(fields);
  const row = (field: Field) => <SettingRow key={field.name} field={field} value={values[field.name]} used={used[field.name]} />;
  const known = new Set(spec.fields.map((field) => field.name));
  const unknown = Object.entries(options ?? {}).filter(([name]) => !known.has(name));
  const changed = fields.filter((field) => !isDefaultValue(field, values[field.name])).length;

  return (
    <Stack gap="xs">
      <Text size="sm" c="dimmed">
        {spec.title}: {spec.summary}{" "}
        {fields.length ? (changed ? `${changed} of ${fields.length} options changed from the default.` : "Every option at its default.") : null}
      </Text>
      <Table withTableBorder verticalSpacing={6} fz="sm" className="wz-settings">
        <Table.Thead>
          <Table.Tr>
            <Table.Th>Setting</Table.Th>
            <Table.Th>Value used</Table.Th>
            <Table.Th visibleFrom="xs">Default</Table.Th>
          </Table.Tr>
        </Table.Thead>
        <Table.Tbody>
          {simplify.length ? (
            <>
              <SectionRow title={SIMPLIFY_TITLE} />
              {simplify.map(row)}
              {own.length || extra.length ? <SectionRow title={spec.title} /> : null}
            </>
          ) : null}
          {own.map(row)}
          {extra.map((setting) => (
            <Table.Tr key={setting.label}>
              <Table.Td>
                <Text size="sm" fw={500}>
                  {setting.label}
                </Text>
                <Text size="xs" c="dimmed">
                  {setting.help}
                </Text>
              </Table.Td>
              <Table.Td>
                <Text size="sm" fw={600} style={{ whiteSpace: "nowrap" }}>
                  {setting.value}
                </Text>
              </Table.Td>
              <Table.Td visibleFrom="xs">
                <Text size="sm" c="dimmed" style={{ whiteSpace: "nowrap" }}>
                  {setting.default ?? ""}
                </Text>
              </Table.Td>
            </Table.Tr>
          ))}
        </Table.Tbody>
      </Table>
      {unknown.length ? (
        <Text size="xs" c="dimmed">
          Also in the request, but not an option of {spec.title} (any more): {unknown.map(([name, value]) => `${name}=${String(value)}`).join(", ")}.
        </Text>
      ) : null}
    </Stack>
  );
}

function SectionRow({ title }: { title: string }) {
  return (
    <Table.Tr>
      <Table.Th colSpan={3} scope="colgroup">
        {title}
      </Table.Th>
    </Table.Tr>
  );
}

function SettingRow({ field, value, used }: { field: Field; value: unknown; used?: unknown }) {
  const changed = !isDefaultValue(field, value);
  const shown = used ?? value;
  // A number stays on one line with its unit; the words for a blank wrap, or they squeeze the help text.
  const wrap = (item: unknown) => ({ whiteSpace: isBlank(item) ? undefined : ("nowrap" as const) });
  return (
    <Table.Tr className={changed ? "wz-changed" : undefined}>
      <Table.Td>
        <Text size="sm" fw={500}>
          {field.label}
        </Text>
        {field.help ? (
          <Text size="xs" c="dimmed">
            {field.help}
          </Text>
        ) : null}
      </Table.Td>
      <Table.Td>
        <Text size="sm" fw={600} className="wz-num" style={wrap(shown)}>
          {displayValue(field, shown)}
        </Text>
        {changed ? (
          <Text size="xs" c="var(--mantine-primary-color-filled)" fw={600}>
            changed
          </Text>
        ) : null}
      </Table.Td>
      <Table.Td visibleFrom="xs">
        <Text size="sm" c="dimmed" className="wz-num" style={wrap(field.default)}>
          {displayValue(field, field.default)}
        </Text>
      </Table.Td>
    </Table.Tr>
  );
}

/**
 * The machine and software a job ran on, so a result says what produced it. A job
 * without an environment (stored before it was recorded, or not started yet) says so
 * instead of showing nothing.
 */
export function MachineBlock({ environment }: { environment: RunEnvironment | null }) {
  return (
    <div>
      <Text fw={600} size="sm" mb={4}>
        Machine
      </Text>
      {environment ? (
        <FactsList facts={machineFacts(environment)} />
      ) : (
        <Text size="sm" c="dimmed">
          The machine this job ran on was not recorded.
        </Text>
      )}
    </div>
  );
}

/** Solver statistics with a readable label; hovering a label explains the number. */
export function StatsTable({ stats, size = "sm" }: { stats: Stats; size?: "xs" | "sm" }) {
  const specs = useStatSpecs();
  return (
    <Table striped withTableBorder className="wz-num" fz={size}>
      <Table.Tbody>
        {Object.entries(stats).map(([key, value]) => {
          const help = statHelp(key, specs);
          const unit = specs.find((spec) => spec.key === key)?.unit;
          return (
            <Table.Tr key={key}>
              <Table.Td>
                <Tooltip label={help} disabled={!help} multiline maw={320} position="top-start">
                  <span className={help ? "wz-explained" : undefined}>{statLabel(key, specs)}</span>
                </Tooltip>
              </Table.Td>
              <Table.Td ta="right">
                {key === "elapsed" && typeof value === "number"
                  ? formatSeconds(value)
                  : `${formatStat(value)}${unit && typeof value === "number" ? ` ${unit}` : ""}`}
              </Table.Td>
            </Table.Tr>
          );
        })}
      </Table.Tbody>
    </Table>
  );
}
