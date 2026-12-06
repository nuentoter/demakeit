"""Inventory donor assets or generate a non-destructive replacement PNG."""
import argparse,json,time,hashlib
from pathlib import Path
from PIL import Image
from vox import load_vox,triangles
from raster import render

def main():
    p=argparse.ArgumentParser(description=__doc__)
    sub=p.add_subparsers(dest='command',required=True)
    scan=sub.add_parser('scan')
    scan.add_argument('veloren',type=Path)
    scan.add_argument('flare',type=Path)
    bake=sub.add_parser('replace')
    for name in ('source','target','output'): bake.add_argument(name,type=Path)
    bake.add_argument('--azimuth',type=float,default=45)
    bake.add_argument('--target-box',nargs=4,type=int,metavar=('X','Y','WIDTH','HEIGHT'),
                      help='Select a cell inside a target atlas')
    a=p.parse_args()
    if a.command=='scan':
        donor=a.veloren/'assets/voxygen/voxel'
        recipient=a.flare/'mods/fantasycore/images'
        if not donor.is_dir() or not recipient.is_dir(): p.error('Expected source repository roots')
        print(json.dumps({'vox':[str(x.relative_to(donor)) for x in sorted(donor.rglob('*.vox'))],'png':[str(x.relative_to(recipient)) for x in sorted(recipient.rglob('*.png'))]},indent=2))
        return
    if a.output.resolve() in (a.source.resolve(),a.target.resolve()) or a.output.exists(): p.error('Choose a new output file')
    start=time.perf_counter()
    with Image.open(a.target) as target:
        w,h=target.size
    if a.target_box is not None:
        x,y,width,height=a.target_box
        if min(x,y)<0 or min(width,height)<=0 or x+width>w or y+height>h:
            p.error('Target box must fit inside the target image')
        w,h=width,height
    if min(w,h)<8 or max(w,h)>512: p.error('Target icon dimensions must be between 8 and 512 pixels')
    try:
        mesh=triangles(load_vox(a.source))
        if not mesh:
            raise ValueError('Empty voxel model')
    except (OSError,ValueError) as error:
        p.error(str(error))
    im=render(mesh,max(w,h),a.azimuth,35.264)
    im.thumbnail((w,h),Image.Resampling.NEAREST)
    out=Image.new('RGBA',(w,h));out.paste(im,((w-im.width)//2,(h-im.height)//2))
    a.output.parent.mkdir(parents=True,exist_ok=True)
    with a.output.open('xb') as stream:
        out.save(stream,format='PNG')
    print(json.dumps({'source':str(a.source),'source_sha256':hashlib.sha256(a.source.read_bytes()).hexdigest(),'target':str(a.target),'target_box':a.target_box,'size':[w,h],'output':str(a.output),'triangles':len(mesh),'seconds':time.perf_counter()-start,'bytes':a.output.stat().st_size},indent=2))

if __name__=='__main__': main()
