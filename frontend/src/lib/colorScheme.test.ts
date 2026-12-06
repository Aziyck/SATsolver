import { afterEach, describe, expect, it } from "vitest";
import { COLOR_SCHEME_KEY, readSavedScheme, resolveScheme, saveScheme } from "./colorScheme";

describe("resolveScheme", () => {
  it("takes a saved light or dark choice over the system setting", () => {
    expect(resolveScheme("dark", false)).toBe("dark");
    expect(resolveScheme("light", true)).toBe("light");
  });

  it("follows the system setting for auto, for no value and for a value it does not know", () => {
    for (const saved of ["auto", null, "", "purple", '"dark"']) {
      expect(resolveScheme(saved, true)).toBe("dark");
      expect(resolveScheme(saved, false)).toBe("light");
    }
  });
});

describe("the saved choice", () => {
  afterEach(() => window.localStorage.clear());

  it("uses the key and the plain text value that Mantine uses", () => {
    saveScheme("dark");
    expect(window.localStorage.getItem("mantine-color-scheme-value")).toBe("dark");
    expect(COLOR_SCHEME_KEY).toBe("mantine-color-scheme-value");
    window.localStorage.setItem(COLOR_SCHEME_KEY, "light");
    expect(readSavedScheme()).toBe("light");
  });

  it("reads nothing when no choice is saved", () => {
    expect(readSavedScheme()).toBeNull();
  });
});
