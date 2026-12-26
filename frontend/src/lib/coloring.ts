/** Cytoscape draws at most 16 slices per node. */
export const MAX_SLICES = 16;

const MAX_LISTED_NODES = 20;
const MAX_LISTED_COLORS = 8;

function shortList(items: (string | number)[], limit: number): string {
  const rest = items.length - limit;
  return items.slice(0, limit).join(", ") + (rest > 0 ? ` and ${rest} more` : "");
}

/** The pie of a node with several colours (1-based), as the element data that the styles of GraphView read. */
export function pieSlices(colors: number[], palette: string[]): Record<string, string | number> {
  const drawn = colors.slice(0, MAX_SLICES);
  return {
    ...Object.fromEntries(drawn.map((color, index) => [`slice${index + 1}`, palette[(color - 1) % palette.length]])),
    sliceSize: 100 / drawn.length,
  };
}

/** The pies in words: why a node has several colours, and which ones. */
export function severalColorsText(extraColors: Record<string, number[]>): string {
  const nodes = Object.entries(extraColors).map(([node, colors]) => `${node} (${shortList(colors, MAX_LISTED_COLORS)})`);
  const cut = Object.values(extraColors).some((colors) => colors.length > MAX_SLICES) ? ` A pie shows at most ${MAX_SLICES} colors.` : "";
  return `A pie is a node that can take any of several colors. The answer uses the lowest color of each node: ${shortList(nodes, MAX_LISTED_NODES)}.${cut}`;
}
