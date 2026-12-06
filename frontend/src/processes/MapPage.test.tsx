import { beforeEach, describe, expect, it } from "vitest";
import { renderWithApp } from "../test/render";
import { layoutParts } from "./catalogue";
import MapPage from "./MapPage";

describe("MapPage", () => {
  beforeEach(() => window.localStorage.clear());

  it("shows a box's sentence when the pointer rests on it (processes-page-plain-language MUST 5)", () => {
    renderWithApp(<MapPage />);
    for (const id of ["browser", "lock", "job-mirror", "db"]) {
      const box = document.querySelector(`.react-flow__node[data-id="${id}"] > div`)!;
      expect(box.getAttribute("title"), id).toBe(layoutParts().find((p) => p.id === id)!.explain);
    }
  });
});
