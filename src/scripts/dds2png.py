#!/usr/bin/env python3
"""Convert SCS DDS textures (including BC7) to PNG."""
import struct
import sys

from PIL import Image
import texture2ddecoder

BC = {
    70: "bc1", 71: "bc1", 72: "bc1",
    73: "bc2", 74: "bc2", 75: "bc2",
    76: "bc3", 77: "bc3", 78: "bc3",
    79: "bc4", 80: "bc4", 81: "bc4",
    82: "bc5", 83: "bc5", 84: "bc5",
    95: "bc6", 96: "bc6", 97: "bc6",
    98: "bc7", 99: "bc7", 100: "bc7",
}


def decode_bc(data, kind, width, height):
    if kind == "bc1":
        return texture2ddecoder.decode_bc1(data, width, height)
    if kind == "bc3":
        return texture2ddecoder.decode_bc3(data, width, height)
    if kind == "bc4":
        return texture2ddecoder.decode_bc4(data, width, height)
    if kind == "bc5":
        return texture2ddecoder.decode_bc5(data, width, height)
    if kind == "bc6":
        return texture2ddecoder.decode_bc6(data, width, height)
    if kind == "bc7":
        return texture2ddecoder.decode_bc7(data, width, height)
    raise ValueError(kind)


def main(src, dst):
    with open(src, "rb") as f:
        buf = f.read()
    if buf[:4] != b"DDS ":
        raise ValueError("not a dds file")
    height, width = struct.unpack_from("<II", buf, 12)
    fourcc = buf[84:88]
    offset = 128

    if fourcc == b"DX10":
        dxgi = struct.unpack_from("<I", buf, 128)[0]
        offset = 148
        kind = BC.get(dxgi)
        if not kind:
            raise ValueError(f"unsupported DXGI format {dxgi}")
        raw = decode_bc(buf[offset:], kind, width, height)
        img = Image.frombytes("RGBA", (width, height), raw, "raw", "BGRA")
    else:
        # Legacy DXT formats: let Pillow handle these.
        img = Image.open(src).convert("RGBA")

    img.save(dst)


if __name__ == "__main__":
    main(sys.argv[1], sys.argv[2])
