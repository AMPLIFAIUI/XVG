import io
import json
from pathlib import Path
import struct
import unittest
import zlib

from xvg import dump, load
from xvg.bitstream import (
    EOF_SENTINEL,
    HEADER_V2_MIN_LEN,
    MAGIC_V2,
    MAGIC_V3,
    read_f32be,
    read_u16be,
    read_u32be,
)
from xvg.structs import Frame, Header, XVGFile


def seal_v3(body: bytes) -> bytes:
    return body + struct.pack(">I", zlib.crc32(body) & 0xFFFFFFFF) + EOF_SENTINEL


def add_section(file_bytes: bytes, section_id: int, payload: bytes) -> bytes:
    body = file_bytes[:-len(EOF_SENTINEL) - 4]
    record = bytes([section_id]) + struct.pack("<I", len(payload)) + payload
    return seal_v3(body + record)


def make_v2_file(width=64, height=48, commands=b"legacy-path-data") -> bytes:
    metadata = json.dumps({"legacy": True}, separators=(",", ":")).encode("utf-8")
    header = (
        MAGIC_V2
        + struct.pack(">H", HEADER_V2_MIN_LEN)
        + struct.pack("<H", width)
        + struct.pack("<H", height)
        + struct.pack("<H", 0)
        + struct.pack("<I", 0)
        + struct.pack(">f", 30.0)
        + struct.pack(">I", 0)
    )
    body = header + struct.pack("<I", len(metadata)) + metadata
    body += struct.pack("<I", len(commands)) + commands
    return body + struct.pack(">I", zlib.crc32(body) & 0xFFFFFFFF) + EOF_SENTINEL


class V3FormatTests(unittest.TestCase):
    def make_document(self):
        return XVGFile(
            header=Header(320, 240, 0, 0, 30.0, 0),
            json={"title": "golden", "version": 3},
            frames=[],
            cmds=b"",
            assets=[],
        )

    def test_writer_emits_v3_header_footer_and_crc(self):
        encoded = dump(self.make_document())
        self.assertEqual(encoded[:4], MAGIC_V3)
        self.assertEqual(struct.unpack(">H", encoded[4:6])[0], 24)
        self.assertEqual(encoded[-6:], EOF_SENTINEL)
        crc_start = len(encoded) - 10
        self.assertEqual(
            struct.unpack(">I", encoded[crc_start:crc_start + 4])[0],
            zlib.crc32(encoded[:crc_start]) & 0xFFFFFFFF,
        )

    def test_python_round_trip_preserves_canonical_v3_bytes(self):
        encoded = dump(self.make_document())
        self.assertEqual(dump(load(encoded)), encoded)

    def test_shared_fixture_round_trips_byte_for_byte(self):
        fixture = Path(__file__).resolve().parents[2] / "examples" / "out.xvg"
        encoded = fixture.read_bytes()
        loaded = load(encoded)
        self.assertEqual(loaded.header.width, 320)
        self.assertEqual(loaded.header.height, 240)
        self.assertEqual(loaded.header.feature_flags, 0x100)
        self.assertEqual(loaded.header.frame_count, 1)
        self.assertEqual(loaded.frames[0].offset, 7)
        self.assertEqual(loaded.json["title"], "shared-format-fixture")
        self.assertEqual(loaded.assets[0].type, 0)
        self.assertEqual(loaded.assets[0].name, "tiny.png")
        self.assertEqual(loaded.assets[0].data, b"\x89PNG\r\n")
        self.assertEqual(json.loads(loaded.cmds)[0]["data"], [1, 2, 3])
        self.assertEqual(dump(loaded), encoded)

    def test_frame_table_round_trip_and_count(self):
        document = self.make_document()
        document.header.frame_count = 1
        document.frames = [Frame(7, 1.25)]
        encoded = dump(document)
        loaded = load(encoded)
        self.assertEqual(loaded.header.frame_count, 1)
        self.assertEqual(loaded.frames[0].offset, 7)
        self.assertAlmostEqual(loaded.frames[0].duration, 1.25)
        self.assertEqual(dump(loaded), encoded)

    def test_asset_edit_rewrites_section_and_preserves_metadata(self):
        fixture = Path(__file__).resolve().parents[2] / "examples" / "out.xvg"
        loaded = load(fixture.read_bytes())
        original_metadata = json.loads(loaded._sections[4])[0]["metadata"]
        loaded.assets[0].name = "renamed.png"
        encoded = dump(loaded)
        reparsed = load(encoded)
        self.assertEqual(reparsed.assets[0].name, "renamed.png")
        asset_records = json.loads(reparsed._sections[4])
        self.assertEqual(asset_records[0]["metadata"], original_metadata)

    def test_unknown_section_is_skipped_and_preserved(self):
        encoded = dump(self.make_document())
        extended = add_section(encoded, 240, b"opaque future payload")
        loaded = load(extended)
        self.assertEqual(loaded._sections[240], b"opaque future payload")
        self.assertEqual(dump(loaded), extended)

    def test_rejects_unknown_magic_with_valid_checksum(self):
        encoded = dump(self.make_document())
        body = bytearray(encoded[:-10])
        body[:4] = b"NOPE"
        with self.assertRaisesRegex(ValueError, "magic|version"):
            load(seal_v3(bytes(body)))

    def test_rejects_crc_corruption(self):
        encoded = bytearray(dump(self.make_document()))
        encoded[30] ^= 1
        with self.assertRaisesRegex(ValueError, "CRC"):
            load(bytes(encoded))

    def test_rejects_truncated_section_payload(self):
        encoded = dump(self.make_document())
        body = bytearray(encoded[:-10])
        section_offset = 24
        body[section_offset + 1:section_offset + 5] = struct.pack("<I", 64)
        with self.assertRaisesRegex(ValueError, "exceeds|extends"):
            load(seal_v3(bytes(body)))

    def test_rejects_truncated_section_header(self):
        encoded = dump(self.make_document())
        body = encoded[:-10] + b"\x01\x00\x00"
        with self.assertRaisesRegex(ValueError, "section header"):
            load(seal_v3(body))

    def test_rejects_duplicate_section_ids(self):
        encoded = dump(self.make_document())
        duplicate = add_section(encoded, 1, b"{}")
        with self.assertRaisesRegex(ValueError, "duplicate"):
            load(duplicate)

    def test_rejects_invalid_known_json_section(self):
        encoded = dump(self.make_document())
        malformed = add_section(encoded, 2, b"{")
        with self.assertRaisesRegex(ValueError, "JSON"):
            load(malformed)

    def test_rejects_frame_count_mismatch(self):
        encoded = dump(self.make_document())
        body = bytearray(encoded[:-10])
        body[12:16] = struct.pack("<I", 1)
        with self.assertRaisesRegex(ValueError, "frame count"):
            load(add_section(seal_v3(bytes(body)), 2, b"[]"))


class LegacyV2CompatibilityTests(unittest.TestCase):
    def test_reads_v2_for_inspection_only(self):
        encoded = make_v2_file()
        loaded = load(encoded)
        self.assertEqual(loaded.header.width, 64)
        self.assertEqual(loaded.header.height, 48)
        self.assertEqual(loaded.json, {"legacy": True})
        self.assertEqual(loaded.cmds, b"legacy-path-data")
        self.assertEqual(loaded._source_version, 2)

    def test_refuses_to_rewrite_v2_as_if_it_were_v3(self):
        with self.assertRaisesRegex(ValueError, "read-only"):
            dump(load(make_v2_file()))

    def test_rejects_v2_crc_corruption(self):
        encoded = bytearray(make_v2_file())
        encoded[25] ^= 1
        with self.assertRaisesRegex(ValueError, "CRC"):
            load(bytes(encoded))


class BigEndianHelperTests(unittest.TestCase):
    def test_big_endian_read_helpers_consume_exact_bytes(self):
        stream = io.BytesIO(b"\x01\x02\x03\x04\x3f\x80\x00\x00")
        self.assertEqual(read_u16be(stream), 0x0102)
        self.assertEqual(read_u32be(stream), 0x03043F80)
        self.assertEqual(read_f32be(io.BytesIO(b"\x3f\x80\x00\x00")), 1.0)

    def test_read_helper_reports_truncation(self):
        with self.assertRaises(EOFError):
            read_u32be(io.BytesIO(b"\x00\x01"))


if __name__ == "__main__":
    unittest.main()
