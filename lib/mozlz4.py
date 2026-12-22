"""Firefox's mozLz40 files (sessionstore.jsonlz4 and friends), in pure Python.

The format is the magic b"mozLz40\\0", the decompressed size as a little-endian
uint32, and one LZ4 block. Reading needs a real LZ4 block decoder; writing
emits a block made of a single literal run, which every LZ4 decoder accepts
(it is just not compressed). That keeps the plugin free of python-lz4.
"""
import struct

MAGIC = b"mozLz40\0"


def _decompress_block(src, size):
    dst = bytearray()
    i, n = 0, len(src)
    while i < n:
        token = src[i]
        i += 1
        literals = token >> 4
        if literals == 15:
            while True:
                b = src[i]
                i += 1
                literals += b
                if b != 255:
                    break
        dst += src[i:i + literals]
        i += literals
        if i >= n:
            break
        offset = src[i] | (src[i + 1] << 8)
        i += 2
        if offset == 0:
            raise ValueError("corrupt LZ4 block (offset 0)")
        length = token & 15
        if length == 15:
            while True:
                b = src[i]
                i += 1
                length += b
                if b != 255:
                    break
        length += 4
        start = len(dst) - offset
        if start < 0:
            raise ValueError("corrupt LZ4 block (offset past start)")
        if offset >= length:
            dst += dst[start:start + length]
        else:  # overlapping copy: repeats the last `offset` bytes
            for k in range(length):
                dst.append(dst[start + k])
    if len(dst) != size:
        raise ValueError(f"LZ4 block gave {len(dst)} bytes, header says {size}")
    return bytes(dst)


def loads(data):
    if data[:8] != MAGIC:
        raise ValueError("not a mozLz40 file")
    size = struct.unpack("<I", data[8:12])[0]
    return _decompress_block(data[12:], size)


def dumps(raw):
    """raw bytes -> mozLz40 bytes (stored as one literal run)."""
    n = len(raw)
    out = bytearray(MAGIC)
    out += struct.pack("<I", n)
    if n < 15:
        out.append(n << 4)
    else:
        out.append(0xF0)
        rest = n - 15
        while rest >= 255:
            out.append(255)
            rest -= 255
        out.append(rest)
    out += raw
    return bytes(out)
