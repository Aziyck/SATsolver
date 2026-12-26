import { Alert, Button, Group, Modal, NumberInput, Stack, Text } from "@mantine/core";
import { useState } from "react";
import { ApiError } from "../api/client";
import { useLive } from "../api/live";
import { useCatalog, useStartGroup } from "../api/queries";
import type { GroupStart, Interpreter, ManifestImport } from "../api/types";
import { groupErrors } from "../lib/benchmark";
import { droppedInterpreterNote, effectiveInterpreter, isLoweredWorkers } from "../lib/interpreter";
import { InterpreterSwitch } from "./InterpreterSwitch";
import { TagInput } from "./Tag";

interface Props {
  benchmarks: GroupStart["benchmarks"];
  initialTag: string;
  /** The imported manifest the benchmarks come from; presets have none. */
  file?: Pick<ManifestImport, "interpreter" | "dropped">;
  onClose: () => void;
  onStarted: () => void;
}

/**
 * Start the ticked benchmarks as one tag group: one tag and one interpreter for all, and one number of parallel
 * cases for all, or, for a manifest, each benchmark's own.
 */
export function RunSelectedDialog({ benchmarks, initialTag, file, onClose, onStarted }: Props) {
  const catalog = useCatalog().data!;
  const [tag, setTag] = useState(initialTag);
  const [interpreter, setInterpreter] = useState<Interpreter>(file?.interpreter ?? "python");
  const [workers, setWorkers] = useState<number | string>(file ? "" : 1);
  // Empty keeps each request's own number, which only a file's requests have to offer.
  const sharedWorkers = typeof workers === "number" ? workers : file && workers === "" ? null : undefined;
  const start = useStartGroup();
  // No edit during the call: start.reset() would drop its reply and allow a second start. A read-only number field
  // still corrects its value when the user leaves it.
  const edit =
    <T,>(set: (value: T) => void) =>
    (value: T) => {
      if (start.isPending) return;
      set(value);
      start.reset();
    };
  const trimmed = tag.trim();
  const joined = useLive((state) => Object.values(state.jobs).filter((job) => job.tag === trimmed).length);

  const error = start.error;
  const { fields, messages } = groupErrors(
    error instanceof ApiError ? error.errors : {},
    benchmarks.map((benchmark) => benchmark.title),
  );
  if (error && messages.length === 0 && Object.keys(fields).length === 0) messages.push(error.message);
  // Status 0: no reply came, and the server may have started the benchmarks.
  const noReply = error instanceof ApiError && error.status === 0;
  if (noReply) messages.push('The benchmarks may have started. Look at "Your benchmarks" before you start them again.');

  return (
    // It does not close during the call: the reply clears the ticks, or says why nothing started.
    <Modal opened onClose={() => (start.isPending ? undefined : onClose())} title="Run selected">
      <form
        onSubmit={(event) => {
          event.preventDefault();
          if (!trimmed || sharedWorkers === undefined || start.isPending) return;
          const body = { tag: trimmed, interpreter: effectiveInterpreter(interpreter, catalog.interpreters.pypy.available), workers: sharedWorkers, benchmarks };
          start.mutate(body, { onSuccess: onStarted });
        }}
      >
        <Stack gap="sm">
          <Text size="sm">
            {benchmarks.length} {benchmarks.length === 1 ? "benchmark runs" : "benchmarks run one after another"} with this tag. Another job
            that runs at the same time as a tagged benchmark disturbs its times.
          </Text>
          <TagInput
            label="Tag"
            readOnly={start.isPending}
            required
            value={tag}
            onChange={edit(setTag)}
            error={fields.tag}
            description={
              // During the call, the new benchmarks can arrive before the reply.
              joined > 0 && !start.isPending ? `${joined} ${joined === 1 ? "benchmark has" : "benchmarks have"} this tag. The new ones join them.` : undefined
            }
          />
          <InterpreterSwitch
            value={interpreter}
            onChange={edit(setInterpreter)}
            pypy={catalog.interpreters.pypy}
          />
          {file?.dropped.map((entry) => (
            <Text size="sm" c="dimmed" key={entry}>
              {droppedInterpreterNote(entry)}
            </Text>
          ))}
          {fields.interpreter && (
            <Text size="sm" c="red">
              {fields.interpreter}
            </Text>
          )}
          <NumberInput
            label="Parallel cases"
            readOnly={start.isPending}
            description="1 gives the cleanest times."
            placeholder={file ? "as in the file" : undefined}
            min={1}
            max={catalog.limits.max_workers}
            allowDecimal={false}
            value={workers}
            error={fields.workers}
            onChange={edit(setWorkers)}
          />
          {sharedWorkers === null && benchmarks.some(({ request }) => request.imported_from?.dropped.some(isLoweredWorkers)) && (
            <Text size="sm" c="dimmed">
              The file asks for more parallel cases than this computer has CPU cores, so those benchmarks run with fewer.
            </Text>
          )}
          {messages.length > 0 && (
            <Alert color="red" title={noReply ? "No reply from the server" : "Nothing was started"}>
              {messages.map((message) => (
                <Text size="sm" key={message}>
                  {message}
                </Text>
              ))}
            </Alert>
          )}
          <Group justify="flex-end">
            <Button variant="default" onClick={onClose} disabled={start.isPending}>
              Cancel
            </Button>
            <Button type="submit" disabled={!trimmed || sharedWorkers === undefined} loading={start.isPending}>
              Start
            </Button>
          </Group>
        </Stack>
      </form>
    </Modal>
  );
}
