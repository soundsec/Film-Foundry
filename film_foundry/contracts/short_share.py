"""Offline transport with immutable baselines. Write ASCII, retain historical FFS1 readers."""
from functools import lru_cache
from pathlib import Path
import base64
import re
import zlib

PREFIX = "FFS1:"
ASCII_PREFIX = "FFS2:"
LIMIT = 262144
FIRST = 0x4E00
MASK = (1 << 14) - 1


@lru_cache(maxsize=1)
def _bases():
    records = {"0": b""}
    path = Path(__file__).resolve().parents[1] / "assets" / "share_bases_v1.txt"
    for line in path.read_text("ascii").splitlines():
        key, code = line.split()
        token = code.removeprefix("FFC2:")
        records[key] = zlib.decompress(base64.urlsafe_b64decode(token + "=" * (-len(token) % 4)))
    return records


@lru_cache(maxsize=1)
def _ascii_bases():
    records = dict(_bases())
    path = Path(__file__).resolve().parents[1] / "assets" / "share_bases_v2.txt"
    for line in path.read_text("ascii").splitlines():
        key, code = line.split()
        if len(key) != 1 or key in records:
            raise ValueError("Duplicate or invalid short code baseline.")
        token = code.removeprefix("FFC2:")
        records[key] = zlib.decompress(base64.urlsafe_b64decode(token + "=" * (-len(token) % 4)))
    return records


def _ascii_packet(packet):
    return base64.urlsafe_b64encode(packet).decode("ascii").rstrip("=")


@lru_cache(maxsize=1)
def _material_blocks():
    """Frozen wire fragments only. Never load the current catalog or a user's library."""
    records = {}
    path = Path(__file__).resolve().parents[1] / "assets" / "share_material_blocks_v1.txt"
    for line in path.read_text("ascii").splitlines():
        key, token = line.split()
        if len(key) != 1 or key in records or key in _ascii_bases():
            raise ValueError("Duplicate or invalid material dictionary.")
        data = zlib.decompress(base64.urlsafe_b64decode(token + "=" * (-len(token) % 4)))
        if not 0 < len(data) <= 32768:
            raise ValueError("Invalid material dictionary size.")
        records[key] = data
    return records


def _unpack(text):
    out = bytearray()
    bits = count = 0
    for index, char in enumerate(text):
        digit = ord(char) - FIRST
        if not 0 <= digit <= MASK:
            raise ValueError("Invalid FFS1 character.")
        width = 14
        if index == len(text) - 1:
            if not digit:
                raise ValueError("Invalid FFS1 end marker.")
            padding = (digit & -digit).bit_length()
            width -= padding
            digit >>= padding
        bits = bits << width | digit
        count += width
        while count >= 8:
            count -= 8
            out.append(bits >> count)
            bits &= (1 << count) - 1
    if count or len(out) < 11:
        raise ValueError("Incomplete FFS1 packet.")
    return bytes(out)


def _packet(raw, base, checksum):
    prefix = 0
    end = min(len(raw), len(base))
    while prefix < end and raw[prefix] == base[prefix]:
        prefix += 1
    suffix = 0
    while suffix < end - prefix and raw[-1-suffix] == base[-1-suffix]:
        suffix += 1
    middle = raw[prefix:len(raw)-suffix]
    compressor = zlib.compressobj(9, zdict=base[-32768:]) if base else zlib.compressobj(9)
    compressed = compressor.compress(middle) + compressor.flush()
    use_zip = len(compressed) < len(middle)
    return (bytes([use_zip]) + prefix.to_bytes(3, "big") + suffix.to_bytes(3, "big")
            + checksum.to_bytes(4, "big") + (compressed if use_zip else middle))


def _layer_columns(raw):
    """Transpose like-shaped coating rows without parsing or formatting their values."""
    if b"\0" in raw or b"\1" in raw:
        return None
    marker = b'"layers":[{'
    before, found, rest = raw.partition(marker)
    rows, end, after = rest.partition(b"}]")
    if not found or not end or not 2 <= rows.count(b"},{") <= 63:
        return None
    tokens = []
    for row in rows.split(b"},{"):
        if not 1 <= len(row) <= 4096 or b"{" in row or b"}" in row:
            return None
        parts = re.findall(rb"[^,:\[\]]+|[,:\[\]]", row)
        if tokens and len(parts) != len(tokens[0]):
            return None
        tokens.append(parts)
    template, values = [], []
    for column in zip(*tokens):
        if all(value == column[0] for value in column):
            template.append(column[0])
        else:
            template.append(b"\1")
            values.extend(column)
    if not 1 <= template.count(b"\1") <= 64:
        return None
    packed = b"\0".join([before + marker, b"".join(template), end + after, *values])
    return packed if len(packed) <= LIMIT else None


def _expand_layers(packed):
    parts = packed.split(b"\0", 3 + 64 * 64)
    if not 4 <= len(parts) <= 3 + 64 * 64:
        raise ValueError("Invalid layer column packet.")
    before, template, after, *values = parts
    literals = template.split(b"\1", 65)
    width = len(literals) - 1
    if not 1 <= width <= 64 or len(values) % width or not all(values):
        raise ValueError("Invalid layer columns.")
    count = len(values) // width
    size = (len(before) + len(after) + (len(template) - width) * count
            + 3 * (count - 1) + sum(map(len, values)))
    if not 3 <= count <= 64 or size > LIMIT:
        raise ValueError("Invalid expanded layer size.")
    out = bytearray(before)
    for row in range(count):
        if row:
            out.extend(b"},{")
        out.extend(literals[0])
        for column in range(width):
            out.extend(values[column * count + row])
            out.extend(literals[column + 1])
    out.extend(after)
    return bytes(out)


def _material_packet(data, base, checksum, kind):
    # The frozen fragments are a dictionary only. No prefix/suffix copies or zlib wrapper.
    compressor = zlib.compressobj(9, wbits=-15, zdict=base)
    return (bytes([kind]) + checksum.to_bytes(4, "big")
            + compressor.compress(data) + compressor.flush())


def _inflate(data, base, available, *, raw_stream=False):
    options = {"zdict": base[-32768:]} if base else {}
    decoder = zlib.decompressobj(-15 if raw_stream else 15, **options)
    try:
        middle = decoder.decompress(data, available + 1)
    except zlib.error as exc:
        raise ValueError("Invalid compressed short code data.") from exc
    if not decoder.eof or decoder.unused_data or len(middle) > available:
        raise ValueError("Incomplete or oversized short code data.")
    return middle


def encode(raw: bytes) -> str:
    if not 0 < len(raw) <= LIMIT:
        raise ValueError("FFS2 document exceeds size limit.")
    checksum = zlib.crc32(raw)
    best = None
    for key, base in _ascii_bases().items():
        if base == raw and key in _bases():
            return PREFIX + key + f"{checksum & 255:02X}"
        packet = _packet(raw, base, checksum)
        if best is None or len(packet) < len(best[1]):
            best = key, packet
    # Keep existing short codes (145 packet bytes fit the 200-character target).
    # A literal/ordinary DEFLATE candidate using the empty base is always included.
    if len(best[1]) > 145 and b'"film":{' in raw:
        for kind, data in ((2, raw), (3, _layer_columns(raw))):
            if data is not None:
                for key, base in _material_blocks().items():
                    packet = _material_packet(data, base, checksum, kind)
                    if len(packet) < len(best[1]):
                        best = key, packet
    return ASCII_PREFIX + best[0] + _ascii_packet(best[1])


def decode(code: str) -> bytes:
    ascii_mode = code.startswith(ASCII_PREFIX)
    records = _ascii_bases() if ascii_mode else _bases()
    body = code[len(PREFIX):]
    fragments = ascii_mode and body and body[0] not in records
    if fragments:
        records = _material_blocks()
    if not body or body[0] not in records:
        raise ValueError("Unknown short code baseline. Request the full FFC2 code.")
    base = records[body[0]]
    if ascii_mode:
        token = body[1:]
        minimum = 8 if fragments else 15
        if not minimum <= len(token) <= ((LIMIT + 11) * 4 + 2) // 3:
            raise ValueError("Invalid FFS2 packet size.")
        packet = base64.b64decode(token + "=" * (-len(token) % 4), altchars=b"-_", validate=True)
        if _ascii_packet(packet) != token:
            raise ValueError("Invalid FFS2 packet.")
    else:
        if base and body[1:] == f"{zlib.crc32(base) & 255:02X}":
            return base
        if len(body) > (LIMIT + 11) * 8 // 14 + 3:
            raise ValueError("FFS1 packet exceeds size limit.")
        packet = _unpack(body[1:])
    if fragments:
        if packet[0] not in (2, 3):
            raise ValueError("Invalid material packet type.")
        raw = _inflate(packet[5:], base, LIMIT, raw_stream=True)
        if packet[0] == 3:
            raw = _expand_layers(raw)
        if zlib.crc32(raw) != int.from_bytes(packet[1:5], "big"):
            raise ValueError("Material checksum mismatch.")
        return raw
    prefix = int.from_bytes(packet[1:4], "big")
    suffix = int.from_bytes(packet[4:7], "big")
    if prefix + suffix > len(base):
        raise ValueError("Invalid short code baseline range.")
    middle = packet[11:]
    available = LIMIT - prefix - suffix
    if packet[0] == 1:
        middle = _inflate(middle, base, available)
    elif packet[0] != 0:
        raise ValueError("Unknown short code packet type.")
    if len(middle) > available:
        raise ValueError("short code document exceeds size limit.")
    raw = base[:prefix] + middle + base[len(base)-suffix:]
    if zlib.crc32(raw) != int.from_bytes(packet[7:11], "big"):
        raise ValueError("short code checksum mismatch.")
    return raw
