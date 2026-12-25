import { Alert, Button, Group, Modal, NumberInput, Stack, Text } from "@mantine/core";
import { useState } from "react";
import { ApiError } from "../api/client";
import { useLive } from "../api/live";
import { useCatalog, useStartGroup } from "../api/queries";
import type { GroupStart, Interpreter } from "../api/types";
import { groupErrors } from "../lib/benchmark";
import { effectiveInterpreter } from "../lib/interpreter";
import { InterpreterSwitch } from "./InterpreterSwitch";
import { TagInput } from "./Tag";

interface Props {
  benchmarks: GroupStart["benchmarks"];
  initialTag: string;
  onClose: () => void;
  onStarted: () => void;
}

/** Start the ticked benchmarks as one tag group: one tag, one interpreter and one number of parallel cases for all. */
export function RunSelectedDialog({ benchmarks, initialTag, onClose, onStarted }: Props) {
  const catalog = useCatalog().data!;
  const [tag, setTag] = useState(initialTag);
  const [interpreter, setInterpreter] = useState<Interpreter>("python");
  const [workers, setWorkers] = useState<number | string>(1);
  const start = useStartGroup();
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
          if (!trimmed || typeof workers !== "number" || start.isPending) return;
          const body = { tag: trimmed, interpreter: effectiveInterpreter(interpreter, catalog.interpreters.pypy.available), workers, benchmarks };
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
            required
            value={tag}
            onChange={(value) => {
              setTag(value);
              start.reset();
            }}
            error={fields.tag}
            description={
              // During the call, the new benchmarks can arrive before the reply.
              joined > 0 && !start.isPending ? `${joined} ${joined === 1 ? "benchmark has" : "benchmarks have"} this tag. The new ones join them.` : undefined
            }
          />
          <InterpreterSwitch
            value={interpreter}
            onChange={(value) => {
              setInterpreter(value);
              start.reset();
            }}
            pypy={catalog.interpreters.pypy}
          />
          {fields.interpreter && (
            <Text size="sm" c="red">
              {fields.interpreter}
            </Text>
          )}
          <NumberInput
            label="Parallel cases"
            description="1 gives the cleanest times."
            min={1}
            max={catalog.limits.max_workers}
            allowDecimal={false}
            value={workers}
            error={fields.workers}
            onChange={(value) => {
              setWorkers(value);
              start.reset();
            }}
          />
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
            <Button type="submit" disabled={!trimmed || typeof workers !== "number"} loading={start.isPending}>
              Start
            </Button>
          </Group>
        </Stack>
      </form>
    </Modal>
  );
}
