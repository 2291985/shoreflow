"""Generate the WireViz connectivity graphic and place it on the E-05 sheet."""
from io import BytesIO
import base64
from pathlib import Path
import subprocess
import sys
import tempfile
import xml.etree.ElementTree as ET

import cairosvg
from PIL import Image, ImageDraw, ImageFont

HERE=Path(__file__).resolve().parent
STEM="E-05_harness_interconnect"
FONT="C:/Windows/Fonts/msyh.ttc"
W,H=2180,1460


def heading():
    img=Image.new("RGBA",(W,H))
    d=ImageDraw.Draw(img)
    d.text((56,40),"E-05  模块间线束与端口配对",font=ImageFont.truetype(FONT,54),fill="#152b37")
    d.text((59,120),"便携式水面测速与流态观测装置   /   PH 总线 · USB-C OTG · 3.5 mm 干接点",font=ImageFont.truetype(FONT,28),fill="#146a78")
    d.text((59,1180),"USB-C 行展示成品线的逻辑通路。PH 端按插合面针号 1:1 核对，Pin 5 仅作预留。",font=ImageFont.truetype(FONT,28),fill="#385260")
    d.text((59,1290),"V2.0 概念工程稿 · 公开规格建模 · 待卡尺实测后冻结加工",font=ImageFont.truetype(FONT,37),fill="#146a78")
    d.text((59,1370),"E-05     修订 V2.0     WireViz 0.4.1 / Graphviz",font=ImageFont.truetype(FONT,26),fill="#385260")
    data=BytesIO()
    img.save(data,format="PNG")
    return base64.b64encode(data.getvalue()).decode("ascii")


def main():
    work=HERE.parents[2]/".work"
    with tempfile.TemporaryDirectory(prefix="hw_v2_wireviz_",dir=work) as scratch:
        cli=Path(sys.executable).with_name("wireviz.exe")
        subprocess.run([str(cli),"-f","st","-o",scratch,str(HERE/(STEM+".yml"))],check=True)
        source=Path(scratch)/STEM
        svg=ET.parse(source.with_suffix(".svg")).getroot()
        sx,sy,w,h=map(float,svg.attrib["viewBox"].split())
        factor=min((W-145)/w,960/h)
        x,y=(W-w*factor)/2,215+(960-h*factor)/2
        fragment="".join(ET.tostring(el,encoding="unicode") for el in svg)
        rules="""<rect x="27" y="22" width="2126" height="1416" stroke="#152b37" stroke-width="2.2" fill="none"/>
<path d="M27 176 H2153 M27 1263 H2153" stroke="#146a78" stroke-width="2.2" fill="none"/>"""
        doc=(f'<svg xmlns="http://www.w3.org/2000/svg" xmlns:xlink="http://www.w3.org/1999/xlink"'
             f' width="420mm" height="281.284mm" viewBox="0 0 {W} {H}">'
             '<title>E-05 模块间线束与端口配对</title>'
             f'<rect width="{W}" height="{H}" fill="white"/>{rules}'
             f'<image width="{W}" height="{H}" xlink:href="data:image/png;base64,{heading()}"/>'
             f'<g transform="translate({x} {y}) scale({factor}) translate({-sx} {-sy})">{fragment}</g></svg>')
        target=HERE/STEM
        target.with_suffix(".svg").write_text(doc,encoding="utf-8")
        cairosvg.svg2png(bytestring=doc.encode("utf-8"),write_to=str(target.with_suffix(".png")),output_width=3000)
        cairosvg.svg2pdf(bytestring=doc.encode("utf-8"),write_to=str(target.with_suffix(".pdf")))
        (HERE/(STEM+".bom.tsv")).write_bytes((Path(scratch)/(STEM+".bom.tsv")).read_bytes())


if __name__=="__main__":
    main()
