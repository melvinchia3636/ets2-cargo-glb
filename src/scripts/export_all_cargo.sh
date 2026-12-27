#!/bin/bash
# Extract all ETS2 cargo models (props + machinery) and write one .glb per cargo.
set -euo pipefail

GAME="${GAME:-/Volumes/External/SteamLibrary/steamapps/common/Euro Truck Simulator 2}"
ROOT="$(cd "$(dirname "$0")/../.." && pwd)"
DOTNET="$ROOT/.tools/dotnet/dotnet"
EXTRACTOR="$ROOT/.tools/Extractor/Extractor/bin/Release/net10.0/extractor.dll"
PY="$ROOT/.venv/bin/python"
RAW="$ROOT/raw"
OUT="$ROOT/out/glb"
EXPORTER="$ROOT/src/GltfExporter/bin/Release/net10.0/gltf-export.dll"

ARCHIVES=(
    base_vehicle
    base_share
    dlc_heavy_cargo
    dlc_oversize
    dlc_trailers
    dlc_farm_machinery
    dlc_forest_harvesting
    dlc_bobcat
    dlc_jcb
    dlc_krone_agriculture
    dlc_volvo_construction
)

if [[ "${1:-}" != "--skip-extract" ]]; then
    for a in "${ARCHIVES[@]}"; do
        echo "Extracting $a ..."
        "$DOTNET" "$EXTRACTOR" "$GAME/$a.scs" \
            -p=/vehicle/props,/vehicle/machine,/vehicle/railcar,/vehicle/car/group,/vehicle/share,/vehicle/truck/share,/automat \
            -d="$RAW" 2>&1 | tail -1
    done
fi

mkdir -p "$OUT"
TMP="$(mktemp -d)"
trap 'rm -rf "$TMP"' EXIT

# Group LOD0 cargo models by cargo name.
find "$RAW/vehicle/props" "$RAW/vehicle/machine" \
    -path '*/cargo/*' -name '*.pmd' ! -iname '*lod*' 2>/dev/null |
    sort |
    while IFS= read -r pmd; do
        cargo="$(echo "$pmd" | awk -F/ '{for(i=1;i<=NF;i++) if($i=="props"||$i=="machine"){print $(i+1); exit}}')"
        echo "$pmd" >> "$TMP/$cargo.list"
    done

count=0
for list in "$TMP"/*.list; do
    cargo="$(basename "$list" .list)"
    args=()
    while IFS= read -r p; do args+=("$p"); done < "$list"
    echo "== $cargo (${#args[@]} model(s))"
    "$DOTNET" "$EXPORTER" --root "$RAW" --out "$OUT" --glb \
        --name "$cargo" --python "$PY" --dds-script "$ROOT/src/scripts/dds2png.py" \
        "${args[@]}" 2>&1 | grep -v '^  ' || true
    count=$((count + 1))
done

# Cargo models that live outside props/machine.
extras=(
    "raw/vehicle/railcar/czloko_effishunter_1000/cargo/cargo.pmd:czloko_effishunter_1000"
    "raw/vehicle/car/group/truck_trans_1/truck_transporter/cargo.pmd:truck_trans_1"
)
for spec in "${extras[@]}"; do
    pmd="${spec%%:*}"
    name="${spec##*:}"
    [[ -f "$pmd" ]] || continue
    echo "== $name (extra)"
    "$DOTNET" "$EXPORTER" --root "$RAW" --out "$OUT" --glb \
        --name "$name" --python "$PY" --dds-script "$ROOT/src/scripts/dds2png.py" "$pmd" 2>&1 | grep -v '^  ' || true
    count=$((count + 1))
done

echo "Done: $count cargo files in $OUT"
# Textures are embedded in the GLBs; the intermediate PNGs aren't needed.
rm -rf "$OUT/textures"
