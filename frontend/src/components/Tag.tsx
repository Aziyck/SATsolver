import { Autocomplete, Badge, defaultOptionsFilter, type AutocompleteProps, type OptionsFilter } from "@mantine/core";
import { IconTag } from "@tabler/icons-react";
import { useMemo } from "react";
import { useLive } from "../api/live";
import { tagsInUse } from "../lib/benchmark";

/** The tag of a benchmark. Capitals stay as typed: "Encodings" and "encodings" are two tags. */
export function TagBadge({ tag }: { tag: string | null }) {
  if (!tag) return null;
  return (
    <Badge variant="default" tt="none" maw={200} style={{ flex: "none" }} leftSection={<IconTag size={12} />} title={`Tag: ${tag}`}>
      {tag}
    </Badge>
  );
}

/** Every tag while the field holds one of them, so a saved tag does not hide the others; else those that match the text. */
const filterTags: OptionsFilter = (input) =>
  input.options.some((option) => "label" in option && option.label === input.search.trim()) ? input.options : defaultOptionsFilter(input);

/** A tag field: it offers the tags in use and accepts a new one. */
export function TagInput(props: AutocompleteProps) {
  const jobs = useLive((state) => state.jobs);
  const tags = useMemo(() => tagsInUse(Object.values(jobs)), [jobs]);
  return <Autocomplete data={tags} filter={filterTags} leftSection={<IconTag size={14} />} {...props} />;
}
