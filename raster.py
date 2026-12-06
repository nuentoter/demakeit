"""CPU triangle rasterizer; orthographic projection, nearest texture sampling."""
import math
from PIL import Image

def render(triangles, size, azimuth=0, elevation=45, *, framing=None, check=None):
    # triangles: (three xyz vertices, three UVs or None, RGBA color, PIL texture or None)
    if framing is None:
        points=[p for t in triangles for p in t[0]]
        if not points: raise ValueError("Empty scene")
        center=[(min(p[i] for p in points)+max(p[i] for p in points))/2 for i in range(3)]
        radius=max(math.dist(p,center) for p in points) or 1
        scale=(size-4)/(2*radius)
        anchor=(size/2,size/2)
    else:
        center, scale, anchor = framing
    a,e=map(math.radians,(azimuth,elevation))
    def project(p):
        x,y,z=[p[i]-center[i] for i in range(3)]
        u=math.cos(a)*x-math.sin(a)*z
        w=math.sin(a)*x+math.cos(a)*z
        return (anchor[0]+u*scale,anchor[1]-(y*math.cos(e)-w*math.sin(e))*scale,y*math.sin(e)+w*math.cos(e))
    image=Image.new("RGBA",(size,size))
    pixels=image.load()
    depth=[-math.inf]*(size*size)
    for index,(vertices,uv,color,texture) in enumerate(triangles):
        if check and index % 256 == 0:
            check()
        p,q,r=map(project,vertices)
        den=(q[1]-r[1])*(p[0]-r[0])+(r[0]-q[0])*(p[1]-r[1])
        if abs(den)<1e-10: continue
        for y in range(max(0,math.floor(min(p[1],q[1],r[1]))),min(size,math.ceil(max(p[1],q[1],r[1])))):
            for x in range(max(0,math.floor(min(p[0],q[0],r[0]))),min(size,math.ceil(max(p[0],q[0],r[0])))):
                b0=((q[1]-r[1])*(x+.5-r[0])+(r[0]-q[0])*(y+.5-r[1]))/den
                b1=((r[1]-p[1])*(x+.5-r[0])+(p[0]-r[0])*(y+.5-r[1]))/den
                b2=1-b0-b1
                if min(b0,b1,b2)<-1e-8: continue
                z=b0*p[2]+b1*q[2]+b2*r[2]
                idx=y*size+x
                if z<=depth[idx]: continue
                rgba=color
                if texture is not None and uv is not None:
                    u=sum(b*t[0] for b,t in zip((b0,b1,b2),uv))
                    v=sum(b*t[1] for b,t in zip((b0,b1,b2),uv))
                    sample=texture.getpixel((int((u%1)*texture.width),int(((1-v)%1)*texture.height)))
                    rgba=tuple(int(c*s/255) for c,s in zip(color,sample))
                if rgba[3]<128: continue
                pixels[x,y]=(*rgba[:3],255)
                depth[idx]=z
    return image
