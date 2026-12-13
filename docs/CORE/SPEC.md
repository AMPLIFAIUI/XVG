# XVG 1.0 "Tesseract" File Format

## Overview

XVG (eXtended Vector Graphics) is a modular vector-graphics and interactive-content format.

## File Structure

- **Canonical writer magic**: `XVG\x03` (v3 container)
- **Footer**: `XVGEOF` (6 bytes)
- **Header**: 24-byte minimum; the big-endian header-length field permits future extension.
- **Sections**: zero or more length-prefixed records after the header and before the checksum/footer.
- **Checksum**: CRC-32 over every byte from the magic through the final section; stored as a 4-byte big-endian integer immediately before the footer.
- **Safety limit**: the complete file and each individual section are limited to 512 MiB.

The exact header offsets, section record framing, payload encodings, and validation rules are defined in [XVG_FULL_SPECIFICATION.md](XVG_FULL_SPECIFICATION.md). Defined section payloads use UTF-8 JSON unless their definition says otherwise; section 12 (Custom) is opaque bytes. JSON byte vectors are arrays of unsigned integer values from 0 through 255.

## Section Types

| ID | Name | Description |
|----|------|-------------|
| 0 | Header | Reserved; the header is represented by the fixed header prefix |
| 1 | JSON Metadata | Structured metadata |
| 2 | Frame Table | Animation frame definitions |
| 3 | Vector Commands | Drawing instructions and path data |
| 4 | Raster Assets | PNG/JPEG/OTF/WAV files |
| 5 | SDF Weights | Neural-network weights for signed distance fields |
| 6 | CRDT Log | Conflict-free replicated data type log |
| 7 | Shader Library | GPU shader code (WGSL) |
| 8 | Scene 3D | 3D scene definitions |
| 9 | Audio | Audio data |
| 10 | Physics | Physics simulation state |
| 11 | Font Subsets | Font character subsets |
| 12 | Custom | User-defined sections |
| 13 | Animation Curves | Keyframe and easing data |
| 14 | Audio Tracks | Audio track data |
| 15 | Metadata | Additional metadata |
| 16 | Font Subsets | Font character subsets |
| 17 | Physics Snapshots | Physics simulation state |
| 18 | Instancing | 3D object instancing |
| 19 | Effects | Visual effects and filters |
| 20 | Color Profile | ICC color profiles |
| 21 | Variable Fonts | Variable font support |
| 22 | HDR Lightfield | High dynamic range lighting |
| 23 | Deltas | Incremental updates |

## Core Features

- **Vector Graphics**: Path-based drawing with fill/stroke styles
- **SDF Engine**: Neural-network-based signed distance fields
- **WGSL Shaders**: GPU-accelerated shader execution
- **3D Extrusion**: 2D path to 3D mesh conversion
- **CRDT Engine**: Real-time collaboration support
- **Animation**: Keyframe-based animation curves
- **Audio**: Multi-track audio support
- **Physics**: Real-time physics simulation
- **Fonts**: Variable font and subset support

## Version Compatibility

Writers emit v3. The Python reader retains read-only support for the legacy `XVG\x02` layout; the Python writer never emits v2. A v3 reader must reject v2 rather than guessing which legacy layout was used.

## Forward Compatibility

Unknown section IDs are skipped using their declared lengths. JSON-defined sections must contain valid UTF-8 JSON; readers that map a payload into a typed structure must reject values that structure cannot represent. Unknown section IDs must not be confused with defined IDs 0–23.
