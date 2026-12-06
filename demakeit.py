import argparse
import json
import math
import sys
from pathlib import Path
from PIL import Image, ImageDraw

def load_obj(path):
    vertices, faces = [], []
    for line in Path(path).read_text().splitlines():
        f = line.split('#',1)[0].split()
        if not f: continue
        if f[0]=='v':
            vertices.append(tuple(map(float,f[1:4])))
        elif f[0]=='f':
            ids=[int(x.split('/')[0]) for x in f[1:]]
            face=[i-1 if i>0 else len(vertices)+i for i in ids]
            if len(face)<3 or any(i==0 for i in ids) or any(i<0 or i>=len(vertices) for i in face):
                raise ValueError('Invalid OBJ face')
            faces.append(face)
    if not vertices or not faces: raise ValueError('Empty mesh')
    return vertices,faces

def bake(vertices,faces,size=64,directions=8,elevation=45):
    center=[(min(v[i] for v in vertices)+max(v[i] for v in vertices))/2 for i in range(3)]
    pts=[tuple(v[i]-center[i] for i in range(3)) for v in vertices]
    scale=(size-4)/(2*(max(math.sqrt(sum(x*x for x in p)) for p in pts) or 1))
    e=math.radians(elevation)
    for d in range(directions):
        a=2*math.pi*d/directions
        c,s=math.cos(a),math.sin(a)
        projected=[]
        for x,y,z in pts:
            u,w=c*x-s*z,s*x+c*z
            projected.append((size/2+u*scale,size/2-(y*math.cos(e)-w*math.sin(e))*scale,y*math.sin(e)+w*math.cos(e)))
        im=Image.new('RGBA',(size,size))
        draw=ImageDraw.Draw(im)
        for f in sorted(faces,key=lambda f:sum(projected[i][2] for i in f)/len(f)):
            p,q,r=[pts[i] for i in f[:3]]
            u=[q[i]-p[i] for i in range(3)]
            v=[r[i]-p[i] for i in range(3)]
            n=(u[1]*v[2]-u[2]*v[1],u[2]*v[0]-u[0]*v[2],u[0]*v[1]-u[1]*v[0])
            length=math.sqrt(sum(x*x for x in n)) or 1
            shade=int(80+150*abs((.3*n[0]+.8*n[1]+.4*n[2])/length))
            draw.polygon([projected[i][:2] for i in f],fill=(shade,shade,shade,255))
        yield im

def main(argv=None):
    argv = sys.argv[1:] if argv is None else argv
    if argv[:1] == ['sprite']:
        from textured import main as sprite_main
        return sprite_main(argv[1:], prog='demakeit.py sprite')

    p=argparse.ArgumentParser(
        description='CPU OBJ sprite baker',
        epilog='Use demakeit.py sprite --help for supported mesh formats and baking options.',
    )
    p.add_argument('source',type=Path)
    p.add_argument('output',type=Path)
    p.add_argument('--size',type=int,choices=[16,32,64,128,256,512],default=64)
    p.add_argument('--directions',type=int,choices=[1,4,8,16],default=8)
    p.add_argument('--elevation',type=float,default=45)
    a=p.parse_args(argv)
    if not 0<=a.elevation<=90: p.error('Elevation must be 0 to 90')
    vertices,faces=load_obj(a.source)
    a.output.mkdir(parents=True,exist_ok=True)
    frames=[]
    for i,im in enumerate(bake(vertices,faces,a.size,a.directions,a.elevation)):
        name=f'direction_{i:02}.png'
        im.save(a.output/name)
        frames.append({'file':name,'azimuth':360*i/a.directions})
    (a.output/'manifest.json').write_text(json.dumps({'version':1,'size':a.size,'elevation':a.elevation,'frames':frames},indent=2))

if __name__=='__main__': main()
