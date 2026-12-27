#!/usr/bin/env python3
"""Z-buffered software renderer for glTF/GLB previews.

Renders textured, lit, alpha-blended previews using a real depth buffer so
surfaces no longer "poke through" each other like the old painter's-algorithm
preview did.
"""
import io
import json
import math
import struct
import sys

import numpy as np
from PIL import Image


# ---------------------------------------------------------------- glTF loading

def read_gltf(path):
    if path.lower().endswith(".glb"):
        blob = open(path, "rb").read()
        magic, _, _ = struct.unpack_from("<4sII", blob, 0)
        assert magic == b"glTF"
        jlen, _ = struct.unpack_from("<II", blob, 12)
        g = json.loads(blob[20:20 + jlen])
        off = 20 + jlen
        blen, _ = struct.unpack_from("<II", blob, off)
        return g, blob[off + 8:off + 8 + blen]
    g = json.load(open(path))
    return g, open(path.rsplit(".", 1)[0] + ".bin", "rb").read()


PAINT_IMG = None
PAINT_UV = 1

COMP = {5120: np.int8, 5121: np.uint8, 5122: np.int16, 5123: np.uint16,
        5125: np.uint32, 5126: np.float32}
NCOMP = {"SCALAR": 1, "VEC2": 2, "VEC3": 3, "VEC4": 4, "MAT4": 16}


def accessor(g, blob, index):
    acc = g["accessors"][index]
    bv = g["bufferViews"][acc["bufferView"]]
    n = NCOMP[acc["type"]]
    dtype = COMP[acc["componentType"]]
    start = bv.get("byteOffset", 0) + acc.get("byteOffset", 0)
    return np.frombuffer(blob, dtype=dtype, count=acc["count"] * n,
                         offset=start).reshape(-1, n)


def quat_matrix(q):
    x, y, z, w = q
    return np.array([
        [1 - 2 * (y * y + z * z), 2 * (x * y - z * w), 2 * (x * z + y * w)],
        [2 * (x * y + z * w), 1 - 2 * (x * x + z * z), 2 * (y * z - x * w)],
        [2 * (x * z - y * w), 2 * (y * z + x * w), 1 - 2 * (x * x + y * y)],
    ])


def node_transform(node):
    rot = quat_matrix(node["rotation"]) if "rotation" in node else np.eye(3)
    trans = np.array(node.get("translation", [0, 0, 0]), dtype=np.float32)
    scale = np.array(node.get("scale", [1, 1, 1]), dtype=np.float32)
    return rot, trans, scale


def image_array(g, blob, image_index):
    img = g["images"][image_index]
    bv = g["bufferViews"][img["bufferView"]]
    data = blob[bv.get("byteOffset", 0):bv.get("byteOffset", 0) + bv["byteLength"]]
    im = Image.open(io.BytesIO(data)).convert("RGBA")
    return np.asarray(im, dtype=np.float32) / 255.0


def materials(g, blob):
    out = []
    for m in g.get("materials", []):
        pbr = m.get("pbrMetallicRoughness", {})
        factor = np.array(pbr.get("baseColorFactor", [1, 1, 1, 1]), dtype=np.float32)
        tex = None
        texcoord = 0
        if "baseColorTexture" in pbr:
            ref = pbr["baseColorTexture"]
            texcoord = ref.get("texCoord", 0)
            t = g["textures"][ref["index"]]
            tex = image_array(g, blob, t["source"])
        out.append({
            "factor": factor,
            "tex": tex,
            "blend": m.get("alphaMode", "OPAQUE") == "BLEND",
            "texcoord": texcoord,
            "paint": "paint" in (m.get("extras", {}) or {}).get("scs_effect", "").lower(),
        })
    if not out:
        out.append({"factor": np.array([1, 1, 1, 1], np.float32), "tex": None, "blend": False, "texcoord": 0, "paint": False})
    return out


def gather(g, blob):
    mats = materials(g, blob)
    prims = []
    for node in g.get("nodes", []):
        if "mesh" not in node:
            continue
        rot, trans, scale = node_transform(node)
        for prim in g["meshes"][node["mesh"]]["primitives"]:
            pos = accessor(g, blob, prim["attributes"]["POSITION"]).astype(np.float32)
            pos = (pos * scale) @ rot.T + trans

            if "NORMAL" in prim["attributes"]:
                nor = accessor(g, blob, prim["attributes"]["NORMAL"]).astype(np.float32)
                nor = nor @ rot.T
            else:
                nor = np.zeros_like(pos)

            mi = prim.get("material", 0)
            mat = mats[mi] if mi < len(mats) else mats[0]
            if PAINT_IMG is not None and mat.get("paint"):
                mat = dict(mat)
                mat["tex"] = PAINT_IMG
                mat["factor"] = np.array([1, 1, 1, 1], np.float32)
                mat["texcoord"] = PAINT_UV
            uv_key = f"TEXCOORD_{mat.get('texcoord', 0)}"
            if uv_key not in prim["attributes"]:
                uv_key = "TEXCOORD_0"
            if uv_key in prim["attributes"]:
                uv = accessor(g, blob, prim["attributes"][uv_key]).astype(np.float32)
            else:
                uv = np.zeros((len(pos), 2), dtype=np.float32)

            idx = accessor(g, blob, prim["indices"]).astype(np.int64).reshape(-1, 3)
            prims.append((pos, nor, uv, idx, mat))
    return prims


# ------------------------------------------------------------------- rendering

def main(src, out_path, size=900, yaw_deg=35.0, pitch_deg=20.0, paint=None, paint_uv=1, ssaa=2):
    global PAINT_IMG, PAINT_UV
    PAINT_IMG = None
    if paint:
        PAINT_IMG = np.asarray(Image.open(paint).convert("RGBA"), dtype=np.float32) / 255.0
        PAINT_UV = paint_uv
    out_size = size
    size *= ssaa

    g, blob = read_gltf(src)
    prims = gather(g, blob)
    if not prims:
        raise SystemExit("no geometry")

    allpos = np.vstack([p[0] for p in prims])
    center = (allpos.min(0) + allpos.max(0)) / 2
    radius = max(np.linalg.norm(allpos.max(0) - allpos.min(0)) / 2, 1e-3)

    # Camera orbit around the scene, fitted to the projected bounds.
    yaw, pitch = math.radians(yaw_deg), math.radians(pitch_deg)
    offset = np.array([math.cos(pitch) * math.sin(yaw),
                       math.sin(pitch),
                       math.cos(pitch) * math.cos(yaw)])
    forward = -offset
    world_up = np.array([0.0, 1.0, 0.0])
    right = np.cross(forward, world_up)
    right /= np.linalg.norm(right)
    up = np.cross(right, forward)

    tan_half = math.tan(math.radians(19))
    focal = 0.5 * size / tan_half
    rel = allpos - center
    px = rel @ right
    py = rel @ up
    pz = rel @ forward
    dist = float(max((np.abs(px) / tan_half - pz).max(),
                     (np.abs(py) / tan_half - pz).max()))

    def measure(d):
        eye = center + d * offset
        r = allpos - eye
        z = np.maximum(r @ forward, 1e-6)
        sx = (r @ right) * focal / z
        sy = -(r @ up) * focal / z
        return sx.min(), sx.max(), sy.min(), sy.max()

    # Fit the projected span and centre it on the image.
    for _ in range(3):
        minx, maxx, miny, maxy = measure(dist)
        span = max(maxx - minx, maxy - miny)
        if span > 1e-6:
            dist *= span / (size * 0.94)

    minx, maxx, miny, maxy = measure(dist)
    cx = size / 2 - (minx + maxx) / 2
    cy = size / 2 - (miny + maxy) / 2
    eye = center + dist * offset

    color = np.zeros((size, size, 4), np.float32)
    zbuf = np.full((size, size), np.inf, np.float32)

    key = np.array([0.45, 0.80, 0.55], np.float32)
    key /= np.linalg.norm(key)
    fill = np.array([-0.55, 0.25, -0.45], np.float32)
    fill /= np.linalg.norm(fill)

    view = -forward
    half = key + view
    half /= np.linalg.norm(half)
    rim_tint = np.array([0.55, 0.68, 0.9], np.float32)

    def project(pos):
        rel = pos - eye
        x = rel @ right
        y = rel @ up
        z = rel @ forward
        sx = cx + x * focal / z
        sy = cy - y * focal / z
        return sx, sy, z

    def rasterize(pos, nor, uv, idx, mat, blend):
        sx, sy, z = project(pos)
        # scene-space normal for lighting
        nall = nor

        order = np.arange(len(idx))
        if blend:
            depth = z[idx].mean(1)
            order = order[np.argsort(-depth)]

        for ti in order:
            a, b, c = idx[ti]
            z0, z1, z2 = z[a], z[b], z[c]
            if z0 < 1e-4 or z1 < 1e-4 or z2 < 1e-4:
                continue
            x0, x1, x2 = sx[a], sx[b], sx[c]
            y0, y1, y2 = sy[a], sy[b], sy[c]
            area = (x1 - x0) * (y2 - y0) - (x2 - x0) * (y1 - y0)
            if abs(area) < 1e-9:
                continue

            minx = max(int(math.floor(min(x0, x1, x2))), 0)
            maxx = min(int(math.ceil(max(x0, x1, x2))) + 1, size)
            miny = max(int(math.floor(min(y0, y1, y2))), 0)
            maxy = min(int(math.ceil(max(y0, y1, y2))) + 1, size)
            if minx >= maxx or miny >= maxy:
                continue

            xs = np.arange(minx, maxx, dtype=np.float32) + 0.5
            ys = np.arange(miny, maxy, dtype=np.float32) + 0.5
            X, Y = np.meshgrid(xs, ys)

            w0 = ((x1 - X) * (y2 - Y) - (x2 - X) * (y1 - Y)) / area
            w1 = ((x2 - X) * (y0 - Y) - (x0 - X) * (y2 - Y)) / area
            w2 = 1.0 - w0 - w1
            inside = (w0 >= 0) & (w1 >= 0) & (w2 >= 0)
            if not inside.any():
                continue

            invz = w0 / z0 + w1 / z1 + w2 / z2
            depth = 1.0 / np.maximum(invz, 1e-9)
            # nudge blended overlays (decals/glass) toward the camera
            test_depth = depth - (0.004 * radius if blend else 0.0)
            region = zbuf[miny:maxy, minx:maxx]
            keep = inside & (test_depth < region)
            if not keep.any():
                continue

            n = (w0[..., None] * nall[a] + w1[..., None] * nall[b] + w2[..., None] * nall[c])
            ln = np.linalg.norm(n, axis=2, keepdims=True)
            n = n / np.maximum(ln, 1e-6)
            ndotk = np.maximum(n @ key, 0)
            ndotf = np.maximum(n @ fill, 0)
            ndotv = np.clip(n @ view, 0, 1)
            spec = np.power(np.maximum(n @ half, 0), 32) * 0.22
            rim = np.power(1 - ndotv, 3) * 0.12
            shade = 0.30 + 0.62 * ndotk + 0.20 * ndotf

            if mat["tex"] is not None:
                u = (w0 * uv[a, 0] + w1 * uv[b, 0] + w2 * uv[c, 0]) % 1.0
                v = (w0 * uv[a, 1] + w1 * uv[b, 1] + w2 * uv[c, 1]) % 1.0
                th, tw = mat["tex"].shape[:2]
                ix = np.clip((u * tw).astype(np.int32), 0, tw - 1)
                iy = np.clip((v * th).astype(np.int32), 0, th - 1)
                texel = mat["tex"][iy, ix]
                rgb = texel[..., :3] * mat["factor"][:3]
                alpha = texel[..., 3] * mat["factor"][3]
            else:
                rgb = np.broadcast_to(mat["factor"][:3], n.shape)
                alpha = np.full(n.shape[:2], mat["factor"][3], np.float32)

            albedo = np.power(np.clip(rgb, 0, 1), 2.2)
            lit = (albedo * shade[..., None]
                   + spec[..., None]
                   + rim[..., None] * rim_tint)
            mapped = 1 - np.exp(-lit * 1.35)
            src_rgb = np.power(np.clip(mapped, 0, 1), 1 / 2.2)

            if blend:
                src_a = np.where(keep, alpha, 0.0)[..., None]
                dst = color[miny:maxy, minx:maxx]
                dst_rgb, dst_a = dst[..., :3], dst[..., 3:4]
                out_a = src_a + dst_a * (1 - src_a)
                out_rgb = src_rgb * src_a + dst_rgb * (1 - src_a)
                color[miny:maxy, minx:maxx] = np.where(
                    keep[..., None],
                    np.concatenate([out_rgb, out_a], axis=2),
                    dst)
            else:
                dst = color[miny:maxy, minx:maxx]
                opaque = np.concatenate(
                    [src_rgb, np.ones((*src_rgb.shape[:2], 1), np.float32)], axis=2)
                color[miny:maxy, minx:maxx] = np.where(keep[..., None], opaque, dst)
                region[keep] = depth[keep]

    for pos, nor, uv, idx, mat in prims:
        if not mat["blend"]:
            rasterize(pos, nor, uv, idx, mat, blend=False)
    for pos, nor, uv, idx, mat in prims:
        if mat["blend"]:
            rasterize(pos, nor, uv, idx, mat, blend=True)

    img = Image.fromarray((np.clip(color, 0, 1) * 255).astype(np.uint8), 'RGBA')
    if ssaa > 1:
        img = img.resize((out_size, out_size), Image.LANCZOS)
    img.save(out_path)
    tris = sum(len(p[3]) for p in prims)
    print(f"saved {out_path}  tris={tris}")


if __name__ == "__main__":
    argv = sys.argv[1:]
    paint = None
    paint_uv = 1
    ssaa = 2
    positional = []
    i = 0
    while i < len(argv):
        if argv[i] == "--paint":
            paint = argv[i + 1]; i += 2
        elif argv[i] == "--paint-uv":
            paint_uv = int(argv[i + 1]); i += 2
        elif argv[i] == "--ssaa":
            ssaa = int(argv[i + 1]); i += 2
        else:
            positional.append(argv[i]); i += 1
    main(positional[0], positional[1], int(positional[2]) if len(positional) > 2 else 900,
         paint=paint, paint_uv=paint_uv, ssaa=ssaa)
