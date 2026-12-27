# ETS2 cargo models → single-file GLB

Extracted 3D cargo models from the local Euro Truck Simulator 2 installation
(`/Volumes/External/SteamLibrary/steamapps/common/Euro Truck Simulator 2`).

## Results

**`out/glb/` — 185 self-contained `.glb` models** (textures embedded):
cargo/machine models plus trailer visuals used as fallbacks.

- **60 prop cargos**: containers, logs, marble, pipes, transformer, wind blade,
  yacht, oversize loads, etc.
- **76 machines**: farm, forestry, Bobcat, JCB, Volvo CE, Krone agriculture,
  heavy/oversize machines.
- railcars, car/van transporter loads, 20/40 ft containers, tank trailers.
- Variants are placed **side by side along +X** in one GLB, one named node each.

### Preview assets

```
out/
├── glb/                        185 .glb models
└── previews/
    ├── models/<model>.png      185 model/trailer renders
    ├── trailers/<type>/...     301 paint-job masks + type defaults
    └── _default.png            generic fallback
```

The `defs*` extraction folders are no longer needed: their cargo/company/model
data is snapshotted in `src/data/cargo_meta.json`. There is **no per-cargo image
folder**. `src/data/cargo_preview_map.py` maps each
of the **418 cargo ids** to either a model render or a trailer type, and
`src/scripts/resolve_preview.py` derives the final image at runtime:

- cargo with a visible model → `previews/models/<model>.png`
- enclosed/bulk cargo → `previews/trailers/<type>/<company skin>.png`
  (tries `comp_src_id`, then `comp_dst_id`)
- no matching skin → the cargo's default trailer image
- unknown cargo → `previews/_default.png`

There are **301 rendered paint-job masks**. Paint-job masks use **UV set 1**
(`TEXCOORD_1`) — UV0 makes the art repeat per side panel.

## Job → cargo mapping (`lifeforge` DB)

`src/pipeline.py map` regenerates the cargo map.

| File | Contents |
|---|---|
| `src/data/cargo_preview_map.py` | generated cargo_id → (kind, trailer type, default preview) |
| `src/scripts/resolve_preview.py` | derives the preview path for a job at runtime |

No preview path is stored per job and no CSV/SQL files are shipped in `out/`.
`resolve_preview.py` uses `comp_src_id`, then `comp_dst_id`, then falls back to
the cargo's default preview and finally `previews/_default.png`.

Current 53 jobs: **18 use a cargo model**, **34 use a trailer visual**, **1**
(`vans_vt`) uses a placeholder spawn box. All 53 have a preview file.

```sh
.venv/bin/python src/pipeline.py map
```

## Coordinate system

SCS model space is **X right, Y up, Z forward**, which already matches glTF's
up axis, so no axis conversion is applied. Models keep their in-game origin
(cargo is usually authored relative to the trailer mount, not the ground).

## Source archives

HashFS v2 (`SCS#` / `CITY`, introduced in 1.50), so `unzip` cannot open `.scs`.

| Content | Archives |
|---|---|
| Props / base cargo | `base_vehicle`, `base_share`, `dlc_trailers` |
| Heavy / oversize cargo | `dlc_heavy_cargo`, `dlc_oversize` |
| Machinery | `dlc_farm_machinery`, `dlc_forest_harvesting`, `dlc_bobcat`, `dlc_jcb`, `dlc_krone_agriculture`, `dlc_volvo_construction` |

Geometry lives in `/vehicle/props/<cargo>/cargo/` and
`/vehicle/machine/<machine>/cargo/`; materials in `/automat/`.

## Usage

```sh
# Full pipeline from an ETS2 install (installs missing deps first)
make all GAME="/path/to/Euro Truck Simulator 2"

# Individual stages: setup, extract, models, render, snapshot, map
make setup
make map

# Cleanup
make clean      # caches + build artifacts
make distclean  # also out/, raw/, .tools/, .venv/
```

`make setup` (run automatically by the pipeline targets) creates `.venv`,
installs `src/requirements.txt`, downloads a local .NET 10 SDK into
`.tools/dotnet`, clones/builds `sk-zk/Extractor`, and builds `src/GltfExporter`.

Equivalent manual invocation:

```sh
# Full pipeline from an ETS2 install
.venv/bin/python src/pipeline.py all --game "/path/to/Euro Truck Simulator 2"

# Individual stages
.venv/bin/python src/pipeline.py extract   # models, textures, defs from every .scs -> raw/
.venv/bin/python src/pipeline.py models    # PMD/PMG -> out/glb/*.glb
.venv/bin/python src/pipeline.py render    # transparent, fitted previews
.venv/bin/python src/pipeline.py snapshot  # raw/def -> src/data/cargo_meta.json
.venv/bin/python src/pipeline.py map       # cargo_meta.json -> cargo_preview_map.py
```

Single cargo / custom selection:

```sh
.tools/dotnet/dotnet src/GltfExporter/bin/Release/net10.0/gltf-export.dll \
  --root raw --out out/glb --glb --name my_cargo \
  --python .venv/bin/python --dds-script src/scripts/dds2png.py \
  raw/vehicle/props/transformer/cargo/cargo.pmd
```

Preview any GLB (flat-shaded software render, no textures):

```sh
.venv/bin/python src/scripts/render_preview.py out/glb/yacht.glb preview.png
```

## Pipeline

- `sk-zk/Extractor` (built from source with a local .NET 10 SDK) unpacks
  HashFS v2 and reconstructs packed `.tobj`/`.dds` texture objects.
- `TruckLib.Models` parses binary `.pmd`/`.pmg` (PMG 0x15).
- `src/GltfExporter` writes glTF 2.0 and GLB: positions, normals, UVs,
  materials, embedded textures, Z-up-free Y-up output, LOD0.
- `src/scripts/dds2png.py` decodes DDS with `texture2ddecoder` (BC1/3/4/5/6/7).

### Z-fighting / "surfaces poking through"

SCS models often contain a `eut2.shadowonly.rfx` mesh (a full duplicate of the
body used for shadow rendering) and a `eut2.fakeshadow.rfx` flat quad under the
vehicle. Both are **skipped** — the first caused z-fighting, the second showed
up as a grey "bottom sheet". Materials using `glass`, `decal`/`.over`, or the
SCS alpha suffix `.a.rfx` are exported with `alphaMode: BLEND`, so windows,
decals and body-wide livery overlays render correctly instead of covering the
model as opaque geometry. Texture PNGs also keep their full relative path
inside `textures/`, because generic basenames like `color.dds` exist in many
machine folders and previously collided in a shared texture directory. Blended overlays are also
nudged slightly toward the camera in the preview renderer.

Limitations: static meshes only (no animations/skins), LOD0 only, SCS shader
effects approximated as PBR (metallic 0, roughness 0.55). Some SCS materials
use atlases or effects that won't look identical to the game.

## Licensing

These are copyrighted SCS Software assets from your own game installation.
Use them for personal projects/modding; do not redistribute the extracted
models or textures.
