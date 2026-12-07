const sceneModels = byId('scene-models');
const sceneTextures = byId('scene-textures');
const sceneTarget = byId('scene-target');
const sceneTexture = byId('scene-texture');
const sceneOffsets = ['x', 'y', 'z'].map((axis) => byId('scene-' + axis));
const sceneChecks = new Set();
const scenePositions = new Map();
const sceneMaterials = new Map();
const sceneSuggestions = new Map();
const sceneDuplicates = new Map();
const sceneDuplicateNumbers = new Map();
let assemblyRevision = 0;
let folderAnalysisRevision = 0;

function updateClearSource() {
  byId('clear-source').disabled = !files.length && !libraryBoard.length;
}

function resetAssembly() {
  sceneChecks.clear();
  scenePositions.clear();
  sceneMaterials.clear();
  sceneSuggestions.clear();
  sceneDuplicates.clear();
  sceneDuplicateNumbers.clear();
  assemblyRevision++;
  folderAnalysisRevision++;
  byId('scene-analysis').hidden = true;
  byId('scene-assets').hidden = true;
  byId('scene-placement').hidden = true;
  updateClearSource();
}

function setAssemblySource() {
  const names = [...sceneChecks];
  const current = sceneTarget.value;
  const models = names.filter((name) => !imageExtension.test(name));
  sceneTarget.replaceChildren(...models.slice(0, 64).map((name) => new Option(name.split('/').at(-1), name)));
  if (models.includes(current)) sceneTarget.value = current;
  asset.value = sceneTarget.value || names[0] || '';
  byId('scene-placement').hidden = !models.length;
  bake.disabled = !asset.value;
  byId('inspect').disabled = !asset.value;
  byId('scene-batch').disabled = !asset.value;
  updateAssetControls();
  updatePlacement();
}

function updatePlacement() {
  const path = sceneTarget.value;
  const offset = scenePositions.get(path) || [0, 0, 0];
  sceneOffsets.forEach((field, index) => { field.value = offset[index]; });
  const textures = [...sceneChecks].filter((name) => imageExtension.test(name));
  sceneTexture.replaceChildren(new Option('Use embedded materials', ''),
    ...textures.slice(0, 64).map((name) => new Option(name.split('/').at(-1), name)));
  sceneTexture.value = textures.includes(sceneMaterials.get(path)) ? sceneMaterials.get(path) : '';
  byId('scene-apply-offset').hidden = !sceneSuggestions.has(path);
  byId('scene-remove-copy').hidden = !sceneDuplicates.has(path);
}

function syncAssembly(entries, selectTextures) {
  for (const entry of entries) {
    if (entry.duplicateOf) {
      sceneDuplicates.set(entry.path, entry.duplicateOf);
      const offset = scenePositions.get(entry.copyPlacementFrom);
      if (offset) scenePositions.set(entry.path, [...offset]);
      const texture = sceneMaterials.get(entry.copyPlacementFrom);
      if (texture) sceneMaterials.set(entry.path, texture);
    }
    if (selectTextures || !imageExtension.test(entry.path)) sceneChecks.add(entry.path);
  }
  const models = document.createDocumentFragment();
  const textures = document.createDocumentFragment();
  for (const path of libraryBoard) {
    const image = imageExtension.test(path);
    const label = document.createElement('label');
    const input = document.createElement('input');
    input.type = 'checkbox';
    input.checked = sceneChecks.has(path);
    const name = document.createElement('span');
    name.textContent = path.split('/').at(-1);
    label.title = path;
    label.append(input, name);
    input.addEventListener('change', () => {
      if (input.checked) sceneChecks.add(path);
      else sceneChecks.delete(path);
      assemblyRevision++;
      setAssemblySource();
      queueScenePreview();
    });
    (image ? textures : models).append(label);
  }
  for (const [list, group, label] of [[sceneModels, models, 'No models'], [sceneTextures, textures, 'No textures']]) {
    if (!group.childElementCount) {
      const empty = document.createElement('p');
      empty.className = 'hint';
      empty.textContent = label;
      group.append(empty);
    }
    list.replaceChildren(group);
  }
  byId('scene-assets').hidden = false;
  byId('asset-field').hidden = true;
  byId('batch-picker').hidden = true;
  assemblyRevision++;
  setAssemblySource();
  updateClearSource();
  queueScenePreview();
}

function assemblyComposition(force = false) {
  if (!workshopLibrary || !sceneChecks.size) return null;
  const paths = [...sceneChecks];
  const assigned = new Set(paths.map((path) => sceneMaterials.get(path)).filter((path) => sceneChecks.has(path)));
  const parts = paths.filter((path) => !assigned.has(path)).map((path, index) => ({
    path, offset: scenePositions.get(path) || (imageExtension.test(path) ? [0, 0, index * .001] : [0, 0, 0]),
    ...(assigned.has(sceneMaterials.get(path)) ? {texture: sceneMaterials.get(path)} : {}),
  }));
  return force || paths.length > 1 || parts.some((part) => part.texture || part.offset.some(Boolean)) ? parts : null;
}

async function assemblyData(composition) {
  if (composition.length > 64) throw new Error('Select up to 64 assets for one scene.');
  const data = new FormData();
  data.set('model', 'sprite-scene.glb');
  const included = new Map();
  let total = 0;
  for (const part of composition) {
    for (const path of [part.path, part.texture].filter(Boolean)) {
      if (included.has(path)) continue;
      for (const [name, blob] of await workshopAssetFiles(path, included)) {
        if (included.has(name)) continue;
        total += blob.size;
        if (total > libraryBakeLimit || included.size >= 256) throw new Error('Scene files exceed the 30 MB / 256 file limit.');
        included.set(name, blob);
        data.append('asset', blob, name);
      }
    }
  }
  return data;
}

async function workshopAssetFiles(path, cached) {
  const origin = sceneDuplicates.get(path);
  const dependencies = await selectLibraryFiles(workshopLibrary, origin || path, cached);
  if (origin) {
    dependencies.set(path, dependencies.get(origin));
    dependencies.delete(origin);
  }
  return dependencies;
}

function updateSceneOffset(offset) {
  if (!sceneTarget.value) return;
  scenePositions.set(sceneTarget.value, offset);
  updateAssetControls();
  drawSource();
  showStatus('Model offset updated. Bake to apply it to the sprites.');
}

function explicitFolderHints(document, entry, models) {
  if (!document || typeof document !== 'object') return [];
  const hints = [];
  const records = [document, ...['parts', 'models', 'objects', 'nodes'].flatMap((key) => {
    const values = document[key];
    return Array.isArray(values) ? values : values && typeof values === 'object'
      ? Object.entries(values).map(([path, value]) => ({path, ...value})) : [];
  })];
  for (const record of records.slice(0, 512)) {
    if (!record || typeof record !== 'object') continue;
    const source = [record.file, record.path, record.model, record.asset].find((value) => typeof value === 'string');
    const offset = record.offset ?? record.translation ?? record.position;
    if (!source || !Array.isArray(offset) || offset.length !== 3 ||
        !offset.every((value) => typeof value === 'number' && Number.isFinite(value) && Math.abs(value) <= 100000)) continue;
    const exact = models.find((path) => path === resourcePath(entry.path, source) || path === source);
    const matches = models.filter((path) => path.split('/').at(-1) === source);
    const asset = exact || (matches.length === 1 ? matches[0] : null);
    if (asset) hints.push({asset, offset});
  }
  return hints;
}

async function analyzeAssemblyFolder(library, folder) {
  const revision = ++folderAnalysisRevision;
  const panel = byId('scene-analysis');
  const output = byId('scene-analysis-text');
  panel.hidden = false;
  output.textContent = 'Checking companion files for placement, materials, and motion…';
  const prefix = folder ? folder + '/' : '';
  const contents = library.entries.filter((entry) => entry.path.startsWith(prefix));
  const models = contents.filter((entry) => entry.canBake && !imageExtension.test(entry.path)).map((entry) => entry.path);
  const companions = contents.filter((entry) => !entry.canBake);
  const lines = [];
  let budget = 2 * 1024 * 1024;
  let inspected = 0;
  for (const entry of companions) {
    if (revision !== folderAnalysisRevision) return;
    const name = entry.path.split('/').at(-1);
    if (entry.data?.assembly) {
      for (const note of entry.data.assembly) lines.push(`${name}: ${note}`);
    }
    if (!entry.read || !/\.(json|mtl|txt|xml|ini|cfg|csv|vmt|anim|gltf)$/i.test(entry.path)
        || entry.size > Math.min(budget, 256 * 1024) || inspected >= 128) {
      if (entry.category === 'Animations') lines.push(`${name}: motion file found; format not decoded.`);
      continue;
    }
    budget -= entry.size;
    inspected++;
    try {
      const text = await (await entry.read(256 * 1024)).text();
      if (revision !== folderAnalysisRevision) return;
      if (/\.json$/i.test(entry.path)) {
        const document = JSON.parse(text);
        for (const {asset, offset} of explicitFolderHints(document, entry, models)) {
          sceneSuggestions.set(asset, offset);
          lines.push(`${name}: ${asset.split('/').at(-1)} → ${offset.join(', ')}`);
        }
      }
      if (/^\s*(?:newmtl|map_kd)\s+/im.test(text)) lines.push(`${name}: material and texture references.`);
      if (/\b(?:hinge|joint|skeleton|animation|keyframes|bone)\b/i.test(text)) {
        lines.push(`${name}: motion or hierarchy data found; playback was not inferred.`);
      }
    } catch {
      lines.push(`${name}: companion metadata could not be read.`);
    }
  }
  if (revision !== folderAnalysisRevision) return;
  const summary = `${companions.length} companion files found · ${inspected} text files checked.`;
  output.textContent = [summary, ...lines.slice(0, 100),
    ...(lines.length > 100 ? [`${lines.length - 100} additional findings.`] : []),
    ...(lines.length ? [] : ['No recognized placement or motion data.'])].join('\n');
  panel.open = Boolean(lines.length);
  updatePlacement();
}

sceneTarget.addEventListener('change', () => {
  asset.value = sceneTarget.value;
  updatePlacement();
  drawSource();
});
sceneTexture.addEventListener('change', () => {
  if (sceneTarget.value) sceneMaterials.set(sceneTarget.value, sceneTexture.value);
  updateAssetControls();
  queueScenePreview();
});
for (const field of sceneOffsets) {
  field.addEventListener('input', () => {
    if (sceneOffsets.every((input) => input.validity.valid)) {
      updateSceneOffset(sceneOffsets.map((input) => Number(input.value)));
    }
  });
}
byId('scene-reset-offset').addEventListener('click', () => {
  updateSceneOffset([0, 0, 0]);
  updatePlacement();
});
byId('scene-duplicate').addEventListener('click', () => duplicateWorkshopModel(sceneTarget.value));
byId('scene-remove-copy').addEventListener('click', () => {
  const path = sceneTarget.value;
  if (busy || !sceneDuplicates.delete(path)) return;
  libraryBoard = libraryBoard.filter((name) => name !== path);
  asset.selectedOptions[0]?.remove();
  sceneChecks.delete(path);
  scenePositions.delete(path);
  sceneMaterials.delete(path);
  clearPreview();
  resetTools();
  syncAssembly([], false);
  byId('files-note').hidden = !libraryBoard.length;
  byId('scene-assets').hidden = !libraryBoard.length;
  showStatus(`Removed ${path.split('/').at(-1)} from the workshop.`);
});
byId('scene-apply-offset').addEventListener('click', () => {
  const suggestion = sceneSuggestions.get(sceneTarget.value);
  if (suggestion) {
    updateSceneOffset(suggestion);
    updatePlacement();
  }
});
