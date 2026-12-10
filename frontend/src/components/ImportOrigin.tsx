import { Text } from "@mantine/core";
import type { ImportedFrom } from "../api/types";

/** The origin line of an imported benchmark (BIM-5); nothing for a benchmark that was not imported. */
export function ImportOrigin({ origin }: { origin: ImportedFrom | undefined }) {
  if (!origin) return null;
  // Only the day: a hand-written file can give any text, and a date in the local zone would move the day.
  const date = origin.exported_at?.match(/^\d{4}-\d{2}-\d{2}/)?.[0] ?? origin.exported_at;
  const details = [origin.id === null ? null : `J${origin.id}`, date ? `export of ${date}` : null].filter(Boolean).join(", ");
  const dropped = origin.dropped.length ? `; dropped: ${origin.dropped.join(", ")}` : "";
  return (
    <Text size="sm" c="dimmed">
      {`Imported from ${origin.label}${details ? ` (${details})` : ""}${dropped}`}
    </Text>
  );
}
