#!/usr/bin/env python3
"""Build Hauler's per-ship cargo grid list from scunpacked-data ships.json.

Usage: build_ship_grids.py ships.json out_v1.json [--v2 out_v2.json] [--kotlin out.kt]

v1 entry: "Ship name|Label:COLSxROWSxHEIGHT;..."
v2 entry: "Ship name|Label:COLSxROWSxHEIGHT@DECK/ROW/COL;..."
  cells are 1 SCU (1.25 m). ROW runs front (small) to rear (large), COL runs left (small) to right (large),
  DECK is "top", "bottom" or "" - all taken from the grid's hardpoint name in the ship's loadout.
"""
import datetime
import json
import re
import sys

SKIP = re.compile(r"wikelo|teach's|best in show|citizencon|pyam|edition|bis\d|_bis|display|collector|"
                  r"temp_medical|boarded|shatteredblade|_fw_|_tsg|tier_", re.I)
MANUFACTURERS = {"Aegis", "Anvil", "Argo", "ARGO", "Banu", "C.O.", "Crusader", "Drake", "Esperia", "Gatac",
                 "Greycat", "Grey's", "MISC", "Origin", "RSI", "Tumbril", "Mirai", "Kruger", "Consolidated",
                 "Aopoa", "Musashi"}
DROP_TOKEN = re.compile(r"\d+|IC|Template|[A-Z]\d|MAX|Max|Cargo|DUR|MIS|TEMP")

ROW_WORDS = {"nose": -1.0, "front": 0.0, "fwd": 0.0, "mid": 1.0, "middle": 1.0, "center": 1.0, "centre": 1.0,
             "rear": 2.0, "back": 2.0, "aft": 2.0, "tail": 3.0, "lift": 2.5, "ramp": 2.5}
COL_WORDS = {"left": 0.0, "l": 0.0, "port": 0.0, "mid": 1.0, "middle": 1.0, "center": 1.0, "centre": 1.0,
             "right": 2.0, "r": 2.0, "starboard": 2.0}
OUTER = {"upper", "outer", "alcove", "side"}
INNER = {"lower", "inner"}


def grid_label(cls):
    m = re.search(r"(?:CargoGrid|CargoInventory)(.*)$", cls, re.I)
    toks = [t for t in (m.group(1) if m else "").strip("_").split("_") if t and not DROP_TOKEN.fullmatch(t)]
    toks = [re.sub(r"(?<=[a-z])(?=[A-Z])", " ", t) for t in toks]
    return " ".join(toks) or "Hold"


def walk(loadout, path=()):
    for e in loadout or []:
        hp = e.get("HardpointName") or ""
        cls = e.get("ClassName") or ""
        if "CargoGrid" in (e.get("Type") or "") or re.search(r"cargogrid|cargoinventory", cls, re.I):
            yield path + (hp,), cls
        yield from walk(e.get("Loadout") or [], path + (hp,))


def tokens(text):
    return [t for t in re.split(r"[^a-z0-9]+", text.lower()) if t]


def placement(hp_path, cls):
    """(deck, row, col, known) from hardpoint names, falling back to the grid's class name."""
    hp_toks = tokens(" ".join(hp_path[-2:]))
    cls_toks = tokens(re.sub(r"(?<=[a-z])(?=[A-Z])", "_", cls.split("CargoGrid")[-1]))
    deck, row, col, known = "", None, None, False
    for toks in (hp_toks, cls_toks):
        if "top" in toks and not deck:
            deck = "top"
        if ("bottom" in toks or "bot" in toks) and not deck:
            deck = "bottom"
        if row is None:
            hits = [ROW_WORDS[t] for t in toks if t in ROW_WORDS and t not in COL_WORDS]
            if hits:
                row = hits[0]
        if col is None:
            hits = [COL_WORDS[t] for t in toks if t in COL_WORDS and t not in ("mid", "middle", "center", "centre")]
            mids = [t for t in toks if t in ("center", "centre", "middle")]
            if hits:
                col = hits[0]
            elif mids:
                col = 1.0
    nums = [int(t) for t in hp_toks if t.isdigit()]
    if nums and (row is None or row == 1.0):
        row = float(nums[-1])
    if row is not None or col is not None or deck:
        known = True
    col = 1.0 if col is None else col
    toks = set(hp_toks)
    if toks & OUTER or toks & INNER:
        outward = -1 if col < 1.0 else 1
        col += outward * (0.4 if toks & OUTER else 0.2)
    return deck, row, col, known


def build(ships, with_position):
    out = set()
    for ship in ships:
        grids = ship.get("CargoGrids") or []
        if not grids:
            continue
        cls_name, name = ship.get("ClassName", ""), (ship.get("Name") or "").strip()
        if not name or SKIP.search(cls_name) or SKIP.search(name):
            continue
        parts = name.split()
        short = " ".join(parts[1:]) if parts[0] in MANUFACTURERS and len(parts) > 1 else name

        # Pair each cargo grid with a hardpoint of the same class, in loadout order.
        free = [(path, c) for path, c in walk(ship.get("Loadout")) if "armory" not in c.lower()]
        specs = []
        for g in grids:
            cols, rows, h = (round(g[k] / 1.25) for k in ("X", "Y", "Z"))
            if min(cols, rows, h) <= 0:
                continue
            cls = g.get("Class", "")
            want = set(tokens(re.sub(r"(?<=[a-z])(?=[A-Z])", "_", cls)))
            best, best_score = None, 0
            for i, (path, c) in enumerate(free):
                score = 100 if c.lower() == cls.lower() else len(want & set(tokens(re.sub(r"(?<=[a-z])(?=[A-Z])", "_", c))))
                if score > best_score:
                    best, best_score = i, score
            path = free.pop(best)[0] if best is not None else ()
            specs.append([grid_label(cls), cols, rows, h, *placement(path, cls)])
        if not specs:
            continue

        # No usable positions at all: stack front-to-rear by size (smallest forward, main hold aft).
        if not any(s[7] for s in specs):
            for i, s in enumerate(sorted(specs, key=lambda s: s[1] * s[2] * s[3])):
                s[5] = float(i)
        else:
            for s in specs:
                if s[5] is None:
                    s[5] = 1.0

        deck_order = {"top": 0, "": 1, "bottom": 2}
        specs.sort(key=lambda s: (deck_order.get(s[4], 1), s[5], s[6]))
        counts = {}
        for s in specs:
            counts[s[0]] = counts.get(s[0], 0) + 1
        seen, parts_out = {}, []
        for label, cols, rows, h, deck, row, col, _ in specs:
            if counts[label] > 1:
                seen[label] = seen.get(label, 0) + 1
                label = f"{label} {seen[label]}"
            label = re.sub(r"[|;:@/]", " ", label)
            text = f"{label}:{cols}x{rows}x{h}"
            if with_position:
                text += f"@{deck}/{row:g}/{col:g}"
            parts_out.append(text)
        out.add(f"{short.replace('|', ' ')}|{';'.join(parts_out)}")
    return sorted(out)


def feed(entries, version):
    return {
        "version": version,
        "generatedAt": datetime.datetime.now(datetime.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
        "source": "https://github.com/StarCitizenWiki/scunpacked-data",
        "entries": entries,
    }


def write_json(path, data):
    with open(path, "w", encoding="utf-8") as f:
        json.dump(data, f, indent=1, ensure_ascii=False)
        f.write("\n")


def main():
    if len(sys.argv) < 3:
        sys.exit(__doc__)
    with open(sys.argv[1], encoding="utf-8") as f:
        ships = json.load(f)
    v1 = build(ships, with_position=False)
    v2 = build(ships, with_position=True)
    if len(v1) < 50 or len(v2) < 50:
        sys.exit(f"Only {len(v2)} ships with cargo grids; refusing to publish")
    write_json(sys.argv[2], feed(v1, 1))
    if "--v2" in sys.argv:
        write_json(sys.argv[sys.argv.index("--v2") + 1], feed(v2, 2))
    if "--kotlin" in sys.argv:
        path = sys.argv[sys.argv.index("--kotlin") + 1]
        with open(path, "w", encoding="utf-8") as f:
            f.write("package com.star.citizen.haulingmilo.engine\n\n")
            f.write("/**\n * Built-in cargo grids per ship (fallback when the weekly feed can't be downloaded).\n"
                    " * Generated by tools/build_ship_grids.py from scunpacked-data ships.json.\n"
                    " * Format: \"Ship|Label:COLSxROWSxHEIGHT@DECK/ROW/COL;...\" in 1 SCU cells (1.25 m).\n"
                    " * ROW: front (small) to rear (large). COL: left (small) to right (large). DECK: top, bottom or blank.\n */\n")
            f.write("internal object ShipCargoGridData {\n    val entries: List<String> = listOf(\n")
            for e in v2:
                f.write("        " + json.dumps(e, ensure_ascii=False) + ",\n")
            f.write("    )\n}\n")
    print(f"{len(v2)} ships")


if __name__ == "__main__":
    main()
