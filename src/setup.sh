#!/usr/bin/env bash
# Install everything the pipeline needs, skipping whatever is already present:
#   - .venv with Python deps (src/requirements.txt)
#   - local .NET 10 SDK in .tools/dotnet
#   - Extractor (sk-zk/Extractor) cloned + built in .tools/Extractor
#   - src/GltfExporter built in Release (NuGet deps restored by dotnet)
set -euo pipefail

ROOT="$(cd "$(dirname "$0")/.." && pwd)"
cd "$ROOT"

DOTNET_DIR="$ROOT/.tools/dotnet"
DOTNET="$DOTNET_DIR/dotnet"
EXTRACTOR_DLL="$ROOT/.tools/Extractor/Extractor/bin/Release/net10.0/extractor.dll"
EXPORTER_DLL="$ROOT/src/GltfExporter/bin/Release/net10.0/gltf-export.dll"

# 1. Python venv + deps
if ! .venv/bin/python -c "import PIL, numpy, texture2ddecoder" >/dev/null 2>&1; then
    if [ ! -x .venv/bin/python ]; then
        echo "== creating .venv"
        python3 -m venv .venv
    fi
    echo "== installing Python deps"
    .venv/bin/python -m pip install -r src/requirements.txt
fi

# 2. .NET SDK
if [ ! -x "$DOTNET" ]; then
    echo "== installing .NET 10 SDK into .tools/dotnet"
    mkdir -p .tools
    [ -f .tools/dotnet-install.sh ] || \
        curl -fsSL https://dot.net/v1/dotnet-install.sh -o .tools/dotnet-install.sh
    bash .tools/dotnet-install.sh --channel 10.0 --install-dir "$DOTNET_DIR"
fi
export DOTNET_ROOT="$DOTNET_DIR"
export PATH="$DOTNET_DIR:$PATH"
export DOTNET_CLI_TELEMETRY_OPTOUT=1

# 3. Extractor (unpacks .scs archives)
if [ ! -f "$EXTRACTOR_DLL" ]; then
    if [ ! -d .tools/Extractor ]; then
        echo "== cloning sk-zk/Extractor"
        mkdir -p .tools
        git clone --depth 1 https://github.com/sk-zk/Extractor.git .tools/Extractor
    fi
    echo "== building Extractor"
    "$DOTNET" build .tools/Extractor/Extractor/Extractor.csproj -c Release
fi

# 4. glTF/GLB exporter
if [ ! -f "$EXPORTER_DLL" ]; then
    echo "== building src/GltfExporter"
    "$DOTNET" build src/GltfExporter/GltfExporter.csproj -c Release
fi
