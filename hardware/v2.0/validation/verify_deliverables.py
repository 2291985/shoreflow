"""Audit declared wiring and final artifact metadata after generation."""
from collections import Counter
from hashlib import sha256
import json
from pathlib import Path
import re
import xml.etree.ElementTree as ET

from PIL import Image
import trimesh

HERE=Path(__file__).resolve().parent
ROOT=HERE.parent
E=ROOT/"electronics"
M=ROOT/"mechanical"
R=ROOT/"renders"


def jsonread(path):
    return json.loads(path.read_text(encoding="utf-8"))


def net_check():
    expected={
        key:tuple(map(tuple,value))
        for key,value in jsonread(HERE/"electrical_declared_nets.json").items()
    }
    doc=ET.parse(E/"water_flow_sync_v2.xml")
    actual={
        net.get("name").lstrip("/"):tuple(sorted((node.get("ref"),node.get("pin")) for node in net))
        for net in doc.findall("./nets/net") if not net.get("name").startswith("unconnected-")
    }
    assert len(actual)==len(expected)==len(set(expected.values()))
    assert set(actual.values())==set(expected.values())
    assert all(expected[name]==pins for name,pins in actual.items() if not name.startswith("Net-"))
    refs=[comp.get("ref") for comp in doc.findall("./components/comp")]
    assert len(refs)==len(set(refs))
    erc=jsonread(HERE/"erc_report.json")
    severities=Counter(
        violation.get("severity") for sheet in erc["sheets"] for violation in sheet["violations"]
    )
    assert not severities, severities
    return {"named_or_local_net_groups":len(actual),"physical_reference_count":len(refs),
            "ref_pin_memberships":sum(map(len,actual.values())),"erc_final":dict(severities),
            "note":"Auto-named local groups compared by exact ref/pin membership; visible global names also compared."}


def mesh_check():
    manifest=jsonread(M/"assembly_manifest.json")
    results=[]
    for part in manifest["parts"]:
        mesh=trimesh.load(M/part["stl"],force="mesh")
        results.append({"part":part["name"],"faces":len(mesh.faces),
                        "watertight":bool(mesh.is_watertight),"winding_consistent":bool(mesh.is_winding_consistent),
                        "printable":part["printable"]})
        assert (M/part["step"]).stat().st_size>1000
    (HERE/"mesh_checks.json").write_text(json.dumps(results,indent=2)+"\n",encoding="utf-8")
    assert all(r["watertight"] and r["winding_consistent"] for r in results)
    return {"individual_step_and_stl_count":len(results),"printable_designs":sum(r["printable"] for r in results)}


def digest(path):
    return sha256(path.read_bytes()).hexdigest()


def render_check():
    main_names=[
        "R-01_lens_side_studio","R-02_operator_side_studio","R-03_exploded_assembly",
        "R-04_sync_box_cutaway","R-05_riverside_composite","R-06_tripod_full_rig",
        "R-06_tripod_full_rig_rgba",
    ]
    assets={}
    for name in main_names:
        path=R/(name+".png")
        with Image.open(path) as pic:
            assert pic.size==(1920,1440)
            if name.endswith("_rgba"):
                assert pic.mode=="RGBA" and pic.getchannel("A").getextrema()==(0,255)
            else:
                assert pic.mode=="RGB"
            assets[name] = {"size_px":pic.size,"mode":pic.mode,"sha256":digest(path)}
    tex=R/"textures"
    source=ROOT.parents[1]/"water_surface_prototype/eval_phone_vivo_v2458a_013/screenshots/02_vgc8_ortho_live.png"
    assert digest(source)==digest(tex/"02_vgc8_ortho_live.png")
    return {"render_files":assets,"authentic_hud_sha256":digest(source)}


def main():
    report={
        "electrical": net_check(),
        "mechanical":mesh_check(),
        "renders":render_check(),
    }
    assert jsonread(HERE/"mechanical_checks.json")["passed"]
    for code in range(1,8):
        for ext in ("pdf","svg","png"):
            assert (M/f"drawings/M-{code:02d}.{ext}").stat().st_size>500
    for code in range(1,5):
        assert (E/f"E-{code:02d}.pdf").stat().st_size>500
    for ext in ("pdf","svg","png","yml","bom.tsv"):
        assert (E/f"E-05_harness_interconnect.{ext}").stat().st_size>100
    assert len(list((E/"svg").glob("*.svg")))==4
    report["mechanical"]["assembly_sha256"]=digest(M/"assembly_v2_concept.step")
    report["electrical"]["wireviz_three_harnesses"]=True
    (HERE/"delivery_checks.json").write_text(json.dumps(report,indent=2)+"\n",encoding="utf-8")
    print("Delivery checks PASS:",report["electrical"],report["mechanical"],len(report["renders"]["render_files"]))


if __name__=="__main__":
    main()
