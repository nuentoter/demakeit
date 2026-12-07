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

Use the **Theme** menu in the header to choose Workshop, Rad 80’s, Terminal,
Midnight, or Paper. Studio remembers the theme in your browser.

| Input | Supported formats |
| --- | --- |
| Static meshes | OBJ, glTF, GLB, STL, PLY, OFF |
| Legacy scenes | COLLADA DAE, FBX, and older Blender BLEND via the optional `assimp` command |
| Voxels | Single-model MagicaVoxel VOX with an explicit palette |
| Minecraft Java | Block and item model JSON with companion PNG textures |
| Images and atlases | PNG, JPEG, WebP, BMP, TGA |
| Asset bundles | ZIP containing any supported input above and its companion files |

### Scan a whole game

Click **Scan game folder** and choose an installation folder, or drop the
folder or a game archive onto the source panel. In **Game library**, expand
folders in the sidebar and browse their contents in the scrollable file list.
Use **All assets** to search across the game, or select a folder to scope the
search to it. Sort by name, type, or size and filter by asset type. Select a
result to inspect its original path and available metadata. **Add to workshop**
queues a supported asset. **Add folder** loads supported models and textures
from the selected folder and every subfolder, even when a library filter is
active. Checked assets bake together as one static scene. Folder models start
checked, and textures can be checked as flat layers or assigned to a model
as a material override. Embedded materials are used by default.

Checking a model opens the live scene preview. Select a part under **Move model**
and adjust its X, Y, and Z offsets, or Shift-drag in the preview to move it
in the view plane. **Duplicate model** adds an independently movable copy
to the workshop with a numbered filename, such as `wheel-1.obj`.
**Folder assembly report** checks companion files for
explicit positions and motion or material references. Verified file offsets
can be applied per model with **Use file offset**. Driver's mount coordinates
are shown in game units for reference. **Clear** removes the workshop source
selection and keeps the game library available.
**Export inventory** saves the scan as JSON. Select an embedded glTF animation
to load its model and clip together.

Folder scans and archive indexes run in the browser. Studio reads ZIP and
ZIP64 archives, JAR, PK3 and other ZIP-based game packs, Quake PAK directories,
and Doom WAD lump directories. It can index small nested packs too. A large
game archive can be browsed without uploading it. A bake sends only the
selected asset and resolved companions to the local server, up to 30 MB. ZIP
members using storage or DEFLATE compression can be opened individually.

The inventory distinguishes recognized assets from files the baker can
actually open. For example, it lists BSP maps, DDS textures, and proprietary
packages such as Unity bundles and Unreal containers, but does not unpack
those proprietary containers or convert those map and texture formats. Use
extracted assets for packages Studio cannot open. Newer BLEND files can be
exported as glTF from Blender.

### Open a GOG offline installer

Drop the original Windows setup EXE and all matching BIN files together, or
select the set with **Open GOG installer**. Keep the original filenames.
A single-file offline installer only needs its EXE. Studio uses
[innoextract](https://constexpr.org/innoextract/) on your PATH to unpack the
game into a temporary cache and indexes that directory without running the
installer. Some GOG packages also need `unar` and `lsar` for RAR data.
Supported parts are copied to the local Studio server in chunks, so the
ordinary asset upload limit does not apply. The cache needs room for both
the installer and the unpacked game during extraction. **Close installer
library** frees that cache. Use `studio.py --installer-cache /path/to/cache`
to select another drive.

If the browser reloads while Studio is still running, reselecting the same
installer set reopens a completed library without copying the files again.
For an unfinished import or a different set, **Replace active installer**
closes the earlier session and retries with the selected files.

GOG Linux `.sh` installers with an appended MojoSetup ZIP can be scanned
directly in the browser. Online Galaxy installers and Windows installers
that your installed version of innoextract cannot unpack are unsupported.

The Windows PC release of **Driver: Parallel Lines** also gets a second scan
inside its proprietary CHNK archives. Its vehicle parts, character meshes,
and city meshes appear as GLB assets, and its embedded DDS textures appear
as PNG assets. Select a library result to download it or add it to the
workshop. These are static exports. Vehicle components are listed separately,
and the importer uses the first available geometry LOD and base texture.
Chunk layouts were checked against the [Driver Tools format reference](https://github.com/Fireboyd78/driver-tools).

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
