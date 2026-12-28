"""Builds source and compiler variants of Cake and compares each with the official x64 DLL.

usage (from the repository root, with the MSVC environment set up):
    python third_party/cake-src/try_variants.py
"""
import os, re, shutil, subprocess, sys

ROOT = os.getcwd()
CAKE = os.path.join(ROOT, "cake")
FLAGS = "/nologo /c /MP /TC /O2 /Ob2 /Oi /Ot /Oy /Gy /GL /MT /GS- /Gz /DWIN32 /DNDEBUG /D_WINDOWS /D_USRDLL /DCAKE_EXPORTS /D_WINDLL /D_MBCS".split()
CALL = "booklookup(p,&booklookupvalue,0,&bookdepth,&bookindex,str, book, bookentries, usethebook, fp)"


def edit(folder, name, old, new):
    path = os.path.join(folder, name)
    text = open(path, "rb").read().decode("latin-1").replace("\r\n", "\n")
    if text.count(old) != 1:
        raise RuntimeError(f"{name}: expected one match for {old!r}, found {text.count(old)}")
    open(path, "wb").write(text.replace(old, new).replace("\n", "\r\n").encode("latin-1"))


def second_caller(d):
    edit(d, "cakepp.c", "\nint cake_getmove(",
         "\nint booktest(POSITION *p, char *str)\n{\n\tint value = 0, best = -1;\n\tint32 depth = 0;\n"
         "\treturn booklookup(p, &value, 1, &depth, &best, str, book, bookentries, usethebook, 0);\n}\n\nint cake_getmove(")
    edit(d, "cakedll.c", '\tif(strcmp(command,"name")==0)',
         '\tif(strcmp(command,"booktest")==0)\n\t{\n\t\tPOSITION q;\n\t\tint booktest(POSITION *p, char *str);\n'
         '\t\tmemset(&q, 0, sizeof(q));\n\t\tsprintf(reply, "%i", booktest(&q, reply));\n\t\treturn 1;\n\t}\n\n\tif(strcmp(command,"name")==0)')


def function_pointer(d):
    edit(d, "cakepp.c", "\nint cake_getmove(",
         "\nstatic int (*volatile booklookup_ptr)(POSITION *, int *, int, int32 *, int *, char *, HASHENTRY *, int, int, FILE *) = (void *)booklookup;\n\nint cake_getmove(")
    edit(d, "cakepp.c", CALL, CALL.replace("booklookup(", "booklookup_ptr("))


def use_arguments(d):
    edit(d, "cake_book.c", "\n\tindex = hash.key % size;\n",
         '\n\tif (depth != 0 || usethebook == 0)\n\t\tprintf("%i %i", depth, usethebook);\n\tindex = hash.key % size;\n')


LASTSTR = '\tchar laststr[1024] = "";\t// status text of the last completed iteration\n'


def move_laststr(before):
    """Declares laststr just above the given line of cake_getmove."""
    def change(d):
        edit(d, "cakepp.c", LASTSTR, "")
        edit(d, "cakepp.c", before, LASTSTR + before)
    return change


above_bookdepth = move_laststr("\tunsigned int bookdepth=0;\n")
above_bookmove = move_laststr("\tMOVE bookmove;\n")
NO_GL = {"cake_book.c": [f for f in FLAGS if f != "/GL"]}


# name: (source edit, {file: flags} overrides, flags for every file)
VARIANTS = {
    "baseline": (None, {}, FLAGS),
    "laststr_above_bookdepth": (above_bookdepth, {}, FLAGS),
    "laststr_above_bookmove": (above_bookmove, {}, FLAGS),
    # booklookup hidden: these do not match booklookup, but show what else differs in cake_getmove
    "hidden": (None, NO_GL, FLAGS),
    "hidden_laststr_above_bookdepth": (above_bookdepth, NO_GL, FLAGS),
    "hidden_laststr_above_bookmove": (above_bookmove, NO_GL, FLAGS),
}


def run(command, cwd):
    result = subprocess.run(command, cwd=cwd, capture_output=True, text=True, errors="replace")
    if result.returncode:
        raise RuntimeError(result.stdout[-3000:] + result.stderr[-3000:])


def build(name, change, overrides, flags):
    out = os.path.join(ROOT, "report", "variants", name)
    src = os.path.join(ROOT, "variant-build", name)
    os.makedirs(out, exist_ok=True)
    shutil.copytree(CAKE, src, dirs_exist_ok=True, ignore=shutil.ignore_patterns(".git", "obj"))
    # start from a booklookup that is not exported, whatever the patch says
    path = os.path.join(src, "cake_book.c")
    text = open(path, "rb").read().replace(b"__declspec(dllexport) int booklookup(", b"int booklookup(")
    open(path, "wb").write(text)
    if change:
        change(src)
    project = open(os.path.join(src, "cake.vcxproj"), encoding="utf-8-sig").read()
    sources = re.findall(r'<ClCompile Include="([^"]+)"', project)
    os.makedirs(os.path.join(src, "obj"), exist_ok=True)
    normal = [s for s in sources if s not in overrides]
    run(["cl", *flags, "/Foobj\\", *normal], src)
    for source, special in overrides.items():
        run(["cl", *special, "/Foobj\\", source], src)
    dll, mapfile = os.path.join(out, "cake.dll"), os.path.join(out, "cake.map")
    run(["link", "/nologo", "/DLL", "/LTCG", "/MANIFEST:EMBED", "/OPT:REF", "/OPT:ICF", "/SUBSYSTEM:WINDOWS",
         "/FORCE:MULTIPLE", "/DEF:cakedll.def", f"/MAP:{mapfile}", f"/OUT:{dll}",
         *[f"obj\\{os.path.splitext(s)[0]}.obj" for s in sources],
         "kernel32.lib", "user32.lib", "advapi32.lib", "shell32.lib", "shlwapi.lib",
         os.path.join(ROOT, "egdb_8x8", "egdb64.lib")], src)
    compare = os.path.join(ROOT, "third_party", "cake-src", "compare.py")
    official = os.path.join(ROOT, "third_party", "cake", "cake_189k.dll")
    report = subprocess.run([sys.executable, compare, official, dll, mapfile, os.path.join(out, "functions")],
                            capture_output=True, text=True, check=True).stdout
    open(os.path.join(out, "functions.md"), "w", encoding="utf-8").write(report)
    return report


def main():
    subprocess.run([sys.executable, "-m", "pip", "install", "--quiet", "pefile==2024.8.26", "capstone==5.0.6"], check=True)
    rows = ["## Variants", "", "| variant | identical | records match | functions that differ |", "|---|---|---|---|"]
    for name, (change, overrides, flags) in VARIANTS.items():
        try:
            report = build(name, change, overrides, flags)
            identical = re.search(r"(\d+) identical", report)[1]
            records = re.search(r"records match: (\w+)", report)[1]
            found = re.findall(r"^\| ([\d.]+) \| (\S+) \|", report, re.M)
            differing = ", ".join(f"{f} {s}" for s, f in found[:6]) + (" …" if len(found) > 6 else "")
            rows.append(f"| {name} | {identical} | {records} | {differing or 'none'} |")
        except Exception as error:
            print(f"::warning::variant {name} failed: {error}")
            rows.append(f"| {name} | failed | | |")
        print(rows[-1], flush=True)
    summary = "\n".join(rows) + "\n"
    open(os.path.join(ROOT, "report", "variants", "summary.md"), "w", encoding="utf-8").write(summary)
    if "GITHUB_STEP_SUMMARY" in os.environ:
        open(os.environ["GITHUB_STEP_SUMMARY"], "a", encoding="utf-8").write(summary)


if __name__ == "__main__":
    main()
