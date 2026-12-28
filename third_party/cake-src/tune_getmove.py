"""Tries small, behaviour-preserving rewrites and keeps those that bring cake_getmove closer.

usage (from the repository root, with the MSVC environment set up):
    python third_party/cake-src/tune_getmove.py

Each tweak is built twice: as normal, and with booklookup hidden (cake_book.c without /GL),
which shows the differences other than the booklookup call. Tweaks that raise either score
without losing a matching function are then combined. Results: report/tune/summary.md
"""
import difflib, os, re, shutil, subprocess, sys

import try_variants as t

MOVE_COPY = "\t\t\tbookmove = movelist[bookindex];\n"
DEPTH = "\tunsigned int bookdepth=0;\n"
INDEX = "\tint bookindex=-1,booklookupvalue;\n"
RESET = "\tint reset = (info & 1);\n"
VALUES = "\tint values[MAXMOVES];\n"


def edits(*changes):
    def apply(folder):
        for name, old, new in changes:
            t.edit(folder, name, old, new)
    return apply


def notation(*pairs):
    return edits(*[("cake_misc.c", old, new) for old, new in pairs])


def swap_or(folder):
    """(bm|bk) -> (bk|bm) and (wm|wk) -> (wk|wm) in the from/to lines; works after swap_and too."""
    path = os.path.join(folder, "cake_misc.c")
    text = open(path, "rb").read()
    for old, new in ((b"(m->bm|m->bk)", b"(m->bk|m->bm)"), (b"(m->wm|m->wk)", b"(m->wk|m->wm)")):
        if text.count(old) != 2:
            raise RuntimeError(f"cake_misc.c: expected two matches for {old!r}")
        text = text.replace(old, new)
    open(path, "wb").write(text)


TWEAKS = {
    "swap_and": notation(
        ("from = (m->bm|m->bk)&(p->bm|p->bk);", "from = (p->bm|p->bk)&(m->bm|m->bk);"),
        ("to = (m->bm|m->bk)&(~(p->bm|p->bk));", "to = (~(p->bm|p->bk))&(m->bm|m->bk);"),
        ("from=(m->wm|m->wk)&(p->wm|p->wk);", "from=(p->wm|p->wk)&(m->wm|m->wk);"),
        ("to=  (m->wm|m->wk)&(~(p->wm|p->wk));", "to=  (~(p->wm|p->wk))&(m->wm|m->wk);")),
    "swap_or": swap_or,
    "swap_capture_test": notation(
        ("if(m->wk|m->wm) c='x';", "if(m->wm|m->wk) c='x';"),
        ("if(m->bk|m->bm) c='x';", "if(m->bm|m->bk) c='x';")),
    "copy_bookmove_by_field": edits(("cakepp.c", MOVE_COPY,
        "".join(f"\t\t\tbookmove.{f} = movelist[bookindex].{f};\n" for f in ("bm", "bk", "wm", "wk")))),
    "laststr_first": t.move_laststr("\tchar Lstr[1024];\n\tint bookfound=1,bookbestvalue=-MATE;\n"),
    "bookindex_before_bookdepth": edits(("cakepp.c", DEPTH + INDEX, INDEX + DEPTH)),
    "reset_before_values": edits(("cakepp.c", VALUES + RESET, RESET + VALUES)),
    "separate_booklookupvalue": edits(("cakepp.c", INDEX, "\tint booklookupvalue;\n\tint bookindex=-1;\n")),
}


def compile_tree(name, changes):
    src = os.path.join(t.ROOT, "variant-build", "tune_" + name)
    shutil.copytree(t.CAKE, src, dirs_exist_ok=True, ignore=shutil.ignore_patterns(".git", "obj"))
    for change in changes:
        change(src)
    project = open(os.path.join(src, "cake.vcxproj"), encoding="utf-8-sig").read()
    sources = re.findall(r'<ClCompile Include="([^"]+)"', project)
    os.makedirs(os.path.join(src, "obj"), exist_ok=True)
    os.makedirs(os.path.join(src, "hidden"), exist_ok=True)
    t.run(["cl", *t.FLAGS, "/Foobj\\", *sources], src)
    t.run(["cl", *[f for f in t.FLAGS if f != "/GL"], "/Fohidden\\", "cake_book.c"], src)
    return src, sources


def link_and_score(name, mode, src, sources):
    out = os.path.join(t.ROOT, "report", "tune", name, mode)
    os.makedirs(out, exist_ok=True)
    dll, mapfile = os.path.join(out, "cake.dll"), os.path.join(out, "cake.map")
    objects = [("hidden\\" if mode == "hidden" and s == "cake_book.c" else "obj\\")
               + os.path.splitext(s)[0] + ".obj" for s in sources]
    t.run(["link", "/nologo", "/DLL", "/LTCG", "/MANIFEST:EMBED", "/OPT:REF", "/OPT:ICF", "/SUBSYSTEM:WINDOWS",
           "/FORCE:MULTIPLE", "/DEF:cakedll.def", f"/MAP:{mapfile}", f"/OUT:{dll}", *objects,
           "kernel32.lib", "user32.lib", "advapi32.lib", "shell32.lib", "shlwapi.lib",
           os.path.join(t.ROOT, "egdb_8x8", "egdb64.lib")], src)
    report = subprocess.run(
        [sys.executable, os.path.join(t.ROOT, "third_party", "cake-src", "compare.py"),
         os.path.join(t.ROOT, "third_party", "cake", "cake_189k.dll"), dll, mapfile, os.path.join(out, "functions")],
        capture_output=True, text=True, check=True).stdout
    open(os.path.join(out, "functions.md"), "w", encoding="utf-8").write(report)
    os.remove(dll)  # keep the artifact small
    found = re.search(r"^\| ([\d.]+) \| cake_getmove \|", report, re.M)
    return (float(found[1]) if found else 1.0), int(re.search(r"(\d+) identical", report)[1])


def measure(name, changes):
    try:
        src, sources = compile_tree(name, changes)
        result = {mode: link_and_score(name, mode, src, sources) for mode in ("normal", "hidden")}
        shutil.rmtree(src, ignore_errors=True)
        return result
    except Exception as error:
        print(f"::warning::{name} failed: {error}", flush=True)
        return None


def row(name, result):
    if result is None:
        return f"| {name} | failed | | | |"
    (a, b), (c, d) = result["normal"], result["hidden"]
    return f"| {name} | {a:.3f} | {b} | {c:.3f} | {d} |"


def main():
    subprocess.run([sys.executable, "-m", "pip", "install", "--quiet", "pefile==2024.8.26", "capstone==5.0.6"], check=True)
    rows = ["## cake_getmove tuning", "", "| tweak | normal | identical | hidden | identical |", "|---|---|---|---|---|"]
    base = measure("baseline", [])
    if base is None:
        sys.exit("baseline build failed")
    rows.append(row("baseline", base))
    helpful = []
    for name, change in TWEAKS.items():
        result = measure(name, [change])
        rows.append(row(name, result))
        print(rows[-1], flush=True)
        if result and all(result[m][1] >= base[m][1] for m in result) and any(result[m][0] > base[m][0] for m in result):
            helpful.append(name)
    if len(helpful) > 1:
        rows.append(row("combined: " + ", ".join(helpful), measure("combined", [TWEAKS[n] for n in helpful])))
    rows += ["", "Helpful tweaks: " + (", ".join(helpful) or "none")]
    summary = "\n".join(rows) + "\n"
    open(os.path.join(t.ROOT, "report", "tune", "summary.md"), "w", encoding="utf-8").write(summary)
    print(summary)
    if "GITHUB_STEP_SUMMARY" in os.environ:
        open(os.environ["GITHUB_STEP_SUMMARY"], "a", encoding="utf-8").write(summary)


if __name__ == "__main__":
    main()
