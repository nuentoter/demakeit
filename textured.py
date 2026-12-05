"""Import static glTF/GLB/OBJ scenes through trimesh and bake sprites."""
import argparse
import json
from pathlib import Path
import trimesh
from raster import render

def load_scene(path):
    scene=trimesh.load(path,force="scene",process=False)
    triangles=[]
    for node in sorted(scene.graph.nodes_geometry):
        transform,key=scene.graph[node]
        mesh=scene.geometry[key].copy()
        mesh.apply_transform(transform)
        visual=mesh.visual
        material=getattr(visual,"material",None)
        texture=getattr(material,"baseColorTexture",None)
        if texture is None: texture=getattr(material,"image",None)
        if texture is not None: texture=texture.convert("RGBA")
        uv=getattr(visual,"uv",None)
        color=getattr(material,"baseColorFactor",None)
        if color is None: color=getattr(material,"diffuse",None)
        if color is None: color=(255,255,255,255)
        color=tuple(int(x) for x in color)
        if len(color)==3: color=(*color,255)
        for face in mesh.faces:
            triangles.append((mesh.vertices[face].tolist(),None if uv is None else uv[face].tolist(),color,texture))
    return triangles

def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument("source",type=Path)
    p.add_argument("output",type=Path)
    p.add_argument("--size",type=int,choices=[16,32,64,128,256,512],default=64)
    p.add_argument("--directions",type=int,choices=[1,4,8,16],default=8)
    p.add_argument("--elevation",type=float,default=45)
    a=p.parse_args()
    if not 0<=a.elevation<=90: p.error("Elevation must be 0 to 90")
    triangles=load_scene(a.source)
    a.output.mkdir(parents=True,exist_ok=True)
    frames=[]
    for i in range(a.directions):
        angle=i*360/a.directions
        name=f"direction_{i:02}.png"
        render(triangles,a.size,angle,a.elevation).save(a.output/name)
        frames.append({"file":name,"azimuth":angle})
    (a.output/"manifest.json").write_text(json.dumps({"version":1,"size":a.size,"elevation":a.elevation,"frames":frames},indent=2))

if __name__=="__main__": main()
