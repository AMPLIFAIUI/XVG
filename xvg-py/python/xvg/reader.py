import copy
import io
import json
import struct
import zlib

from .bitstream import (
    CRC_LEN,
    EOF_SENTINEL,
    HEADER_V2_MIN_LEN,
    HEADER_V3_MIN_LEN,
    MAGIC_V2,
    MAGIC_V3,
    MAX_SECTION_LEN,
    decompress,
    read_exact,
    read_f32be,
    read_f32le,
    read_u16be,
    read_u16le,
    read_u32le,
)
from .structs import Asset, Frame, Header, XVGFile


_ASSET_VARIANTS = {
    "ImagePng": 0,
    "ImageJpeg": 1,
    "ImageWebP": 2,
    "ImageExr": 3,
    "FontOtf": 4,
    "FontTtf": 5,
    "AudioOpus": 6,
    "AudioFlac": 7,
    "AudioMp3": 8,
    "VideoMp4": 9,
    "VideoWebm": 10,
    "ShaderWGSL": 11,
    "ShaderGLSL": 12,
    "ShaderHLSL": 13,
    "ModelGltf": 14,
    "ModelObj": 15,
}


def _validate_envelope(src: bytes) -> int:
    footer_len = len(EOF_SENTINEL)
    minimum = HEADER_V2_MIN_LEN + CRC_LEN + footer_len
    if len(src) < minimum:
        raise ValueError("XVG file is too short")
    if len(src) > MAX_SECTION_LEN:
        raise ValueError("XVG file exceeds 512 MiB limit")
    if src[-footer_len:] != EOF_SENTINEL:
        raise ValueError("missing XVG EOF sentinel")
    crc_start = len(src) - footer_len - CRC_LEN
    stored_crc = struct.unpack(">I", src[crc_start:crc_start + CRC_LEN])[0]
    actual_crc = zlib.crc32(src[:crc_start]) & 0xFFFFFFFF
    if stored_crc != actual_crc:
        raise ValueError("XVG CRC mismatch")
    return crc_start


def _json_payload(payload: bytes, section_id: int):
    try:
        return json.loads(payload.decode("utf-8"))
    except (UnicodeDecodeError, json.JSONDecodeError) as exc:
        raise ValueError(f"section {section_id} is not valid UTF-8 JSON") from exc


def _parse_v3_sections(src: bytes, offset: int, crc_start: int):
    sections = {}
    while offset < crc_start:
        if crc_start - offset < 5:
            raise ValueError("truncated section header")
        section_id = src[offset]
        if section_id == 0:
            raise ValueError("section ID 0 is reserved")
        if section_id in sections:
            raise ValueError(f"duplicate section ID {section_id}")
        payload_len = int.from_bytes(src[offset + 1:offset + 5], "little")
        if payload_len > MAX_SECTION_LEN:
            raise ValueError(f"section {section_id} exceeds 512 MiB limit")
        payload_start = offset + 5
        payload_end = payload_start + payload_len
        if payload_end < payload_start or payload_end > crc_start:
            raise ValueError(f"section {section_id} extends beyond the payload")
        payload = src[payload_start:payload_end]
        if 1 <= section_id <= 23 and section_id != 12:
            _json_payload(payload, section_id)
        sections[section_id] = payload
        offset = payload_end
    if offset != crc_start:
        raise ValueError("section stream does not end at checksum")
    return sections


def _frame_from_json(item: dict) -> Frame:
    if not isinstance(item, dict) or "offset" not in item:
        raise ValueError("frame entries must be objects containing offset")
    frame = Frame(int(item["offset"]), item.get("duration"))
    # Preserve v3 fields not represented by the legacy Python dataclass.
    frame._xvg_extra = {
        key: value for key, value in item.items()
        if key not in ("offset", "duration")
    }
    return frame


def _read_v3(src: bytes, crc_start: int) -> XVGFile:
    if len(src) < HEADER_V3_MIN_LEN + CRC_LEN + len(EOF_SENTINEL):
        raise ValueError("v3 file is too short")
    header_len = read_u16be(io.BytesIO(src[4:6]))
    if header_len < HEADER_V3_MIN_LEN:
        raise ValueError("v3 header shorter than 24 bytes")
    if header_len > crc_start:
        raise ValueError("v3 header extends beyond the payload")

    header = Header(
        width=read_u16le(io.BytesIO(src[6:8])),
        height=read_u16le(io.BytesIO(src[8:10])),
        flags=read_u16le(io.BytesIO(src[10:12])),
        frame_count=read_u32le(io.BytesIO(src[12:16])),
        frame_rate=read_f32be(io.BytesIO(src[16:20])),
        feature_flags=int.from_bytes(src[20:24], "big"),
    )
    sections = _parse_v3_sections(src, header_len, crc_start)

    metadata = _json_payload(sections[1], 1) if 1 in sections else {}
    if 2 in sections:
        frame_data = _json_payload(sections[2], 2)
        if not isinstance(frame_data, list):
            raise ValueError("frame table payload must be a JSON array")
        frames = [_frame_from_json(item) for item in frame_data]
        if len(frames) != header.frame_count:
            raise ValueError("frame count does not match frame table")
    else:
        frames = []
    commands = sections.get(3, b"")
    if commands:
        paths = _json_payload(commands, 3)
        if not isinstance(paths, list):
            raise ValueError("vector section payload must be a JSON array")
    assets_data = []
    if 4 in sections:
        assets_data = _json_payload(sections[4], 4)
        if not isinstance(assets_data, list):
            raise ValueError("asset section payload must be a JSON array")
        assets = []
        for item in assets_data:
            required = {"ty", "name", "data", "compressed", "metadata"}
            if not isinstance(item, dict) or not required.issubset(item):
                raise ValueError("asset entries are missing required Rust asset fields")
            ty = item["ty"]
            if isinstance(ty, dict) and set(ty) == {"Custom"}:
                custom_type = ty["Custom"]
                if type(custom_type) is not int or not 0 <= custom_type <= 255:
                    raise ValueError("custom asset type must be an unsigned byte")
                asset_type = custom_type
            elif isinstance(ty, str) and ty in _ASSET_VARIANTS:
                asset_type = _ASSET_VARIANTS[ty]
            else:
                raise ValueError(f"unsupported v3 asset type: {ty!r}")
            name = item["name"]
            compressed = item["compressed"]
            values = item["data"]
            asset_metadata = item["metadata"]
            if not isinstance(name, str) or type(compressed) is not bool:
                raise ValueError("asset name must be a string and compressed must be a boolean")
            if not isinstance(values, list) or any(type(value) is not int or not 0 <= value <= 255 for value in values):
                raise ValueError("asset data must be an array of unsigned bytes")
            if not isinstance(asset_metadata, dict):
                raise ValueError("asset metadata must be an object")
            if not isinstance(asset_metadata.get("mime_type"), str):
                raise ValueError("asset metadata mime_type must be a string")
            for key in ("size", "created", "modified"):
                value = asset_metadata.get(key)
                if type(value) is not int or not 0 <= value <= 0xFFFFFFFFFFFFFFFF:
                    raise ValueError(f"asset metadata {key} must be an unsigned 64-bit integer")
            checksum = asset_metadata.get("checksum")
            if not isinstance(checksum, list) or len(checksum) != 32 or any(
                type(value) is not int or not 0 <= value <= 255 for value in checksum
            ):
                raise ValueError("asset metadata checksum must contain 32 unsigned bytes")
            tags = asset_metadata.get("tags")
            if not isinstance(tags, list) or any(not isinstance(tag, str) for tag in tags):
                raise ValueError("asset metadata tags must be an array of strings")
            asset = Asset(asset_type, name, bytes(values), compressed)
            asset._xvg_extra = {
                key: value for key, value in item.items()
                if key not in ("ty", "name", "data", "compressed")
            }
            assets.append(asset)
    else:
        assets = []

    xvg = XVGFile(
        header=header,
        json=metadata,
        frames=frames,
        cmds=commands,
        assets=assets,
    )
    xvg._source_version = 3
    xvg._sections = sections
    xvg._original_json = copy.deepcopy(metadata)
    xvg._original_frames = [
        {"offset": frame.offset, "duration": frame.duration, **frame._xvg_extra}
        for frame in frames
    ]
    xvg._original_cmds = commands
    xvg._original_assets = copy.deepcopy(assets_data)
    return xvg


def _parse_v2_assets(src: bytes, offset: int, crc_start: int):
    """Best-effort parser for the unframed asset tail emitted by the old v2 writer."""
    assets = []
    while offset < crc_start:
        if crc_start - offset < 7:
            break
        asset_type, compressed, name_len = src[offset:offset + 3]
        if asset_type == 0xFF or compressed not in (0, 1) or name_len == 0:
            break
        name_start = offset + 3
        name_end = name_start + name_len
        if name_end + 4 > crc_start:
            break
        try:
            name = src[name_start:name_end].decode("utf-8")
        except UnicodeDecodeError:
            break
        data_len = int.from_bytes(src[name_end:name_end + 4], "little")
        data_start = name_end + 4
        if compressed:
            if data_start + 4 > crc_start:
                break
            expanded_len = int.from_bytes(src[data_start:data_start + 4], "little")
            data_start += 4
        else:
            expanded_len = None
        data_end = data_start + data_len
        if data_end > crc_start:
            break
        raw_data = src[data_start:data_end]
        if compressed:
            try:
                data = decompress(raw_data)
            except zlib.error:
                break
            if expanded_len is not None and len(data) != expanded_len:
                break
        else:
            data = raw_data
        assets.append(Asset(asset_type, name, data, bool(compressed)))
        offset = data_end
    return assets


def _read_v2(src: bytes, crc_start: int) -> XVGFile:
    if len(src) < HEADER_V2_MIN_LEN + CRC_LEN + len(EOF_SENTINEL):
        raise ValueError("legacy v2 file is too short")
    stream = io.BytesIO(src[:crc_start])
    if read_exact(stream, 4) != MAGIC_V2:
        raise ValueError("not a legacy XVG v2 file")
    header_len = read_u16be(stream)
    if header_len < HEADER_V2_MIN_LEN or header_len > crc_start:
        raise ValueError("invalid legacy v2 header length")
    width = read_u16le(stream)
    height = read_u16le(stream)
    flags = read_u16le(stream)
    frame_count = read_u32le(stream)
    frame_rate = read_f32be(stream)
    feature_flags = int.from_bytes(read_exact(stream, 4), "big")
    # The old writer declares 22 bytes but physically emits 24 (the final
    # four-byte feature-flags field is not included in its header-length value).
    # Accept that known v2 bug; still skip any genuine extension beyond the fields.
    if stream.tell() < header_len:
        stream.seek(header_len)

    json_len = read_u32le(stream)
    if json_len > MAX_SECTION_LEN or json_len > crc_start - stream.tell():
        raise ValueError("invalid legacy v2 JSON length")
    metadata = _json_payload(read_exact(stream, json_len), 1)

    variable_rate = frame_rate == 0.0 or bool(flags & 1)
    minimum_frame_bytes = 8 if variable_rate else 4
    if frame_count > (crc_start - stream.tell()) // minimum_frame_bytes:
        raise ValueError("legacy v2 frame table exceeds available data")
    frames = []
    for _ in range(frame_count):
        frame_offset = read_u32le(stream)
        duration = read_f32le(stream) if variable_rate else None
        frames.append(Frame(frame_offset, duration))

    command_len = read_u32le(stream)
    if command_len > MAX_SECTION_LEN or command_len > crc_start - stream.tell():
        raise ValueError("invalid legacy v2 command length")
    commands = read_exact(stream, command_len)
    assets = _parse_v2_assets(src, stream.tell(), crc_start)

    xvg = XVGFile(
        header=Header(width, height, flags, frame_count, frame_rate, feature_flags),
        json=metadata,
        frames=frames,
        cmds=commands,
        assets=assets,
    )
    xvg._source_version = 2
    xvg._sections = {}
    xvg._original_json = copy.deepcopy(metadata)
    xvg._original_frames = []
    xvg._original_cmds = commands
    return xvg


def load(src: bytes) -> XVGFile:
    if not isinstance(src, bytes):
        src = bytes(src)
    crc_start = _validate_envelope(src)
    magic = src[:4]
    if magic == MAGIC_V3:
        return _read_v3(src, crc_start)
    if magic == MAGIC_V2:
        return _read_v2(src, crc_start)
    raise ValueError("unsupported XVG magic or version")
