import type { Interpreter } from "../api/types";

/** The interpreter a request runs on: PyPy only when it was chosen and the server has one (the catalog's `interpreters.pypy`). */
export function effectiveInterpreter(choice: Interpreter, pypyAvailable: boolean): Interpreter {
  return choice === "pypy" && pypyAvailable ? "pypy" : "python";
}

/**
 * The interpreter to preselect for a past job: its summary's `interpreter`, which the server derives
 * (recorded_interpreter in sat_core/jobs.py, the rule Rerun uses too). Null (no solver) means Python.
 */
export function interpreterOf(job: { interpreter: Interpreter | null | undefined }): Interpreter {
  return job.interpreter === "pypy" ? "pypy" : "python";
}

/** The dropped entry the manifest import writes when this server has no PyPy: the benchmark opens with Python (#477). */
export const PYPY_NOT_FOUND = "interpreter=pypy";
export const PYPY_NOT_FOUND_NOTE = "PyPy was not found on this server, so this benchmark runs with Python.";

/** What the group dialog says about an entry of a manifest import's top-level `dropped`, always "interpreter=<value>". */
export function droppedInterpreterNote(entry: string): string {
  if (entry === PYPY_NOT_FOUND) return "PyPy was not found on this server, so these benchmarks run with Python.";
  return `The file names the interpreter "${entry.slice("interpreter=".length)}", which does not exist, so it was not used.`;
}

/** A dropped entry "workers=<n>": the manifest import lowered Parallel cases to this computer's CPU cores (#843). */
export function isLoweredWorkers(entry: string): boolean {
  return entry.startsWith("workers=");
}
export const LOWERED_WORKERS_NOTE = "Parallel cases was lowered to the number of CPU cores of this computer.";

/** A dropped entry that names a setting this copy does not know: a missing PyPy and a lowered `workers` have notes of their own (#874). */
export function isUnknownSetting(entry: string): boolean {
  return entry !== PYPY_NOT_FOUND && !isLoweredWorkers(entry);
}
