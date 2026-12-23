"""Generate a multi-size PNG-in-ICO icon for PyInstaller with zero external deps."""

from __future__ import annotations

import struct
import zlib
from pathlib import Path


def _chunk(chunk_type: bytes, data: bytes) -> bytes:
    crc = zlib.crc32(chunk_type + data) & 0xFFFFFFFF
    return struct.pack(">I", len(data)) + chunk_type + data + struct.pack(">I", crc)


def _render_png(size: int) -> bytes:
    """Render a crisp rounded teal badge with a 3-bar white waveform."""
    pixels = bytearray(size * size * 4)

    bg_r, bg_g, bg_b = 15, 118, 110  # #0f766e
    bd_r, bd_g, bd_b = 45, 212, 191  # #2dd4bf
    fg_r, fg_g, fg_b = 248, 250, 252  # #f8fafc

    margin = size * 0.06
    inner = size - margin * 2.0
    radius = size * 0.24
    border_w = max(1.2, size * 0.045)

    cx = size / 2.0
    cy = size / 2.0
    bar_w = max(1.6, size * 0.11)
    gap = size * 0.11
    bars = [
        (-(bar_w + gap), size * 0.28),
        (0.0, size * 0.50),
        (bar_w + gap, size * 0.28),
    ]

    def _rounded_rect_sdf(px: float, py: float, hx: float, hy: float, r: float) -> float:
        qx = abs(px) - (hx - r)
        qy = abs(py) - (hy - r)
        ox = max(qx, 0.0)
        oy = max(qy, 0.0)
        return (ox * ox + oy * oy) ** 0.5 + min(max(qx, qy), 0.0) - r

    for y in range(size):
        for x in range(size):
            px = x + 0.5 - cx
            py = y + 0.5 - cy
            d = _rounded_rect_sdf(px, py, inner / 2.0, inner / 2.0, radius)
            if d > 0.75:
                continue

            alpha = max(0.0, min(1.0, 0.75 - d))
            if d >= -border_w:
                r, g, b = bd_r, bd_g, bd_b
            else:
                r, g, b = bg_r, bg_g, bg_b

            # Draw waveform bars with antialiasing
            for ox, bh in bars:
                bd = _rounded_rect_sdf(px - ox, py, bar_w / 2.0, bh / 2.0, bar_w / 2.0)
                if bd < 0.75:
                    ba = max(0.0, min(1.0, 0.75 - bd))
                    r = int(r * (1.0 - ba) + fg_r * ba)
                    g = int(g * (1.0 - ba) + fg_g * ba)
                    b = int(b * (1.0 - ba) + fg_b * ba)

            idx = (y * size + x) * 4
            pixels[idx] = r
            pixels[idx + 1] = g
            pixels[idx + 2] = b
            pixels[idx + 3] = int(alpha * 255)

    raw_rows = bytearray()
    stride = size * 4
    for y in range(size):
        raw_rows.append(0)  # filter type None
        raw_rows.extend(pixels[y * stride : (y + 1) * stride])

    ihdr = struct.pack(">IIBBBBB", size, size, 8, 6, 0, 0, 0)
    idat = zlib.compress(bytes(raw_rows), level=9)
    return (
        b"\x89PNG\r\n\x1a\n"
        + _chunk(b"IHDR", ihdr)
        + _chunk(b"IDAT", idat)
        + _chunk(b"IEND", b"")
    )


def build_ico(output_path: Path, sizes: tuple[int, ...] = (16, 32, 48, 64, 128, 256)) -> None:
    images = [(s, _render_png(s)) for s in sizes]
    header = struct.pack("<HHH", 0, 1, len(images))
    offset = 6 + 16 * len(images)
    entries = bytearray()
    payload = bytearray()

    for size, png_data in images:
        dim = 0 if size >= 256 else size
        entries.extend(
            struct.pack(
                "<BBBBHHII",
                dim,
                dim,
                0,
                0,
                1,
                32,
                len(png_data),
                offset,
            )
        )
        payload.extend(png_data)
        offset += len(png_data)

    output_path.parent.mkdir(parents=True, exist_ok=True)
    output_path.write_bytes(header + bytes(entries) + bytes(payload))


if __name__ == "__main__":
    target = Path(__file__).resolve().parent.parent / "assets" / "icon.ico"
    build_ico(target)
    print(f"Generated {target}")
