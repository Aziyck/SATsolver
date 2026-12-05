import { describe, expect, it } from "vitest";
import { learnLink } from "./learn";

describe("links in the algorithm notes", () => {
  const topics = ["dpll", "cdcl", "walksat", "encodings"];
  it("maps repository-relative links to app routes or GitHub", () => {
    expect(learnLink("dpll.md", topics)).toEqual({ href: "/learn/dpll", internal: true });
    expect(learnLink("../visualisations/cdcl/index.html", topics).href).toBe("/visualisations/cdcl/");
    expect(learnLink("../guide/performance.md", topics).href).toBe("https://github.com/Aziyck/SATsolver/blob/main/docs/guide/performance.md");
    expect(learnLink("https://example.org/x", topics).href).toBe("https://example.org/x");
  });
});
