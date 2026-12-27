#!/usr/bin/env python3
"""ETS2 preview pipeline.

    python src/pipeline.py extract  # pull models/textures/defs from every .scs
    python src/pipeline.py models   # export cargo GLBs from raw/
    python src/pipeline.py render   # render all previews (transparent, fitted)
    python src/pipeline.py snapshot # build src/data/cargo_meta.json from defs
    python src/pipeline.py map      # generate src/data/cargo_preview_map.py
    python src/pipeline.py all      # extract + models + render + snapshot + map
"""
import argparse
import concurrent.futures
import glob
import json
import os
import pprint
import re
import shutil
import subprocess
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
OUT = os.path.join(ROOT, "out")
PREV = os.path.join(OUT, "previews")
GLB = os.path.join(OUT, "glb")
MASK_DIR = os.path.join(ROOT, "raw", "vehicle", "trailer_eu", "company")
CACHE = os.path.join(PREV, ".cache")
CARGO_DEFS = os.path.join(ROOT, "raw", "def", "cargo")
MODEL_DEFS = os.path.join(ROOT, "raw", "def", "vehicle", "cargo")
COMPANY_DIR = os.path.join(ROOT, "raw", "def", "company")
META = os.path.join(ROOT, "src", "data", "cargo_meta.json")
DOTNET = os.path.join(ROOT, ".tools", "dotnet", "dotnet")
EXTRACTOR = os.path.join(ROOT, ".tools", "Extractor", "Extractor", "bin", "Release", "net10.0", "extractor.dll")
DEFAULT_GAME = "/Volumes/External/SteamLibrary/steamapps/common/Euro Truck Simulator 2"
EXTRACT_PATHS = ",".join([
    "/def/cargo", "/def/vehicle/cargo", "/def/company",
    "/vehicle/props", "/vehicle/machine", "/vehicle/railcar", "/vehicle/car",
    "/vehicle/truck", "/vehicle/trailer_owned", "/vehicle/trailer_eu",
    "/vehicle/share", "/automat", "/material",
])
RENDER = os.path.join(ROOT, "src", "scripts", "render_preview.py")
DDS2PNG = os.path.join(ROOT, "src", "scripts", "dds2png.py")

TRAILER_GLB = {
    "box": "trailer_box",
    "cool": "trailer_box",
    "krone": "trailer_box",
    "dumper": "trailer_dumper",
    "silo": "trailer_silo",
    "feldbinder": "trailer_silo",
    "tank": "trailer_fueltank",
    "food": "trailer_foodtank",
    "fuel": "trailer_fueltank",
    "flatbed": "trailer_flatbed",
}

TRAILER_TYPE = {
    "dryvan": "box", "curtainside": "box", "refrigerated": "box",
    "insulated": "box", "walkingfloor": "box",
    "dumper": "dumper", "silo": "silo",
    "fueltank": "fuel", "foodtank": "food",
    "gastank": "tank", "chemtank": "tank",
    "flatbed": "flatbed", "flatbed_cont": "flatbed",
    "lowbed": "flatbed", "lowboy": "flatbed", "lowloader": "flatbed",
    "_paneoorflls": "flatbed", "_paneallwals": "flatbed",
    "_paneassglss": "flatbed", "_gls_lergled": "flatbed",
}

BOX_TYPES = {
    "_trucansdatr", "_trucanspigr", "_trucanshotr", "_trucansvotr",
    "_ffb_t35ff35", "_ffb_m32ff32", "_ffb_r22ff22", "_ffb_p60ff60",
    "_profr17krfi", "_profebmkrib", "_coolr17krol", "_boxlboxkrox",
    "_car_anscagr", "_car_ansvors",
}

TYPE_DIRS = {
    "box": ["box", "cool", "krone"],
    "tank": ["tank", "fuel", "food", "feldbinder"],
    "food": ["food", "tank", "feldbinder"],
    "fuel": ["fuel", "tank"],
    "silo": ["silo", "feldbinder"],
    "dumper": ["dumper"],
    "flatbed": ["flatbed"],
}

SPECIAL_PREVIEW = {
    "ffb_eut35": "ffb_eut35_trailer",
    "ffb_kip60": "ffb_kip60_trailer",
    "ffb_tsaadr22": "ffb_tsaadr22_trailer",
    "ffb_tsalm32": "ffb_tsalm32_trailer",
    "krone_box": "krone_box_trailer",
    "krone_cool": "krone_cool_trailer",
    "krone_profi": "krone_profi_trailer",
    "krone_profib": "krone_profib_trailer",
    "floorpanels": "panel_transporter_trailer",
    "glass": "panel_transporter_trailer",
    "wallpanels": "panel_transporter_trailer",
    "glass_packed": "glass_trailer",
}

TYPE_DEFAULT_GLB = {
    "box": "trailer_box",
    "tank": "trailer_fueltank",
    "food": "trailer_foodtank",
    "fuel": "trailer_fueltank",
    "silo": "trailer_silo",
    "dumper": "trailer_dumper",
    "flatbed": "trailer_flatbed",
}


# -------------------------------------------------------------------- extract

def extract(game=DEFAULT_GAME):
    archives = sorted(glob.glob(os.path.join(game, "*.scs")))
    if not archives:
        raise SystemExit(f"no .scs archives found in {game}")

    print(f"extracting {len(archives)} archives ...")
    for i, archive in enumerate(archives, 1):
        subprocess.run(
            [DOTNET, EXTRACTOR, archive, f"-p={EXTRACT_PATHS}", f"-d={ROOT}/raw"],
            check=True, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        if i % 20 == 0 or i == len(archives):
            print(f"  {i}/{len(archives)}")
    print("done")


# -------------------------------------------------------------------- models

def export_models():
    subprocess.run([os.path.join(ROOT, "src", "scripts", "export_all_cargo.sh"),
                    "--skip-extract"], check=True)


# --------------------------------------------------------------------- render

def mask_png(stem):
    os.makedirs(CACHE, exist_ok=True)
    png = os.path.join(CACHE, stem + ".png")
    if not os.path.exists(png):
        subprocess.run([sys.executable, DDS2PNG,
                        os.path.join(MASK_DIR, stem + ".dds"), png],
                       check=True, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    return png


def render_one(task):
    glb, dest, mask = task
    cmd = [sys.executable, RENDER, os.path.join(GLB, glb + ".glb"), dest, "800"]
    if mask:
        cmd += ["--paint", mask, "--paint-uv", "1"]
    subprocess.run(cmd, check=True, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    return dest


def render(workers=6):
    tasks = []

    for p in glob.glob(os.path.join(GLB, "*.glb")):
        name = os.path.basename(p)[:-4]
        tasks.append((name, os.path.join(PREV, "models", name + ".png"), None))

    for p in glob.glob(os.path.join(PREV, "trailers", "*", "*.png")):
        ttype = os.path.basename(os.path.dirname(p))
        stem = os.path.basename(p)[:-4]
        glb = TRAILER_GLB.get(ttype)
        if not glb:
            continue
        mask = None
        if stem != "_default" and os.path.exists(os.path.join(MASK_DIR, stem + ".tobj")):
            mask = mask_png(stem)
        tasks.append((glb, p, mask))

    print(f"rendering {len(tasks)} previews ...")
    with concurrent.futures.ThreadPoolExecutor(max_workers=workers) as pool:
        for i, _ in enumerate(pool.map(render_one, tasks), 1):
            if i % 60 == 0:
                print(f"  {i}/{len(tasks)}")

    shutil.copyfile(os.path.join(PREV, "trailers", "box", "_default.png"),
                    os.path.join(PREV, "_default.png"))
    shutil.rmtree(CACHE, ignore_errors=True)
    print("done")


# ------------------------------------------------------------------------ map

def cargo_defs():
    out = {}
    for f in glob.glob(os.path.join(CARGO_DEFS, "*.sui")):
        text = open(f, errors="ignore").read()
        ids = re.findall(r"cargo_data\s*:\s*cargo\.([A-Za-z0-9_]+)", text)
        bts = sorted(set(re.findall(r"body_types\[\]\s*:\s*(\S+)", text)))
        for cid in ids:
            out[cid] = bts
    return out


def model_names(cid):
    d = os.path.join(MODEL_DEFS, cid)
    if not os.path.isdir(d):
        return []
    paths = set()
    for f in glob.glob(d + "/**/*.sii", recursive=True) + glob.glob(d + "/**/*.sui", recursive=True):
        paths |= set(re.findall(
            r'^\s*model\s*:\s*"([^"]+)"', open(f, errors="ignore").read(), re.M))
    names = []
    for p in paths:
        s = p.split("/")
        name = None
        if len(s) > 3 and s[2] in ("props", "machine", "railcar"):
            name = s[3]
        elif len(s) > 3 and s[2] == "car":
            name = s[4] if s[3] == "group" else s[3]
        elif len(s) > 3 and s[2] == "truck":
            name = os.path.splitext(s[-1])[0]
        if name and os.path.exists(os.path.join(GLB, name + ".glb")):
            names.append(name)
    return sorted(set(names))


def trailer_type(body_types):
    for bt in body_types:
        if bt in TRAILER_TYPE:
            return TRAILER_TYPE[bt]
    for bt in body_types:
        if bt in BOX_TYPES:
            return "box"
    if any(bt.startswith("_scs_l26") for bt in body_types):
        return "halloween"
    return "none"


def company_data():
    companies = [d for d in os.listdir(COMPANY_DIR)
                 if os.path.isdir(os.path.join(COMPANY_DIR, d))]
    produce, consume = {}, {}
    for c in companies:
        for f in glob.glob(os.path.join(COMPANY_DIR, c, "out", "*.sii")) + \
                 glob.glob(os.path.join(COMPANY_DIR, c, "out", "*.sui")):
            produce.setdefault(os.path.basename(f).rsplit(".", 1)[0], set()).add(c)
        for f in glob.glob(os.path.join(COMPANY_DIR, c, "in", "*.sii")) + \
                 glob.glob(os.path.join(COMPANY_DIR, c, "in", "*.sui")):
            consume.setdefault(os.path.basename(f).rsplit(".", 1)[0], set()).add(c)
    sizes = {c: len(glob.glob(os.path.join(COMPANY_DIR, c, "out", "*.sii"))) +
                len(glob.glob(os.path.join(COMPANY_DIR, c, "out", "*.sui")))
             for c in companies}
    return produce, consume, sizes


def skin_index():
    index = {}
    for ttype, dirs in TYPE_DIRS.items():
        items = []
        for d in dirs:
            p = os.path.join(PREV, "trailers", d)
            if not os.path.isdir(p):
                continue
            for f in sorted(os.listdir(p)):
                if f.endswith(".png") and f != "_default.png":
                    items.append((d, f[:-4]))
        index[ttype] = items
    return index


def find_skin(skins, ttype, company):
    for d, stem in skins.get(ttype, []):
        if stem == company or stem.startswith(company + "_"):
            return f"trailers/{d}/{stem}"
    return None


def build_meta():
    cargo = cargo_defs()
    produce, consume, sizes = company_data()
    meta = {
        "cargo": cargo,
        "models": {cid: model_names(cid) for cid in cargo},
        "produce": {cid: sorted(cs) for cid, cs in produce.items()},
        "consume": {cid: sorted(cs) for cid, cs in consume.items()},
        "sizes": sizes,
    }
    with open(META, "w") as f:
        json.dump(meta, f, separators=(",", ":"), sort_keys=True)
    print(f"meta: {len(cargo)} cargo ids -> {os.path.relpath(META, ROOT)}")
    return meta


def load_meta():
    if os.path.exists(META):
        with open(META) as f:
            return json.load(f)
    print("meta snapshot not found; building from defs/")
    return build_meta()


def build_map():
    skins = skin_index()
    meta = load_meta()
    produce = {cid: set(cs) for cid, cs in meta["produce"].items()}
    consume = {cid: set(cs) for cid, cs in meta["consume"].items()}
    sizes = meta["sizes"]
    cargo = meta["cargo"]
    models = meta["models"]
    data = {}

    for cid in sorted(cargo):
        special = SPECIAL_PREVIEW.get(cid)
        names = models.get(cid, [])
        ttype = trailer_type(cargo[cid])

        if special:
            data[cid] = ("trailer", "", f"out/previews/models/{special}.png")
        elif names:
            data[cid] = ("model", ttype, f"out/previews/models/{names[0]}.png")
        elif ttype == "halloween":
            data[cid] = ("trailer", "", "out/previews/models/halloween_trailer.png")
        else:
            company = None
            source = produce.get(cid, set())
            choices = [c for c in source if find_skin(skins, ttype, c)]
            if not choices:
                source = consume.get(cid, set())
                choices = [c for c in source if find_skin(skins, ttype, c)]
            if choices:
                company = min(choices, key=lambda c: (sizes.get(c, 999), c))
                preview = find_skin(skins, ttype, company)
                if preview:
                    preview = f"out/previews/{preview}.png"
            else:
                preview = None
            if preview is None:
                default = f"trailers/{ttype}/_default.png"
                preview = f"out/previews/{default}" \
                    if os.path.exists(os.path.join(PREV, default)) \
                    else f"out/previews/models/{TYPE_DEFAULT_GLB.get(ttype, 'trailer_box')}.png"
            data[cid] = ("trailer", ttype, preview)

    with open(os.path.join(ROOT, "src", "data", "cargo_preview_map.py"), "w") as f:
        f.write('"""Generated cargo_id -> (kind, trailer_type, preview).\n\n'
                'Regenerate with src/pipeline.py map.\n"""\n\n')
        f.write("CARGO = ")
        f.write(pprint.pformat(data, width=140, sort_dicts=True))
        f.write("\n")

    kinds = {}
    for kind, _, _ in data.values():
        kinds[kind] = kinds.get(kind, 0) + 1
    print(f"map: {len(data)} cargo ids {kinds}")


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("command",
                        choices=["extract", "models", "render", "map", "snapshot", "all"])
    parser.add_argument("--workers", type=int, default=6)
    parser.add_argument("--game", default=DEFAULT_GAME)
    args = parser.parse_args()

    if args.command in ("extract", "all"):
        extract(args.game)
    if args.command in ("models", "all"):
        export_models()
    if args.command in ("render", "all"):
        render(args.workers)
    if args.command in ("snapshot", "all"):
        build_meta()
    if args.command in ("map", "all"):
        build_map()


if __name__ == "__main__":
    main()
