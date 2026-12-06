"""Single-model MagicaVoxel reader. Reject scene graphs and missing palettes."""
import struct
from pathlib import Path

def load_vox(path):
    return parse_vox(Path(path).read_bytes())

def parse_vox(data):
    if data[:4]!=b'VOX ': raise ValueError('Not VOX data (check Git LFS)')
    if len(data)<20 or data[8:12]!=b'MAIN': raise ValueError('Missing MAIN')
    content,children=struct.unpack_from('<II',data,12)
    start=20+content
    end=start+children
    if end!=len(data): raise ValueError('Invalid MAIN length')
    models=[]; palette=None
    while start<end:
        if start+12>end: raise ValueError('Truncated chunk')
        tag,n,k=struct.unpack_from('<4sII',data,start)
        start+=12
        if start+n+k>end: raise ValueError('Truncated payload')
        b=data[start:start+n]
        start+=n+k
        if tag==b'XYZI':
            if len(b)<4: raise ValueError('Invalid XYZI')
            count=struct.unpack_from('<I',b)[0]
            if len(b)!=4+4*count: raise ValueError('Invalid XYZI')
            models.append(list(struct.iter_unpack('BBBB',b[4:])))
        elif tag==b'RGBA':
            if len(b)!=1024: raise ValueError('Invalid palette')
            palette=list(struct.iter_unpack('BBBB',b))
        elif tag in (b'nTRN',b'nGRP',b'nSHP'):
            raise ValueError('Scene graph unsupported')
    if len(models)!=1 or palette is None: raise ValueError('Need one model and explicit RGBA palette')
    return {(x,z,-y):palette[i-1] for x,y,z,i in models[0] if i}

def triangles(voxels):
    result=[]
    for p,color in sorted(voxels.items()):
        for axis in range(3):
            for sign in (-1,1):
                neighbor=list(p); neighbor[axis]+=sign
                if tuple(neighbor) in voxels: continue
                corners=[]
                for a,b in ((0,0),(1,0),(1,1),(0,1)):
                    q=list(p); q[axis]+=int(sign>0)
                    q[(axis+1)%3]+=a; q[(axis+2)%3]+=b
                    corners.append(tuple(q))
                for ids in ((0,1,2),(0,2,3)):
                    result.append(([corners[i] for i in ids],None,color,None))
    return result
