import { describe, expect, it } from "vitest";
import { effectiveInterpreter, interpreterOf } from "./interpreter";

describe("effectiveInterpreter", () => {
  it("is PyPy only when it was chosen and the server has it", () => {
    expect(effectiveInterpreter("pypy", true)).toBe("pypy");
    expect(effectiveInterpreter("pypy", false)).toBe("python");
    expect(effectiveInterpreter("python", true)).toBe("python");
    expect(effectiveInterpreter("python", false)).toBe("python");
  });

  it("preselects what the job summary says, Python for a job without a solver", () => {
    expect(interpreterOf({ interpreter: "pypy" })).toBe("pypy");
    expect(interpreterOf({ interpreter: "python" })).toBe("python");
    expect(interpreterOf({ interpreter: null })).toBe("python");
  });
});
