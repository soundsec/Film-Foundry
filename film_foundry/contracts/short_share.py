"""FFS1 offline text transport. Baselines are immutable JSON bytes shared with Android."""
from functools import lru_cache
from pathlib import Path
import base64
import zlib

PREFIX = "FFS1:"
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


def _pack(data):
    # A final one bit marks the end even when the last octet ends in zeros.
    bits = count = 0
    out = []
    for byte in data:
        bits = (bits << 8) | byte
        count += 8
        if count >= 14:
            count -= 14
            out.append(chr(FIRST + (bits >> count)))
            bits &= (1 << count) - 1
    out.append(chr(FIRST + ((bits << 1 | 1) << (13 - count))))
    return "".join(out)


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


def encode(raw: bytes) -> str:
    if not 0 < len(raw) <= LIMIT:
        raise ValueError("FFS1 document exceeds size limit.")
    checksum = zlib.crc32(raw)
    best = None
    for key, base in _bases().items():
        if base == raw:
            return PREFIX + key + f"{checksum & 255:02X}"
        packet = _packet(raw, base, checksum)
        if best is None or len(packet) < len(best[1]):
            best = key, packet
    return PREFIX + best[0] + _pack(best[1])


def decode(code: str) -> bytes:
    body = code[len(PREFIX):]
    if not body or body[0] not in _bases():
        raise ValueError("Unknown FFS1 baseline.")
    base = _bases()[body[0]]
    if base and body[1:] == f"{zlib.crc32(base) & 255:02X}":
        return base
    if len(body) > (LIMIT + 11) * 8 // 14 + 3:
        raise ValueError("FFS1 packet exceeds size limit.")
    packet = _unpack(body[1:])
    prefix = int.from_bytes(packet[1:4], "big")
    suffix = int.from_bytes(packet[4:7], "big")
    if prefix + suffix > len(base):
        raise ValueError("Invalid FFS1 baseline range.")
    middle = packet[11:]
    available = LIMIT - prefix - suffix
    if packet[0] == 1:
        decoder = zlib.decompressobj(zdict=base[-32768:]) if base else zlib.decompressobj()
        try:
            middle = decoder.decompress(middle, available + 1)
        except zlib.error as exc:
            raise ValueError("Invalid compressed FFS1 data.") from exc
        if not decoder.eof or decoder.unused_data:
            raise ValueError("Incomplete or oversized FFS1 data.")
    elif packet[0] != 0:
        raise ValueError("Unknown FFS1 packet type.")
    if len(middle) > available:
        raise ValueError("FFS1 document exceeds size limit.")
    raw = base[:prefix] + middle + base[len(base)-suffix:]
    if zlib.crc32(raw) != int.from_bytes(packet[7:11], "big"):
        raise ValueError("FFS1 checksum mismatch.")
    return raw
