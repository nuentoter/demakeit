const libraryPanel = byId('game-library');
const folderPicker = byId('game-folder');
const libraryKinds = byId('library-kind');
const librarySearch = byId('library-search');
const libraryStatus = byId('library-status');
const libraryList = byId('library-list');
const libraryUse = byId('library-use');
const libraryDuplicate = byId('library-duplicate');
const libraryTree = byId('library-tree');
const libraryBreadcrumbs = byId('library-breadcrumbs');
const libraryListSpace = byId('library-list-space');
const libraryListWindow = byId('library-list-window');
const librarySort = byId('library-sort');
const libraryAddFolder = byId('library-add-folder');
const libraryRowHeight = 48;
const libraryCollator = new Intl.Collator(undefined, {numeric: true, sensitivity: 'base'});

let libraryFolders = new Map();
let libraryFolder = null;
let libraryExpanded = new Set(['']);
let libraryVisible = [];
let libraryActiveIndex = 0;
let libraryWindowStart = -1;
let libraryWindowEnd = -1;
let libraryScrollFrame;

let gameLibrary;
let librarySource;
let librarySelected;
let libraryLoading = false;
let workshopLibrary;
let libraryBoard = [];
let manifestScan;
let detailSequence = 0;

function libraryRows() {
  return [...gameLibrary.entries, ...gameLibrary.clips];
}

function libraryHeadline(detail = '') {
  if (!gameLibrary) {
    libraryStatus.textContent = detail;
    return;
  }
  const recognized = libraryRows().filter((entry) => entry.category !== 'Other').length;
  const skipped = gameLibrary.skipped ? ` · ${gameLibrary.skipped} paths skipped` : '';
  libraryStatus.textContent = `${librarySource} · ${gameLibrary.entries.length.toLocaleString()} files · ${recognized.toLocaleString()} recognized${skipped}${detail ? ' · ' + detail : ''}`;
}

function renderLibraryFilters() {
  const active = libraryKinds.value || 'Recognized';
  const counts = new Map();
  for (const row of libraryRows()) counts.set(row.category, (counts.get(row.category) || 0) + 1);
  const recognized = libraryRows().length - (counts.get('Other') || 0);
  libraryKinds.replaceChildren(new Option(`Recognized (${recognized.toLocaleString()})`, 'Recognized'),
    new Option(`All types (${libraryRows().length.toLocaleString()})`, 'All'),
    ...[...Object.keys(libraryFormats), 'Other'].filter((kind) => counts.has(kind)).map((kind) =>
      new Option(`${kind} (${counts.get(kind).toLocaleString()})`, kind)));
  libraryKinds.value = [...libraryKinds.options].some((option) => option.value === active) ? active : 'Recognized';
}

function entryName(entry) {
  return entry.name || entry.path.split('/').at(-1);
}

function parentFolder(path) {
  return path.slice(0, Math.max(0, path.lastIndexOf('/')));
}

function buildLibraryFolders(entries) {
  const folders = new Map([['', []]]);
  for (const entry of entries) {
    for (let path = parentFolder(entry.path); !folders.has(path);) {
      folders.set(path, []);
      path = parentFolder(path);
    }
  }
  for (const path of folders.keys()) {
    if (path) folders.get(parentFolder(path)).push(path);
  }
  for (const children of folders.values()) children.sort(libraryCollator.compare);
  return folders;
}

function folderSymbol() {
  const icon = document.createElement('span');
  icon.className = 'folder-symbol';
  icon.setAttribute('aria-hidden', 'true');
  return icon;
}

function openLibraryFolder(path) {
  libraryFolder = path;
  if (path !== null) {
    for (let folder = path; folder; folder = parentFolder(folder)) libraryExpanded.add(folder);
    libraryExpanded.add('');
  }
  librarySelected = undefined;
  detailSequence++;
  showLibraryDetail(null);
  renderLibraryTree();
  renderLibrary();
}

function renderLibraryTree(focused) {
  function selectFolder(path, label) {
    const button = document.createElement('button');
    button.type = 'button';
    button.className = 'tree-label';
    if (path === libraryFolder) button.setAttribute('aria-current', 'true');
    const title = document.createElement('span');
    title.textContent = label;
    title.title = label;
    button.append(folderSymbol(), title);
    button.addEventListener('click', () => {
      openLibraryFolder(path);
      const selected = libraryTree.querySelector('[aria-current="true"]');
      selected?.focus({preventScroll: true});
    });
    return button;
  }
  const tree = document.createElement('ul');
  tree.className = 'tree-branch';
  const all = document.createElement('li');
  all.className = 'tree-folder';
  const spacer = document.createElement('span');
  spacer.className = 'tree-spacer';
  all.append(spacer, selectFolder(null, 'All assets'));

  function directory(path) {
    const item = document.createElement('li');
    const row = document.createElement('div');
    row.className = 'tree-folder';
    const label = path.split('/').at(-1) || 'Root folder';
    const children = libraryFolders.get(path);
    const expanded = libraryExpanded.has(path);
    const prefix = document.createElement(children.length ? 'button' : 'span');
    if (children.length) {
      prefix.className = 'tree-toggle';
      prefix.type = 'button';
      prefix.textContent = expanded ? '▾' : '▸';
      prefix.setAttribute('aria-label', `${expanded ? 'Collapse' : 'Expand'} ${label}`);
      prefix.setAttribute('aria-expanded', String(expanded));
      prefix.addEventListener('click', () => {
        if (expanded) libraryExpanded.delete(path);
        else libraryExpanded.add(path);
        renderLibraryTree(path);
      });
    } else prefix.className = 'tree-spacer';
    row.append(prefix, selectFolder(path, label));
    item.append(row);
    if (expanded && children.length) {
      const branch = document.createElement('ul');
      branch.className = 'tree-branch';
      for (const child of children) branch.append(directory(child));
      item.append(branch);
    }
    if (focused === path) item.dataset.focusFolder = 'true';
    return item;
  }

  tree.append(all, directory(''));
  const scroll = libraryTree.scrollTop;
  libraryTree.replaceChildren(tree);
  libraryTree.scrollTop = scroll;
  if (focused !== undefined) {
    libraryTree.querySelector('[data-focus-folder] > .tree-folder > button')?.focus({preventScroll: true});
  }
}

function renderLibraryBreadcrumbs() {
  libraryAddFolder.hidden = libraryFolder === null;
  const crumbs = [['All assets', null]];
  if (libraryFolder !== null) {
    crumbs.push(['Root', '']);
    let path = '';
    for (const segment of libraryFolder.split('/').filter(Boolean)) {
      path = path ? `${path}/${segment}` : segment;
      crumbs.push([segment, path]);
    }
  }
  libraryBreadcrumbs.replaceChildren(...crumbs.flatMap(([label, path], index) => {
    const button = document.createElement('button');
    button.type = 'button';
    button.className = 'library-crumb';
    button.textContent = label;
    if (index === crumbs.length - 1) button.setAttribute('aria-current', 'location');
    button.addEventListener('click', () => {
      openLibraryFolder(path);
      libraryBreadcrumbs.querySelector('[aria-current]')?.focus({preventScroll: true});
    });
    if (!index) return [button];
    const divider = document.createElement('span');
    divider.textContent = '/';
    divider.setAttribute('aria-hidden', 'true');
    return [divider, button];
  }));
}

function renderLibrary({keepScroll = false} = {}) {
  const query = librarySearch.value.trim().toLowerCase();
  const category = libraryKinds.value;
  const inFolder = libraryFolder !== null;
  const searching = query || !['Recognized', 'All'].includes(category);
  const filtered = libraryRows().filter((entry) => {
    if (inFolder) {
      const parent = parentFolder(entry.path);
      if (!searching && parent !== libraryFolder) return false;
      if (searching && libraryFolder && parent !== libraryFolder && !parent.startsWith(libraryFolder + '/')) return false;
    }
    const included = category === 'All' || (category === 'Recognized' ? entry.category !== 'Other' : entry.category === category);
    return included && `${entry.path} ${entry.name || ''}`.toLowerCase().includes(query);
  });
  filtered.sort((a, b) => {
    const name = libraryCollator.compare(entryName(a), entryName(b));
    if (librarySort.value === 'size') return b.size - a.size || name;
    if (librarySort.value === 'type') return libraryCollator.compare(a.category, b.category) || name;
    return librarySort.value === 'name-desc' ? -name : name;
  });
  let folders = [];
  if (inFolder && !searching) {
    folders = libraryFolders.get(libraryFolder).map((folder) => ({folder}));
    if (librarySort.value === 'name-desc') folders.reverse();
  }
  libraryVisible = [...folders, ...filtered];
  byId('library-count').textContent = [
    folders.length ? `${folders.length.toLocaleString()} ${folders.length === 1 ? 'folder' : 'folders'}` : '',
    `${filtered.length.toLocaleString()} ${filtered.length === 1 ? 'asset' : 'assets'}`,
  ].filter(Boolean).join(' · ');
  renderLibraryBreadcrumbs();
  libraryListSpace.style.height = `${libraryVisible.length ? libraryVisible.length * libraryRowHeight : libraryRowHeight}px`;
  libraryList.style.setProperty('--library-row-height', `${libraryRowHeight}px`);
  if (!keepScroll) {
    libraryActiveIndex = 0;
    libraryList.scrollTop = 0;
  }
  libraryWindowStart = -1;
  renderLibraryWindow();
}

function libraryRow(entry, index) {
  const row = document.createElement('button');
  row.type = 'button';
  row.className = 'library-line';
  row.dataset.index = index;
  row.tabIndex = index === libraryActiveIndex ? 0 : -1;
  const name = document.createElement('strong');
  const kind = document.createElement('small');
  if (entry.folder !== undefined) {
    name.className = 'library-folder-name';
    name.append(folderSymbol(), entry.folder.split('/').at(-1));
    kind.textContent = 'Folder';
  } else {
    row.setAttribute('aria-pressed', String(entry === librarySelected));
    name.textContent = entryName(entry);
    kind.textContent = entry.canBake ? `${entry.category} · Bakeable` : entry.category;
  }
  const path = document.createElement('small');
  path.className = 'library-path';
  path.textContent = entry.folder ?? entry.path;
  row.title = path.textContent;
  row.append(name, kind, path);
  row.addEventListener('click', async () => {
    libraryActiveIndex = index;
    if (entry.folder !== undefined) {
      openLibraryFolder(entry.folder);
      libraryList.focus({preventScroll: true});
    } else {
      for (const item of libraryListWindow.querySelectorAll('button')) {
        if (item.hasAttribute('aria-pressed')) item.setAttribute('aria-pressed', String(item === row));
        item.tabIndex = item === row ? 0 : -1;
      }
      await chooseLibraryRow(entry);
    }
  });
  return row;
}

function renderLibraryWindow() {
  const firstVisible = Math.floor(libraryList.scrollTop / libraryRowHeight);
  const start = Math.max(0, firstVisible - 5);
  const end = Math.min(libraryVisible.length, firstVisible + Math.ceil(libraryList.clientHeight / libraryRowHeight) + 6);
  if (start === libraryWindowStart && end === libraryWindowEnd) return;
  const focused = libraryListWindow.contains(document.activeElement);
  const focusedIndex = Number(document.activeElement?.dataset.index);
  libraryWindowStart = start;
  libraryWindowEnd = end;
  libraryListWindow.style.transform = `translateY(${start * libraryRowHeight}px)`;
  if (!libraryVisible.length) {
    const empty = document.createElement('p');
    empty.className = 'library-empty';
    empty.textContent = 'No matching assets in this view.';
    libraryListWindow.replaceChildren(empty);
    return;
  }
  if (libraryActiveIndex < start || libraryActiveIndex >= end) libraryActiveIndex = firstVisible;
  libraryListWindow.replaceChildren(...libraryVisible.slice(start, end).map((entry, index) =>
    libraryRow(entry, start + index)));
  if (focused) {
    const same = libraryListWindow.querySelector(`[data-index="${focusedIndex}"]`);
    (same || libraryList).focus({preventScroll: true});
  }
}

libraryList.addEventListener('scroll', () => {
  if (libraryScrollFrame !== undefined) return;
  libraryScrollFrame = requestAnimationFrame(() => {
    libraryScrollFrame = undefined;
    if (gameLibrary) renderLibraryWindow();
  });
});
new ResizeObserver(() => {
  if (gameLibrary) renderLibraryWindow();
}).observe(libraryList);
libraryList.addEventListener('keydown', (event) => {
  if (!libraryVisible.length || event.altKey || event.ctrlKey || event.metaKey) return;
  const current = event.target === libraryList ? libraryActiveIndex : Number(event.target.dataset.index);
  if (!Number.isFinite(current)) return;
  const viewport = Math.max(1, Math.floor(libraryList.clientHeight / libraryRowHeight));
  const jump = {ArrowDown: current + 1, ArrowUp: current - 1, Home: 0, End: libraryVisible.length - 1,
    PageDown: current + viewport, PageUp: current - viewport};
  if (!(event.key in jump)) {
    if (event.target === libraryList && event.key === 'Enter') {
      libraryListWindow.querySelector(`[data-index="${current}"]`)?.click();
    }
    return;
  }
  event.preventDefault();
  libraryActiveIndex = Math.max(0, Math.min(libraryVisible.length - 1, jump[event.key]));
  const top = libraryActiveIndex * libraryRowHeight;
  const bottom = top + libraryRowHeight;
  if (top < libraryList.scrollTop) libraryList.scrollTop = top;
  else if (bottom > libraryList.scrollTop + libraryList.clientHeight) {
    libraryList.scrollTop = bottom - libraryList.clientHeight;
  }
  renderLibraryWindow();
  const row = libraryListWindow.querySelector(`[data-index="${libraryActiveIndex}"]`);
  for (const item of libraryListWindow.querySelectorAll('button')) item.tabIndex = item === row ? 0 : -1;
  row?.focus({preventScroll: true});
});

function sizeLabel(size) {
  if (size >= 1024 * 1024) return `${(size / (1024 * 1024)).toFixed(1)} MB`;
  if (size >= 1024) return `${(size / 1024).toFixed(1)} KB`;
  return `${size} bytes`;
}

function showLibraryDetail(entry) {
  byId('library-name').textContent = entry ? entryName(entry) : 'Select an asset';
  byId('library-description').textContent = entry?.problem ||
    (entry?.indexed ? 'Contents indexed into this library.' :
      entry?.canBake ? 'Available in the sprite workshop.' :
      entry ? 'Listed in the inventory. No baker is available for this format.' : '');
  libraryUse.disabled = !entry?.canBake;
  libraryDuplicate.hidden = !entry?.canBake || Boolean(entry.owner) || !modelExtension.test(entry.path);
  const downloadAsset = byId('library-download');
  downloadAsset.hidden = !entry?.generated;
  const extension = entry?.path.split('.').at(-1).toUpperCase();
  downloadAsset.textContent = extension ? 'Download ' + extension : 'Download asset';
  const values = entry ? {Path: entry.path, Category: entry.category,
    ...(entry.owner || entry.generated ? {} : {Size: sizeLabel(entry.size)}), ...entry.data} : {};
  byId('library-metadata').replaceChildren(...Object.entries(values)
    .filter(([, value]) => value !== undefined).flatMap(([key, value]) => {
      const label = document.createElement('dt');
      label.textContent = key[0].toUpperCase() + key.slice(1);
      const info = document.createElement('dd');
      info.textContent = Array.isArray(value) ? value.join(', ') : value;
      return [label, info];
    }));
}

async function chooseLibraryRow(entry) {
  librarySelected = entry;
  const id = ++detailSequence;
  showLibraryDetail(entry);
  if (!entry.owner && !entry.data && /\.(json|tmx|tmj|ldtk|glb|gltf)$/i.test(entry.path)) {
    try {
      const clips = await enrichLibraryEntry(entry);
      if (id !== detailSequence) return;
      addLibraryClips(clips);
      showLibraryDetail(entry);
    } catch {
      // A metadata failure does not remove the file from the inventory.
    }
  }
}

function addLibraryClips(clips) {
  for (const clip of clips) {
    const key = `${clip.path}\0${clip.clip}`;
    if (!gameLibrary.clipKeys.has(key)) {
      gameLibrary.clipKeys.add(key);
      gameLibrary.clips.push(clip);
    }
  }
}

async function scanLibraryMetadata(library, token) {
  let budget = 96 * 1024 * 1024;
  let inspected = 0;
  const candidates = library.entries.filter((entry) => /\.(glb|gltf|tmx|tmj|ldtk)$/i.test(entry.path) ||
    (/\.json$/i.test(entry.path) && entry.size <= 512 * 1024));
  const unread = candidates.filter((entry) => !entry.generated);
  unread.sort((a, b) => Number(/\.json$/i.test(a.path)) - Number(/\.json$/i.test(b.path)));
  for (let index = 0; index < unread.length && inspected < 3000 && budget > 0; index += 8) {
    if (token !== manifestScan) return;
    const group = unread.slice(index, index + 8).filter((entry) => {
      const estimate = entry.source && /\.glb$/i.test(entry.path) ? libraryMetadataLimit : entry.size;
      if (estimate > budget || (!entry.source && estimate > libraryMetadataLimit)) return false;
      budget -= estimate;
      inspected++;
      return true;
    });
    const results = await Promise.allSettled(group.map(enrichLibraryEntry));
    if (token !== manifestScan) return;
    for (const result of results) if (result.status === 'fulfilled') addLibraryClips(result.value);
    // Yield to input and scrolling even on cached local files.
    if (index % 128 === 0) {
      renderLibraryFilters();
      libraryHeadline('Reading model and map metadata…');
      await new Promise((resolve) => setTimeout(resolve, 0));
    }
  }
  if (token !== manifestScan) return;
  renderLibraryFilters();
  renderLibrary({keepScroll: true});
  if (librarySelected) showLibraryDetail(librarySelected);
  const limited = inspected < unread.length && (budget <= 0 || inspected >= 3000);
  libraryHeadline(limited ? 'Metadata scan capped. Select any asset to inspect it.' :
    library.notices.length ? `${library.notices.length} packages could not be opened` : '');
}

async function openGame(input, title, progressPromise) {
  if (busy || libraryLoading) return;
  libraryLoading = true;
  libraryPanel.hidden = false;
  libraryPanel.scrollIntoView({block: 'start'});
  gameLibrary = undefined;
  manifestScan = {};
  const token = manifestScan;
  librarySelected = undefined;
  detailSequence++;
  byId('library-export').disabled = true;
  libraryTree.replaceChildren();
  libraryBreadcrumbs.replaceChildren();
  libraryAddFolder.hidden = true;
  libraryListWindow.replaceChildren();
  libraryListSpace.style.height = '0';
  libraryVisible = [];
  libraryFolder = null;
  libraryExpanded = new Set(['']);
  byId('library-count').textContent = '';
  libraryKinds.replaceChildren(new Option('Recognized', 'Recognized'));
  librarySearch.value = '';
  showLibraryDetail(null);
  libraryHeadline('Reading game files…');
  try {
    const {entries, inaccessible} = progressPromise ? await progressPromise : {entries: input, inaccessible: 0};
    const scanned = await loadLibraryInventory(entries, (count) => libraryHeadline(`Indexing ${count.toLocaleString()} files…`));
    scanned.skipped += inaccessible;
    scanned.clips = [];
    scanned.clipKeys = new Set();
    scanned.resolver = libraryResolver(scanned);
    gameLibrary = scanned;
    librarySource = title;
    libraryFolders = buildLibraryFolders(scanned.entries);
    renderLibraryTree();
    renderLibraryFilters();
    renderLibrary();
    libraryHeadline('Reading model and map metadata…');
    byId('library-export').disabled = false;
    if (entries.length === 1 && folderPackage.test(entries[0].path)) {
      const best = scanned.entries.find((entry) => entry.canBake && /\.(obj|gltf|glb|vox|ply|stl|off)$/i.test(entry.path))
        || scanned.entries.find((entry) => entry.canBake);
      if (best) addToWorkshop(best, false);
    }
    scanLibraryMetadata(scanned, token);
  } catch (error) {
    libraryHeadline(error.message);
  } finally {
    libraryLoading = false;
  }
}

function queueWorkshopAssets(entries, selectTextures = true, library = gameLibrary) {
  if (workshopLibrary !== library) {
    workshopLibrary = library;
    libraryBoard = [];
    resetAssembly();
  }
  const existing = new Set(libraryBoard);
  for (const entry of entries) {
    if (!existing.has(entry.path)) {
      libraryBoard.push(entry.path);
      existing.add(entry.path);
    }
  }
  files = [];
  const options = document.createDocumentFragment();
  for (const path of libraryBoard) options.append(new Option(path, path));
  asset.replaceChildren(options);
  asset.value = entries[0].path;
  byId('files-note').hidden = false;
  if (library === gameLibrary) byId('files-note').textContent = librarySource;
  bake.disabled = false;
  clearPreview();
  resetTools();
  syncAssembly(entries, selectTextures);
}

function addToWorkshop(entry, jump = true) {
  if (busy) return;
  const source = entry.owner || entry;
  queueWorkshopAssets([source]);
  showStatus('Library asset ready to bake.');
  if (!jump) return;
  form.scrollIntoView({block: 'start'});
  if (entry.owner && sceneChecks.size === 1) {
    inspectSelected().then(() => {
      if (asset.value === source.path) {
        byId('clip').value = entry.clip;
        byId('motion-settings').open = true;
      }
    });
  }
}

function addFolderToWorkshop() {
  if (busy || !gameLibrary || libraryFolder === null) return;
  const entries = workshopFolderAssets(gameLibrary.entries, libraryFolder);
  if (!entries.length) {
    libraryHeadline('This folder has no supported workshop assets.');
    return;
  }
  queueWorkshopAssets(entries, false);
  const count = entries.length.toLocaleString();
  const message = `${count} ${entries.length === 1 ? 'asset' : 'assets'} from this folder queued.`;
  showStatus(message);
  libraryHeadline(message);
  analyzeAssemblyFolder(gameLibrary, libraryFolder);
  form.scrollIntoView({block: 'start'});
}

function duplicateLibraryModel() {
  if (busy || libraryDuplicate.hidden || !librarySelected || !gameLibrary) return;
  duplicateWorkshopModel(librarySelected.path, gameLibrary);
  form.scrollIntoView({block: 'start'});
}

function duplicateWorkshopModel(model, library = workshopLibrary) {
  if (busy || !library || !model) return;
  const sameWorkshop = workshopLibrary === library;
  const source = (sameWorkshop && sceneDuplicates.get(model)) || model;
  const dot = source.lastIndexOf('.');
  const occupied = new Set(sameWorkshop ? libraryBoard : []);
  let number = (sameWorkshop && sceneDuplicateNumbers.get(source)) || 1;
  let path;
  do {
    path = `${source.slice(0, dot)}-${number++}${source.slice(dot)}`;
  } while (occupied.has(path) || library.byPath.has(path));
  queueWorkshopAssets([{path, duplicateOf: source, copyPlacementFrom: model}], true, library);
  sceneDuplicateNumbers.set(source, number);
  sceneTarget.value = path;
  sceneTarget.dispatchEvent(new Event('change'));
  const message = `Added ${path.split('/').at(-1)} to the workshop.`;
  showStatus(message);
  if (library === gameLibrary) libraryHeadline(message);
}

function resetLibraryWorkshop() {
  workshopLibrary = undefined;
  libraryBoard = [];
  resetAssembly();
}

byId('open-game').addEventListener('click', () => { if (!busy && !libraryLoading) folderPicker.click(); });
folderPicker.addEventListener('change', () => {
  const entries = [...folderPicker.files].map((file) => looseEntry(file));
  if (entries.length) openGame(entries, entries[0].path.split('/')[0]);
  folderPicker.value = '';
});
for (const item of [librarySearch, libraryKinds, librarySort]) {
  item.addEventListener('input', () => {
    if (gameLibrary) renderLibrary();
  });
}
libraryUse.addEventListener('click', () => { if (librarySelected) addToWorkshop(librarySelected); });
libraryDuplicate.addEventListener('click', duplicateLibraryModel);
libraryAddFolder.addEventListener('click', addFolderToWorkshop);
byId('library-download').addEventListener('click', async (event) => {
  const entry = librarySelected;
  if (!entry?.generated) return;
  const button = event.currentTarget;
  button.disabled = true;
  libraryHeadline('Converting selected asset…');
  try {
    const blob = await entry.read(libraryBakeLimit);
    const url = URL.createObjectURL(blob);
    const link = document.createElement('a');
    link.href = url;
    link.download = entry.path.split('/').slice(-2).join('-');
    link.click();
    setTimeout(() => URL.revokeObjectURL(url), 1000);
    libraryHeadline('Asset ready');
  } catch (error) {
    libraryHeadline(error.message);
  } finally {
    button.disabled = false;
  }
});
byId('library-export').addEventListener('click', () => {
  if (!gameLibrary) return;
  const inventory = libraryRows().map(({path, size, category, name, clip, canBake, data, problem, indexed}) =>
    ({path, size, category, name, clip, canBake, metadata: data, problem, indexed}));
  const blob = new Blob([JSON.stringify({source: librarySource, assets: inventory, skipped: gameLibrary.skipped,
    notices: gameLibrary.notices}, null, 2)], {type: 'application/json'});
  const url = URL.createObjectURL(blob);
  const link = document.createElement('a');
  link.href = url;
  link.download = 'demakeit-game-inventory.json';
  link.click();
  setTimeout(() => URL.revokeObjectURL(url), 1000);
});
