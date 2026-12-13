import hashlib
import os
import struct
import zlib
from collections import defaultdict


def read_fstring(buf: bytes, p: int) -> tuple[str, int]:
    n = struct.unpack_from("<i", buf, p)[0]
    p += 4
    if n > 0:
        return buf[p : p + n - 1].decode("utf-8", errors="replace"), p + n
    if n < 0:
        return buf[p : p + (-n) * 2 - 2].decode("utf-16le", errors="replace"), p + (-n) * 2
    return "", p


def write_fstring(s: str) -> bytes:
    raw = s.encode("utf-8") + b"\x00"
    return struct.pack("<i", len(raw)) + raw


def ue4_pak_hash(path: str, seed: int) -> int:
    h = (0xCBF29CE484222325 + seed) & 0xFFFFFFFFFFFFFFFF
    for b in path.lower().encode("utf-16-le"):
        h = ((h ^ b) * 0x100000001B3) & 0xFFFFFFFFFFFFFFFF
    return h


def parse_uasset_namemap(uasset_bytes: bytes) -> list[str]:
    p = 20
    cv_cnt = struct.unpack_from("<i", uasset_bytes, p)[0]
    p += 4 + cv_cnt * 20 + 4
    _, p = read_fstring(uasset_bytes, p)
    _, name_cnt, name_off = struct.unpack_from("<Iii", uasset_bytes, p)
    names = []
    np_off = name_off
    for _ in range(name_cnt):
        s, np_off = read_fstring(uasset_bytes, np_off)
        np_off += 4
        names.append(s)
    return names


def read_pak_directory(pak_path: str) -> tuple[bytes, dict[str, int]]:
    with open(pak_path, "rb") as f:
        f.seek(-221, 2)
        footer = f.read(221)
        _, _, idx_off, idx_size = struct.unpack("<IIQQ", footer[17:41])
        f.seek(idx_off)
        idx_data = f.read(idx_size)

    pos = 0
    _, pos = read_fstring(idx_data, pos)
    pos += 92
    _, fd_off, fd_sz = struct.unpack_from("<IQQ", idx_data, pos - 40)
    enc_sz = struct.unpack_from("<I", idx_data, pos)[0]
    pos += 4
    enc_buf = idx_data[pos : pos + enc_sz]

    with open(pak_path, "rb") as f:
        f.seek(fd_off)
        fdi = f.read(fd_sz)

    p = 0
    dir_cnt = struct.unpack_from("<I", fdi, p)[0]
    p += 4
    entries: dict[str, int] = {}
    for _ in range(dir_cnt):
        dname, p = read_fstring(fdi, p)
        fcnt = struct.unpack_from("<I", fdi, p)[0]
        p += 4
        for _ in range(fcnt):
            fname, p = read_fstring(fdi, p)
            enc_off = struct.unpack_from("<i", fdi, p)[0]
            p += 4
            entries[dname + fname] = enc_off
    return enc_buf, entries


def extract_pak_entry(f, enc_buf: bytes, enc_off: int) -> bytes:
    flags = struct.unpack_from("<I", enc_buf, enc_off)[0]
    ep = enc_off + 4
    b32_off = (flags >> 31) & 1
    b32_unc = (flags >> 30) & 1
    off = struct.unpack_from("<I" if b32_off else "<Q", enc_buf, ep)[0]
    ep += 4 if b32_off else 8
    unc = struct.unpack_from("<I" if b32_unc else "<Q", enc_buf, ep)[0]
    f.seek(off)
    hdr = f.read(48)
    _, _, _, h_cm = struct.unpack("<QQQI", hdr[:28])
    if h_cm == 0:
        f.seek(off + 53)
        return f.read(unc)
    bc = struct.unpack("<I", f.read(4))[0]
    blks = [struct.unpack("<QQ", f.read(16)) for _ in range(bc)]
    f.read(5)
    out = bytearray()
    for s, e in blks:
        f.seek(off + s)
        out.extend(zlib.decompress(f.read(e - s)))
    return bytes(out)


def build_pak(files: list[tuple[str, str, bytes]], out_pak_path: str) -> None:
    os.makedirs(os.path.dirname(out_pak_path), exist_ok=True)
    seed = 0x21673A69
    entries = []
    with open(out_pak_path, "wb") as f:
        for pak_dir, fn, data in files:
            offset = f.tell()
            sha1 = hashlib.sha1(data).digest()
            sz = len(data)
            hdr53 = struct.pack("<QQQI20sBI", 0, sz, sz, 0, sha1, 0, 0)
            f.write(hdr53)
            f.write(data)
            entries.append((pak_dir, fn, offset, sz))

        enc_buf = bytearray()
        by_dir = defaultdict(list)
        phi_items = []
        for pak_dir, fn, offset, sz in entries:
            eoff = len(enc_buf)
            by_dir[pak_dir].append((fn, eoff))
            phi_items.append((ue4_pak_hash(pak_dir + fn, seed), eoff))
            flags = (1 << 31) | (1 << 30) | (1 << 29)
            enc_buf += struct.pack("<III", flags, offset, sz)

        phi_buf = bytearray()
        phi_buf += struct.pack("<I", len(phi_items))
        for h, eoff in phi_items:
            phi_buf += struct.pack("<QI", h, eoff)

        phi_offset = f.tell()
        phi_size = len(phi_buf)
        phi_hash = hashlib.sha1(phi_buf).digest()
        f.write(phi_buf)

        fdi_buf = bytearray()
        fdi_buf += struct.pack("<I", len(by_dir))
        for pak_dir in sorted(by_dir.keys()):
            items = by_dir[pak_dir]
            fdi_buf += write_fstring(pak_dir)
            fdi_buf += struct.pack("<I", len(items))
            for fn, eoff in sorted(items):
                fdi_buf += write_fstring(fn)
                fdi_buf += struct.pack("<i", eoff)

        fdi_offset = f.tell()
        fdi_size = len(fdi_buf)
        fdi_hash = hashlib.sha1(fdi_buf).digest()
        f.write(fdi_buf)

        idx_buf = bytearray()
        idx_buf += write_fstring("../../../")
        idx_buf += struct.pack("<IQ", len(entries), seed)
        idx_buf += struct.pack("<IQQ20s", 1, phi_offset, phi_size, phi_hash)
        idx_buf += struct.pack("<IQQ20s", 1, fdi_offset, fdi_size, fdi_hash)
        idx_buf += struct.pack("<I", len(enc_buf))
        idx_buf += enc_buf

        idx_offset = f.tell()
        idx_size = len(idx_buf)
        idx_hash = hashlib.sha1(idx_buf).digest()
        f.write(idx_buf)

        footer = bytearray(221)
        struct.pack_into("<16sBIIQQ20s", footer, 0, b"\x00" * 16, 0, 0x5A6F12E1, 11, idx_offset, idx_size, idx_hash)
        f.write(footer)
