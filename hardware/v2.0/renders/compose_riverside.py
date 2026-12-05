"""Composite the transparent Cycles render over the archived VGC8 river frame."""
import json
from math import atan2, cos, sin
from pathlib import Path

from PIL import Image, ImageDraw, ImageEnhance, ImageFilter, ImageFont, ImageOps

HERE=Path(__file__).resolve().parent
FONT="C:/Windows/Fonts/msyh.ttc"


def main():
    path=HERE/"R-05_riverside_foreground_rgba.png"
    foreground=Image.open(path).convert("RGBA")
    size=1920,1440
    background=Image.open(HERE/"textures/vgc8_river_background.jpg").convert("RGB")
    base=ImageOps.fit(background,size,Image.Resampling.LANCZOS,centering=(.5,1.0))
    base=ImageEnhance.Color(base).enhance(.79)
    base=ImageEnhance.Brightness(base).enhance(.81).convert("RGBA")
    bounds=foreground.getchannel("A").getbbox()
    scene_facts=json.loads((HERE/"render_facts.json").read_text(encoding="utf-8"))["R-05"]
    cropped=foreground.crop(bounds)
    h=860
    scale=h/cropped.height
    cropped=cropped.resize((round(cropped.width*scale),h),Image.Resampling.LANCZOS)
    x,y=1105-cropped.width//2,1305-h
    shadow=Image.new("RGBA",size)
    draw=ImageDraw.Draw(shadow)
    draw.ellipse((x+92,1280,x+cropped.width-30,1325),fill=(5,10,14,96))
    base.alpha_composite(shadow.filter(ImageFilter.GaussianBlur(19)))
    base.alpha_composite(cropped,(x,y))

    layer=Image.new("RGBA",size)
    draw=ImageDraw.Draw(layer)
    main_font=ImageFont.truetype(FONT,37)
    minor=ImageFont.truetype(FONT,24)
    ink=(243,249,251,255)
    panel=(13,30,40,225)
    lines=("部署效果示意（V2.0 概念工程建模渲染合成）","V2.0 概念工程稿 · 公开规格建模 · 待卡尺实测后冻结加工")
    widths=[draw.textlength(line,font=font) for line,font in zip(lines,(main_font,minor))]
    edge=size[0]-55
    left=int(edge-max(widths)-47)
    draw.rounded_rectangle((left,1309,edge,1403),radius=15,fill=panel)
    draw.text((left+24,1319),lines[0],font=main_font,fill=ink)
    draw.text((left+25,1368),lines[1],font=minor,fill=(197,220,223,255))

    source=scene_facts["projected_lens_direction"]
    def placement(pair):
        return (x+(pair[0]*foreground.width-bounds[0])*scale,
                y+(pair[1]*foreground.height-bounds[1])*scale)
    p,q=map(placement,source)
    vx,vy=q[0]-p[0],q[1]-p[1]
    arrow_start=(p[0]+3.75*vx,p[1]+3.75*vy)
    arrow_end=(p[0]+6.85*vx,p[1]+6.85*vy)
    draw.line((arrow_start,arrow_end),fill=(222,249,249,235),width=4)
    angle=atan2(vy,vx)
    left_fin=(arrow_end[0]-24*cos(angle-.48),arrow_end[1]-24*sin(angle-.48))
    right_fin=(arrow_end[0]-24*cos(angle+.48),arrow_end[1]-24*sin(angle+.48))
    draw.polygon((arrow_end,left_fin,right_fin),fill=(222,249,249,255))
    draw.text((arrow_end[0]-8,arrow_end[1]-31),"镜头朝向水面",font=minor,fill=ink,anchor="rb",
              stroke_width=1,stroke_fill=(12,28,32,255))

    base.alpha_composite(layer)
    output=HERE/"R-05_riverside_composite.png"
    base.convert("RGB").save(output)
    print(output)


if __name__=="__main__":
    main()
