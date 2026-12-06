const byId = (id) => document.getElementById(id);
const form = byId('bake-form');
const input = byId('files');
const drop = byId('drop');
const asset = byId('asset');
const bake = byId('bake');
const sprite = byId('sprite');
const frameList = byId('frames');
const status = byId('status');
const download = byId('download');
const exportAll = byId('export');
const modelExtension = /\.(vox|obj|glb|gltf|stl|ply|off|dae|fbx|blend|json)$/i;
const imageExtension = /\.(png|jpe?g|webp|bmp|tga)$/i;
const cropFields = [...byId('crop-box').querySelectorAll('input')];
const themePicker = byId('theme');
const themeKey = 'demakeit-studio-theme';

function applyTheme(value) {
  const theme = [...themePicker.options].some((option) => option.value === value) ? value : 'workshop';
  document.documentElement.dataset.theme = theme;
  themePicker.value = theme;
}

try {
  applyTheme(localStorage.getItem(themeKey));
} catch {
  applyTheme('workshop');
}
themePicker.addEventListener('change', () => {
  applyTheme(themePicker.value);
  try {
    localStorage.setItem(themeKey, themePicker.value);
  } catch {
    // Theme switching still works if browser storage is unavailable.
  }
  document.dispatchEvent(new Event('studio-theme-changed'));
});

let files = [];
let result;
let selectedFrame = 0;
let busy = false;

function showStatus(message, error = false) {
  status.textContent = message;
  status.classList.toggle('error', error);
}

function clearPreview() {
  result = undefined;
  byId('original').hidden = true;
  byId('canvas').classList.remove('comparison');
  frameList.replaceChildren();
  sprite.hidden = true;
  sprite.removeAttribute('src');
  byId('empty').hidden = false;
  byId('details').textContent = 'Select an asset and bake to preview it.';
  download.disabled = true;
  exportAll.disabled = true;
}

async function loadFiles(selection) {
  if (!selection.length || busy || libraryLoading) return;
  const picked = Array.from(selection);
  if (picked.some((file) => /^setup_.*\.exe$/i.test(file.name) || /\.bin$/i.test(file.name)) &&
      picked.every((file) => /\.(exe|bin)$/i.test(file.name))) {
    await importGog(picked);
    return;
  }
  if (picked.length === 1 && (folderPackage.test(picked[0].name) || categoryFor(picked[0].name) === 'Packages')) {
    await openGame([looseEntry(picked[0])], picked[0].name);
    return;
  }
  files = picked;
  resetLibraryWorkshop();
  const candidates = files.map((file) => file.name);
  const supported = candidates.filter((name) => modelExtension.test(name));
  supported.push(...candidates.filter((name) => imageExtension.test(name)));
  asset.replaceChildren(...supported.map((name) => new Option(name, name)));
  byId('asset-label').textContent = 'Asset';
  byId('asset-field').hidden = !supported.length;
  const note = byId('files-note');
  note.hidden = !supported.length;
  note.textContent = `${files.length} ${files.length === 1 ? 'file' : 'files'} selected`;
  bake.disabled = !supported.length;
  clearPreview();
  updateAssetControls();
  resetTools();
  updateClearSource();
  showStatus(supported.length ? '' : 'Choose a supported mesh, Minecraft model, or image.', !supported.length);
}

function updateAssetControls() {
  const isImage = imageExtension.test(asset.value) && !assemblyComposition();
  byId('minecraft-note').hidden = Boolean(workshopLibrary) || !/\.json$/i.test(asset.value);
  byId('png-options').hidden = !isImage;
  byId('direction-field').hidden = isImage;
  const showCrop = isImage && byId('crop').checked;
  byId('crop-box').hidden = !showCrop;
  for (const field of cropFields) field.disabled = !showCrop;
  for (const radio of form.querySelectorAll('input[name="style"]')) {
    const visible = radio.value === 'mono' || (isImage === (radio.value === 'original'));
    radio.closest('label').hidden = !visible;
    if (!visible && radio.checked) {
      form.querySelector(`input[value="${isImage ? 'original' : 'isometric'}"]`).checked = true;
    }
  }
}

byId('clear-source').addEventListener('click', () => {
  if (busy) return;
  files = [];
  resetLibraryWorkshop();
  input.value = '';
  asset.replaceChildren();
  byId('asset-field').hidden = true;
  byId('files-note').hidden = true;
  bake.disabled = true;
  clearPreview();
  updateAssetControls();
  resetTools();
  showStatus('Source cleared.');
});

function setZoom() {
  if (result) byId('canvas').style.setProperty('--sprite-width', `${result.size * Number(byId('zoom').value)}px`);
}

function viewFrame(index) {
  selectedFrame = index;
  const frame = result.frames[index];
  sprite.src = `data:image/png;base64,${frame.png}`;
  sprite.alt = frame.azimuth === null ? result.source : `${result.source} at ${frame.azimuth}°`;
  setZoom();
  const compare = index === 0 && Boolean(result.original);
  byId('original').hidden = !compare;
  byId('canvas').classList.toggle('comparison', compare);
  for (const [position, button] of Array.from(frameList.children).entries()) {
    button.setAttribute('aria-pressed', String(position === index));
  }
}

function showResult(response) {
  result = response;
  frameList.replaceChildren(...result.frames.map((frame, index) => {
    const button = document.createElement('button');
    button.type = 'button';
    const thumbnail = new Image();
    thumbnail.src = `data:image/png;base64,${frame.png}`;
    thumbnail.alt = '';
    const angle = frame.azimuth === null ? '' : `${frame.azimuth}°`;
    let label = angle || 'Sprite';
    if (frame.sample !== undefined) label += ` · ${frame.sample + 1}`;
    if (!angle && result.frames.length > 1) label = `Cell ${index + 1}`;
    button.append(thumbnail, label);
    button.addEventListener('click', () => viewFrame(index));
    return button;
  }));
  byId('empty').hidden = true;
  sprite.hidden = false;
  download.disabled = false;
  exportAll.disabled = false;
  byId('details').textContent = `${result.source} · ${result.size} × ${result.size} px`;
  viewFrame(0);
  const original = byId('original');
  if (result.original) original.src = 'data:image/png;base64,' + result.original;
  showStatus(`${result.frames.length} ${result.frames.length === 1 ? 'sprite' : 'sprites'} ready`);
}

async function assetData(name) {
  const data = new FormData();
  data.set('model', name);
  if (workshopLibrary) {
    for (const [path, payload] of await selectLibraryFiles(workshopLibrary, name)) {
      data.append('asset', payload, path);
    }
    return data;
  }
  const isImage = imageExtension.test(name);
  const isMinecraft = /\.json$/i.test(name);
  for (const file of files) {
    const companion = isMinecraft ? /\.(json|png)$/i.test(file.name) : !modelExtension.test(file.name);
    if (file.name === name || (!isImage && companion)) data.append('asset', file);
  }
  return data;
}

async function bakeSprites(event) {
  event.preventDefault();
  if (busy || !asset.value) return;
  await runBake();
}

function save(data, mime, name) {
  const bytes = Uint8Array.from(atob(data), (character) => character.charCodeAt(0));
  const url = URL.createObjectURL(new Blob([bytes], {type: mime}));
  const anchor = document.createElement('a');
  anchor.href = url;
  anchor.download = name;
  anchor.click();
  setTimeout(() => URL.revokeObjectURL(url), 1000);
}

function exportName() {
  return result.source.split('/').at(-1).replace(/\.[^.]+$/, '') + '-' + result.style;
}

drop.addEventListener('click', () => input.click());
input.addEventListener('change', () => {
  loadFiles(input.files);
  input.value = '';
});
window.addEventListener('dragover', (event) => {
  if (event.dataTransfer.types.includes('Files')) event.preventDefault();
});
window.addEventListener('drop', (event) => {
  if (event.dataTransfer.types.includes('Files')) event.preventDefault();
});
drop.addEventListener('dragover', (event) => {
  event.preventDefault();
  if (!busy) drop.classList.add('dragging');
});
drop.addEventListener('dragleave', (event) => {
  if (!drop.contains(event.relatedTarget)) drop.classList.remove('dragging');
});
drop.addEventListener('drop', (event) => {
  event.preventDefault();
  drop.classList.remove('dragging');
  if (busy || libraryLoading) return;
  const items = [...event.dataTransfer.items].map((item) => item.webkitGetAsEntry?.()).filter(Boolean);
  if (items.some((entry) => entry.isDirectory)) {
    const title = items.find((entry) => entry.isDirectory).name;
    openGame([], title, entriesFromDrop(items, (count) => libraryHeadline(`Reading ${count.toLocaleString()} files…`)));
  } else {
    loadFiles(event.dataTransfer.files);
  }
});
byId('sample').addEventListener('click', async () => {
  try {
    const response = await fetch('/sample.obj');
    if (!response.ok) throw new Error('Could not load the sample.');
    await loadFiles([new File([await response.blob()], 'cube.obj')]);
    if (!busy && asset.value === 'cube.obj') form.requestSubmit();
  } catch (error) {
    showStatus(error.message, true);
  }
});
form.addEventListener('submit', bakeSprites);
asset.addEventListener('change', () => { updateAssetControls(); clearInspection(); });
byId('crop').addEventListener('change', updateAssetControls);
form.addEventListener('change', (event) => {
  if (event.target !== input && result) showStatus('Settings changed. Bake to update the preview.');
});
byId('zoom').addEventListener('change', setZoom);
download.addEventListener('click', () => {
  const frame = result.frames[selectedFrame];
  save(frame.png, 'image/png', `${exportName()}-${frame.file}`);
});
exportAll.addEventListener('click', () => save(result.zip, 'application/zip', `${exportName()}.zip`));
