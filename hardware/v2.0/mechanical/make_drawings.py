"""Place TechDraw's vector views and dimensions on seven fixed A3 sheets."""
import json
from pathlib import Path

import cairosvg
from fontTools.pens.svgPathPen import SVGPathPen
from fontTools.ttLib import TTFont

HERE=Path(__file__).resolve().parent
OUT=HERE/"drawings"
PROJECTION=json.loads((HERE.parent/"validation/techdraw_projections.json").read_text(encoding="utf-8"))
CHECK=json.loads((HERE.parent/"validation/mechanical_checks.json").read_text(encoding="utf-8"))
V=PROJECTION["views"]
INK="#172b3a"
MUTED="#486573"
TEAL="#076775"
RULE="#adc0ca"
STAMP="V2.0 概念工程稿 · 公开规格建模 · 待卡尺实测后冻结加工"
FONT=TTFont("C:/Windows/Fonts/msyh.ttc",fontNumber=0)
CMAP=FONT.getBestCmap()
METRICS=FONT["hmtx"].metrics
GLYPHS=FONT.getGlyphSet()
UNITS=FONT["head"].unitsPerEm
GLYPH_PATHS={}


def paths(value,x,y,size,label_color=INK,anchor="left"):
    glyphs=[CMAP.get(ord(ch),".notdef") for ch in str(value)]
    width=sum(METRICS[g][0] for g in glyphs)*size/UNITS
    if anchor=="middle":
        x-=width/2
    if anchor=="right":
        x-=width
    scale=size/UNITS
    result=[f'<g fill="{label_color}" transform="translate({x:.4f} {y:.4f}) scale({scale:.7f} {-scale:.7f})">']
    dist=0
    for glyph in glyphs:
        if glyph not in GLYPH_PATHS:
            pen=SVGPathPen(GLYPHS)
            GLYPHS[glyph].draw(pen)
            GLYPH_PATHS[glyph]=pen.getCommands()
        if GLYPH_PATHS[glyph]:
            result.append(f'<path transform="translate({dist} 0)" d="{GLYPH_PATHS[glyph]}"/>')
        dist+=METRICS[glyph][0]
    return "".join(result)+"</g>"


class Drawing:
    def __init__(self,no,title,sub):
        self.no=no
        self.content=[
            '<svg xmlns="http://www.w3.org/2000/svg" width="420mm" height="297mm" viewBox="0 0 420 297">',
            f'<title>{no} {title} · {STAMP}</title>',
            '<rect width="420" height="297" fill="white"/>',
            '<rect x="8" y="8" width="404" height="281" fill="none" stroke="#172b3a" stroke-width=".42"/>',
            '<defs><marker id="arr" markerWidth="5" markerHeight="5" refX="4.7" refY="2.5" orient="auto-start-reverse">'
            '<path d="M0 0 L5 2.5 L0 5 Z" fill="#486573"/></marker></defs>',
        ]
        self.txt("便携式水面测速与流态观测装置",16,20,3.8,TEAL)
        self.txt(title,16,32,7)
        self.txt(no,402,29,10,TEAL,"right")
        self.txt(sub,402,37,3.3,MUTED,"right")
        self.line(8,41,412,41,TEAL,.50)
        self.line(8,258,412,258,INK,.42)
        self.line(286,258,286,289,INK,.42)
        self.txt(STAMP,16,270,4.85,TEAL)
        self.txt("单位 mm  |  右手坐标系  |  外形、接口及光轴坐标须由实物复核",16,281,3.1,MUTED)
        self.txt("技术制图   FreeCAD TechDraw 1.1.4",293,268,3.2)
        self.txt(f"图号   {no}    修订   V2.0    图幅   A3",293,276,3.2)
        self.txt("日期   2026-12-02     阶段   概念",293,284,3.2)

    def txt(self,s,x,y,size=3.25,color=INK,anchor="left"):
        self.content.append(paths(str(s),x,y,size,color,anchor))

    def line(self,x,y,xx,yy,color=MUTED,weight=.24,attrs=""):
        self.content.append(f'<line x1="{x:.4f}" y1="{y:.4f}" x2="{xx:.4f}" y2="{yy:.4f}" stroke="{color}" stroke-width="{weight}" {attrs}/>')

    def frame(self,x,y,w,h,label):
        self.content.append(f'<rect x="{x}" y="{y}" width="{w}" height="{h}" fill="none" stroke="{RULE}" stroke-width=".22"/>')
        self.txt(label,x+4,y+6,3.45,TEAL)

    def notes(self,items,x,y,w):
        self.line(x,y,x+w,y,RULE,.3)
        for i,item in enumerate(items,1):
            self.txt(item,x,y+5.7*i,3.15,MUTED)

    def view(self,key,x,y,w,h,clear=10,scale=None,color=INK,over=None):
        view=View(self,key,x,y,w,h,clear,scale)
        view.geom(key,color)
        if over:
            view.geom(over,TEAL,.46)
        return view

    def save(self):
        OUT.mkdir(exist_ok=True)
        text="".join(self.content)+"</svg>"
        svg=OUT/(self.no+".svg")
        svg.write_text(text,encoding="utf-8")
        cairosvg.svg2pdf(bytestring=text.encode("utf-8"),write_to=str(svg.with_suffix(".pdf")))
        cairosvg.svg2png(bytestring=text.encode("utf-8"),write_to=str(svg.with_suffix(".png")), output_width=3200)
        print(f"{self.no}: SVG / PDF / PNG")


class View:
    def __init__(self,drawing,key,x,y,w,h,clear,scale):
        self.d=drawing
        self.model=V[key]
        a,b,c,d=self.model["bounds"]
        self.scale=scale or min((w-2*clear)/(c-a),(h-2*clear)/(d-b))
        self.tx=x+w/2-self.scale*(a+c)/2
        self.ty=y+h/2+self.scale*(b+d)/2

    def geom(self,source,color=INK,stroke=.34):
        entry=V[source]
        transform=f'translate({self.tx:.4f} {self.ty:.4f}) scale({self.scale:.7f} {-self.scale:.7f})'
        prefix=f'<g fill="none" stroke-linejoin="round" transform="{transform}"'
        if entry["hidden"]:
            self.d.content.append(f'{prefix} stroke="{RULE}" stroke-width="{.23/self.scale:.5f}" stroke-dasharray="{1.7/self.scale:.5f} {1.22/self.scale:.5f}">{entry["hidden"]}</g>')
        self.d.content.append(f'{prefix} stroke="{color}" stroke-width="{stroke/self.scale:.5f}">{entry["visible"]}</g>')

    def pt(self,point):
        a,b=self.model["basis"]
        return self.tx+self.scale*sum(x*y for x,y in zip(a,point)), self.ty-self.scale*sum(x*y for x,y in zip(b,point))

    def mark(self,p):
        x,y=self.pt(p)
        self.d.line(x-4,y,x+4,y,TEAL,.25,'stroke-dasharray="2 1 .6 1"')
        self.d.line(x,y-4,x,y+4,TEAL,.25,'stroke-dasharray="2 1 .6 1"')

    def dimension(self,p,q,pos,label,vertical=False,reverse=False):
        a,b=self.pt(p)
        c,d=self.pt(q)
        arrow='marker-start="url(#arr)" marker-end="url(#arr)"'
        if vertical:
            self.d.line(a,b,pos+1,b)
            self.d.line(c,d,pos+1,d)
            self.d.line(pos,b,pos,d,attrs=arrow)
            label_x, anchor = (pos+1.8,"left") if reverse else (pos-1.8,"right")
            self.d.txt(label,label_x,(b+d)/2+1.5,2.85,MUTED,anchor)
        else:
            self.d.line(a,b,a,pos+1)
            self.d.line(c,d,c,pos+1)
            self.d.line(a,pos,c,pos,attrs=arrow)
            self.d.txt(label,(a+c)/2,pos-1.5,2.9,MUTED,"middle")

    def leader(self,p,at,value):
        px,py=self.pt(p)
        x,y=at
        to_left=x<px
        x2=x-3 if to_left else x+3
        self.d.line(px,py,x,y,TEAL,.28,'marker-start="url(#arr)"')
        self.d.line(x,y,x2,y,TEAL,.28)
        self.d.txt(value,x2-1 if to_left else x2+1,y+1.1,2.95,TEAL,"right" if to_left else "left")

    def bubble(self,p,ref):
        x,y=self.pt(p)
        self.d.content.append(f'<circle cx="{x:.3f}" cy="{y:.3f}" r="3.7" fill="white" stroke="{TEAL}" stroke-width=".38"/>')
        self.d.txt(ref,x,y+1.1,2.8,TEAL,"middle")


def four(d,items,clearances=None):
    clearances = clearances or {}
    out=[]
    for i,(key,title) in enumerate(items):
        x,y=(17,215)[i%2],(48,148)[i//2]
        d.frame(x,y,188,93,title)
        out.append(d.view(key,x+5,y+9,178,76,clear=clearances.get(key,6)))
    return out


def main():
    d=Drawing("M-01","总装与三视图","镜头侧为主视 · 正投影 · 视图各自缩放")
    front,top,left,iso=four(d,[("M01_front","主视  +Z"),("M01_top","俯视  +Y"),("M01_left","左视  −X"),("M01_iso","轴测")],
                            clearances={"M01_top":14})
    w,h,z=CHECK["assembly_bounds_mm"]
    front.dimension((-23.3,-50,0),(200.55,-50,0),134,f"{w:.2f}")
    front.dimension((-23.3,-51,0),(-23.3,116,0),32,f"{h:.2f}",vertical=True)
    # Both extension lines start outside the projected cable silhouette.
    witness_x = top.model["bounds"][2] + 2.5
    top.dimension((witness_x,0,-21.3),(witness_x,0,24),391,f"{z:.2f}",vertical=True,reverse=True)
    d.notes(["含原型占位、盒间线束与两端插头。外廓计入固定状态下右侧 OTG 短线。"],17,245,386)
    d.save()

    d=Drawing("M-02","爆炸装配与部件表","沿接合方向拆解 · 三脚架为展示占位")
    d.frame(17,48,240,199,"爆炸轴测")
    v=d.view("M02_exploded",23,58,230,185,clear=6)
    for p,num in [((80,145,21),"01"),((72,86,6),"02"),((134,48,-47),"03"),((14,41,69),"04"),
                  ((78,-52,20),"05"),((131,-49,-44),"06"),((80,-134,20),"07")]:
        v.bubble(p,num)
    d.frame(266,48,138,199,"件号与部件组")
    rows=[
        ("01","测距顶盒总成","PETG 壳、测距窗、预留盲封与冷靴滑块"),
        ("02","PETG 快拆兔笼","承力框、1 mm 防滑槽、线夹和冷靴接收座"),
        ("03","vivo V2458A 占位","外形与后摄圆环按公开外观估读"),
        ("04","52 mm CPL 总成","旋转滤镜环、支架、M2 预留及光学片"),
        ("05","同步盒后壳","上下金属 1/4″-20 嵌件和模块支承"),
        ("06","同步盒面板与内部组件","OLED、三键、切断开关、指示灯和板件"),
        ("07","便携三脚架与球台","承力接口包络占位，采购料号待确认"),
    ]
    for i,(idx,name,detail) in enumerate(rows):
        y=68+i*24
        d.line(272,y+11,398,y+11,RULE,.25)
        d.txt(idx,272,y,4,TEAL)
        d.txt(name,287,y,3.6)
        d.txt(detail,287,y+6,2.95,MUTED)
    d.save()

    d=Drawing("M-03","PETG 快拆兔笼","承力截面 · 按键开窗 · 双侧走线固定")
    front,top,left,iso=four(d,[("M03_front","主视"),("M03_top","俯视 · 虚线为遮挡边"),("M03_left","左视 · PH 槽"),("M03_iso","卡扣与顶部冷靴")])
    front.dimension((-8,0,0),(168.01,0,0),136,"176.01  框身")
    top.dimension((24,0,5),(69,0,5),134,"45.0  按键避让")
    left.leader((-18,42,8.5),(145,203),"左侧 PH 半包槽")
    iso.leader((171,37.145,4),(363,164),"右侧应力释放")
    d.notes(["承力截面下限 2.8。硅胶槽深 1.0。打印材料 PETG，装配前复核按键与端口。"],17,245,386)
    d.save()

    d=Drawing("M-04","52 mm CPL 同心座","与后摄圆环共轴 · 独立镜头光轴待实测")
    front,top,rear,iso=four(d,[("M04_front","镜头侧视图"),("M04_top","俯视 · 环口台阶"),("M04_rear","安装侧"),("M04_iso","轴测 · M2 预留座")])
    front.mark((32.8,37.145,13.3))
    front.dimension((4.8,37.145,13.3),(60.8,37.145,13.3),132,"Ø56.0 滤镜包络")
    iso.leader((67.8,40.245,12.3),(310,167),"2 × Ø2.2（M2）")
    d.notes(["名义 52。滤镜安装面与镜头保护玻璃概念间隙 1.22。通光 Ø49.0，前扩 Ø53.6。"],17,245,386)
    d.save()

    d=Drawing("M-05","冷靴测距顶盒","TF-Luna A05 · 主原型双孔盲封")
    front,top,left,iso=four(d,[("M05_front","出光方向 +Z"),("M05_top","俯视 · 机内占位"),("M05_left","PH 进线侧"),("M05_iso","冷靴滑块与测距窗")])
    for x in (55.005,105.005):
        front.mark((x,101,24))
    front.dimension((55.005,101,24),(105.005,101,24),62,"50.0  基线")
    top.dimension((39,104,10),(121,104,10),132,"82.0")
    iso.leader((105.005,101,24),(359,165),"预留孔位，未装红光器件")
    d.notes(["可选光学辅助模块未完成人眼安全验证。主原型采用非主动光学定标。"],17,245,386)
    d.save()

    d=Drawing("M-06","底部云台同步盒","开孔、上下金属嵌件与面板装配")
    front,top,section,cutaway=four(d,[("M06_front","操作面 −Z"),("M06_top","俯视 · 1/4″-20 上嵌件"),("M06_section","A–A 中心纵剖 · X=80.005"),("M06_cutaway","面板局部剖开 · 模块占位")])
    front.dimension((23,-51,-19),(137,-51,-19),133,"114.0")
    section.leader((80.005,-9.5,5),(143,171),"1/4″-20 金属嵌件")
    cutaway.leader((50,-30,6),(373,168),"C3")
    cutaway.leader((92,-29,6),(294,172),"IMU")
    d.notes(["名义止口间隙 0.3。OLED、三键、红色切断滑块、三灯、TRS 和 USB-C 按图布置。"],17,245,386)
    d.save()

    d=Drawing("M-07","走线与接口净空","青色为从同一装配导出的线束实体投影")
    d.frame(17,48,237,198,"主视 · 护套与插头路径")
    f=d.view("M07_body",30,57,199,177,clear=4,color="#889aa4",over="M07_cables")
    f.leader((-18,65,8.5),(52,89),"PH 盒间总线")
    f.leader((181,35,3.55),(227,193),"USB-C")
    d.frame(264,48,139,86,"右视 · USB-C 与卡扣")
    d.view("M07_right",268,56,128,74,clear=7)
    d.frame(264,141,139,86,"左视 · PH 暗槽与独立 TRS")
    d.view("M07_left",268,150,128,72,clear=7)
    d.notes(["PH／USB 路径弯曲半径 R15。","USB-C 成品长度 150–200。",
             "端口沿插拔轴预留 15（概念目标）。","先释放线夹再拔插。TRS 仅接独立快门。"],264,232,139)
    d.save()


if __name__=="__main__":
    main()
