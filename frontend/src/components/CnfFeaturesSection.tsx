import { Button, Stack, Table, Text, Tooltip } from "@mantine/core";
import { IconChevronDown, IconChevronRight } from "@tabler/icons-react";
import { useQuery } from "@tanstack/react-query";
import { useState, type ReactNode } from "react";
import { api, ApiError } from "../api/client";
import { useCatalog } from "../api/queries";
import type { CnfFeatureSpec, CnfFeatures, InstanceInfo } from "../api/types";
import { formatStat } from "../lib/format";

/**
 * The structural measures of the instance's formula, collapsed until opened.
 * A live job brings them in its instance event; a finished job keeps only the
 * hash, so they are read by hash when the section is opened. Labels and units
 * come from the catalog. A failed computation has a null hash: live, its
 * error shows; a finished job keeps no error, only that none was computed.
 * Older jobs have no `cnf_sha256` key at all and show nothing.
 */
/** `instance` is a Solve job's instance or a benchmark row: both carry the hash, only the live instance the features. */
export function CnfFeaturesSection({ instance, note }: { instance: Pick<InstanceInfo, "cnf_sha256" | "cnf_features">; /** Which formula these are of, when that is not clear. */ note?: string }) {
  const [opened, setOpened] = useState(false);
  if (instance.cnf_sha256 === undefined) return null;
  return (
    <Stack gap="xs">
      <Button
        variant="subtle"
        size="compact-sm"
        onClick={() => setOpened((open) => !open)}
        leftSection={opened ? <IconChevronDown size={14} /> : <IconChevronRight size={14} />}
        aria-expanded={opened}
        style={{ alignSelf: "flex-start" }}
      >
        CNF features
      </Button>
      {opened && note ? <Line>{note}</Line> : null}
      {opened ? <FeaturesBody sha256={instance.cnf_sha256} live={instance.cnf_features ?? null} /> : null}
    </Stack>
  );
}

function FeaturesBody({ sha256, live }: { sha256: string | null; live: CnfFeatures | null }) {
  const specs = useCatalog().data?.cnf_features ?? [];
  const stored = useQuery({
    queryKey: ["cnf-features", sha256],
    queryFn: () => api.cnfFeatures(sha256 as string),
    enabled: !live && sha256 !== null,
    staleTime: Infinity,
    // A missing entry stays missing: no second request before the line shows.
    retry: false,
  });
  const features = live ?? stored.data;
  if (!features) {
    if (sha256 === null) return <Line>The CNF features of this formula were not computed.</Line>;
    if (stored.error instanceof ApiError && stored.error.status === 404) return <Line>The CNF features of this formula were not stored.</Line>;
    if (stored.error) return <Line>Could not load the CNF features: {stored.error.message}</Line>;
    return <Line>Loading the CNF features...</Line>;
  }
  if (features.error) return <Line>The CNF features could not be computed: {features.error}</Line>;
  if (!specs.length) return <Line>Loading the CNF features...</Line>;
  return (
    <Table striped withTableBorder fz="sm">
      <Table.Tbody>
        {specs.map((spec) => (
          <Table.Tr key={spec.key}>
            <Table.Td>
              {/* The same hover explanation as the Statistics tab (StatsTable). */}
              <Tooltip label={spec.meaning} disabled={!spec.meaning} multiline maw={320} position="top-start">
                <span className={spec.meaning ? "wz-explained" : undefined}>{spec.label}</span>
              </Tooltip>
            </Table.Td>
            <Table.Td className="wz-num" style={{ wordBreak: "break-all" }}>
              {formatValue(features[spec.key], spec.type)}
            </Table.Td>
            <Table.Td c="dimmed">{spec.unit}</Table.Td>
          </Table.Tr>
        ))}
      </Table.Tbody>
    </Table>
  );
}

const fraction = new Intl.NumberFormat("en", { maximumSignificantDigits: 4 });

function formatValue(value: CnfFeatures[string] | undefined, type: CnfFeatureSpec["type"]): string {
  if (value === null || value === undefined) return "-";
  if (type === "boolean") return value ? "yes" : "no";
  // A number is a float, also when it is whole: four significant digits, without formatStat's
  // trailing zeros (0.25, not 0.2500). A count is shown in full.
  if (type === "number" && typeof value === "number") return fraction.format(value);
  return formatStat(value);
}

function Line({ children }: { children: ReactNode }) {
  return (
    <Text size="sm" c="dimmed">
      {children}
    </Text>
  );
}
