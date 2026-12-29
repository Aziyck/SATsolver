import { SegmentedControl, Stack, Table, Text } from "@mantine/core";
import { useState } from "react";
import type { FormulaVersion, InstanceInfo, SimplifiedInfo } from "../api/types";
import { formatCount, formatSeconds } from "../lib/format";
import { sizeRows } from "../lib/simplify";
import { CnfFeaturesSection } from "./CnfFeaturesSection";
import { CnfViewer } from "./Display";

/**
 * The CNF tab of a solve or encode job: the formula, or two parts when it was simplified. The simplified one,
 * which the solver gets, opens first, also when it arrives while the tab is open, until the user picks a part.
 */
export function CnfTab({ jobId, instance, height }: { jobId: number; instance: InstanceInfo; height: number }) {
  const [picked, setPicked] = useState<FormulaVersion | null>(null);
  const simplified = instance.simplified;
  if (!simplified) return <CnfViewer key="original" jobId={jobId} height={height} />;
  const version = picked ?? "simplified";
  const decided = version === "simplified" && simplified.status !== null;
  return (
    <Stack gap="md">
      <SegmentedControl
        aria-label="Formula"
        value={version}
        onChange={(next) => setPicked(next as FormulaVersion)}
        data={[
          { value: "simplified", label: "Simplified" },
          { value: "original", label: "Original" },
        ]}
        style={{ alignSelf: "flex-start" }}
      />
      {version === "simplified" ? <SimplifiedSizes instance={instance} simplified={simplified} /> : null}
      {decided ? null : (
        <>
          <CnfFeaturesSection instance={version === "simplified" ? { cnf_sha256: simplified.cnf_sha256 } : instance} />
          <CnfViewer key={version} jobId={jobId} version={version} height={height} />
        </>
      )}
    </Stack>
  );
}

function SimplifiedSizes({ instance, simplified }: { instance: InstanceInfo; simplified: SimplifiedInfo }) {
  return (
    <>
      <Text size="sm">
        {simplified.status
          ? `Nothing left to solve: simplifying alone showed that the formula is ${simplified.status}.`
          : "The solver gets this formula."}{" "}
        Simplifying took {formatSeconds(simplified.seconds)}.
      </Text>
      {/* The steps before a contradiction do not add up to what is left. */}
      {simplified.status === "UNSAT" ? null : (
        <Table withTableBorder fz="sm">
          <Table.Thead>
            <Table.Tr>
              <Table.Th>Formula</Table.Th>
              <Table.Th ta="right">Variables</Table.Th>
              <Table.Th ta="right">Clauses</Table.Th>
            </Table.Tr>
          </Table.Thead>
          <Table.Tbody>
            {sizeRows(instance, simplified).map((row) => (
              <Table.Tr key={row.label}>
                <Table.Td>{row.label}</Table.Td>
                <Table.Td ta="right" className="wz-num">
                  {formatCount(row.variables)}
                </Table.Td>
                <Table.Td ta="right" className="wz-num">
                  {formatCount(row.clauses)}
                </Table.Td>
              </Table.Tr>
            ))}
          </Table.Tbody>
        </Table>
      )}
    </>
  );
}
