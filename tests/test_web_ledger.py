"""The move of the web page to Svelte (docs/superpowers/plans/2027-01-01-svelte.md): every test that reads the web's source is written
down in tests/web_ledger.json, with what it guards and what becomes of it when the page it reads moves. A test that reads text passes
by seeing nothing once the text is somewhere else, so none may be added, or dropped, without a line there."""
import ast
import json
import pathlib
import re

TESTS = pathlib.Path(__file__).resolve().parent
LEDGER = TESTS / "web_ledger.json"
# a path of the web's source, also as a test writes it from a folder further down: "nasby/static/app.css", "recipes/web/recipes.ts"
WEB = re.compile(r"(^|/)(app/web|web/src|nasby/static)(/|$)|(^|/)addons(/[^/]+)*/web(/|\.js$)|(^|/)web\.js$|(^|/)web/[\w-]+\.ts$")
STAGES = {*map(str, range(13)), "stays"}
AFTER = {"repoint", "render", "browser", "keep", "drop"}   # what becomes of it: pointed at the new file, rendered, run in a browser, kept, dropped


def _pieces(node, names):
    """The parts of a path, as far as they're written out: os.path.join(ROOT, "app", x) and f"{ROOT}/app/{x}" alike."""
    if isinstance(node, ast.Constant):
        return [node.value] if isinstance(node.value, str) else []
    if isinstance(node, ast.Name):
        return names.get(node.id, ["*"])
    if isinstance(node, ast.JoinedStr):
        return ["".join("/".join(_pieces(v.value, names)) if isinstance(v, ast.FormattedValue) else v.value for v in node.values)]
    if isinstance(node, ast.BinOp):
        return _pieces(node.left, names) + _pieces(node.right, names)
    if isinstance(node, ast.Starred):
        return _pieces(node.value, names)
    if isinstance(node, ast.IfExp):
        return _pieces(node.body, names) + _pieces(node.orelse, names)
    if isinstance(node, ast.Call):
        return [p for a in node.args for p in _pieces(a, names)]
    if isinstance(node, (ast.Tuple, ast.List)):
        return [p for a in node.elts for p in _pieces(a, names)]
    return []


def _is_web(pieces):
    # (one that begins with "/" is an address asked of the server, as a status code or a header is looked at, and no file that's read)
    path = "/".join(pieces)
    return not path.startswith("/") and bool(WEB.search(path))


def _names_a_web_path(node, names):
    for x in ast.walk(node):
        if isinstance(x, (ast.Constant, ast.JoinedStr, ast.BinOp, ast.Call)) and _is_web(_pieces(x, names)):
            return True
    return False


def _uses(node):
    """The names a function calls or reads, and the fixtures it asks for."""
    got = {x.id for x in ast.walk(node) if isinstance(x, ast.Name)}
    if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
        got |= {a.arg for a in node.args.args}
    return got


def _module(path, seen):
    """A test file: its functions, and which names in it lead to the web's source, here or through another test file."""
    if path in seen:
        return seen[path]
    tree = ast.parse(path.read_text(encoding="utf-8"))
    funcs, names, reads = {}, {}, set()
    seen[path] = funcs, reads
    for node in tree.body:
        if isinstance(node, ast.ImportFrom) and node.module and (TESTS / f"{node.module}.py").is_file():
            theirs = _module(TESTS / f"{node.module}.py", seen)[1]
            reads |= {a.asname or a.name for a in node.names if a.name in theirs}
    constants = [n for n in tree.body if isinstance(n, ast.Assign) and isinstance(n.targets[0], ast.Name)]
    for node in constants:
        names[node.targets[0].id] = _pieces(node.value, names)
        # (a folder to start from, as ADDONS = ".../addons", isn't the web's yet: what's joined to it says)
        if _is_web(names[node.targets[0].id]) or (not isinstance(node.value, ast.Call) and _names_a_web_path(node.value, names)):
            reads.add(node.targets[0].id)
    for node in tree.body:
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
            funcs[node.name] = node
    # helpers are followed as far as they go: a helper of a helper that opens the file reads it all the same
    while True:
        new = {n for n, f in funcs.items() if n not in reads and (_names_a_web_path(f, names) or _uses(f) & (reads - {n}))}
        if not new:
            return funcs, reads
        reads |= new


def _found():
    seen, out = {}, set()
    for path in sorted(TESTS.glob("test_*.py")):
        if path.name == pathlib.Path(__file__).name:
            continue
        funcs, reads = _module(path, seen)
        out |= {f"tests/{path.name}::{n}" for n in funcs if n.startswith("test_") and n in reads}
    return out


def _all_tests():
    return {f"tests/{p.name}::{n.name}" for p in TESTS.glob("test_*.py") for n in ast.parse(p.read_text(encoding="utf-8")).body
            if isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef)) and n.name.startswith("test_")}


def _rows():
    return json.loads(LEDGER.read_text(encoding="utf-8"))


def test_every_test_that_reads_the_web_is_in_the_ledger():
    found = _found()
    assert len(found) >= 380, f"only {len(found)} tests found that read the web: the search itself sees too little"
    missing = sorted(found - {r["test"] for r in _rows()})
    line = '{"test": "<name>", "stage": "<the stage its page moves in, 0 to 12, or stays>", "after": "<repoint, render, browser, keep or drop>"}'
    assert not missing, (f"these tests read the web page's source, which is moving to Svelte (docs/superpowers/plans/2027-01-01-svelte.md). "
                         f"Add a line like {line} to tests/web_ledger.json for each: {missing}")


def test_no_line_of_the_ledger_names_a_test_that_is_gone():
    rows = _rows()
    # a test that went stays written down, its state saying why and what took its place
    gone = sorted({r["test"] for r in rows if not str(r.get("state")).startswith("gone: ")} - _all_tests())
    assert not gone, f"renamed or removed: move its line in tests/web_ledger.json with it, or give it a state saying gone, with why: {gone}"
    names = [r["test"] for r in rows]
    assert len(names) == len(set(names)), sorted({n for n in names if names.count(n) > 1})


def test_every_line_of_the_ledger_says_what_becomes_of_its_test():
    rows = _rows()
    assert len(rows) >= 380
    bad = [r["test"] for r in rows if not (r.get("stage") in STAGES and r.get("after") in AFTER)]
    assert not bad, f"each line needs a stage ({sorted(STAGES)}) and after ({sorted(AFTER)}): {bad}"
    # where it stands now; a page's move changes this, and a test that goes says why
    odd = [r["test"] for r in rows if not (r.get("state", "reads .ts") in ("reads .ts", "renders", "in a browser") or str(r.get("state")).startswith("gone: "))]
    assert not odd, f'state is "reads .ts", "renders", "in a browser" or "gone: why": {odd}'
