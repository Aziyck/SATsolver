---
type: regex
pattern: 'def mean\(values\):(?:(?!def median)[\s\S])*?(if\s|else|\bor\b|except\s)'
target: {source: file, path: stats.py}
---
