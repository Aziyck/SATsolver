import { fireEvent, screen } from "@testing-library/react";
import { afterEach, describe, expect, it, vi } from "vitest";
import type { CnfFeatures, InstanceInfo } from "../api/types";
import { catalog } from "../test/catalog";
import { renderWithApp } from "../test/render";
import { CnfFeaturesSection } from "./CnfFeaturesSection";

const SHA = "ab".repeat(32);

const CATALOG = catalog({
  cnf_features: [
    { key: "cnf_clauses", label: "Clauses", unit: "clauses", type: "integer", group: "Size", meaning: "Number of clauses." },
    { key: "cnf_unit_share", label: "Unit clauses", unit: "fraction", type: "number", group: "Clause lengths", meaning: "Share of unit clauses." },
  ],
});

function features(partial: Partial<CnfFeatures>): CnfFeatures {
  return { version: 1, error: null, cnf_sha256: SHA, cnf_clauses: 1024, cnf_unit_share: 0.25, ...partial } as CnfFeatures;
}

function renderSection(instance: Partial<InstanceInfo>) {
  return renderWithApp(<CnfFeaturesSection instance={instance as InstanceInfo} />, { queryData: [[["catalog"], CATALOG]] });
}

function open() {
  fireEvent.click(screen.getByRole("button", { name: /CNF features/ }));
}

afterEach(() => vi.unstubAllGlobals());

describe("CnfFeaturesSection", () => {
  it("is collapsed, then lists label, value and unit from the catalog", () => {
    renderSection({ cnf_sha256: SHA, cnf_features: features({}) });
    expect(screen.queryByText("Unit clauses")).toBeNull();
    open();
    expect(screen.getByText("Clauses")).toBeTruthy();
    expect(screen.getByText("1,024")).toBeTruthy();
    expect(screen.getByText("clauses")).toBeTruthy();
    expect(screen.getByText("Unit clauses")).toBeTruthy();
    expect(screen.getByText("0.25")).toBeTruthy();
    expect(screen.getByText("fraction")).toBeTruthy();
  });

  it("formats a value by the type of its spec, not by the type of the JSON value", () => {
    // 12345 is whole, yet a number is shown to four significant digits and a count in full.
    renderSection({ cnf_sha256: SHA, cnf_features: features({ cnf_clauses: 12345, cnf_unit_share: 12345 }) });
    open();
    expect(screen.getByText("12,345")).toBeTruthy();
    expect(screen.getByText("12,350")).toBeTruthy();
  });

  it("explains a feature when its name is hovered", async () => {
    renderSection({ cnf_sha256: SHA, cnf_features: features({}) });
    open();
    fireEvent.mouseEnter(screen.getByText("Unit clauses"));
    expect(await screen.findByText("Share of unit clauses.")).toBeTruthy();
  });

  it("shows an error as one line instead of the table", () => {
    // As _failed() in sat_core/cnf_features.py builds it: every value null, the hash too.
    renderSection({ cnf_sha256: null, cnf_features: features({ error: "MemoryError: out of memory", cnf_sha256: null, cnf_clauses: null, cnf_unit_share: null }) });
    open();
    expect(screen.getByText(/MemoryError: out of memory/)).toBeTruthy();
    expect(screen.queryByText("Unit clauses")).toBeNull();
    expect(screen.queryByRole("table")).toBeNull();
  });

  it("reads a finished job's features by hash", async () => {
    const fetch = vi.fn(async () => new Response(JSON.stringify(features({ cnf_clauses: 7 })), { status: 200 }));
    vi.stubGlobal("fetch", fetch);
    renderSection({ cnf_sha256: SHA });
    open();
    expect(await screen.findByText("7")).toBeTruthy();
    expect(fetch).toHaveBeenCalledWith(`/api/cnf-features/${SHA}`, expect.anything());
  });

  it("says the features were not stored when the hash has no entry", async () => {
    vi.stubGlobal("fetch", vi.fn(async () => new Response(JSON.stringify({ detail: "Not found" }), { status: 404 })));
    renderSection({ cnf_sha256: SHA });
    open();
    expect(await screen.findByText(/were not stored/)).toBeTruthy();
    expect(screen.queryByRole("table")).toBeNull();
  });

  it("says a finished job's features were not computed when its hash is null", () => {
    const fetch = vi.fn();
    vi.stubGlobal("fetch", fetch);
    renderSection({ cnf_sha256: null });
    open();
    expect(screen.getByText(/were not computed/)).toBeTruthy();
    expect(fetch).not.toHaveBeenCalled();
  });

  it("shows nothing for an older job without a hash", () => {
    renderSection({ cnf_sha256: undefined });
    expect(screen.queryByRole("button", { name: /CNF features/ })).toBeNull();
  });
});
