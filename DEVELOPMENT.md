# DemakeIt development plan

## Mission
Convert authorized 3D assets and scenes into editable, lightweight 2D resources. Independent of DRE and any game runtime. CPU-first, offline, deterministic, bounded memory.

## Architecture
Import adapters -> versioned scene IR -> sprite/world/spatial/style processors -> atlas/cache -> exporters. IR records units, Y-up coordinates, stable IDs, transforms, mesh/material references, animation, provenance and unsupported features. Preserve vertical layers and portals; never silently flatten overlapping floors.

## Milestones and acceptance gates
0. Foundation: CLI, documentation, fixtures and tests.
1. Static OBJ sprites: transparent PNG, orthographic directions, consistent scale and metadata; synthetic cube fixture.
2. CPU depth rasterizer: triangulation, depth, UV textures, glTF/GLB import; overlapping triangle tests.
3. Animation: sample skeletal clips, fixed anchors, directional atlases; frame count and timing tests.
4. Style: palette quantization, dithering, pixel sizing, isometric/top-down/oblique projection; deterministic image hashes.
5. Batch: content-addressed cache, bounded workers, deduplication, atomic output; repeat-run cache tests.
6. Terrain: sampled elevation, slope, surface classes and chunked tiles; synthetic ramp tests.
7. World: transformed instances, footprints, roads, water and vegetation; placement accuracy tests.
8. Spatial: multi-floor walkability, collision, bridges, doors and portals; connectivity tests.
9. Export: PNG/JSON, Tiled and LDtk adapters; schema validation and round-trip tests.
10. GUI: preview, profiles, progress and cancellation; CPU-compatible desktop.
11. Import SDK: documented plugin contract, format detection, explicit unsupported-feature diagnostics.
12. Semantic classification: metadata-first rules, optional local inference; confidence and manual override.
13. Benchmark: report wall time, peak RSS, output bytes, fidelity and scaling on legacy hardware.
14. Release: reproducible installation, documentation, example assets and regression suite.

## Constraints
Python 3.10+ and Pillow initially; native acceleration only after profiling. No proprietary assets committed. No automatic gameplay conversion. No guarantee of importing arbitrary commercial games. Avoid GPU-only dependencies. Default single worker; target 4 GB RAM systems, measure rather than claim performance. Use synthetic or permissively licensed fixtures. License selection remains owner decision.

## First prototype
OBJ positions and polygon faces -> orthographic grayscale sprites. Painter sorting is temporary and can fail on intersecting geometry. Texture, animation and world support are not yet implemented.
