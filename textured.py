"""Import static mesh scenes through trimesh and bake sprites."""
import argparse
import json
from pathlib import Path
from raster import render
from vox import load_vox, triangles as voxel_triangles

MESH_FORMATS = {".obj", ".gltf", ".glb", ".ply", ".stl", ".off"}

def load_scene_nodes(path, *, materials=None, **options):
    import trimesh

    scene=trimesh.load(path,force="scene",process=False,**options)
    nodes = []
    for node in sorted(scene.graph.nodes_geometry):
        triangles = []
        transform,key=scene.graph[node]
        mesh=scene.geometry[key].copy()
        if not isinstance(mesh, trimesh.Trimesh):
            raise ValueError("The asset contains geometry without mesh faces.")
        mesh.apply_transform(transform)
        visual=mesh.visual
        material=getattr(visual,"material",None)
        texture=getattr(material,"baseColorTexture",None)
        if texture is None: texture=getattr(material,"image",None)
        if texture is not None: texture=texture.convert("RGBA")
        if materials is not None and material is not None:
            label = getattr(material, 'name', None) or str(node)
            materials[label] = 'textured' if texture is not None else 'flat color'
        uv=getattr(visual,"uv",None)
        color=getattr(material,"baseColorFactor",None)
        if color is None: color=getattr(material,"diffuse",None)
        if color is None: color=(255,255,255,255)
        color=tuple(int(x) for x in color)
        if len(color)==3: color=(*color,255)
        face_colors = visual.face_colors if visual.kind in {"face", "vertex"} else None
        for index, face in enumerate(mesh.faces):
            face_color = color if face_colors is None else tuple(map(int, face_colors[index]))
            triangles.append((mesh.vertices[face].tolist(),None if uv is None else uv[face].tolist(),face_color,texture))
        nodes.append((str(node), triangles))
    return nodes


def load_scene(path, **options):
    return [triangle for _, mesh in load_scene_nodes(path, **options) for triangle in mesh]


def main(argv=None, *, prog=None):
    p=argparse.ArgumentParser(prog=prog, description="Bake static OBJ, glTF, GLB, PLY, STL, OFF, and VOX sprites")
    p.add_argument("source",type=Path)
    p.add_argument("output",type=Path)
    p.add_argument("--size",type=int,choices=[16,32,64,128,256,512],default=64)
    p.add_argument("--directions",type=int,choices=[1,4,8,16],default=8)
    p.add_argument("--elevation",type=float,default=45)
    a=p.parse_args(argv)
    if not 0<=a.elevation<=90: p.error("Elevation must be 0 to 90")
    try:
        suffix = a.source.suffix.lower()
        if suffix == ".vox":
            triangles = voxel_triangles(load_vox(a.source))
        elif suffix in MESH_FORMATS:
            triangles = load_scene(a.source, file_type=suffix[1:])
        else:
            raise ValueError(f"Unsupported source format: {suffix}")
        if not triangles:
            raise ValueError("Empty scene")
    except (OSError, ValueError) as error:
        p.error(str(error))
    a.output.mkdir(parents=True,exist_ok=True)
    frames=[]
    for i in range(a.directions):
        angle=i*360/a.directions
        name=f"direction_{i:02}.png"
        render(triangles,a.size,angle,a.elevation).save(a.output/name)
        frames.append({"file":name,"azimuth":angle})
    (a.output/"manifest.json").write_text(json.dumps({"version":1,"size":a.size,"elevation":a.elevation,"frames":frames},indent=2))

if __name__=="__main__": main()
