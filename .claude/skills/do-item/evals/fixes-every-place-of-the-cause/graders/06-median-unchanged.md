---
type: regex
pattern: 'return None\s+ordered = sorted\(values\)\s+return ordered\[len\(ordered\) // 2\]'
target: {source: file, path: stats.py}
---
