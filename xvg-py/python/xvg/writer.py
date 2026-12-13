import copy
import json
import struct
import zlib

from .bitstream import (
    EOF_SENTINEL,
    HEADER_V3_MIN_LEN,
    MAGIC_V3,
    MAX_SECTION_LEN,
)


SECTION_JSON = 1
SECTION_FRAMES = 2
SECTION_VECTOR = 3
SECTION_RASTER = 4

_ASSET_VARIANTS = {
    0: "ImagePng",
    1: "ImageJpeg",
    2: "ImageWebP",
    3: "ImageExr",
    4: "FontOtf",
    5: "FontTtf",
    6: "AudioOpus",
    7: "AudioFlac",
    8: "AudioMp3",
    9: "VideoMp4",
    10: "VideoWebm",
    11: "ShaderWGSL",
    12: "ShaderGLSL",
    13: "ShaderHLSL",
    14: "ModelGltf",
    15: "ModelObj",
}


def _json_bytes(value) -> bytes:
    return json.dumps(
        value,
        ensure_ascii=False,
        allow_nan=False,
        separators=(",", ":"),
        sort_keys=True,
    ).encode("utf-8")


def _frame_json(frame) -> dict:
    item = {
        "offset": int(frame.offset),
        "duration": frame.duration,
        "keyframe": False,
        "easing": None,
        "metadata": None,
    }
    item.update(getattr(frame, "_xvg_extra", {}))
    return item


def _asset_json(asset) -> dict:
    asset_type = asset.type
    if type(asset_type) is int and 0 <= asset_type <= 255:
        ty = _ASSET_VARIANTS.get(asset_type, {"Custom": asset_type})
    elif isinstance(asset_type, str) and asset_type in _ASSET_VARIANTS.values():
        ty = asset_type
    else:
        raise ValueError("asset type must be an unsigned byte or valid Rust enum name")
    if not isinstance(asset.name, str):
        raise ValueError("asset name must be a string")
    if not isinstance(asset.data, (bytes, bytearray, memoryview)):
        raise ValueError("asset data must be bytes-like")
    if type(asset.compressed) is not bool:
        raise ValueError("asset compressed flag must be a boolean")
    data = bytes(asset.data)
    item = copy.deepcopy(getattr(asset, "_xvg_extra", {}))
    item.update({
        "ty": ty,
        "name": asset.name,
        "data": list(data),
        "compressed": asset.compressed,
    })
    item.setdefault(
        "metadata",
        {
            "mime_type": "",
            "size": len(data),
            "created": 0,
            "modified": 0,
            "checksum": [0] * 32,
            "tags": [],
        },
    )
    return item


def _append_section(out: bytearray, section_id: int, payload: bytes) -> None:
    if not 1 <= section_id <= 255:
        raise ValueError("section ID must be in the range 1..255")
    if len(payload) > MAX_SECTION_LEN:
        raise ValueError(f"section {section_id} exceeds 512 MiB limit")
    out.append(section_id)
    out.extend(struct.pack("<I", len(payload)))
    out.extend(payload)


def dump(xvg) -> bytes:
    """Encode a new XVG v3 file. Legacy v2 objects are intentionally read-only."""
    if getattr(xvg, "_source_version", None) == 2:
        raise ValueError("legacy XVG v2 files are read-only; create a new v3 document to export")

    frames = list(xvg.frames or [])
    if frames and xvg.header.frame_count != len(frames):
        raise ValueError("header frame_count must match the supplied frame table")

    raw_sections = dict(getattr(xvg, "_sections", {}) or {})
    original_json = getattr(xvg, "_original_json", object())
    original_frames = getattr(xvg, "_original_frames", None)
    original_cmds = getattr(xvg, "_original_cmds", None)
    original_assets = getattr(xvg, "_original_assets", None)

    # Keep untouched payloads byte-for-byte, including sections this Python model does
    # not understand. Regenerate editable core sections only when their values changed.
    sections = raw_sections
    if SECTION_JSON not in sections or xvg.json != original_json:
        sections[SECTION_JSON] = _json_bytes(xvg.json)
    if SECTION_FRAMES not in sections or original_frames is None or [_frame_json(f) for f in frames] != original_frames:
        if frames:
            sections[SECTION_FRAMES] = _json_bytes([_frame_json(frame) for frame in frames])
        else:
            sections.pop(SECTION_FRAMES, None)
    commands = bytes(xvg.cmds or b"")
    if commands != original_cmds:
        if commands:
            try:
                parsed = json.loads(commands.decode("utf-8"))
            except (UnicodeDecodeError, json.JSONDecodeError) as exc:
                raise ValueError("v3 vector payload must be a JSON PathRecord array") from exc
            if not isinstance(parsed, list):
                raise ValueError("v3 vector payload must be a JSON PathRecord array")
            sections[SECTION_VECTOR] = commands
        else:
            sections.pop(SECTION_VECTOR, None)

    asset_data = [_asset_json(asset) for asset in xvg.assets]
    if SECTION_RASTER not in sections or original_assets is None or asset_data != original_assets:
        if asset_data:
            sections[SECTION_RASTER] = _json_bytes(asset_data)
        else:
            sections.pop(SECTION_RASTER, None)

    if not sections:
        sections[SECTION_JSON] = _json_bytes(xvg.json)
    if 0 in sections:
        raise ValueError("section ID 0 is reserved")
    if any(not isinstance(section_id, int) or not 0 <= section_id <= 255 for section_id in sections):
        raise ValueError("section IDs must be unsigned bytes")

    out = bytearray(MAGIC_V3)
    out.extend(struct.pack(">H", HEADER_V3_MIN_LEN))
    out.extend(struct.pack("<H", int(xvg.header.width)))
    out.extend(struct.pack("<H", int(xvg.header.height)))
    out.extend(struct.pack("<H", 0))  # reserved legacy flags
    out.extend(struct.pack("<I", int(xvg.header.frame_count)))
    out.extend(struct.pack(">f", float(xvg.header.frame_rate)))
    out.extend(struct.pack(">I", int(xvg.header.feature_flags)))
    if len(out) != HEADER_V3_MIN_LEN:
        raise AssertionError("internal v3 header length mismatch")

    for section_id in sorted(sections):
        _append_section(out, section_id, bytes(sections[section_id]))

    if len(out) + 4 + len(EOF_SENTINEL) > MAX_SECTION_LEN:
        raise ValueError("XVG file exceeds 512 MiB limit")
    out.extend(struct.pack(">I", zlib.crc32(out) & 0xFFFFFFFF))
    out.extend(EOF_SENTINEL)
    return bytes(out)
