"""Prepare unaltered HUD artwork and pixel-aligned OLED/panel labels."""
from hashlib import sha256
from pathlib import Path
from shutil import copyfile
import json

from PIL import Image, ImageDraw, ImageFont

HERE = Path(__file__).resolve().parent
WORKSPACE = HERE.parents[2]
TEXTURES = HERE / "textures"
FONT = Path("C:/Windows/Fonts/consola.ttf")


def digest(path):
    return sha256(path.read_bytes()).hexdigest()


def main():
    TEXTURES.mkdir(exist_ok=True)
    screenshot = WORKSPACE / "water_surface_prototype/eval_phone_vivo_v2458a_013/screenshots/02_vgc8_ortho_live.png"
    target = TEXTURES / "02_vgc8_ortho_live.png"
    copyfile(screenshot, target)

    oled = Image.new("RGB", (128,64), "#020b11")
    draw = ImageDraw.Draw(oled)
    draw.fontmode = "1"
    font = ImageFont.truetype(str(FONT),9)
    lines = ["PITCH: 36.8° [OK ≈36.9°]", "ROLL: +0.2°", "RANGE: 3.42 m", "USB: SYNC  LASER: OFF"]
    for i, line in enumerate(lines):
        assert draw.textlength(line,font=font) <= 122
        draw.text((3,5+i*14),line,font=font,fill="#a9eff9")
    oled.save(TEXTURES/"oled_128x64.png")
    oled.resize((1024,512),Image.Resampling.NEAREST).save(TEXTURES/"oled_1024x512.png")

    labels = Image.new("RGBA",(2280,870))
    draw = ImageDraw.Draw(labels)
    font = ImageFont.truetype(str(FONT),34)
    small = ImageFont.truetype(str(FONT),28)
    for label,x,y,f in [
        ("SHUTTER",61,-28,font),("MODE",44,-26,font),("EXP",63,-43,font),
        ("OFF   ARMED",41.5,-41,small),("PWR",120,-46.5,small),
        ("SYNC",109,-46.5,small),("AUX",98,-46.5,small),
    ]:
        draw.text(((137-x)*20,(-7.5-y)*20),label,font=f,anchor="mm",fill="#bdc8cfff")
    labels.save(TEXTURES/"operator_panel_ink.png")

    background = WORKSPACE / ".work/hw_v2_refs/VGC8_video.jpg"
    if background.is_file():
        copyfile(background, TEXTURES / "vgc8_river_background.jpg")
    metadata = {
        "hud_source":str(screenshot.relative_to(WORKSPACE)),
        "hud_sha256":digest(target),
        "hud_dimensions_px":Image.open(target).size,
        "oled_dimensions_px":[128,64],
        "oled_display_data":"示意读数",
        "background": "VGC2020 Video_8, VGC8_video.mp4, frame 0, from the existing project dataset",
    }
    (TEXTURES/"sources.json").write_text(json.dumps(metadata,indent=2,ensure_ascii=False)+"\n",encoding="utf-8")
    print(metadata)


if __name__ == "__main__":
    main()
