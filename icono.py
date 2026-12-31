"""Genera icono.ico (dos cajas y una flecha). Solo hace falta si se cambia el dibujo."""
import struct
import zlib
from pathlib import Path


def color(x, y):
    """Color RGBA en un lienzo de 32x32; se dibuja lo último que coincida."""
    c = (0, 0, 0, 0)
    for x0, y0, x1, y1, borde, relleno in ((1, 3, 17, 19, (52, 73, 94), (127, 150, 173)),
                                           (13, 12, 31, 30, (20, 90, 80), (38, 166, 144))):
        if x0 <= x < x1 and y0 <= y < y1:
            c = (*(relleno if x0 + 2 <= x < x1 - 2 and y0 + 2 <= y < y1 - 2 else borde), 255)
    if (17 <= x < 22 and 19.5 <= y < 22.5) or (21.5 <= x < 27 and abs(y - 21) <= 27 - x and abs(y - 21) < 5):
        c = (255, 255, 255, 255)
    return c


def png(n):
    filas = b"".join(b"\0" + b"".join(bytes(color((x + .5) * 32 / n, (y + .5) * 32 / n)) for x in range(n))
                     for y in range(n))
    trozo = lambda t, d: struct.pack(">I", len(d)) + t + d + struct.pack(">I", zlib.crc32(t + d))
    return (b"\x89PNG\r\n\x1a\n" + trozo(b"IHDR", struct.pack(">IIBBBBB", n, n, 8, 6, 0, 0, 0))
            + trozo(b"IDAT", zlib.compress(filas, 9)) + trozo(b"IEND", b""))


if __name__ == "__main__":
    tamanos = (16, 24, 32, 48, 64, 128, 256)
    imagenes, pos = [png(n) for n in tamanos], 6 + 16 * len(tamanos)
    cabecera = struct.pack("<HHH", 0, 1, len(tamanos))
    for n, d in zip(tamanos, imagenes):
        cabecera += struct.pack("<BBBBHHII", n % 256, n % 256, 0, 0, 1, 32, len(d), pos)
        pos += len(d)
    Path(__file__).with_name("icono.ico").write_bytes(cabecera + b"".join(imagenes))
