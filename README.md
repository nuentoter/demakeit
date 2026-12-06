# demakeit

a tool to demake 3d assets and maps in 2d ones

## Install

Download the Windows or Linux installer from
[GitHub Releases](https://github.com/nuentoter/demakeit/releases/latest).
See the [installation instructions](INSTALL.md) for launching and uninstalling.

## Studio

After installing the dependencies below, run `.venv/bin/python studio.py`
and open [DemakeIt Studio](http://127.0.0.1:8765). Drop a model onto the source
panel, choose a style, size, and direction count, then click **Bake sprites**.
Select a direction to preview it or download its PNG. **Export ZIP** downloads
the individual PNGs, a packed sprite sheet, and a JSON manifest with each
frame's pixel rectangle.

| Input | Supported formats |
| --- | --- |
| Static meshes | OBJ, glTF, GLB, STL, PLY, OFF |
| Legacy scenes | COLLADA DAE, FBX, and older Blender BLEND via the optional `assimp` command |
| Voxels | Single-model MagicaVoxel VOX with an explicit palette |
| Minecraft Java | Block and item model JSON with companion PNG textures |
| Images and atlases | PNG, JPEG, WebP, BMP, TGA |
| Asset bundles | ZIP containing any supported input above and its companion files |

Drop one ZIP into Studio and choose a model under **Asset in ZIP**. Studio
lists models first and resolves bundled materials and textures using their
relative paths. Leave the archive intact. ZIP uploads are limited to 32 MB
with up to 96 MB of uncompressed contents. Blender's glTF export is the
fallback for newer BLEND files that Assimp cannot read.

Drop an image to resize or restyle it. For an atlas, enable **Extract an
atlas cell** and enter the rectangle in source pixels.

- **Inspect asset** lists resolved and missing dependencies, material types,
  and clips. Drag the 3D wireframe to orbit, then choose **Use this angle** to
  set the bake camera. For images, click a cell, drag a crop rectangle, or
  enable **Slice whole grid** to export up to 64 complete cells.
- **Camera and anchors** sets the up axis, view, ground or center anchor,
  optional pixel coordinates for the anchor, and pixels per unit. Use the
  same scale across assets for consistent size.
- **Pixel finish** sets directional light, brightness, outlines, color count,
  a custom palette, and dithering. **Compare first frame** shows the image
  before palette, brightness, and outline changes.
- **Choose batch** bakes up to 24 selected assets sequentially. Cancel stops
  the current render at a checkpoint and skips remaining items. Finished
  results can be downloaded separately or together. Save repeatable settings
  under **Saved presets** in this browser.
- **Animation and export** samples glTF or GLB clips at the selected FPS.
  Supported channels include node transforms and skins with up to four
  influences per vertex. Morph weight animation and sparse motion accessors
  are currently unsupported. Each bake supports up to 20 time samples per
  direction and 64 combined frames. Lower FPS or direction count for long clips.
- Export **Aseprite JSON** for engines that read JSON Hash, or **Godot
  SpriteFrames** for Godot 4. The Godot sheet path must point to the copied
  `sheet.png` inside your project. The standard manifest also records pixel
  anchors and animation timing.
- **Tiled scene map** packages a top-down sprite per mesh node and a `scene.tmj`
  placement map with a separate object layer per source elevation. Extract
  its ZIP before opening the map. Scene export covers visual placement,
  with collision and navigation outside its current scope.

For Minecraft, use a JSON file from `assets/<namespace>/models/block` or
`models/item`. Drop it with its PNG textures and any parent model files.
Studio resolves uploaded companion files by basename, so give each file a
unique name within the upload. It supports textured cuboid elements, common
cube parents, and single-layer generated items as flat sprites. World saves,
blockstate variants, Bedrock geometry, and in-game tinting are outside this
importer's current scope.

Studio runs locally. For an OBJ or glTF with external buffers, materials, or
textures, drop the companion files alongside the model. A self-contained GLB
is useful for assets with a nested directory layout. **Try sample** bakes the
included cube.

## Development
DemakeIt is an offline CPU-first 3D-to-2D asset and world compiler. See [development plan](DEVELOPMENT.md).

The static scene baker accepts OBJ, glTF, GLB, STL, PLY, OFF, and single-model MagicaVoxel
files with explicit palettes. It writes directional
transparent PNG sprites and a JSON manifest. Run these commands from the
repository root with Python 3.10 or later.

```sh
python -m venv .venv
.venv/bin/python -m pip install -r requirements.txt
.venv/bin/python demakeit.py sprite examples/cube.obj output/cube --directions 4
.venv/bin/python -m unittest discover -s tests -v
```

For `.gltf` files with external buffers or textures, keep those files at the
relative paths specified by the scene. See `demakeit.py sprite --help` for sprite size
and elevation options.
