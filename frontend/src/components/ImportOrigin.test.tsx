import { screen } from "@testing-library/react";
import { describe, expect, it } from "vitest";
import type { ImportedFrom } from "../api/types";
import { renderWithApp } from "../test/render";
import { ImportOrigin } from "./ImportOrigin";

const FULL: ImportedFrom = { label: "Sudoku sweep", id: 12, exported_at: "2026-12-01T09:30:00+00:00", fingerprint: "abc", dropped: [] };

describe("ImportOrigin", () => {
  it("shows the label, the job id and the export date", () => {
    renderWithApp(<ImportOrigin origin={FULL} />);
    expect(screen.getByText("Imported from Sudoku sweep (J12, export of 2026-12-01)")).toBeTruthy();
    expect(screen.queryByText(/dropped/)).toBeNull();
  });

  it("lists the dropped settings when there are some", () => {
    renderWithApp(<ImportOrigin origin={{ ...FULL, dropped: ["solvers.1.options.noise", "extra"] }} />);
    expect(screen.getByText(/dropped: solvers\.1\.options\.noise, extra/)).toBeTruthy();
  });

  it("leaves out the part of a missing id or date, without an error", () => {
    const { unmount } = renderWithApp(<ImportOrigin origin={{ ...FULL, id: null }} />);
    expect(screen.getByText("Imported from Sudoku sweep (export of 2026-12-01)")).toBeTruthy();
    unmount();
    const second = renderWithApp(<ImportOrigin origin={{ ...FULL, exported_at: null }} />);
    expect(screen.getByText("Imported from Sudoku sweep (J12)")).toBeTruthy();
    second.unmount();
    renderWithApp(<ImportOrigin origin={{ ...FULL, id: null, exported_at: null }} />);
    expect(screen.getByText("Imported from Sudoku sweep")).toBeTruthy();
  });

  it("shows nothing for a benchmark that was not imported", () => {
    renderWithApp(<ImportOrigin origin={undefined} />);
    expect(screen.queryByText(/Imported from/)).toBeNull();
  });
});
