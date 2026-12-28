"""Function-by-function comparison of a rebuilt Cake DLL with the official one.

usage: compare.py official.dll rebuilt.dll rebuilt.map outdir
"""
import difflib, os, re, struct, sys
import capstone, pefile

md = capstone.Cs(capstone.CS_ARCH_X86, capstone.CS_MODE_64)
md.detail = True


def load(path):
    pe = pefile.PE(path)
    img = pe.get_memory_mapped_image()
    imports = {i.address - pe.OPTIONAL_HEADER.ImageBase: (i.name or b"?").decode()
               for d in pe.DIRECTORY_ENTRY_IMPORT for i in d.imports}
    pdata = next(s for s in pe.sections if s.Name.startswith(b".pdata"))
    entries = sorted(e for e in (struct.unpack_from("<III", img, pdata.VirtualAddress + o)
                                 for o in range(0, pdata.Misc_VirtualSize, 12)) if e[0])
    ranges = []
    for begin, end, unwind in entries:
        if img[unwind] >> 3 & 4 and ranges:  # chained fragment of the previous function
            ranges[-1][1] = end
        else:
            ranges.append([begin, end])
    functions = {}
    for begin, end in ranges:
        # switch jump tables are stored after the code: stop where the first one starts
        limit, tables = end, set()
        for i in md.disasm(img[begin:end], begin):
            if i.address >= limit:
                break
            for o in i.operands:
                if (o.type == capstone.x86.X86_OP_MEM and o.mem.index and i.address < o.mem.disp < end
                        and o.mem.base not in (capstone.x86.X86_REG_RSP, capstone.x86.X86_REG_RBP)):
                    limit = min(limit, o.mem.disp)
                    tables.add(o.mem.disp)
        ins = []
        for i in md.disasm(img[begin:limit], begin):
            if i.mnemonic == "int3":
                continue
            ops = i.op_str
            for t in tables:
                ops = ops.replace(f"+ {t:#x}]", "+ TABLE]")
            if i.group(capstone.CS_GRP_JUMP) or i.group(capstone.CS_GRP_CALL):
                if i.operands[0].type == capstone.x86.X86_OP_IMM:
                    ops = "TARGET"
            for o in i.operands:
                if o.type == capstone.x86.X86_OP_MEM and o.mem.base == capstone.x86.X86_REG_RIP:
                    target = i.address + i.size + o.mem.disp
                    text = img[target:target + 60].split(b"\0")[0]
                    if target in imports:
                        label = imports[target]
                    elif len(text) > 3 and all(32 <= c < 127 or c == 10 for c in text):
                        label = "[%r]" % text.decode()
                    else:
                        label = "[GLOBAL]"
                    ops = re.sub(r"\[rip[^\]]*\]", lambda m: label, ops)
            # offsets of tables addressed from the image base move between builds
            ops = re.sub(r"\+ 0x[0-9a-f]{5,}\]", "+ TABLE]", ops)
            ins.append(f"{i.mnemonic} {ops}")
        functions[begin] = ins
    return pe, functions


def map_names(path):
    names = {}
    for line in open(path, errors="replace"):
        m = re.match(r"\s*[0-9a-f]{4}:[0-9a-f]{8}\s+(\S+)\s+([0-9a-f]{16})\s", line)
        if m:
            names[int(m[2], 16) - 0x180000000] = m[1]
    return names


def compiler_builds(pe):
    values = (pe.parse_rich_header() or {"values": []})["values"]
    return sorted({(values[i] >> 16, values[i] & 0xFFFF, values[i + 1]) for i in range(0, len(values), 2)})


official_path, rebuilt_path, map_path, out = sys.argv[1:]
os.makedirs(out, exist_ok=True)
official_pe, official = load(official_path)
rebuilt_pe, rebuilt = load(rebuilt_path)
names = map_names(map_path)

# identical code first, then the most similar of what is left
matches, used, by_code = {}, set(), {}
for address, ins in official.items():
    by_code.setdefault(tuple(ins), []).append(address)
for address, ins in rebuilt.items():
    if by_code.get(tuple(ins)):
        matches[address] = (by_code[tuple(ins)].pop(), 1.0)
        used.add(matches[address][0])
candidates = []
for r, ri in rebuilt.items():
    if r in matches:
        continue
    for o, oi in official.items():
        if o in used or min(len(ri), len(oi)) * 3 < max(len(ri), len(oi)):
            continue
        sm = difflib.SequenceMatcher(None, oi, ri, autojunk=False)
        if sm.quick_ratio() > 0.5:
            candidates.append((sm.ratio(), r, o))
for score, r, o in sorted(candidates, reverse=True):
    if r not in matches and o not in used and score > 0.3:
        matches[r] = (o, score)
        used.add(o)

different = []
for r, (o, score) in matches.items():
    if score < 1.0:
        name = names.get(r, f"sub_{r:x}")
        different.append((score, name, o, r))
        safe = re.sub(r"\W", "_", name)[:80]
        with open(os.path.join(out, f"{safe}_{r:x}.diff"), "w") as f:
            f.write("\n".join(difflib.unified_diff(official[o], rebuilt[r], "official", "rebuilt", lineterm="")))

identical = sum(score == 1.0 for _, score in matches.values())
print("## Rebuilt DLL compared with official 1.89k\n")
print(f"- Functions: {len(official)} official, {len(rebuilt)} rebuilt, {identical} identical")
o_builds, r_builds = compiler_builds(official_pe), compiler_builds(rebuilt_pe)
print(f"- Compiler records match: {'yes' if o_builds == r_builds else 'no'}")
print(f"  - official (id, build, count): {o_builds}")
print(f"  - rebuilt (id, build, count): {r_builds}")
print("\n### Differing functions (least similar first)\n")
print("| similarity | function | official address | rebuilt address |\n|---|---|---|---|")
for score, name, o, r in sorted(different)[:60]:
    print(f"| {score:.3f} | {name} | {o:#x} | {r:#x} |")
print("\n### Official functions with no counterpart\n")
print(", ".join(f"{a:#x} ({len(i)} instructions)" for a, i in official.items() if a not in used and len(i) > 15) or "none")

print("\n### Rebuilt functions with no counterpart\n")
matched_rebuilt = set(matches)
lonely = {a: i for a, i in rebuilt.items() if a not in matched_rebuilt and len(i) > 15}
print(", ".join(f"{names.get(a, f'sub_{a:x}')} at {a:#x} ({len(i)} instructions)" for a, i in lonely.items()) or "none")
# full listings, so unpaired functions can be compared by hand
for label, group, source in (("official", [a for a in official if a not in used and len(official[a]) > 15], official),
                             ("rebuilt", list(lonely), rebuilt)):
    for a in group:
        with open(os.path.join(out, f"unmatched_{label}_{a:x}.asm"), "w") as f:
            f.write("\n".join(source[a]))
