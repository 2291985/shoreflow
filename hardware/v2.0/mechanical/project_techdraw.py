"""Run in FreeCADCmd's console. Project CAD B-reps with the TechDraw kernel."""

from functools import cache
import json
import os
from pathlib import Path
import re

import FreeCAD as App
import Part
import TechDraw

HERE = Path(__file__).resolve().parent
RESULT = HERE.parent / "validation" / "techdraw_projections.json"
MANIFEST = json.loads((HERE/"assembly_manifest.json").read_text(encoding="utf-8"))
P = MANIFEST["parts"]
V = App.Vector

NORMALS = {
    "front": (0,0,1), "operator": (0,0,-1), "top": (0,1,0), "left": (-1,0,0),
    "right": (1,0,0), "bottom": (0,-1,0),
    "iso": (.39,.47,1), "iso_rear": (-.48,.4,-1), "exploded": (.55,.27,1),
}


@cache
def step(file):
    origin=Path.cwd()
    try:
        os.chdir(HERE)
        shape = Part.read(str(file))
    finally:
        os.chdir(origin)
    if shape.isNull() or not shape.isValid():
        raise RuntimeError(f"FreeCAD invalid STEP {file}")
    return shape


def group(*names, prefixes=(), explode=False, cutaway=False):
    shapes=[]
    for record in P:
        if record["group"] not in names and not record["name"].startswith(prefixes):
            continue
        source=record["step"]
        if cutaway and record["name"].startswith(("20_","21_")):
            source=source.replace(".step","_section.step")
        shape=step(source).copy()
        if explode:
            move=MANIFEST["exploded_offsets_mm"].get(record["group"],[0,0,0])
            shape.translate(V(*move))
        shapes.append(shape)
    return Part.makeCompound(shapes)


def basis(key):
    normal=V(*NORMALS[key]).normalize()
    up=V(0,0,-1 if key=="top" else 1) if key in ("top","bottom") else V(0,1,0)
    right=up.cross(normal).normalize()
    return right,normal.cross(right),normal


def svg_edges(parts, indices):
    paths=[]
    for index in indices:
        if not parts[index].isNull() and parts[index].Edges:
            fragment=TechDraw.exportSVGEdges(parts[index])
            paths.append(re.sub(r'\s+id\s*=\s*"\d+"', "", fragment))
    return "\n".join(paths)


def projection(shape, key, hidden=False):
    axes=basis(key)
    values=[float(value) for vector in axes for value in (vector.x,vector.y,vector.z,0)]
    frame=App.Matrix(*values,0,0,0,1)
    view_shape=shape.transformGeometry(frame)
    layers=TechDraw.projectEx(view_shape,V(0,0,1))
    if not any(not part.isNull() and part.Edges for part in layers[:5]):
        raise RuntimeError(f"No visible geometry in {key}")
    bb=view_shape.BoundBox
    return {
        "visible":svg_edges(layers,range(5)),
        "hidden":svg_edges(layers,range(5,10)) if hidden else "",
        "bounds":[bb.XMin,bb.YMin,bb.XMax,bb.YMax],
        "basis":[[vec.x,vec.y,vec.z] for vec in axes[:2]],
    }


def axes_for_section(cased):
    cut=Part.makeBox(129,91,100,V(MANIFEST["section_x_mm"],-80,-50))
    return cased.common(cut)


def main():
    solid=step("assembly_v2_concept.step")
    envelope=solid.BoundBox
    cage=group("cage",prefixes=("12_",))
    optics=group("optic")
    top=group("head")
    base=group("sync_rear","sync_face","sync_boards")
    base_cut=group("sync_rear","sync_face","sync_boards",cutaway=True)
    metal_section=axes_for_section(group(prefixes=("20_","22_")))
    outlines=group("cage","head","sync_face","sync_rear",prefixes=("01_","15_","16_"))
    harness=group("harness")
    exploded=group("phone","optic","cage","head","sync_rear","sync_face","sync_boards","tripod",explode=True)
    work={
        "M01_front":(solid,"front",False), "M01_top":(solid,"top",False),
        "M01_left":(solid,"left",False), "M01_iso":(solid,"iso",False),
        "M02_exploded":(exploded,"exploded",False),
        "M03_front":(cage,"front",False), "M03_top":(cage,"top",True),
        "M03_left":(cage,"left",True), "M03_iso":(cage,"iso",False),
        "M04_front":(optics,"front",False), "M04_top":(optics,"top",True),
        "M04_rear":(optics,"operator",False), "M04_iso":(optics,"iso",False),
        "M05_front":(top,"front",False), "M05_top":(top,"top",True),
        "M05_left":(top,"left",False), "M05_iso":(top,"iso",False),
        "M06_front":(base,"operator",False), "M06_top":(base,"top",False),
        "M06_section":(metal_section,"left",False), "M06_cutaway":(base_cut,"iso_rear",False),
        "M07_body":(outlines,"front",False), "M07_cables":(harness,"front",False),
        "M07_right":(solid,"right",False), "M07_left":(solid,"left",False),
    }
    output={}
    for key, (shape, orientation, hidden) in work.items():
        output[key]=projection(shape,orientation,hidden)
        print("TechDraw",key,len(output[key]["visible"]))
    metadata = {
        "version":App.Version()[:3],
        "step_independent_solid_count":len(solid.Solids),
        "step_bounds_mm":[envelope.XLength,envelope.YLength,envelope.ZLength],
        "views":output,
    }
    RESULT.write_text(json.dumps(metadata,indent=2,ensure_ascii=False)+"\n",encoding="utf-8")
    print("TECHDRAW_OK",len(output),RESULT)


if __name__ in {"__main__","builtins"}:
    main()
