import { describe, expect, it } from "vitest";
import type { ExportFile, JobSummary } from "../api/types";
import { jobSummary } from "../api/wireSamples";
import { defaultChoices, exportGroups, exportRequest, exportTotal, extendedExportBlocker, featuresVersion, sameExports } from "./export";

function file(name: string, choice: string | null, in_zip: ExportFile["in_zip"], bytes: number): ExportFile {
  return { name, holds: `what ${name} holds`, choice, in_zip, bytes, included: in_zip !== "optional" };
}

// The order and the choices of the server's EXPORT_FILES; the dictionary is two files behind one checkbox.
const FILES = [
  file("runs.csv", null, "always", 1000),
  file("manifest.json", null, "always", 200),
  file("instances.csv", "instances", "default", 300),
  file("dictionary.json", "dictionary", "default", 40),
  file("README.md", "dictionary", "default", 60),
  file("cnf/<cnf_sha256>.cnf", "cnf", "optional", 5000),
];

describe("extendedExportBlocker", () => {
  it("lets a finished benchmark with CNF features through", () => {
    expect(extendedExportBlocker([{ label: "J1", status: "done", cnfFeaturesVersion: 1 }])).toBeNull();
    expect(extendedExportBlocker([{ label: "J1", status: "cancelled", cnfFeaturesVersion: 1 }])).toBeNull();
  });

  it("says why a benchmark cannot be exported, naming it", () => {
    expect(extendedExportBlocker([{ label: "J1", status: "done", cnfFeaturesVersion: null }])).toBe(
      "J1 has no CNF features: it ran before they were computed",
    );
    expect(extendedExportBlocker([{ label: "J1", status: "queued", cnfFeaturesVersion: 1 }])).toBe(
      "J1 is queued: it can be exported once it has finished",
    );
    expect(extendedExportBlocker([{ label: "J1", status: "running", cnfFeaturesVersion: 1 }])).toBe(
      "J1 is running: it can be exported once it has finished",
    );
  });

  it("names the compared benchmark that blocks the export", () => {
    const sources = [
      { label: "J1", status: "done" as const, cnfFeaturesVersion: 1 },
      { label: "J4", status: "done" as const, cnfFeaturesVersion: 1 },
      { label: "J7", status: "done" as const, cnfFeaturesVersion: null },
    ];
    expect(extendedExportBlocker(sources)).toBe("J7 has no CNF features: it ran before they were computed");
  });

  it("waits for a benchmark whose details have not loaded", () => {
    expect(extendedExportBlocker([{ label: "J2", status: "done", cnfFeaturesVersion: undefined }])).toBe("Loading J2...");
  });

  it("says so when a benchmark's details could not be loaded, instead of waiting for good", () => {
    expect(extendedExportBlocker([{ label: "J2", status: "done", cnfFeaturesVersion: undefined, failed: true }])).toBe(
      "J2 could not be loaded: it may have been deleted",
    );
  });
});

describe("featuresVersion", () => {
  it("reads a benchmark's CNF features version, and null for a benchmark run before the features", () => {
    expect(featuresVersion({ cnf_features_version: 2 })).toBe(2);
    expect(featuresVersion(null)).toBeNull();
  });
});

describe("the files of the dialog", () => {
  it("checks the files the server marks as default, once per checkbox", () => {
    expect(defaultChoices(FILES)).toEqual(["instances", "dictionary"]);
  });

  it("puts the files of one checkbox together, and each always-included file on its own", () => {
    expect(exportGroups(FILES).map((group) => [group.choice, group.files.map((item) => item.name)])).toEqual([
      [null, ["runs.csv"]],
      [null, ["manifest.json"]],
      ["instances", ["instances.csv"]],
      ["dictionary", ["dictionary.json", "README.md"]],
      ["cnf", ["cnf/<cnf_sha256>.cnf"]],
    ]);
  });

  it("asks for the checked choices once each, in the order of the files", () => {
    expect(exportRequest([3, 1], FILES, ["cnf", "instances"])).toEqual({ jobs: [3, 1], files: ["instances", "cnf"] });
    expect(exportRequest([3], FILES, ["dictionary"])).toEqual({ jobs: [3], files: ["dictionary"] });
    expect(exportRequest([3], FILES, [])).toEqual({ jobs: [3], files: [] });
  });

  it("adds the always-included files and the checked ones to the total", () => {
    expect(exportTotal(FILES, [])).toBe(1200);
    expect(exportTotal(FILES, ["dictionary"])).toBe(1300);
    expect(exportTotal(FILES, ["instances", "dictionary", "cnf"])).toBe(6600);
  });
});

describe("sameExports", () => {
  function exportJob(id: number, jobs: number[], files: string[], partial: Partial<JobSummary> = {}): JobSummary {
    return { ...jobSummary, id, label: `J${id}`, kind: "export", status: "done", export: { jobs, files }, ...partial };
  }

  it("finds the done exports of the same benchmarks and files, newest first", () => {
    const jobs = [
      exportJob(5, [1, 2], ["instances", "dictionary"]),
      exportJob(6, [1, 2], ["dictionary", "instances"], { outdated: true }),
      exportJob(7, [2, 1], ["instances", "dictionary"]),
      exportJob(8, [1, 2], ["instances"]),
      exportJob(9, [1, 2], ["instances", "dictionary"], { status: "running" }),
      exportJob(10, [1, 2], ["instances", "dictionary"], { status: "cancelled" }),
      { ...jobSummary, id: 11 },
    ];
    expect(sameExports(jobs, { jobs: [1, 2], files: ["instances", "dictionary"] }).map((job) => job.id)).toEqual([6, 5]);
  });
});
