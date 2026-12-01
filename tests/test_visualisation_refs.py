"""
The code references of the process visualiser stay true.

docs/visualisations/processes/scenarios.js names the code each step shows, as
"<path>:<name>" (for example "sat_core/solver_process.py:run_in_child"). A
rename or a removal must break this test and name the scenario and step, so
the page does not keep describing code that is gone. The test checks names,
not behaviour: a changed order of events with the same names passes (the
AGENTS.md row for the page and the reviewer cover that).

How a step is found: every `id: "..."` line starts a scenario and every
`what:` line starts a step, so a step's "what" must come before its "where"
(the header of scenarios.js says so).
"""

import ast
import re
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SCENARIOS = ROOT / "docs" / "visualisations" / "processes" / "scenarios.js"

REFERENCE = re.compile(r'"([A-Za-z0-9_./-]+\.(?:py|ts|tsx)):([A-Za-z_][A-Za-z0-9_.]*)"')
WHERE_LIST = re.compile(r'where:\s*\[((?:\s*"[^"]*"\s*,?)*)\s*\]')
WHERE_START = re.compile(r"where:\s*\[")
QUOTED = re.compile(r'"([^"]*)"')
LINK = re.compile(r'link:\s*"([^"]+)"')
SCENARIO_LINE = re.compile(r'^\s*id:\s*"([\w-]+)"')
STEP_LINE = re.compile(r"(?:^|[{,])\s*what:")


def find_references(text: str) -> list[dict]:
    """Every "<path>:<name>" in the text, with its line, scenario id and step number (from 1)."""

    found = []
    scenario, step = None, 0
    for number, line in enumerate(text.splitlines(), 1):
        match = SCENARIO_LINE.match(line)
        if match:
            scenario, step = match.group(1), 0
        if STEP_LINE.search(line):
            step += 1
        if line.lstrip().startswith("//"):
            continue
        for ref in REFERENCE.finditer(line):
            found.append({"path": ref.group(1), "name": ref.group(2), "line": number, "scenario": scenario, "step": step})
    return found


def malformed_where_entries(text: str) -> list[str]:
    """Entries of a `where: [...]` list that are not "<path>:<name>": they would be skipped silently."""

    bad = []
    if len(WHERE_LIST.findall(text)) != len(WHERE_START.findall(text)):
        bad.append("a where: list that is not a plain list of quoted strings")
    for block in WHERE_LIST.findall(text):
        for entry in QUOTED.findall(block):
            if not REFERENCE.fullmatch(f'"{entry}"'):
                bad.append(entry)
    return bad


def python_defines(source: str, name: str) -> bool:
    """A def, a class or a module-level assignment called `name`; `Class.member` for a member of a class."""

    tree = ast.parse(source)
    if "." not in name:
        for node in ast.walk(tree):
            if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)) and node.name == name:
                return True
        return any(name in assigned_names(node) for node in tree.body)
    owner, member = name.split(".", 1)
    for node in ast.walk(tree):
        if isinstance(node, ast.ClassDef) and node.name == owner and class_has(node, member):
            return True
    return False


def assigned_names(node: ast.AST) -> set[str]:
    targets = []
    if isinstance(node, ast.Assign):
        targets = node.targets
    elif isinstance(node, (ast.AnnAssign, ast.AugAssign)):
        targets = [node.target]
    return {target.id for target in targets if isinstance(target, ast.Name)}


def class_has(cls: ast.ClassDef, member: str) -> bool:
    """A method, a class-level name, or an attribute assigned as `self.<member>` anywhere in the class."""

    for node in cls.body:
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)) and node.name == member:
            return True
        if member in assigned_names(node):
            return True
    for node in ast.walk(cls):
        targets = []
        if isinstance(node, ast.Assign):
            targets = node.targets
        elif isinstance(node, (ast.AnnAssign, ast.AugAssign)):
            targets = [node.target]
        for target in targets:
            if isinstance(target, ast.Attribute) and isinstance(target.value, ast.Name) and target.value.id == "self" and target.attr == member:
                return True
    return False


def typescript_defines(source: str, name: str) -> bool:
    """A function, const, class, ... called `name`; comments and string literals do not count."""

    source = re.sub(r"/\*.*?\*/|//[^\n]*|\"(?:\\.|[^\"\\\n])*\"|'(?:\\.|[^'\\\n])*'|`(?:\\.|[^`\\])*`", " ", source, flags=re.DOTALL)
    return re.search(rf"\b(?:function|const|let|var|class|interface|type|enum)\s+{re.escape(name)}\b", source) is not None


def check_reference(root: Path, ref: dict) -> str | None:
    """An error message, or None when the file exists and defines the name."""

    path = root / ref["path"]
    if not path.is_file():
        return f"{ref['path']} does not exist"
    source = path.read_text(encoding="utf-8")
    if ref["path"].endswith(".py"):
        try:
            found = python_defines(source, ref["name"])
        except SyntaxError as exc:
            return f"{ref['path']} does not parse: {exc}"
    else:
        found = "." not in ref["name"] and typescript_defines(source, ref["name"])
    return None if found else f"{ref['path']} defines no {ref['name']}"


def describe(ref: dict, problem: str) -> str:
    return f'scenario "{ref["scenario"]}", step {ref["step"]} (scenarios.js line {ref["line"]}): {problem}'


def slug(heading: str) -> str:
    """GitHub's anchor for a heading: lower case, punctuation dropped (underscores kept), spaces to hyphens."""

    text = re.sub(r"[`*]", "", heading.strip().lower())
    return re.sub(r"[^\w\- ]", "", text).replace(" ", "-")


def anchors(markdown: str) -> set[str]:
    """Every heading anchor, skipping fenced code blocks; a repeated heading gets -1, -2, ... as on GitHub."""

    seen: dict[str, int] = {}
    found = set()
    fenced = False
    for line in markdown.splitlines():
        if line.lstrip().startswith("```"):
            fenced = not fenced
            continue
        match = re.match(r"^#+\s+(.*)$", line)
        if fenced or not match:
            continue
        base = slug(match.group(1))
        count = seen.get(base, 0)
        seen[base] = count + 1
        found.add(base if count == 0 else f"{base}-{count}")
    return found


def check_link(root: Path, link: str) -> str | None:
    path, _, anchor = link.partition("#")
    target = root / path
    if not target.is_file():
        return f"{path} does not exist"
    if anchor:
        if anchor not in anchors(target.read_text(encoding="utf-8")):
            return f"{path} has no heading #{anchor}"
    return None


class CodeReferences(unittest.TestCase):
    def test_every_reference_in_scenarios_js_resolves(self):
        text = SCENARIOS.read_text(encoding="utf-8")
        refs = find_references(text)
        self.assertGreater(len(refs), 10, "the reference pattern found almost nothing: did the format change?")
        errors = [describe(ref, problem) for ref in refs if (problem := check_reference(ROOT, ref))]
        self.assertEqual(errors, [], "\n" + "\n".join(errors))

    def test_every_where_entry_is_a_reference(self):
        text = SCENARIOS.read_text(encoding="utf-8")
        self.assertEqual(malformed_where_entries(text), [])

    def test_every_why_link_points_at_a_real_file_and_heading(self):
        text = SCENARIOS.read_text(encoding="utf-8")
        links = LINK.findall(text)
        self.assertTrue(links)
        errors = [f"{link}: {problem}" for link in links if (problem := check_link(ROOT, link))]
        self.assertEqual(errors, [], "\n" + "\n".join(errors))


class Checker(unittest.TestCase):
    """The checks above must be able to fail."""

    SCENARIOS = "\n".join(
        [
            "window.WIZSAT_SCENARIOS = [",
            "  {",
            '    id: "first",',
            "    steps: [",
            '      { what: "one", where: ["pkg/mod.py:alive"] },',
            '      { what: "two", where: ["pkg/mod.py:gone", "pkg/mod.py:Box.size"] },',
            "    ],",
            "  },",
            "  {",
            '    id: "second",',
            "    steps: [",
            '      { what: "one", where: ["pkg/missing.py:alive"] },',
            "    ],",
            "  },",
            "];",
        ]
    )

    def make_tree(self, files: dict[str, str]) -> Path:
        folder = Path(tempfile.mkdtemp())
        self.addCleanup(lambda: __import__("shutil").rmtree(folder, ignore_errors=True))
        for name, content in files.items():
            (folder / name).parent.mkdir(parents=True, exist_ok=True)
            (folder / name).write_text(content, encoding="utf-8")
        return folder

    def problems(self, files: dict[str, str]) -> list[str]:
        root = self.make_tree(files)
        return [describe(ref, p) for ref in find_references(self.SCENARIOS) if (p := check_reference(root, ref))]

    def test_a_missing_name_and_a_missing_file_are_named_with_scenario_and_step(self):
        problems = self.problems({"pkg/mod.py": "def alive():\n    pass\n\nclass Box:\n    size = 1\n"})
        self.assertEqual(
            problems,
            [
                'scenario "first", step 2 (scenarios.js line 6): pkg/mod.py defines no gone',
                'scenario "second", step 1 (scenarios.js line 12): pkg/missing.py does not exist',
            ],
        )

    def test_a_renamed_function_fails(self):
        problems = self.problems({"pkg/mod.py": "def alive_now():\n    pass\n\nclass Box:\n    size = 1\n"})
        self.assertTrue(any("defines no alive" in p and 'step 1' in p for p in problems), problems)

    def test_a_name_that_only_a_comment_or_a_string_mentions_is_not_defined(self):
        source = "# def gone(): pass\ntext = 'def gone(): pass'\ndef alive(): pass\nclass Box:\n    size = 1\n"
        self.assertTrue(any("defines no gone" in p for p in self.problems({"pkg/mod.py": source})))

    def test_what_counts_as_a_definition(self):
        source = "\n".join(
            [
                "VALUE = 1",
                "typed: int = 2",
                "async def fetch(): pass",
                "def outer():",
                "    def inner(): pass",
                "class Box:",
                "    size = 1",
                "    def grow(self): pass",
                "    def __init__(self):",
                "        self.lock = object()",
            ]
        )
        for name in ("VALUE", "typed", "fetch", "outer", "inner", "Box", "Box.size", "Box.grow", "Box.lock"):
            self.assertTrue(python_defines(source, name), name)
        for name in ("missing", "Box.missing", "Other.size", "size", "lock"):
            self.assertFalse(python_defines(source, name), name)

    def test_typescript_names(self):
        source = "export function startLive() {}\nexport const applyEvents = () => {};\n// function gone() {}\n"
        self.assertTrue(typescript_defines(source, "startLive"))
        self.assertTrue(typescript_defines(source, "applyEvents"))
        self.assertFalse(typescript_defines(source, "startLiv"))
        self.assertFalse(typescript_defines(source, "other"))
        self.assertFalse(typescript_defines(source, "gone"))
        self.assertFalse(typescript_defines('const note = "function gone() {}";', "gone"))

    def test_a_malformed_where_entry_is_found(self):
        text = 'where: ["pkg/mod.py:alive", "pkg/mod.py#alive", "just words"]'
        self.assertEqual(malformed_where_entries(text), ["pkg/mod.py#alive", "just words"])
        self.assertTrue(malformed_where_entries("where: [ref('pkg/mod.py', 'alive')]"))

    def test_a_what_after_another_key_still_counts_as_a_step(self):
        text = '  id: "s",\n  { what: "a" },\n  { clock: "1 s", what: "b", where: ["pkg/mod.py:alive"] },\n'
        self.assertEqual(find_references(text)[0]["step"], 2)

    def test_links_need_the_file_and_the_heading(self):
        root = self.make_tree(
            {"docs/guide.md": "# Guide\n\n## Why every pipe has its own thread\n\n### Locks & `threads`\n\n## `JobManager._start`\n\n## Guide\n\n```python\n# not a heading\n```\n"}
        )
        self.assertIsNone(check_link(root, "docs/guide.md#jobmanager_start"))
        self.assertIsNone(check_link(root, "docs/guide.md#guide-1"))
        self.assertIn("no heading", check_link(root, "docs/guide.md#not-a-heading"))
        self.assertIsNone(check_link(root, "docs/guide.md#why-every-pipe-has-its-own-thread"))
        self.assertIsNone(check_link(root, "docs/guide.md#locks--threads"))
        self.assertIsNone(check_link(root, "docs/guide.md"))
        self.assertIn("no heading", check_link(root, "docs/guide.md#nope"))
        self.assertIn("does not exist", check_link(root, "docs/other.md"))


if __name__ == "__main__":
    unittest.main()
