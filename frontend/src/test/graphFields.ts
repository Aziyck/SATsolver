import { field } from "./fields";

/** A graph-style problem's fields: `p` shows for G(n,p), `edges` for a manual graph. */
export const MODE = field({
  name: "mode",
  kind: "choice",
  default: "gnp",
  sweepable: true,
  choices: [
    { value: "gnp", label: "G(n,p)", help: "" },
    { value: "manual", label: "Manual", help: "" },
  ],
});
export const P = field({ name: "p", kind: "float", default: 0.3, sweepable: true, show_if: { mode: ["gnp"] } });
export const EDGES = field({ name: "edges", kind: "edges", default: "1-2", show_if: { mode: ["manual"] } });
