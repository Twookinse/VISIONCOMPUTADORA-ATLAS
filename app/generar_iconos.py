"""
Genera el icono de Nex Vision (app/nex_vision.ico) y las imagenes del Dashboard
(dashboard/public/favicon.png, icon-192.png, icon-512.png).

Solo hace falta volver a ejecutarlo si se cambia el diseno:
    python app/generar_iconos.py
Requiere Pillow (se instala con Ultralytics).
"""

from pathlib import Path

from PIL import Image, ImageDraw

ROOT = Path(__file__).resolve().parent.parent
BG = (59, 65, 81)          # Gris oscuro del Dashboard (--secondary)
RING = (236, 240, 244)     # Aro del lente
LENS = (73, 204, 144)      # Verde del Dashboard (--primary)
LENS_DARK = (41, 128, 92)
DOT = (252, 161, 48)       # Ambar de las jarras (--lifted)


def draw_icon(size=1024):
    img = Image.new("RGBA", (size, size), (0, 0, 0, 0))
    d = ImageDraw.Draw(img)
    s = size
    d.rounded_rectangle([0, 0, s - 1, s - 1], radius=int(s * 0.22), fill=BG)
    c = s / 2
    # Aro exterior del lente
    r_out, r_ring = s * 0.36, s * 0.29
    d.ellipse([c - r_out, c - r_out, c + r_out, c + r_out], fill=RING)
    d.ellipse([c - r_ring, c - r_ring, c + r_ring, c + r_ring], fill=BG)
    # Lente verde con centro oscuro
    r_lens, r_pupil = s * 0.22, s * 0.10
    d.ellipse([c - r_lens, c - r_lens, c + r_lens, c + r_lens], fill=LENS)
    d.ellipse([c - r_pupil, c - r_pupil, c + r_pupil, c + r_pupil], fill=LENS_DARK)
    # Brillo y punto ambar (deteccion)
    r_shine = s * 0.04
    sx, sy = c - s * 0.08, c - s * 0.08
    d.ellipse([sx - r_shine, sy - r_shine, sx + r_shine, sy + r_shine], fill=(255, 255, 255, 220))
    r_dot = s * 0.07
    dx, dy = s * 0.78, s * 0.22
    d.ellipse([dx - r_dot, dy - r_dot, dx + r_dot, dy + r_dot], fill=DOT)
    return img


def main():
    big = draw_icon(1024)
    public = ROOT / "dashboard" / "public"
    public.mkdir(parents=True, exist_ok=True)
    for name, px in (("favicon.png", 64), ("icon-192.png", 192), ("icon-512.png", 512)):
        big.resize((px, px), Image.LANCZOS).save(public / name)
    ico_sizes = [(16, 16), (24, 24), (32, 32), (48, 48), (64, 64), (128, 128), (256, 256)]
    big.resize((256, 256), Image.LANCZOS).save(ROOT / "app" / "nex_vision.ico", sizes=ico_sizes)
    big.resize((256, 256), Image.LANCZOS).save(ROOT / "app" / "nex_vision.png")
    print("Iconos generados en app/ y dashboard/public/")


if __name__ == "__main__":
    main()
