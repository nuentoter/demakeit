"""Studio asset adapters and import diagnostics."""
from io import BytesIO
from pathlib import Path, PurePosixPath
import posixpath
import shutil
import subprocess
from tempfile import TemporaryDirectory

from PIL import Image, ImageOps

from minecraft import load_minecraft
from textured import MESH_FORMATS, load_scene_nodes
from vox import parse_vox, triangles as voxel_triangles

CONVERTED_FORMATS = {'.dae', '.fbx', '.blend'}
IMAGE_FORMATS = {'.png': 'PNG', '.jpg': 'JPEG', '.jpeg': 'JPEG', '.webp': 'WEBP',
                 '.bmp': 'BMP', '.tga': 'TGA'}
FORMATS = MESH_FORMATS | CONVERTED_FORMATS | IMAGE_FORMATS.keys() | {'.vox', '.json'}


def convert_with_assimp(name, files):
    executable = shutil.which('assimp')
    if executable is None:
        raise ValueError('COLLADA, FBX and Blender imports require the Assimp command-line tool.')
    with TemporaryDirectory(prefix='demakeit-import-') as temporary:
        root = Path(temporary)
        for relative, data in files.items():
            path = PurePosixPath(relative)
            if path.is_absolute() or '..' in path.parts or '\\' in relative:
                raise ValueError('Invalid companion path.')
            target = root / 'source' / path
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_bytes(data)
        source = root / 'source' / name
        output = root / 'asset.glb'
        try:
            completed = subprocess.run([executable, 'export', str(source), str(output), '-fglb2'],
                                       cwd=source.parent, capture_output=True, timeout=45)
        except subprocess.TimeoutExpired as error:
            raise ValueError('Assimp import timed out after 45 seconds.') from error
        if completed.returncode != 0 or not output.is_file():
            raise ValueError(f'Assimp could not convert this {source.suffix.upper()} asset.')
        if output.stat().st_size > 96 * 1024 * 1024:
            raise ValueError('Assimp output exceeds 96 MB.')
        companions = dict(files)
        companions.update({path.name: path.read_bytes() for path in source.parent.iterdir()
                           if path.is_file() and str(path.relative_to(root / 'source')) in files})
        return output.read_bytes(), companions


def load_model(name, files, clip=None, fps=8, limit=20, check=None, materials=None):
    suffix = PurePosixPath(name).suffix.lower()
    if suffix in ('.json', '.vox'):
        if clip is not None:
            raise ValueError('Select an animated glTF or GLB asset.')
        triangles = (load_minecraft(name, files) if suffix == '.json'
                     else voxel_triangles(parse_vox(files[name])))
        return [[(PurePosixPath(name).stem, triangles)]], [], [], []
    from trimesh.resolvers import ZipResolver

    used, missing = set(), set()

    class ReportingResolver(ZipResolver):
        def get(self, resource):
            try:
                result = super().get(resource)
            except (KeyError, ValueError):
                missing.add(str(resource))
                raise
            used.add(str(resource))
            return result

    folder = str(PurePosixPath(name).parent)
    relative = {posixpath.relpath(path, folder): data for path, data in files.items()}
    source = files[name]
    if suffix in CONVERTED_FORMATS:
        source, companions = convert_with_assimp(name, files)
        relative.update({PurePosixPath(path).name: data for path, data in companions.items()})
        suffix = '.glb'
    resolver = ReportingResolver(relative)

    motion = None
    if suffix in ('.glb', '.gltf'):
        from gltf_motion import Motion

        motion = Motion(source, suffix[1:], resolver)
    if clip is not None and motion is None:
        raise ValueError('Select an animated glTF or GLB asset.')
    sources = motion.frames(clip, fps, limit) if clip is not None else (source,)
    frames = []
    triangles = 0
    for data in sources:
        if check:
            check()
        pose = load_scene_nodes(BytesIO(data), file_type=suffix[1:], resolver=resolver,
                                materials=materials)
        triangles += sum(len(mesh) for _, mesh in pose)
        if triangles > 500_000:
            raise ValueError('This input exceeds the 500,000 triangle budget across sampled poses.')
        frames.append(pose)
    return frames, motion.clips if motion else [], sorted(used), sorted(missing - used)


def image_source(data, suffix):
    image = Image.open(BytesIO(data), formats=[IMAGE_FORMATS[suffix]])
    if image.width * image.height > 16_777_216:
        image.close()
        raise ValueError('Image sources are limited to 16 megapixels.')
    return image


def preview_image(data, suffix):
    with image_source(data, suffix) as source:
        size = source.size
        return size, ImageOps.contain(source.convert('RGBA'), (640, 640), Image.Resampling.NEAREST)
