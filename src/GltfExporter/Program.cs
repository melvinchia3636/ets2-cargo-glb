using System.Diagnostics;
using System.Globalization;
using System.Numerics;
using System.Text;
using System.Text.Json;
using System.Text.Json.Nodes;
using System.Text.RegularExpressions;
using TruckLib.Models;

// Exports SCS .pmd/.pmg cargo models to glTF 2.0 (+ .bin + PNG textures).
// Usage: gltf-export --root <extracted-game-root> --out <dir> <model1.pmd> ...

var root = "";
var outDir = ".";
var python = "python3";
var script = Path.Combine(AppContext.BaseDirectory, "dds2png.py");
var inputs = new List<string>();
var glb = false;
var sameOrigin = false;
var alignInputs = false;
var paintTobj = "";
var paintUV = 1;
var name = "";
var gap = 0.75f;

for (int i = 0; i < args.Length; i++)
{
    switch (args[i])
    {
        case "--root": root = args[++i]; break;
        case "--out": outDir = args[++i]; break;
        case "--python": python = args[++i]; break;
        case "--dds-script": script = args[++i]; break;
        case "--glb": glb = true; break;
        case "--same-origin": sameOrigin = true; break;
        case "--align": alignInputs = true; break;
        case "--paint": paintTobj = args[++i]; break;
        case "--paint-uv": paintUV = int.Parse(args[++i], CultureInfo.InvariantCulture); break;
        case "--name": name = args[++i]; break;
        case "--gap": gap = float.Parse(args[++i], CultureInfo.InvariantCulture); break;
        default: inputs.Add(args[i]); break;
    }
}

Directory.CreateDirectory(outDir);
Directory.CreateDirectory(Path.Combine(outDir, "textures"));

var job = new ExportJob(root, outDir, python, script, gap, sameOrigin, alignInputs, paintTobj, paintUV);

foreach (var input in inputs)
{
    job.Export(input);
}

if (string.IsNullOrEmpty(name))
{
    name = inputs.Count == 1
        ? Path.GetFileNameWithoutExtension(inputs[0])
        : "models";
}

job.Write(name, glb);
Console.WriteLine($"Wrote {Path.Combine(outDir, name)}.{(glb ? "glb" : "gltf")}");

sealed class ExportJob
{
    private readonly string root;
    private readonly string outDir;
    private readonly string python;
    private readonly string ddsScript;

    private readonly MemoryStream bin = new();
    private readonly JsonArray bufferViews = new();
    private readonly JsonArray accessors = new();
    private readonly JsonArray materials = new();
    private readonly JsonArray meshes = new();
    private readonly JsonArray nodes = new();
    private readonly JsonArray images = new();
    private readonly JsonArray textures = new();
    private readonly JsonArray samplers = new();

    private readonly Dictionary<string, int> materialCache = new();
    private readonly Dictionary<string, string> effectCache = new();
    private readonly Dictionary<string, int> imageCache = new();
    private readonly int samplerRepeat;
    private readonly int samplerClamp;
    private readonly float gap;
    private readonly bool sameOrigin;
    private readonly bool alignInputs;
    private readonly string paintTobj;
    private readonly int paintUV;

    private float cursorX = 0f;
    private Vector3 currentMin = new(float.MaxValue);
    private Vector3 currentMax = new(float.MinValue);
    private Vector3 baseMin;
    private Vector3 baseMax;
    private bool hasBase;

    // SCS model space is already Y-up (X = right, Y = up, Z = forward),
    // which matches glTF's up axis, so no rotation is needed.

    public ExportJob(string root, string outDir, string python, string ddsScript, float gap, bool sameOrigin, bool alignInputs, string paintTobj, int paintUV)
    {
        this.root = root;
        this.outDir = outDir;
        this.python = python;
        this.ddsScript = ddsScript;
        this.gap = gap;
        this.sameOrigin = sameOrigin;
        this.alignInputs = alignInputs;
        this.paintTobj = paintTobj;
        this.paintUV = paintUV;

        samplers.Add(new JsonObject
        {
            ["magFilter"] = 9729,
            ["minFilter"] = 9987,
            ["wrapS"] = 10497,
            ["wrapT"] = 10497,
        });
        samplerRepeat = 0;
        samplers.Add(new JsonObject
        {
            ["magFilter"] = 9729,
            ["minFilter"] = 9987,
            ["wrapS"] = 33071,
            ["wrapT"] = 33071,
        });
        samplerClamp = 1;
    }

    public void Export(string pmdPath)
    {
        var model = Model.Open(pmdPath);
        var baseName = Path.GetFileNameWithoutExtension(pmdPath);
        var look = model.Looks.Count > 0 ? model.Looks[0] : null;

        currentMin = new Vector3(float.MaxValue);
        currentMax = new Vector3(float.MinValue);

        var gltfMeshes = new JsonArray();
        var meshIndex = meshes.Count;

        int partNo = 0;
        foreach (var part in model.Parts)
        {
            int pieceNo = 0;
            foreach (var piece in part.Pieces)
            {
                if (piece.Vertices.Count == 0 || piece.Triangles.Count == 0)
                {
                    pieceNo++;
                    continue;
                }

                // Shadow-only meshes duplicate the real body geometry and are
                // invisible in the game; exporting them causes z-fighting.
                var pieceMat = GetMaterialPath(piece.Material, look);
                var fx = pieceMat != null ? GetEffect(pieceMat) : "";
                if (fx.Contains("shadowonly", StringComparison.OrdinalIgnoreCase)
                    || fx.Contains("fakeshadow", StringComparison.OrdinalIgnoreCase))
                {
                    pieceNo++;
                    continue;
                }

                foreach (var v in piece.Vertices)
                {
                    currentMin = Vector3.Min(currentMin, v.Position);
                    currentMax = Vector3.Max(currentMax, v.Position);
                }

                var primitives = BuildPrimitive(piece, look, baseName);
                if (primitives != null)
                {
                    gltfMeshes.Add(primitives);
                }
                pieceNo++;
            }
            partNo++;
        }

        if (gltfMeshes.Count == 0)
        {
            Console.WriteLine($"  {baseName}: no geometry, skipped");
            return;
        }

        meshes.Add(new JsonObject
        {
            ["name"] = baseName,
            ["primitives"] = gltfMeshes,
        });

        var width = currentMax.X - currentMin.X;
        Vector3 translation;
        if (sameOrigin)
        {
            translation = Vector3.Zero;
        }
        else if (alignInputs)
        {
            if (!hasBase)
            {
                baseMin = currentMin;
                baseMax = currentMax;
                hasBase = true;
                translation = Vector3.Zero;
            }
            else
            {
                translation = new Vector3(
                    (baseMin.X + baseMax.X) / 2 - (currentMin.X + currentMax.X) / 2,
                    baseMax.Y - currentMin.Y - 0.02f,
                    (baseMin.Z + baseMax.Z) / 2 - (currentMin.Z + currentMax.Z) / 2);
            }
        }
        else
        {
            translation = new Vector3(cursorX - currentMin.X, 0f, 0f);
            cursorX += width + gap;
        }

        nodes.Add(new JsonObject
        {
            ["name"] = baseName,
            ["mesh"] = meshIndex,
            ["translation"] = new JsonArray(translation.X, translation.Y, translation.Z),
        });

        Console.WriteLine($"  {baseName}: {model.Parts.Sum(p => p.Pieces.Count)} pieces, " +
            $"{model.Parts.Sum(p => p.Pieces.Sum(x => x.Vertices.Count))} verts");
    }

    private JsonObject? BuildPrimitive(Piece piece, Look? look, string baseName)
    {
        var verts = piece.Vertices;
        var n = verts.Count;

        var pos = new float[n * 3];
        var nor = new float[n * 3];
        var uvSets = piece.UseTextureCoordinates
            ? verts.Min(v => v.TextureCoordinates?.Count ?? 0)
            : 0;
        if (uvSets > 4) uvSets = 4;
        var uvArrays = new float[uvSets][];
        for (int k = 0; k < uvSets; k++) uvArrays[k] = new float[n * 2];

        var min = new Vector3(float.MaxValue);
        var max = new Vector3(float.MinValue);

        for (int i = 0; i < n; i++)
        {
            var v = verts[i];
            pos[i * 3] = v.Position.X;
            pos[i * 3 + 1] = v.Position.Y;
            pos[i * 3 + 2] = v.Position.Z;
            nor[i * 3] = v.Normal.X;
            nor[i * 3 + 1] = v.Normal.Y;
            nor[i * 3 + 2] = v.Normal.Z;
            for (int k = 0; k < uvSets; k++)
            {
                uvArrays[k][i * 2] = v.TextureCoordinates![k].X;
                uvArrays[k][i * 2 + 1] = v.TextureCoordinates[k].Y;
            }
            min = Vector3.Min(min, v.Position);
            max = Vector3.Max(max, v.Position);
        }

        var indices = new ushort[piece.Triangles.Count * 3];
        for (int i = 0; i < piece.Triangles.Count; i++)
        {
            indices[i * 3] = piece.Triangles[i].A;
            indices[i * 3 + 1] = piece.Triangles[i].B;
            indices[i * 3 + 2] = piece.Triangles[i].C;
        }

        var posAcc = AddAccessor(FloatBytes(pos), 5126, n, "VEC3", 34962, min, max);
        var norAcc = AddAccessor(FloatBytes(nor), 5126, n, "VEC3", 34962);
        var uvAccs = new int[uvSets];
        for (int k = 0; k < uvSets; k++)
            uvAccs[k] = AddAccessor(FloatBytes(uvArrays[k]), 5126, n, "VEC2", 34962);
        var idxAcc = AddAccessor(IndexBytes(indices), 5123, indices.Length, "SCALAR", 34963);

        var attrs = new JsonObject
        {
            ["POSITION"] = posAcc,
            ["NORMAL"] = norAcc,
        };
        for (int k = 0; k < uvSets; k++)
            attrs[$"TEXCOORD_{k}"] = uvAccs[k];

        var prim = new JsonObject
        {
            ["attributes"] = attrs,
            ["indices"] = idxAcc,
            ["mode"] = 4,
        };

        var matIdx = GetMaterial(piece.Material, look);
        if (matIdx != null) prim["material"] = matIdx.Value;

        return prim;
    }

    private int? GetMaterial(uint materialIndex, Look? look)
    {
        if (look == null || materialIndex >= look.Materials.Count)
            return null;

        var matPath = GetMaterialPath(materialIndex, look)!;
        if (materialCache.TryGetValue(matPath, out var cached))
            return cached;

        var matFile = Path.Combine(root, matPath.TrimStart('/'));

        var diffuse = new[] { 1f, 1f, 1f };
        string? baseTex = null;
        string? normalTex = null;
        bool clamp = false;

        if (File.Exists(matFile))
        {
            var text = File.ReadAllText(matFile);
            var diffuseMatch = Regex.Match(text, @"diffuse\s*:\s*\{\s*([\d.]+)\s*,\s*([\d.]+)\s*,\s*([\d.]+)\s*\}");
            if (diffuseMatch.Success)
            {
                for (int i = 0; i < 3; i++)
                    diffuse[i] = float.Parse(diffuseMatch.Groups[i + 1].Value, CultureInfo.InvariantCulture);
            }

            foreach (Match m in Regex.Matches(text, @"texture\s*:\s*""([^""]+)""\s*\{([^}]*)\}", RegexOptions.Singleline))
            {
                var slot = m.Groups[1].Value;
                var body = m.Groups[2].Value;
                var src = Regex.Match(body, @"source\s*:\s*""([^""]+)""");
                if (!src.Success) continue;
                var texPath = src.Groups[1].Value;
                if (slot == "texture_base") baseTex = texPath;
                else if (slot == "texture_nmap") normalTex = texPath;
                if (Regex.IsMatch(body, @"(u_address|v_address)\s*:\s*clamp")) clamp = true;
            }
        }
        else
        {
            Console.WriteLine($"    missing material {matPath}");
        }

        var pbr = new JsonObject
        {
            ["baseColorFactor"] = new JsonArray(diffuse[0], diffuse[1], diffuse[2], 1f),
            ["metallicFactor"] = 0.0,
            ["roughnessFactor"] = 0.55,
        };

        var effect = GetEffect(matPath);
        if (!string.IsNullOrEmpty(paintTobj) && effect.Contains("paint", StringComparison.OrdinalIgnoreCase))
        {
            baseTex = paintTobj;
            diffuse = new[] { 1f, 1f, 1f };
        }
        var isGlass = effect.Contains("glass", StringComparison.OrdinalIgnoreCase);
        var isDecal = effect.Contains("decal", StringComparison.OrdinalIgnoreCase)
            || effect.Contains(".over.", StringComparison.OrdinalIgnoreCase);
        // SCS appends ".a" to effects that use the texture's alpha channel
        // (decals, cutouts, glass tint, etc.).
        var isAlpha = effect.Contains(".a.rfx", StringComparison.OrdinalIgnoreCase);

        var mat = new JsonObject
        {
            ["name"] = Path.GetFileNameWithoutExtension(matPath),
            ["extras"] = new JsonObject { ["scs_effect"] = effect },
            ["pbrMetallicRoughness"] = pbr,
            ["doubleSided"] = true,
        };
        if (isGlass || isDecal || isAlpha)
            mat["alphaMode"] = "BLEND";

        if (baseTex != null && TryAddTexture(baseTex, clamp, out var baseIdx))
        {
            var usePaintUV = baseTex == paintTobj && paintUV > 0;
            pbr["baseColorTexture"] = usePaintUV
                ? new JsonObject { ["index"] = baseIdx, ["texCoord"] = paintUV }
                : new JsonObject { ["index"] = baseIdx };
            mat["pbrMetallicRoughness"] = pbr;
        }
        if (normalTex != null && TryAddTexture(normalTex, clamp, out var normIdx))
        {
            mat["normalTexture"] = new JsonObject { ["index"] = normIdx, ["scale"] = 1.0 };
        }

        var idx = materials.Count;
        materials.Add(mat);
        materialCache[matPath] = idx;
        return idx;
    }

    private static string? GetMaterialPath(uint materialIndex, Look? look)
    {
        if (look == null || materialIndex >= look.Materials.Count)
            return null;
        return look.Materials[(int)materialIndex];
    }

    private string GetEffect(string matPath)
    {
        if (effectCache.TryGetValue(matPath, out var cached))
            return cached;

        var effect = "";
        var file = Path.Combine(root, matPath.TrimStart('/'));
        if (File.Exists(file))
        {
            var m = Regex.Match(File.ReadAllText(file), @"effect\s*:\s*""([^""]+)""");
            if (m.Success) effect = m.Groups[1].Value;
        }
        else
        {
            Console.WriteLine($"    missing material {matPath}");
        }

        effectCache[matPath] = effect;
        return effect;
    }

    private bool TryAddTexture(string tobjPath, bool clamp, out int textureIndex)
    {
        textureIndex = -1;
        var tobjFile = Path.Combine(root, tobjPath.TrimStart('/'));
        if (!File.Exists(tobjFile))
        {
            Console.WriteLine($"    missing texture object {tobjPath}");
            return false;
        }

        var tobj = Tobj.Open(tobjFile);
        var ddsPath = tobj.TexturePath;
        if (string.IsNullOrEmpty(ddsPath))
            ddsPath = Path.ChangeExtension(tobjPath, ".dds");

        var ddsFile = Path.Combine(root, ddsPath.TrimStart('/'));
        if (!File.Exists(ddsFile))
        {
            Console.WriteLine($"    missing texture {ddsPath}");
            return false;
        }

        if (imageCache.TryGetValue(ddsFile, out var imgIdx))
        {
            textureIndex = AddTextureRef(imgIdx, clamp);
            return true;
        }

        // Keep the full relative path so different textures that happen to
        // share a basename (color.dds, normal.dds, ...) don't collide.
        var pngRel = Path.Combine("textures",
            Path.ChangeExtension(ddsPath.TrimStart('/'), ".png"));
        var pngAbs = Path.Combine(outDir, pngRel);
        Directory.CreateDirectory(Path.GetDirectoryName(pngAbs)!);

        if (!File.Exists(pngAbs))
        {
            var psi = new ProcessStartInfo(python)
            {
                UseShellExecute = false,
            };
            psi.ArgumentList.Add(ddsScript);
            psi.ArgumentList.Add(ddsFile);
            psi.ArgumentList.Add(pngAbs);
            using var proc = Process.Start(psi);
            proc?.WaitForExit();
            if (proc == null || proc.ExitCode != 0 || !File.Exists(pngAbs))
            {
                Console.WriteLine($"    failed to convert {ddsPath}");
                return false;
            }
        }

        images.Add(new JsonObject
        {
            ["uri"] = pngRel.Replace('\\', '/'),
            ["mimeType"] = "image/png",
        });
        imgIdx = images.Count - 1;
        imageCache[ddsFile] = imgIdx;
        textureIndex = AddTextureRef(imgIdx, clamp);
        return true;
    }

    private int AddTextureRef(int imageIndex, bool clamp)
    {
        textures.Add(new JsonObject
        {
            ["sampler"] = clamp ? samplerClamp : samplerRepeat,
            ["source"] = imageIndex,
        });
        return textures.Count - 1;
    }

    private static byte[] FloatBytes(float[] values)
    {
        var bytes = new byte[values.Length * 4];
        Buffer.BlockCopy(values, 0, bytes, 0, bytes.Length);
        return bytes;
    }

    private static byte[] IndexBytes(ushort[] values)
    {
        var bytes = new byte[values.Length * 2];
        Buffer.BlockCopy(values, 0, bytes, 0, bytes.Length);
        return bytes;
    }

    private int AddAccessor(byte[] data, int componentType, int count, string type,
        int target, Vector3? min = null, Vector3? max = null)
    {
        Align();
        var offset = (int)bin.Length;
        bin.Write(data);

        bufferViews.Add(new JsonObject
        {
            ["buffer"] = 0,
            ["byteOffset"] = offset,
            ["byteLength"] = data.Length,
            ["target"] = target,
        });

        var accessor = new JsonObject
        {
            ["bufferView"] = bufferViews.Count - 1,
            ["componentType"] = componentType,
            ["count"] = count,
        };
        if (type == "SCALAR") accessor["type"] = "SCALAR";
        else accessor["type"] = type;
        if (min.HasValue && max.HasValue)
        {
            accessor["min"] = new JsonArray(min.Value.X, min.Value.Y, min.Value.Z);
            accessor["max"] = new JsonArray(max.Value.X, max.Value.Y, max.Value.Z);
        }

        accessors.Add(accessor);
        return accessors.Count - 1;
    }

    private void Align()
    {
        while (bin.Length % 4 != 0) bin.WriteByte(0);
    }

    public void Write(string name, bool glb)
    {
        Align();

        if (glb)
        {
            // Embed PNGs as buffer views so the .glb is fully self-contained.
            for (var i = 0; i < images.Count; i++)
            {
                var image = images[i]!;
                var uri = (string)image["uri"]!;
                var pngPath = Path.Combine(outDir, uri.Replace('/', Path.DirectorySeparatorChar));
                var bytes = File.ReadAllBytes(pngPath);
                Align();
                var offset = (int)bin.Length;
                bin.Write(bytes);
                bufferViews.Add(new JsonObject
                {
                    ["buffer"] = 0,
                    ["byteOffset"] = offset,
                    ["byteLength"] = bytes.Length,
                });
                images[i] = new JsonObject
                {
                    ["bufferView"] = bufferViews.Count - 1,
                    ["mimeType"] = "image/png",
                };
            }
            Align();
        }

        var buffer = new JsonObject { ["byteLength"] = (int)bin.Length };
        if (!glb) buffer["uri"] = name + ".bin";

        var gltf = new JsonObject
        {
            ["asset"] = new JsonObject
            {
                ["version"] = "2.0",
                ["generator"] = "ets2-3d cargo exporter",
            },
            ["scene"] = 0,
            ["scenes"] = new JsonArray(new JsonObject { ["nodes"] = NodeIndices() }),
            ["nodes"] = nodes,
            ["meshes"] = meshes,
            ["materials"] = materials,
            ["textures"] = textures,
            ["images"] = images,
            ["samplers"] = samplers,
            ["accessors"] = accessors,
            ["bufferViews"] = bufferViews,
            ["buffers"] = new JsonArray(buffer),
        };

        if (glb)
        {
            WriteGlb(Path.Combine(outDir, name + ".glb"), gltf);
        }
        else
        {
            var json = gltf.ToJsonString(new JsonSerializerOptions { WriteIndented = true });
            File.WriteAllText(Path.Combine(outDir, name + ".gltf"), json);
            File.WriteAllBytes(Path.Combine(outDir, name + ".bin"), bin.ToArray());
        }
    }

    private void WriteGlb(string path, JsonObject gltf)
    {
        var jsonBytes = Encoding.UTF8.GetBytes(gltf.ToJsonString());
        var binBytes = bin.ToArray();

        var jsonPad = (4 - jsonBytes.Length % 4) % 4;
        var binPad = (4 - binBytes.Length % 4) % 4;
        var total = 12 + 8 + jsonBytes.Length + jsonPad + 8 + binBytes.Length + binPad;

        using var w = new BinaryWriter(new FileStream(path, FileMode.Create));
        w.Write(Encoding.ASCII.GetBytes("glTF"));
        w.Write(2u);
        w.Write((uint)total);

        w.Write((uint)(jsonBytes.Length + jsonPad));
        w.Write(0x4E4F534Au);
        w.Write(jsonBytes);
        for (var i = 0; i < jsonPad; i++) w.Write((byte)0x20);

        w.Write((uint)(binBytes.Length + binPad));
        w.Write(0x004E4942u);
        w.Write(binBytes);
        for (var i = 0; i < binPad; i++) w.Write((byte)0);
    }

    private JsonArray NodeIndices()
    {
        var arr = new JsonArray();
        for (int i = 0; i < nodes.Count; i++) arr.Add(i);
        return arr;
    }
}
