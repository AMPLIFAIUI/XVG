import io
import struct
import zlib

MAGIC_V2 = b"XVG\x02"
MAGIC_V3 = b"XVG\x03"
HEADER_V2_MIN_LEN = 22
HEADER_V3_MIN_LEN = 24
CRC_LEN = 4
EOF_SENTINEL = b"XVGEOF"
MAX_SECTION_LEN = 512 * 1024 * 1024


def u16le(value: int) -> bytes:
    return struct.pack("<H", value)


def u32le(value: int) -> bytes:
    return struct.pack("<I", value)


def u64le(value: int) -> bytes:
    return struct.pack("<Q", value)


def f32le(value: float) -> bytes:
    return struct.pack("<f", value)


def u16be(value: int) -> bytes:
    return struct.pack(">H", value)


def u32be(value: int) -> bytes:
    return struct.pack(">I", value)


def f32be(value: float) -> bytes:
    return struct.pack(">f", value)


def read_exact(stream, size: int) -> bytes:
    if size < 0:
        raise ValueError("negative read size")
    data = stream.read(size)
    if len(data) != size:
        raise EOFError(f"expected {size} bytes, received {len(data)}")
    return data


def read_u16le(stream) -> int:
    return struct.unpack("<H", read_exact(stream, 2))[0]


def read_u32le(stream) -> int:
    return struct.unpack("<I", read_exact(stream, 4))[0]


def read_u64le(stream) -> int:
    return struct.unpack("<Q", read_exact(stream, 8))[0]


def read_f32le(stream) -> float:
    return struct.unpack("<f", read_exact(stream, 4))[0]


def read_u16be(stream) -> int:
    return struct.unpack(">H", read_exact(stream, 2))[0]


def read_u32be(stream) -> int:
    return struct.unpack(">I", read_exact(stream, 4))[0]


def read_f32be(stream) -> float:
    return struct.unpack(">f", read_exact(stream, 4))[0]


def compress(data: bytes) -> bytes:
    return zlib.compress(data, 9)


def decompress(data: bytes) -> bytes:
    return zlib.decompress(data)
