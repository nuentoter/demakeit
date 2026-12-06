import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

import trimesh
from PIL import Image


class TexturedBakeTests(unittest.TestCase):
    def test_gltf_and_glb_bake_transformed_textured_instances(self):
        color = (24, 80, 160, 255)
        material = trimesh.visual.material.PBRMaterial(
            baseColorTexture=Image.new("RGBA", (2, 2), color)
        )
        mesh = trimesh.Trimesh(
            vertices=[(-1, -1, 0), (1, -1, 0), (0, 1, 0)],
            faces=[(0, 1, 2)],
            visual=trimesh.visual.TextureVisuals(
                uv=[(0, 0), (1, 0), (0.5, 1)], material=material
            ),
            process=False,
        )
        scene = trimesh.Scene()
        scene.add_geometry(mesh, geom_name="triangle", node_name="left")
        scene.graph.update(
            frame_to="right",
            geometry="triangle",
            matrix=trimesh.transformations.translation_matrix((4, 0, 0)),
        )

        cli = Path(__file__).resolve().parents[1] / "textured.py"
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            (root / "scene.glb").write_bytes(scene.export(file_type="glb"))
            for name, contents in scene.export(file_type="gltf").items():
                (root / name).write_bytes(contents)

            for source in (root / "scene.glb", next(root.glob("*.gltf"))):
                with self.subTest(format=source.suffix):
                    output = root / source.suffix[1:]
                    subprocess.run(
                        [
                            sys.executable, str(cli), str(source), str(output),
                            "--directions", "4", "--size", "32", "--elevation", "0",
                        ],
                        check=True,
                    )
                    manifest = json.loads((output / "manifest.json").read_text())
                    self.assertEqual(
                        [frame["azimuth"] for frame in manifest["frames"]],
                        [0, 90, 180, 270],
                    )
                    for frame in manifest["frames"]:
                        with Image.open(output / frame["file"]) as image:
                            self.assertEqual(image.size, (32, 32))
                    with Image.open(output / manifest["frames"][0]["file"]) as image:
                        self.assertEqual(image.getpixel((7, 16)), color)
                        self.assertEqual(image.getpixel((25, 16)), color)
                        self.assertEqual(image.getpixel((16, 16)), (0, 0, 0, 0))
