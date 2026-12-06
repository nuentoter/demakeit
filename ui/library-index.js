/* Inventory and resolve assets in a browser-selected game. */
const libraryBakeLimit = 30 * 1024 * 1024;
const libraryMetadataLimit = 2 * 1024 * 1024;
const libraryFormats = {
  Models: /\.(obj|gltf|glb|vox|ply|stl|off|dae|fbx|blend|md[235]|mdl|smd|iqm|mesh|nif|b3d|3ds|x|bbmodel)$/i,
  Textures: /\.(png|jpe?g|webp|bmp|tga|dds|ktx2?|vtf|wal|pcx|exr|hdr|gif|tiff?|svg)$/i,
  Maps: /\.(bsp|map|vmf|vmap|tmx|tmj|ldtk|ldtkl|umap|unity|tscn|mcworld|mca|mcstructure|schem|schematic|lvl|d4c|d4l)$/i,
  Animations: /\.(anim|animset|anims|bvh|vta|md5anim|hkx|motion|animation\.json)$/i,
  Materials: /\.(mtl|vmt|mat|material|tres|shader)$/i,
  Audio: /\.(wav|ogg|mp3|flac|opus|aiff?|wem|bank)$/i,
  Packages: /\.(zip|jar|pk3|pk4|mcpack|pak|vpk|pck|assets|assetbundle|bundle|uasset|ucas|utoc|bsa|ba2|rpf|wad|7z|rar|appimage|exe|sp|pkg)$/i,
};
const folderPackage = /\.(zip|jar|pk3|pk4|mcpack|mcworld|pak|wad|sh)$/i;

function categoryFor(path) {
  if (/\.geo\.json$/i.test(path)) return 'Models';
  if (/(?:^|\/)models\/(?:block|item)\/.+\.json$/i.test(path)) return 'Models';
  return Object.keys(libraryFormats).find((category) => libraryFormats[category].test(path)) || 'Other';
}

function setupEntry(entry) {
  const category = entry.data?.assembly ? 'Other' : entry.category || categoryFor(entry.path);
  return {...entry, category,
    canBake: Boolean(entry.read) && !entry.problem && (imageExtension.test(entry.path) ||
      (category === 'Models' && modelExtension.test(entry.path) && !/\.geo\.json$/i.test(entry.path))),
  };
}

function workshopFolderAssets(entries, folder) {
  const prefix = folder ? folder + '/' : '';
  return entries.filter((entry) => entry.canBake && entry.path.startsWith(prefix));
}

function looseEntry(file, path = file.webkitRelativePath || file.name) {
  const normalized = libraryPath(path);
  if (!normalized) throw new Error(`Invalid file path: ${path}`);
  return {path: normalized, size: file.size, source: file, read: async (limit) => {
    if (file.size > limit) throw new Error(`Asset exceeds the read limit: ${normalized}`);
    return file;
  }};
}

async function entriesFromDrop(items, progress) {
  const queue = items.slice();
  const files = [];
  let inaccessible = 0;
  for (let index = 0; index < queue.length; index++) {
    const item = queue[index];
    if (item.isFile) files.push(item);
    else if (item.isDirectory) {
      const reader = item.createReader();
      while (true) {
        const children = await new Promise((resolve) => reader.readEntries(resolve, () => {
          inaccessible++;
          resolve([]);
        }));
        if (!children.length) break;
        queue.push(...children);
        if (queue.length > indexLimit) throw new Error('The folder exceeds the 150,000-entry scan limit.');
      }
    }
    if (index % 512 === 0) progress(files.length);
  }
  const collected = [];
  for (let index = 0; index < files.length; index += 128) {
    const batch = await Promise.allSettled(files.slice(index, index + 128).map((item) =>
      new Promise((resolve, reject) => item.file(resolve, reject))
        .then((file) => looseEntry(file, item.fullPath.replace(/^\//, '')))));
    for (const result of batch) {
      if (result.status === 'fulfilled') collected.push(result.value);
      else inaccessible++;
    }
    progress(collected.length);
  }
  return {entries: collected, inaccessible};
}

async function packageEntries(blob, name) {
  if (/\.wad$/i.test(name)) return doomWadLibrary(blob);
  if (/\.pak$/i.test(name)) return quakePakLibrary(blob);
  if (folderPackage.test(name)) {
    try {
      return await zipLibrary(blob);
    } catch (error) {
      if (/\.sh$/i.test(name) && error.message === 'No ZIP directory was found.') return null;
      throw error;
    }
  }
  return null;
}

async function loadLibraryInventory(input, progress) {
  if (input.length > indexLimit) throw new Error('The input exceeds the 150,000-entry scan limit.');
  const entries = [];
  let skipped = 0;
  let indexed = 0;
  const notices = [];
  const single = input.length === 1 && folderPackage.test(input[0].path);
  const queue = input.map((entry) => ({entry, depth: 0}));
  let nestedBudget = 64 * 1024 * 1024;
  for (let index = 0; index < queue.length; index++) {
    const {entry, depth} = queue[index];
    const canReadNested = entry.read && entry.size <= 24 * 1024 * 1024 && entry.size <= nestedBudget;
    const skipScript = /\.sh$/i.test(entry.path) && !single && entry.size < 1024 * 1024;
    if (!folderPackage.test(entry.path) || skipScript || indexed >= 32 || depth > 2 || (!entry.source && !canReadNested)) {
      entries.push(entry);
      continue;
    }
    const root = single && depth === 0;
    try {
      if (!entry.source) nestedBudget -= entry.size;
      const blob = entry.source || await entry.read(24 * 1024 * 1024);
      const opened = await packageEntries(blob, entry.path);
      if (!opened) {
        if (root && /\.sh$/i.test(entry.path)) throw new Error('No readable game ZIP was found in the shell installer.');
        entries.push(entry);
        continue;
      }
      if (entries.length + queue.length - index + opened.entries.length > indexLimit + 1) {
        throw new Error('The combined index is too large.');
      }
      if (!root) entries.push({...entry, indexed: true});
      for (const file of opened.entries) {
        const child = root ? file : {...file, path: `${entry.path}/${file.path}`};
        queue.push({entry: child, depth: depth + 1});
      }
      skipped += opened.skipped;
      indexed++;
      progress(entries.length);
    } catch (error) {
      if (root) throw error;
      entries.push({...entry, problem: error.message});
      notices.push(`${entry.path}: ${error.message}`);
    }
  }
  if (entries.length > indexLimit) throw new Error('The combined inventory exceeds the entry limit.');
  const byPath = new Map();
  for (const entry of entries) {
    const previous = byPath.get(entry.path);
    if (previous) {
      previous.problem = 'Duplicate path in the game library.';
      previous.canBake = false;
      skipped++;
      continue;
    }
    byPath.set(entry.path, setupEntry(entry));
  }
  return {entries: [...byPath.values()].sort((a, b) => a.path.localeCompare(b.path)), byPath, skipped, notices};
}

async function readLibraryJson(entry, limit, full = false) {
  if (/\.glb$/i.test(entry.path)) {
    const blob = entry.source || await entry.read(limit);
    const header = await archiveView(blob, 0, 20);
    if (header.getUint32(0, true) !== 0x46546c67 || header.getUint32(16, true) !== 0x4e4f534a) {
      throw new Error('Invalid GLB document.');
    }
    const length = header.getUint32(12, true);
    if (length > limit) throw new Error('GLB metadata is too large.');
    return JSON.parse(await blob.slice(20, 20 + length).text());
  }
  const blob = entry.source || await entry.read(limit);
  if (blob.size > limit && !full) throw new Error('Metadata file is too large.');
  return JSON.parse(await blob.text());
}

function mapMetadata(document) {
  if (document?.type === 'map' && Array.isArray(document.layers) && Array.isArray(document.tilesets)) {
    return {type: 'Tiled map', width: document.width, height: document.height,
      layers: document.layers.length, tilesets: document.tilesets.length};
  }
  if (Array.isArray(document?.levels) && document.defs && document.jsonVersion) {
    return {type: 'LDtk project', levels: document.levels.length, layers: document.defs.layers?.length};
  }
  if (Array.isArray(document?.variants) || document?.variants || document?.multipart) {
    return {type: 'Minecraft blockstate', variants: Object.keys(document.variants || {}).length};
  }
  return null;
}

function jsonCategory(document) {
  const map = mapMetadata(document);
  if (map && map.type !== 'Minecraft blockstate') return {category: 'Maps', data: map};
  if (map) return {data: map};
  if (document?.['minecraft:geometry']) return {category: 'Models', data: {type: 'Minecraft Bedrock geometry'}};
  if (document?.animations && !Array.isArray(document.animations)) {
    return {category: 'Animations', data: {type: 'Animation definition', clips: Object.keys(document.animations)}};
  }
  if (document?.elements || (typeof document?.parent === 'string' && document?.textures)) {
    return {category: 'Models', canBake: true, data: {type: 'Minecraft Java model'}};
  }
  return {};
}

async function enrichLibraryEntry(entry) {
  if (entry.problem) return [];
  const path = entry.path;
  if (/\.(glb|gltf)$/i.test(path)) {
    const document = await readLibraryJson(entry, libraryMetadataLimit);
    const clips = Array.isArray(document.animations) ? document.animations : [];
    entry.data = {type: 'glTF model', meshes: document.meshes?.length || 0, clips: clips.length};
    return clips.map((clip, index) => ({
      category: 'Animations', path, size: 0, clip: index,
      name: clip.name || `Clip ${index + 1}`, owner: entry, canBake: true,
      data: {type: 'Embedded glTF clip', channels: clip.channels?.length},
    }));
  }
  if (/\.(json|tmj|ldtk)$/i.test(path)) {
    const details = jsonCategory(await readLibraryJson(entry, libraryMetadataLimit));
    Object.assign(entry, details);
  } else if (/\.tmx$/i.test(path)) {
    const blob = entry.source || await entry.read(libraryMetadataLimit);
    const map = /<map\s+([^>]+)>/i.exec(await blob.slice(0, 8192).text());
    if (map) {
      const attributes = Object.fromEntries([...map[1].matchAll(/([\w-]+)="([^"]*)"/g)].map((match) => [match[1], match[2]]));
      entry.data = {type: 'Tiled map', width: attributes.width, height: attributes.height, orientation: attributes.orientation};
    }
  }
  return [];
}

function resourcePath(base, reference) {
  const raw = reference.replaceAll('\\', '/');
  if (/^(?:[a-z][\w+.-]*:|\/)/i.test(raw)) return null;
  const parts = base.split('/').slice(0, -1);
  for (const component of raw.split('/')) {
    if (!component || component === '.') continue;
    if (component === '..') {
      if (!parts.length) return null;
      parts.pop();
    } else parts.push(component);
  }
  return libraryPath(parts.join('/'));
}

function libraryResolver(library) {
  const basenames = new Map();
  for (const [path, entry] of library.byPath) {
    const name = path.split('/').at(-1).toLowerCase();
    if (!basenames.has(name)) basenames.set(name, entry);
    else basenames.set(name, null);
  }
  return {
    relative(entry, reference) {
      let decoded = reference;
      try { decoded = decodeURIComponent(reference); } catch { /* Keep literal filenames. */ }
      return library.byPath.get(resourcePath(entry.path, decoded)) ||
        basenames.get(decoded.replaceAll('\\', '/').split('/').at(-1).toLowerCase());
    },
    minecraft(entry, reference, folder, extension) {
      const separator = reference.indexOf(':');
      const namespace = separator !== -1 ? reference.slice(0, separator) : 'minecraft';
      const relative = separator !== -1 ? reference.slice(separator + 1) : reference;
      const root = entry.path.split(/(?:^|\/)assets\/[^/]+\//)[0];
      const path = [root, 'assets', namespace, folder, relative + extension].filter(Boolean).join('/');
      return library.byPath.get(path) || basenames.get((relative.split('/').at(-1) + extension).toLowerCase());
    },
  };
}

function materialTexture(value) {
  let path = value.trim();
  // Common MTL options precede the filename.
  while (path.startsWith('-')) {
    const match = /^-(\w+)\s+/.exec(path);
    if (!match) break;
    const option = match[1];
    path = path.slice(match[0].length);
    if (['s', 'o', 't'].includes(option)) path = path.replace(/^(?:[-+]?\d*\.?\d+(?:e[-+]?\d+)?\s+){1,3}/i, '');
    else if (option === 'mm') path = path.replace(/^\S+\s+\S+\s+/, '');
    else path = path.replace(/^\S+\s+/, '');
  }
  return path.replace(/^['"]|['"]$/g, '');
}

async function selectLibraryFiles(library, name, cached) {
  const start = library.byPath.get(name);
  if (!start?.canBake) throw new Error('Select a bakeable library asset.');
  const included = new Map();
  const resolver = library.resolver;
  const pending = [start];
  let size = 0;
  function add(entry) {
    if (entry && !included.has(entry.path)) pending.push(entry);
  }
  for (let index = 0; index < pending.length; index++) {
    const entry = pending[index];
    if (included.has(entry.path)) continue;
    size += entry.size;
    if (size > libraryBakeLimit || included.size >= 256) {
      throw new Error('The selected asset and its dependencies exceed the 30 MB / 256 file bake limit.');
    }
    const payload = cached?.get(entry.path) || await entry.read(libraryBakeLimit);
    included.set(entry.path, payload);
    if (/\.obj$/i.test(entry.path)) {
      for (const match of (await payload.text()).matchAll(/^\s*mtllib[ \t]+([^\r\n#]+)/gmi)) {
        const names = match[1].trim().replace(/^['"]|['"]$/g, '');
        const whole = resolver.relative(entry, names);
        if (whole) add(whole);
        else for (const name of names.split(/\s+/)) add(resolver.relative(entry, name));
      }
    } else if (/\.mtl$/i.test(entry.path)) {
      for (const match of (await payload.text()).matchAll(/^\s*map_kd[ \t]+([^\r\n#]+)/gmi)) {
        add(resolver.relative(entry, materialTexture(match[1])));
      }
    } else if (/\.(gltf|glb)$/i.test(entry.path)) {
      const document = await readLibraryJson({...entry, source: payload}, libraryBakeLimit, true);
      for (const info of [...(document.buffers || []), ...(document.images || [])]) {
        if (info.uri && !/^(data:|https?:)/i.test(info.uri)) add(resolver.relative(entry, info.uri));
      }
    } else if (/\.json$/i.test(entry.path)) {
      const document = JSON.parse(await payload.text());
      if (document.parent) add(resolver.minecraft(entry, document.parent, 'models', '.json'));
      const refs = [...Object.values(document.textures || {}), ...(document.elements || [])
        .flatMap((element) => Object.values(element.faces || {}).map((face) => face.texture))];
      for (const reference of refs) {
        if (typeof reference === 'string' && !reference.startsWith('#')) {
          add(resolver.minecraft(entry, reference, 'textures', '.png'));
        }
      }
    } else if (/\.dae$/i.test(entry.path)) {
      const xml = new DOMParser().parseFromString(await payload.text(), 'application/xml');
      for (const image of xml.getElementsByTagNameNS('*', 'image')) {
        const uri = image.getElementsByTagNameNS('*', 'init_from')[0]?.textContent.trim();
        if (uri) add(resolver.relative(entry, uri));
      }
    }
  }
  return included;
}
