"""Generate the MirrorDesk application icon (PNG + multi-size ICO)."""

from pathlib import Path

from PIL import Image, ImageDraw

SIZE = 1024
TOP = (47, 111, 237)     # #2F6FED
BOTTOM = (18, 184, 166)  # #12B8A6
WHITE = (248, 250, 255, 255)


def lerp(a: int, b: int, t: float) -> int:
    return int(round(a + (b - a) * t))


def gradient() -> Image.Image:
    image = Image.new("RGBA", (SIZE, SIZE), (0, 0, 0, 0))
    draw = ImageDraw.Draw(image)
    for y in range(SIZE):
        t = y / (SIZE - 1)
        color = (lerp(TOP[0], BOTTOM[0], t), lerp(TOP[1], BOTTOM[1], t),
                 lerp(TOP[2], BOTTOM[2], t), 255)
        draw.line([(0, y), (SIZE, y)], fill=color)
    return image


def main() -> None:
    image = gradient()
    draw = ImageDraw.Draw(image)

    # Monitor.
    draw.rounded_rectangle([130, 280, 590, 580], radius=38, outline=WHITE, width=34)
    draw.line([(360, 580), (360, 690)], fill=WHITE, width=34)
    draw.line([(280, 700), (440, 700)], fill=WHITE, width=34)

    # Link between the monitor and the phone.
    draw.line([(590, 490), (640, 490)], fill=WHITE, width=20)
    draw.ellipse([580, 480, 600, 500], fill=WHITE)
    draw.ellipse([630, 480, 650, 500], fill=WHITE)

    # Phone.
    draw.rounded_rectangle([640, 330, 830, 750], radius=46, outline=WHITE, width=34)
    draw.line([(710, 365), (760, 365)], fill=WHITE, width=18)
    draw.ellipse([722, 700, 748, 726], outline=WHITE, width=12)

    # Rounded square mask.
    mask = Image.new("L", (SIZE, SIZE), 0)
    ImageDraw.Draw(mask).rounded_rectangle(
        [0, 0, SIZE - 1, SIZE - 1], radius=230, fill=255
    )
    image.putalpha(mask)

    out_dir = Path(__file__).resolve().parents[1] / "app" / "data"
    png = out_dir / "mirrordesk.png"
    ico = out_dir / "mirrordesk.ico"
    image.resize((256, 256), Image.Resampling.LANCZOS).save(png)
    image.save(
        ico,
        format="ICO",
        sizes=[(256, 256), (128, 128), (64, 64), (48, 48), (32, 32), (16, 16)],
    )
    print(f"wrote {png}")
    print(f"wrote {ico}")


if __name__ == "__main__":
    main()
