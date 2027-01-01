"""Generate crisp multi-size Windows .ico for XeroxFlow executable & shortcuts."""
from pathlib import Path
from PIL import Image, ImageDraw

OUT_PATH = Path(__file__).resolve().parent / "xeroxflow.ico"


def make_icon() -> Image.Image:
    size = 256
    img = Image.new("RGBA", (size, size), (0, 0, 0, 0))
    draw = ImageDraw.Draw(img)
    # Rounded blue app tile
    draw.rounded_rectangle([8, 8, 248, 248], radius=54, fill=(37, 99, 235, 255))
    # Top input paper
    draw.rounded_rectangle([76, 44, 180, 108], radius=8, fill=(255, 255, 255, 255))
    # Printer body
    draw.rounded_rectangle([44, 96, 212, 174], radius=20, fill=(255, 255, 255, 255))
    # Status LED
    draw.ellipse([166, 118, 188, 140], fill=(16, 185, 129, 255))
    # Output printed sheet
    draw.rounded_rectangle([76, 148, 180, 214], radius=6, fill=(224, 242, 254, 255), outline=(37, 99, 235, 255), width=6)
    # Printed text lines
    draw.line([96, 172, 160, 172], fill=(37, 99, 235, 255), width=7)
    draw.line([96, 192, 146, 192], fill=(59, 130, 246, 255), width=7)
    return img


def main() -> None:
    icon = make_icon()
    icon.save(
        OUT_PATH,
        format="ICO",
        sizes=[(256, 256), (128, 128), (64, 64), (48, 48), (32, 32), (16, 16)],
    )
    print(f"Created icon: {OUT_PATH}")


if __name__ == "__main__":
    main()
