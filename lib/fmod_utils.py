import struct


def parse_fsb5_samples(fsb: bytes):
    magic, ver, num_samples, shdr_size, name_size, data_size, mode = struct.unpack("<4sIIIIII", fsb[:28])
    assert magic == b"FSB5" and mode == 15, f"Unexpected FSB5: magic={magic}, mode={mode}"
    shdr_start = 60
    name_start = shdr_start + shdr_size
    data_start = name_start + name_size
    p = shdr_start
    recs = []
    for _ in range(num_samples):
        (hdr_val,) = struct.unpack("<Q", fsb[p : p + 8])
        p += 8
        has_next = hdr_val & 1
        data_off = ((hdr_val >> 7) & 0x07FFFFFF) * 32
        samples = (hdr_val >> 34) & 0x3FFFFFFF
        chunks_start = p
        while has_next:
            (cval,) = struct.unpack("<I", fsb[p : p + 4])
            p += 4
            has_next = cval & 1
            csize = (cval >> 1) & 0xFFFFFF
            p += csize
        chunks = fsb[chunks_start:p]
        recs.append([hdr_val & 0x7F, data_off, samples, chunks])

    parsed = []
    for i, (low7, doff, smps, chunks) in enumerate(recs):
        next_off = recs[i + 1][1] if i + 1 < len(recs) else data_size
        raw_data = fsb[data_start + doff : data_start + next_off]
        parsed.append((low7, smps, chunks, raw_data))
    return ver, name_size, fsb[name_start:data_start], data_size, shdr_size, parsed


def rebuild_fsb5_section(orig_fsb: bytes, replacements: dict[int, tuple]):
    _, orig_name_size, orig_names, orig_data_size, orig_shdr_size, all_recs = parse_fsb5_samples(orig_fsb)
    shdr_buf = bytearray()
    data_buf = bytearray()
    for i, rec in enumerate(all_recs):
        low7, smps, chunks, raw_data = replacements.get(i, rec)
        pad = (-len(raw_data)) % 32
        if pad:
            raw_data = raw_data + b"\x00" * pad
        cur_off = len(data_buf)
        hdr_val = (low7 & 0x7F) | ((cur_off // 32) << 7) | (smps << 34)
        shdr_buf.extend(struct.pack("<Q", hdr_val))
        shdr_buf.extend(chunks)
        data_buf.extend(raw_data)

    delta_total = (len(shdr_buf) - orig_shdr_size) + (len(data_buf) - orig_data_size)
    orig_fsb_len = 60 + orig_shdr_size + orig_name_size + orig_data_size
    fsb_hdr = bytearray(orig_fsb[:60])
    struct.pack_into("<I", fsb_hdr, 12, len(shdr_buf))
    struct.pack_into("<I", fsb_hdr, 20, len(data_buf))
    new_fsb = bytes(fsb_hdr) + bytes(shdr_buf) + orig_names + bytes(data_buf)
    return new_fsb, orig_fsb_len, delta_total
