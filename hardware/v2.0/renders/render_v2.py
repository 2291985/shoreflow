"""Headless Cycles rendering using only the build123d assembly's exported meshes."""
import argparse
import json
import math
from pathlib import Path
import struct
import sys

import bpy
from bpy_extras.object_utils import world_to_camera_view
from mathutils import Matrix, Vector

HERE = Path(__file__).resolve().parent
CAD = HERE.parent / "mechanical"
TEXTURES = HERE / "textures"
MANIFEST = json.loads((CAD/"assembly_manifest.json").read_text(encoding="utf-8"))
STL_ROW = struct.Struct("<12fH")
SHOTS = {
    "R-01": ("R-01_lens_side_studio", (.43,-1.45,.47), .84),
    "R-02": ("R-02_operator_side_studio", (-.38,1.52,.43), .86),
    "R-03": ("R-03_exploded_assembly", (.85,-1.42,.58), .85),
    "R-04": ("R-04_sync_box_cutaway", (-.32,1.42,.47), .86),
    "R-05": ("R-05_riverside_foreground_rgba", (.50,1.16,1.53), .91),
    "R-06": ("R-06_tripod_full_rig", (.41,-1.50,.27), .88),
    "R-06A": ("R-06_tripod_full_rig_rgba", (.41,-1.50,.27), .88),
}
STUDIO_LOOK = "AgX - Medium High Contrast"
KEY_WATTS = 5.4
FILL_WATTS = 1.8
STUDIO_SURFACES = {
    "phone": ("#161719", .34),
    "petg": ("#393B3E", .42),
    "petg_dark": ("#2E3033", .46),
    "rubber": ("#151618", .62),
    "aluminum": ("#59626A", .26),
    "machined": ("#C0C4C8", .23),
    "lens": ("#0C141A", .062),
    "brass": ("#CF9758", .27),
    "cpl": ("#CFECE3", .055),
}


def coords(p):
    x,y,z=p
    return Vector(((x-80.005)*.001,-z*.001,y*.001))


def srgb_linear(channel):
    return channel/12.92 if channel < .04045 else ((channel+.055)/1.055)**2.4


def rgba_hex(code):
    return tuple(srgb_linear(int(code[i:i+2],16)/255) for i in (1,3,5))+(1,)


def base_material(name, rgb, roughness):
    mat = bpy.data.materials.new(name)
    mat.diffuse_color = rgb
    bsdf = next(n for n in mat.node_tree.nodes if n.type == "BSDF_PRINCIPLED")
    bsdf.inputs["Base Color"].default_value=rgb
    bsdf.inputs["Roughness"].default_value=roughness
    return mat,bsdf


def material(name, rgb, studio):
    # Keep the river foreground's original material settings reproducible.
    material_name = f"{name} / Studio" if studio else name
    if (old := bpy.data.materials.get(material_name)):
        return old
    rough = {"petg":.37,"petg_dark":.42,"aluminum":.33,"machined":.29,"phone":.31,
             "phone_screen":.24,"cpl":.075,"lens":.15,"rubber":.55,"brass":.33,
             "gold":.32,"board":.38,"chip":.41}.get(name,.38)
    if studio:
        rgb, rough = STUDIO_SURFACES.get(name, (rgb, rough))
    mat,bsdf = base_material(material_name,rgba_hex(rgb),rough)
    tree=mat.node_tree
    if name in {"aluminum","machined","gold","brass"}:
        bsdf.inputs["Metallic"].default_value=1
    if name in {"lens","phone","phone_screen"}:
        bsdf.inputs["Coat Weight"].default_value=.25
    if studio and name=="phone":
        bsdf.inputs["Coat Weight"].default_value=.28
        bsdf.inputs["Coat Roughness"].default_value=.25
    if studio and name=="lens":
        bsdf.inputs["Coat Weight"].default_value=.85
        bsdf.inputs["Coat Roughness"].default_value=.055
    if studio and name in {"aluminum","machined","brass"}:
        bsdf.inputs["Anisotropic"].default_value=.34 if name=="machined" else .28
        tangent=tree.nodes.new("ShaderNodeTangent")
        tangent.direction_type="RADIAL"
        tangent.axis="Y" if name=="machined" else "Z"
        tree.links.new(tangent.outputs["Tangent"],bsdf.inputs["Tangent"])
    if name=="cpl":
        if not studio:
            bsdf.inputs["Base Color"].default_value=(.68,.86,.81,1)
        bsdf.inputs["Transmission Weight"].default_value=.93
        bsdf.inputs["IOR"].default_value=1.48
        bsdf.inputs["Thin Film Thickness"].default_value=255
        bsdf.inputs["Thin Film IOR"].default_value=1.33
        # Represent the anti-reflective glass without letting the studio
        # diffuser hide the camera module behind it.
        clear=tree.nodes.new("ShaderNodeBsdfTransparent")
        clear.inputs[0].default_value=(.93,.98,.96,1) if studio else (.91,.97,.96,1)
        mix=tree.nodes.new("ShaderNodeMixShader")
        mix.inputs[0].default_value=.10 if studio else .22
        target=next(n for n in tree.nodes if n.type=="OUTPUT_MATERIAL")
        tree.links.new(clear.outputs[0],mix.inputs[1])
        tree.links.new(bsdf.outputs[0],mix.inputs[2])
        tree.links.new(mix.outputs[0],target.inputs["Surface"])
    if name in {"petg","petg_dark"}:
        coord=tree.nodes.new("ShaderNodeTexCoord")
        noise=tree.nodes.new("ShaderNodeTexNoise")
        noise.inputs["Scale"].default_value=8500
        noise.inputs["Detail"].default_value=1.4
        bump=tree.nodes.new("ShaderNodeBump")
        bump.inputs["Strength"].default_value=.21
        bump.inputs["Distance"].default_value=.000065
        tree.links.new(coord.outputs["Object"],noise.inputs["Vector"])
        tree.links.new(noise.outputs["Fac"],bump.inputs["Height"])
        tree.links.new(bump.outputs["Normal"],bsdf.inputs["Normal"])
    if name in {"hud","oled"}:
        image=tree.nodes.new("ShaderNodeTexImage")
        image.image=bpy.data.images.load(str(TEXTURES/("02_vgc8_ortho_live.png" if name=="hud" else "oled_1024x512.png")),check_existing=True)
        image.interpolation="Linear" if name=="hud" else "Closest"
        tree.links.new(image.outputs["Color"],bsdf.inputs["Base Color"])
        tree.links.new(image.outputs["Color"],bsdf.inputs["Emission Color"])
        bsdf.inputs["Emission Strength"].default_value=.82 if name=="hud" else 1.5
        bsdf.inputs["Roughness"].default_value=.34
        if studio:
            bsdf.inputs["Specular IOR Level"].default_value=.15
    if name in {"led_blue","led_green"}:
        bsdf.inputs["Emission Color"].default_value=rgba_hex(rgb)
        bsdf.inputs["Emission Strength"].default_value=.42
    return mat


def uv_map(mesh, points, bounds):
    xmin,xmax,ymin,ymax=bounds
    layer=mesh.uv_layers.new()
    for loop in mesh.loops:
        x,y,_=points[loop.vertex_index]
        layer.data[loop.index].uv=((xmax-x)/(xmax-xmin),(y-ymin)/(ymax-ymin))


def read_stl(path, name, mat, uses_uv=None):
    data=path.read_bytes()
    face_count=struct.unpack_from("<I",data,80)[0]
    if len(data)!=84+face_count*50:
        raise ValueError(f"Invalid binary STL {path}")
    vertices,faces,key_to_index=[],[],{}
    for row in STL_ROW.iter_unpack(data[84:]):
        face=[]
        for i in (3,6,9):
            vertex=tuple(round(v,6) for v in row[i:i+3])
            index=key_to_index.get(vertex)
            if index is None:
                index=len(vertices)
                key_to_index[vertex]=index
                vertices.append(vertex)
            face.append(index)
        if len(set(face))==3:
            faces.append(face)
    mesh=bpy.data.meshes.new(name)
    mesh.from_pydata([coords(p) for p in vertices],[],faces)
    mesh.validate()
    mesh.update()
    for face in mesh.polygons:
        face.use_smooth=True
    mesh.set_sharp_from_angle(angle=math.radians(41))
    if uses_uv:
        uv_map(mesh,vertices,uses_uv)
    ob=bpy.data.objects.new(name,mesh)
    bpy.context.collection.objects.link(ob)
    mesh.materials.append(mat)
    return ob


def pose_transform():
    pivot=coords((80.005,-66,4))
    return Matrix.Translation(pivot) @ Matrix.Rotation(math.radians(36.9),4,"X") @ Matrix.Translation(-pivot)


def add_ink(shot, objects):
    mat,bsdf = base_material("Silkscreen",(.5,.6,.7,1),.5)
    tree=mat.node_tree
    stamp=tree.nodes.new("ShaderNodeTexImage")
    stamp.image=bpy.data.images.load(str(TEXTURES/"operator_panel_ink.png"),check_existing=True)
    tree.links.new(stamp.outputs["Color"],bsdf.inputs["Base Color"])
    tree.links.new(stamp.outputs["Alpha"],bsdf.inputs["Alpha"])
    left=23.0
    corners=[(left,-51,-19.024),(137,-51,-19.024),(137,-7.5,-19.024),(left,-7.5,-19.024)]
    mesh=bpy.data.meshes.new("Operator panel ink")
    mesh.from_pydata([coords(p) for p in corners],[],[(3,2,1,0)])
    uv_map(mesh,corners,(23,137,-51,-7.5))
    ob=bpy.data.objects.new("Operator panel ink",mesh)
    bpy.context.collection.objects.link(ob)
    mesh.materials.append(mat)
    if shot=="R-05":
        ob.matrix_world=pose_transform()
    if shot=="R-03":
        ob.location=Vector((0,.029,-.027))
    objects.append(ob)


def load_assembly(shot):
    objects=[]
    for part in MANIFEST["parts"]:
        group=part["group"]
        if shot in {"R-01","R-02"} and group=="tripod":
            continue
        if shot=="R-03" and group=="harness":
            continue
        if shot=="R-04" and group not in {"sync_face","sync_rear","sync_boards"}:
            continue
        name=part["name"]
        source=CAD/part["stl"]
        if shot=="R-04" and name.startswith(("20_","21_")):
            source=source.with_name(source.stem+"_section.stl")
        mat=material(part["material"],part["color"],studio=shot!="R-05")
        dims=None
        if part["material"]=="hud":
            dims=(2.12,157.89,2.12,72.17)
        if part["material"]=="oled":
            dims=(98.13,119.87,-31.43,-20.57)
        ob=read_stl(source,name,mat,dims)
        if shot=="R-03":
            x,y,z=MANIFEST["exploded_offsets_mm"][group]
            ob.location=(x*.001,-z*.001,y*.001)
        if shot=="R-05" and group!="tripod":
            ob.matrix_world=pose_transform()
        objects.append(ob)
    add_ink(shot,objects)
    return objects


def area(name,position,aim,watts,size,color,shape="DISK",secondary=None):
    lamp=bpy.data.lights.new(name,"AREA")
    lamp.energy=watts
    lamp.color=color
    lamp.shape=shape
    lamp.size=size
    if secondary is not None:
        lamp.size_y=secondary
    ob=bpy.data.objects.new(name,lamp)
    bpy.context.collection.objects.link(ob)
    ob.location=position
    ob.rotation_euler=(Vector(aim)-ob.location).to_track_quat("-Z","Y").to_euler()


def world_light(scene, color, strength):
    world=scene.world
    background=next(n for n in world.node_tree.nodes if n.type=="BACKGROUND")
    background.inputs[0].default_value=color
    background.inputs[1].default_value=strength


def add_field_lights(scene):
    world_light(scene,(.35,.43,.52,1),.36)
    area("Key",( .15,-.38,.44),(0,0,.01),9.5,.37,(.87,.94,1),"RECTANGLE",.25)
    area("Fill",(-.31, .18,.32),(0,0,.01),8.5,.39,(.94,.98,1))
    area("Rim", ( .27, .32,.38),(0,0,.02),10,.22,(1,.90,.76),"RECTANGLE",.36)
    area("Lens strip",(-.22,-.24,.19),(0,0,.01),.9,.11,(.76,.91,1),"RECTANGLE",.35)


def add_sweep(target, forward, side, floor, dark):
    base=Vector((target.x,target.y,floor))
    up=Vector((0,0,1))
    # The floor rolls into the wall so no seam can cross the telephoto frame.
    sections=[(-2.0,0.0),(.45,0.0)]
    for step in range(1,21):
        angle=math.pi*step/40
        sections.append((.45+.42*math.sin(angle),.42*(1-math.cos(angle))))
    sections.append((.87,1.65))
    points=[base-forward*depth+up*height+side*edge
            for depth,height in sections for edge in (-2.0,2.0)]
    faces=[(i,i+1,i+3,i+2) for i in range(0,len(points)-2,2)]
    mesh=bpy.data.meshes.new("Studio sweep")
    mesh.from_pydata(points,[],faces)
    for face in mesh.polygons:
        face.use_smooth=True
    color=(.023,.026,.032,1) if dark else (.65,.66,.68,1)
    mat,_=base_material("Graphite sweep" if dark else "Light grey sweep",color,.76)
    mesh.materials.append(mat)
    ob=bpy.data.objects.new("Studio sweep",mesh)
    bpy.context.collection.objects.link(ob)


def add_studio(scene, shot, objects, target, direction, floor):
    dark=shot in {"R-03","R-06","R-06A"}
    forward=Vector((direction.x,direction.y,0)).normalized()
    up=Vector((0,0,1))
    side=up.cross(forward)
    world_light(scene,(.55,.58,.64,1),.12 if dark else .14)
    area("Key",target+forward*.37-side*.27+up*.29,target,
         KEY_WATTS,.38,(1,.97,.93),"RECTANGLE",.27)
    area("Fill",target+forward*.37+side*.27+up*.29,target,
         FILL_WATTS,.32,(.92,.96,1),"RECTANGLE",.28)
    area("Rim strip",target-forward*.22+side*.25+up*.19,target,
         6.5,.083,(.89,.94,1),"RECTANGLE",.39)
    area("Upper strip",target-forward*.09-side*.23+up*.36,target,
         2.8,.056,(1,.94,.84),"RECTANGLE",.30)
    if floor is not None:
        add_sweep(target,forward,side,floor,dark)
        wash_target=Vector((target.x,target.y,floor))-forward*.53+up*.13
        area("Backdrop wash",wash_target+forward*.34+up*.37,wash_target,
             7 if dark else 5,.44,(.95,.97,1),"RECTANGLE",.46)
    if shot=="R-04":
        area("Cutaway fill",(-.013,.12,-.009),(-.008,.001,-.029),.25,.055,(.95,.99,1))
    if shot in {"R-01","R-03","R-06","R-06A"}:
        lens=next(ob for ob in objects if ob.name.startswith("07_camera_aperture_2"))
        centre=lens.matrix_world @ (sum((Vector(p) for p in lens.bound_box),Vector((0,0,0)))/8)
        sight=(scene.camera.location-centre).normalized()
        normal=Vector((0,-1,0))
        reflection=2*sight.dot(normal)*normal-sight
        area("Lens reflection strip",centre+reflection*.30,centre,
             .055,.009,(.95,.98,1),"RECTANGLE",.050)


def add_camera(scene, objects, direction, fill, studio):
    direction=Vector(direction).normalized()
    rot=(-direction).to_track_quat("-Z","Y")
    right, up = rot @ Vector((1,0,0)), rot @ Vector((0,1,0))
    verts=[ob.matrix_world @ Vector(p) for ob in objects for p in ob.bound_box]
    xx=[p.dot(right) for p in verts]
    yy=[p.dot(up) for p in verts]
    dd=[p.dot(direction) for p in verts]
    target=(right*((min(xx)+max(xx))*.5)+up*((min(yy)+max(yy))*.5)
            +direction*((min(dd)+max(dd))*.5))
    cam=bpy.data.cameras.new("Product viewpoint")
    cam.type="PERSP" if studio else "ORTHO"
    cam.lens=85
    cam.clip_start=.015
    cam.clip_end=10
    if studio:
        cam.sensor_fit="HORIZONTAL"
        frame=cam.view_frame(scene=scene)
        tan_h=max(abs(v.x/v.z) for v in frame)
        tan_v=max(abs(v.y/v.z) for v in frame)
        # Fit every corner using its own depth, including the frontmost
        # parts of the cutaway and the exploded assembly.
        relative=[p-target for p in verts]
        distance=max(p.dot(direction)+max(
            abs(p.dot(right))/(fill*tan_h),
            abs(p.dot(up))/(fill*tan_v),
            2*cam.clip_start,
        ) for p in relative)
    else:
        cam.ortho_scale=max(max(xx)-min(xx),(max(yy)-min(yy))*4/3)/fill
        distance=1.15
    ob=bpy.data.objects.new("Product viewpoint",cam)
    bpy.context.collection.objects.link(ob)
    ob.location=target+direction*distance
    ob.rotation_euler=rot.to_euler()
    scene.camera=ob
    return target,direction,distance,verts


def gpu_name(scene):
    options=bpy.context.preferences.addons["cycles"].preferences
    for backend in ("OPTIX","CUDA"):
        try:
            options.compute_device_type=backend
            options.refresh_devices()
        except TypeError:
            continue
        chosen=[d for d in options.devices if d.type==backend]
        if chosen:
            for d in options.devices:
                d.use=d in chosen
            scene.cycles.device="GPU"
            return f"{backend} {chosen[0].name}"
    scene.cycles.device="CPU"
    return "CPU"


def fov_arrow(scene):
    p0=pose_transform() @ coords((32.8,37.145,14))
    p1=pose_transform() @ coords((32.8,37.145,104))
    coords_2d=[]
    for world in (p0,p1):
        p=world_to_camera_view(scene,scene.camera,world)
        coords_2d.append([p.x,1-p.y])
    return coords_2d


def main():
    parser=argparse.ArgumentParser()
    parser.add_argument("--shots",default=",".join(SHOTS))
    parser.add_argument("--draft",action="store_true")
    args=parser.parse_args(sys.argv[sys.argv.index("--")+1:] if "--" in sys.argv else [])
    scene=bpy.context.scene
    scene.render.engine="CYCLES"
    device=gpu_name(scene)
    scene.cycles.samples=16 if args.draft else 80
    scene.cycles.adaptive_threshold=.065 if args.draft else .025
    scene.cycles.use_denoising=True
    scene.cycles.denoiser="OPENIMAGEDENOISE"
    scene.cycles.denoising_input_passes="RGB_ALBEDO_NORMAL"
    scene.cycles.max_bounces=9
    scene.cycles.transmission_bounces=8
    scene.cycles.glossy_bounces=4
    scene.cycles.sample_clamp_indirect=7
    scene.view_settings.view_transform="AgX"
    field_look=scene.view_settings.look
    scene.render.resolution_x=1920
    scene.render.resolution_y=1440
    scene.render.resolution_percentage=40 if args.draft else 100
    scene.render.image_settings.file_format="PNG"
    scene.render.image_settings.compression=24
    canvas=HERE.parents[2]/".work"/"hw_v2_015b"/"preview" if args.draft else HERE
    provenance = {}
    canvas.mkdir(parents=True,exist_ok=True)
    for shot in args.shots.split(","):
        for ob in list(bpy.data.objects):
            bpy.data.objects.remove(ob,do_unlink=True)
        output,direction,fill=SHOTS[shot]
        studio=shot!="R-05"
        transparent=shot in {"R-05","R-06A"}
        scene.view_settings.look=STUDIO_LOOK if studio else field_look
        scene.view_settings.exposure=-.58 if studio else -.45
        scene.render.film_transparent=transparent
        scene.render.image_settings.color_mode="RGBA" if transparent else "RGB"
        active=load_assembly(shot)
        bpy.context.view_layer.update()
        floor_z=min((ob.matrix_world@Vector(p)).z for ob in active for p in ob.bound_box)
        target,direction,distance,vertices=add_camera(scene,active,direction,fill,studio)
        bpy.context.view_layer.update()
        if studio:
            add_studio(scene,shot,active,target,direction,None if transparent else floor_z-.0003)
        else:
            add_field_lights(scene)
        row={"shot":shot,"device":device,"mesh_objects":len(active)-1,
             "triangles":sum(len(o.data.polygons) for o in active if o.name!="Operator panel ink"),
             "width":scene.render.resolution_x*scene.render.resolution_percentage//100,
             "height":scene.render.resolution_y*scene.render.resolution_percentage//100,
             "cycles_samples":scene.cycles.samples,"denoiser":scene.cycles.denoiser,
             "view_transform":"AgX","transparent":transparent}
        if shot=="R-05":
            row["concept_lens_down_angle_deg"]=36.9
            row["projected_lens_direction"]=fov_arrow(scene)
        else:
            projected=[world_to_camera_view(scene,scene.camera,p) for p in vertices]
            margin=min(min(p.x,1-p.x,p.y,1-p.y) for p in projected)
            if margin < (1-fill)/2-.0001:
                raise RuntimeError(f"{shot}: camera framing is too tight ({margin:.4f})")
            row.update(camera="PERSP",lens_mm=scene.camera.data.lens,
                       camera_distance_m=round(distance,4),minimum_frame_margin=round(margin,4),
                       look=scene.view_settings.look,key_watts=KEY_WATTS,fill_watts=FILL_WATTS,
                       backdrop="transparent" if transparent else
                       "graphite" if shot in {"R-03","R-06"} else "light grey")
        scene.render.filepath=str(canvas/(output+".png"))
        print("Render",output,row,flush=True)
        bpy.ops.render.render(write_still=True)
        provenance[shot]=row
    path=canvas/"render_facts.json"
    if path.exists():
        previous=json.loads(path.read_text(encoding="utf-8"))
        previous.update(provenance)
        provenance=previous
    path.write_text(json.dumps(provenance,ensure_ascii=False,indent=2)+"\n",encoding="utf-8")


if __name__ == "__main__":
    main()
