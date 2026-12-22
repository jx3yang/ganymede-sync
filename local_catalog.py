"""Read static French quest names from the installed Dofus Unity 3.8 assets.

This narrow reader checks the observed bundle layout and rejects unknown versions.
The catalog is shared across characters and provides no evidence of progression.
"""
import lzma
from pathlib import Path
import struct


def _require(ok):
    if not ok:
        raise ValueError("Invalid or unsupported Dofus quest catalog")


def _read(path, limit):
    with path.open("rb") as stream:
        data = stream.read(limit + 1)
    _require(0 < len(data) <= limit)
    return data


def _lz4_header(src, size):
    """Decode a small raw LZ4 block, including overlapping match copies."""
    _require(0 < size <= 65536)
    out = bytearray()
    pos = 0

    def length(n):
        nonlocal pos
        if n == 15:
            while True:
                _require(pos < len(src))
                extra = src[pos]
                pos += 1
                n += extra
                if extra != 255:
                    break
        return n

    while pos < len(src):
        token = src[pos]
        pos += 1
        n = length(token >> 4)
        _require(pos + n <= len(src) and len(out) + n <= size)
        out.extend(src[pos:pos + n])
        pos += n
        if pos == len(src):
            break
        _require(pos + 2 <= len(src))
        distance = int.from_bytes(src[pos:pos + 2], "little")
        pos += 2
        n = 4 + length(token & 15)
        _require(0 < distance <= len(out) and len(out) + n <= size)
        for _ in range(n):
            out.append(out[-distance])
    _require(len(out) == size)
    return out


def _unpack(bundle):
    # UnityFS v8, aligned metadata at the front, one raw LZMA1 content block.
    _require(len(bundle) >= 48 and bundle.startswith(b"UnityFS\0\0\0\0\x08" b"5.x.x\0" b"0.0.0\0"))
    total, packed, size, flags = struct.unpack_from(">QIII", bundle, 24)
    _require(total == len(bundle) and flags == 0x243 and 0 < packed <= 65536)
    header = _lz4_header(bundle[48:48 + packed], size)
    _require(len(header) >= 30)
    count, raw_size, length, kind = struct.unpack_from(">IIIH", header, 16)
    start = (48 + packed + 15) & ~15
    _require(count == 1 and kind == 0x41 and 0 < raw_size <= 8 * 1024**2)
    _require(length > 5 and start + length == total and bundle[start] == 0x5D)
    dictionary, = struct.unpack_from("<I", bundle, start + 1)
    _require(4096 <= dictionary <= 16 * 1024**2)
    filters = [dict(id=lzma.FILTER_LZMA1, dict_size=dictionary, lc=3, lp=0, pb=2)]
    try:
        decoder = lzma.LZMADecompressor(format=lzma.FORMAT_RAW, filters=filters)
        data = decoder.decompress(bundle[start + 5:], max_length=raw_size + 1)
    except lzma.LZMAError as exc:
        raise ValueError("Damaged Dofus quest data") from exc
    _require(len(data) == raw_size)
    return data


def _name_ids(data):
    root = data.find(b"QuestsDataRoot\0\0")
    _require(root >= 0 and root + 20 <= len(data))
    count, = struct.unpack_from("<I", data, root + 16)
    _require(0 < count <= 20000 and root + 20 + count * 8 <= len(data))
    expected = {k for k, in struct.iter_unpack("<Q", data[root + 20:root + 20 + count * 8])}
    # Each serialized managed reference starts with class, namespace and assembly.
    marker = (b"QuestData\0\0\0\x1e\0\0\0Core.DataCenter.Metadata.Quest\0\0"
              b"\x1c\0\0\0Ankama.Dofus.Core.DataCenter")
    result = {}
    pos = root + 20 + count * 8
    for _ in range(count):
        offset = data.find(marker, pos)
        pos = offset + len(marker)
        _require(offset >= 0 and pos + 8 <= len(data))
        quest, name = struct.unpack_from("<II", data, pos)
        _require(quest in expected and quest not in result)
        result[quest] = name
    return result


def _title(data, pos):
    # .NET strings use a 7-bit encoded byte length.
    size = 0
    for shift in (0, 7):
        _require(pos < len(data))
        byte = data[pos]
        pos += 1
        size |= (byte & 127) << shift
        if byte < 128:
            break
    _require(0 < size <= 1024 and pos + size <= len(data))
    return data[pos:pos + size].decode("utf-8")


def load(content_dir: Path) -> dict[int, str]:
    """Return a quest ID to French title mapping from StreamingAssets/Content."""
    bundle = content_dir / "Data/data_assets_questsdataroot.asset.bundle"
    ids = _name_ids(_unpack(_read(bundle, 4 * 1024**2)))
    data = _read(content_dir / "I18n/fr.bin", 64 * 1024**2)
    _require(len(data) >= 7 and data.startswith(b"\x02fr"))
    count, = struct.unpack_from("<I", data, 3)
    end = 7 + 8 * count
    _require(0 < count <= 1000000 and end <= len(data))
    wanted = set(ids.values())
    names = {}
    for key, offset in struct.iter_unpack("<II", memoryview(data)[7:end]):
        if key in wanted:
            _require(offset >= end and key not in names)
            names[key] = _title(data, offset)
    _require(len(names) == len(wanted))
    return {quest: names[key] for quest, key in ids.items()}
