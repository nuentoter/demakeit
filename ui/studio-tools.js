const sourceCanvas = byId('source-canvas');
const context = sourceCanvas.getContext('2d');
const presetsKey = 'demakeit-studio-presets';
const presetFields = ['size', 'directions', 'up-axis', 'anchor', 'anchor-x', 'anchor-y', 'azimuth', 'elevation', 'scale',
  'colors', 'brightness', 'light', 'palette', 'dither', 'outline', 'compare', 'fps', 'aseprite',
  'godot', 'godot-path', 'scene'];

let inspection;
let atlasImage;
let atlasLayout;
let sceneProjection;
let previewTimer;
let previewRequest;
let camera = {yaw: 45, pitch: 35.264};
let drag;
let batch = [];
let currentJob;
let cancelRequested = false;

function clearInspection() {
  clearTimeout(previewTimer);
  previewRequest?.abort();
  previewRequest = undefined;
  inspection = undefined;
  sceneProjection = undefined;
  atlasImage = undefined;
  byId('inspection').hidden = true;
  byId('clip').replaceChildren(new Option('Static pose', ''));
  byId('grid').checked = false;
}

function resetTools() {
  clearInspection();
  batch = [];
  byId('source-actions').hidden = !asset.options.length;
  byId('batch-picker').hidden = Boolean(workshopLibrary);
  byId('scene-batch').hidden = !workshopLibrary;
  byId('batch-options').hidden = true;
  const options = document.createDocumentFragment();
  for (const option of asset.options) options.append(new Option(option.text, option.value));
  byId('batch-assets').replaceChildren(options);
  byId('batch-results-field').hidden = true;
  byId('batch-export').hidden = true;
}

function getSettings(name) {
  const options = {
    axis: byId('up-axis').value,
    ground: byId('anchor').value === 'ground',
    palette: byId('palette').value.split(/[\s,]+/).filter(Boolean),
  };
  for (const key of ['azimuth', 'elevation', 'scale', 'colors', 'brightness', 'light', 'fps']) {
    if (byId(key).value !== '') options[key] = Number(byId(key).value);
  }
  for (const axis of ['x', 'y']) {
    const field = byId('anchor-' + axis);
    if (field.value !== '') options['anchor_' + axis] = Number(field.value);
  }
  for (const key of ['dither', 'outline', 'compare', 'aseprite', 'scene']) options[key] = byId(key).checked;
  if (byId('godot').checked) options.godot = byId('godot-path').value.trim();
  if (byId('clip').value !== '' && name === asset.value) options.clip = Number(byId('clip').value);
  if (byId('grid').checked && name === asset.value) {
    options.grid = [Number(byId('crop-width').value), Number(byId('crop-height').value)];
  }
  return options;
}

function formatStyle(name) {
  const value = form.querySelector('input[name="style"]:checked').value;
  if (imageExtension.test(name)) return value === 'mono' ? value : 'original';
  return value === 'original' ? 'isometric' : value;
}

async function readResponse(response) {
  const body = await response.json();
  if (!response.ok) throw new Error(body.error);
  return body;
}

async function runBake(separate = false) {
  const composition = separate ? null : assemblyComposition();
  const picked = [...byId('batch-assets').selectedOptions].map((option) => option.value);
  const names = separate ? [...sceneChecks] : composition ? ['sprite-scene.glb']
    : !byId('batch-options').hidden && picked.length ? picked : [asset.value];
  if (!names.length) return;
  if (names.length > 24) {
    showStatus('Select up to 24 assets for one batch.', true);
    return;
  }
  const controls = [...document.querySelectorAll(
    '#bake-form :is(button, input, select), #scene-placement :is(button, input, select)')];
  const saved = controls.map((control) => control.disabled);
  for (const control of controls) control.disabled = true;
  // Build from values because disabled controls are excluded from form serialization.
  busy = true;
  cancelRequested = false;
  batch = [];
  clearPreview();
  byId('batch-results-field').hidden = true;
  byId('batch-export').hidden = true;
  byId('cancel').hidden = false;
  const failures = [];
  try {
    for (const [index, name] of names.entries()) {
      if (cancelRequested) break;
      showStatus(names.length === 1 ? 'Preparing asset…' : `Preparing ${index + 1} of ${names.length}: ${name}`);
      try {
        const data = composition ? await assemblyData(composition) : await assetData(name);
        if (cancelRequested) break;
        const image = imageExtension.test(name);
        const options = getSettings(name);
        if (composition) {
          options.composition = composition;
          delete options.clip;
        }
        data.set('style', formatStyle(name));
        data.set('size', byId('size').value);
        data.set('directions', image ? '1' : byId('directions').value);
        data.set('options', JSON.stringify(options));
        if (image && !options.grid && byId('crop').checked && name === asset.value) {
          data.set('box', cropFields.map((field) => field.value).join(','));
        }
        currentJob = crypto.randomUUID();
        showStatus(names.length === 1 ? 'Baking sprites…' : `Baking ${index + 1} of ${names.length}: ${name}`);
        const response = await fetch('/api/bake', {
          method: 'POST', body: data, headers: {'X-Studio-Job': currentJob},
        });
        batch.push(await readResponse(response));
      } catch (error) {
        if (!cancelRequested) failures.push(`${name}: ${error.message}`);
      }
    }
    if (batch.length) showResult(batch[0]);
    if (names.length > 1 && batch.length) {
      byId('batch-results').replaceChildren(...batch.map((item, index) => new Option(item.source, index)));
      byId('batch-results-field').hidden = false;
      byId('batch-export').hidden = false;
      showStatus(`${batch.length} of ${names.length} assets baked`);
    }
    if (cancelRequested) showStatus(`Cancelled. ${batch.length} assets finished.`);
    if (failures.length) showStatus(failures.join(' · '), true);
  } finally {
    currentJob = undefined;
    busy = false;
    byId('cancel').hidden = true;
    controls.forEach((control, index) => { control.disabled = saved[index]; });
    byId('inspect').disabled = !asset.value;
    updateAssetControls();
  }
}

byId('cancel').addEventListener('click', async () => {
  cancelRequested = true;
  showStatus('Cancelling…');
  const job = currentJob;
  try {
    for (let attempt = 0; job && currentJob === job && busy && attempt < 5; attempt++) {
      const response = await fetch('/api/cancel', {method: 'POST', headers: {'X-Studio-Job': job}});
      if ((await readResponse(response)).cancelled) break;
      await new Promise((resolve) => setTimeout(resolve, 125));
    }
  } catch (error) {
    showStatus(error.message, true);
  }
});

byId('batch-picker').addEventListener('click', () => {
  byId('batch-options').hidden = !byId('batch-options').hidden;
});
byId('scene-batch').addEventListener('click', () => {
  if (!busy && form.reportValidity()) runBake(true);
});
byId('select-batch').addEventListener('click', () => {
  for (const option of byId('batch-assets').options) option.selected = modelExtension.test(option.value);
});
byId('batch-results').addEventListener('change', () => showResult(batch[Number(byId('batch-results').value)]));

function zipBatch(results) {
  const encoder = new TextEncoder();
  const table = Array.from({length: 256}, (_, index) => {
    let crc = index;
    for (let bit = 0; bit < 8; bit++) crc = (crc >>> 1) ^ (crc & 1 ? 0xedb88320 : 0);
    return crc;
  });
  const blocks = [];
  const directory = [];
  let offset = 0;
  let directorySize = 0;
  results.forEach((item, index) => {
    const name = encoder.encode(`${index + 1}-${item.source.split('/').at(-1)}.zip`);
    const data = Uint8Array.from(atob(item.zip), (character) => character.charCodeAt(0));
    let crc = 0xffffffff;
    for (const byte of data) crc = (crc >>> 8) ^ table[(crc ^ byte) & 255];
    crc ^= 0xffffffff;
    const local = new Uint8Array(30);
    const header = new DataView(local.buffer);
    header.setUint32(0, 0x04034b50, true);
    header.setUint16(4, 20, true);
    header.setUint16(6, 0x800, true);
    header.setUint16(12, 33, true);
    header.setUint32(14, crc, true);
    header.setUint32(18, data.length, true);
    header.setUint32(22, data.length, true);
    header.setUint16(26, name.length, true);
    const central = new Uint8Array(46);
    const entry = new DataView(central.buffer);
    entry.setUint32(0, 0x02014b50, true);
    entry.setUint16(4, 20, true);
    central.set(local.subarray(4, 30), 6);
    entry.setUint32(42, offset, true);
    blocks.push(local, name, data);
    directory.push(central, name);
    offset += local.length + name.length + data.length;
    directorySize += central.length + name.length;
  });
  const end = new DataView(new ArrayBuffer(22));
  end.setUint32(0, 0x06054b50, true);
  end.setUint16(8, results.length, true);
  end.setUint16(10, results.length, true);
  end.setUint32(12, directorySize, true);
  end.setUint32(16, offset, true);
  return new Blob([...blocks, ...directory, end.buffer], {type: 'application/zip'});
}

byId('batch-export').addEventListener('click', () => {
  const url = URL.createObjectURL(zipBatch(batch));
  const link = document.createElement('a');
  link.href = url;
  link.download = 'demakeit-batch.zip';
  link.click();
  setTimeout(() => URL.revokeObjectURL(url), 1000);
});

function readPresets() {
  try {
    return Object.assign(Object.create(null), JSON.parse(localStorage.getItem(presetsKey) || '{}'));
  } catch {
    return Object.create(null);
  }
}

function updatePresets(current = '') {
  byId('presets').replaceChildren(new Option('Choose preset', ''), ...Object.keys(readPresets()).sort()
    .map((name) => new Option(name, name)));
  byId('presets').value = current;
}

byId('save-preset').addEventListener('click', () => {
  const name = byId('preset-name').value.trim();
  if (!name) {
    showStatus('Enter a preset name.', true);
    return;
  }
  const presets = readPresets();
  presets[name] = {
    style: form.querySelector('input[name="style"]:checked').value,
    fields: Object.fromEntries(presetFields.map((id) => [id,
      byId(id).type === 'checkbox' ? byId(id).checked : byId(id).value])),
  };
  localStorage.setItem(presetsKey, JSON.stringify(presets));
  updatePresets(name);
  showStatus(`Saved preset ${name}.`);
});

byId('load-preset').addEventListener('click', () => {
  const preset = readPresets()[byId('presets').value];
  if (!preset) return;
  const radio = [...form.querySelectorAll('input[name="style"]')].find((input) => input.value === preset.style);
  if (radio) radio.checked = true;
  for (const id of presetFields) {
    if (!(id in preset.fields)) continue;
    const input = byId(id);
    if (input.type === 'checkbox') input.checked = preset.fields[id];
    else input.value = preset.fields[id];
  }
  updateAssetControls();
  byId('godot-path-field').hidden = !byId('godot').checked;
  drawSource();
  showStatus('Preset applied.');
});

byId('delete-preset').addEventListener('click', () => {
  const presets = readPresets();
  delete presets[byId('presets').value];
  localStorage.setItem(presetsKey, JSON.stringify(presets));
  updatePresets();
});
updatePresets();
byId('godot').addEventListener('change', () => {
  byId('godot-path-field').hidden = !byId('godot').checked;
});

function reportText(data) {
  const lines = [];
  if (data.image_size) lines.push(`${data.image_size.join(' × ')} px source`);
  else {
    lines.push(`${data.nodes} mesh nodes · ${data.triangles} triangles`);
    lines.push(`${data.textured_triangles} textured · ${data.flat_triangles} flat-color triangles`);
    if (data.clips.length) lines.push(`Clips: ${data.clips.join(', ')}`);
    const materials = Object.entries(data.materials);
    if (materials.length) lines.push('Materials:\n' + materials.map(([name, kind]) => `${name} · ${kind}`).join('\n'));
    if (data.resolved.length) lines.push(`Resolved references:\n${data.resolved.join('\n')}`);
    if (data.missing.length) lines.push(`Missing references (may render in flat color):\n${data.missing.join('\n')}`);
  }
  return [...lines, `Input files:\n${data.files.join('\n')}`].join('\n\n');
}

function queueScenePreview() {
  clearInspection();
  if (!workshopLibrary || !sceneChecks.size) return;
  byId('inspection').hidden = false;
  byId('source-title').textContent = 'Sprite scene preview';
  byId('scene-preview-status').textContent = 'Loading scene…';
  sourceCanvas.hidden = true;
  byId('source-camera').hidden = true;
  byId('atlas-actions').hidden = true;
  byId('source-report').hidden = true;
  previewTimer = setTimeout(() => inspectSelected(true), 100);
}

async function inspectSelected(live = false) {
  if ((!live && busy) || !asset.value) return;
  clearTimeout(previewTimer);
  previewRequest?.abort();
  const request = new AbortController();
  previewRequest = request;
  const name = asset.value;
  const composition = assemblyComposition(live && Boolean(sceneTarget.value));
  const revision = assemblyRevision;
  const options = composition ? {composition, axis: byId('up-axis').value} : null;
  const button = byId('inspect');
  if (!live) {
    button.disabled = true;
    showStatus('Inspecting asset…');
  }
  try {
    const upload = composition ? await assemblyData(composition) : await assetData(name);
    request.signal.throwIfAborted();
    if (options) upload.set('options', JSON.stringify(options));
    const data = await readResponse(await fetch('/api/inspect', {method:'POST', body:upload, signal:request.signal}));
    if (request.signal.aborted || (!live && name !== asset.value) || revision !== assemblyRevision) return;
    if (composition) data.sceneOffsets = new Map(composition.map((part) => [part.path, part.offset]));
    inspection = data;
    byId('inspection').hidden = false;
    byId('scene-preview-status').textContent = '';
    byId('source-report').hidden = false;
    sourceCanvas.hidden = false;
    byId('source-title').textContent = data.image_size ? 'Atlas preview' : composition ? 'Sprite scene preview' : '3D source preview';
    byId('source-camera').hidden = Boolean(data.image_size);
    byId('source-camera-help').textContent = composition ? 'Drag to orbit. Shift-drag to move the selected model.' : 'Drag to orbit.';
    byId('atlas-actions').hidden = !data.image_size;
    byId('import-report').textContent = reportText(data);
    sourceCanvas.classList.toggle('atlas', Boolean(data.image_size));
    const clips = data.clips || [];
    byId('clip').replaceChildren(new Option('Static pose', ''),
      ...clips.map((clip, index) => new Option(clip, index)));
    if (data.image) {
      atlasImage = new Image();
      atlasImage.onload = drawSource;
      atlasImage.src = 'data:image/png;base64,' + data.image;
    } else {
      atlasImage = undefined;
      drawSource();
    }
    if (!live) {
      byId('inspection').scrollIntoView({block: 'nearest'});
      showStatus(data.missing?.length ? `${data.missing.length} unresolved references` : 'Source ready');
    }
  } catch (error) {
    if (request.signal.aborted) return;
    if (live || sourceCanvas.hidden) byId('scene-preview-status').textContent = error.message;
    if (!live) showStatus(error.message, true);
  } finally {
    if (previewRequest === request) {
      previewRequest = undefined;
      button.disabled = busy || !asset.value;
    }
  }
}
byId('inspect').addEventListener('click', () => inspectSelected());
byId('close-inspection').addEventListener('click', () => {
  clearTimeout(previewTimer);
  previewRequest?.abort();
  byId('inspect').disabled = busy || !asset.value;
  byId('inspection').hidden = true;
});

function orientPoint([x, y, z]) {
  const axis = byId('up-axis').value;
  if (axis === 'x') return [y, x, -z];
  if (axis === 'z') return [x, z, -y];
  return [x, y, z];
}

function drawSource() {
  if (!inspection) return;
  const {width, height} = sourceCanvas;
  sceneProjection = undefined;
  const theme = getComputedStyle(document.documentElement);
  context.clearRect(0, 0, width, height);
  if (inspection.image_size) {
    if (!atlasImage?.complete || !atlasImage.naturalWidth) return;
    const [w, h] = inspection.image_size;
    const ratio = Math.min((width - 24) / w, (height - 24) / h);
    const left = (width - w * ratio) / 2;
    const top = (height - h * ratio) / 2;
    atlasLayout = {left, top, ratio, w, h};
    context.imageSmoothingEnabled = false;
    context.drawImage(atlasImage, left, top, w * ratio, h * ratio);
    const box = cropFields.map((field) => Number(field.value));
    if (byId('crop').checked || byId('grid').checked) {
      context.strokeStyle = theme.getPropertyValue('--accent').trim();
      if (byId('grid').checked && box[2] > 0 && box[3] > 0 &&
          Math.floor(w / box[2]) * Math.floor(h / box[3]) <= 64) {
        for (let y = 0; y + box[3] <= h; y += box[3]) {
          for (let x = 0; x + box[2] <= w; x += box[2]) {
            context.strokeRect(left + x*ratio, top + y*ratio, box[2]*ratio, box[3]*ratio);
          }
        }
      } else {
        context.strokeRect(left + box[0]*ratio, top + box[1]*ratio, box[2]*ratio, box[3]*ratio);
      }
    }
    return;
  }
  const [lo, hi] = inspection.bounds;
  const mid = lo.map((value, axis) => (value + hi[axis]) / 2);
  const radius = Math.hypot(...hi.map((value, axis) => value - mid[axis])) || 1;
  const scale = byId('scale').value
    ? Number(byId('scale').value) * height / Number(byId('size').value)
    : Math.min(width, height) * .43 / radius;
  if (byId('anchor').value === 'ground') {
    const axis = inspection.preview_parts ? 1 : 'xyz'.indexOf(byId('up-axis').value);
    mid[axis] = lo[axis];
  }
  const yaw = camera.yaw * Math.PI / 180, pitch = camera.pitch * Math.PI / 180;
  const c = Math.cos(yaw), s = Math.sin(yaw), ce = Math.cos(pitch), se = Math.sin(pitch);
  const spriteSize = Number(byId('size').value);
  const anchorX = byId('anchor-x').value === '' ? .5 : Number(byId('anchor-x').value) / spriteSize;
  const anchorY = byId('anchor-y').value === '' ? (byId('anchor').value === 'ground' ? .8 : .5)
    : Number(byId('anchor-y').value) / spriteSize;
  const parts = inspection.preview_parts || [{triangles: inspection.preview}];
  if (inspection.preview_parts) sceneProjection = {c, s, ce, se, scale};
  for (const part of parts) {
    const previous = inspection.sceneOffsets?.get(part.path) || [0, 0, 0];
    const offset = scenePositions.get(part.path) || previous;
    const selected = part.path && part.path === sceneTarget.value;
    context.strokeStyle = theme.getPropertyValue(selected ? '--accent' : '--wire').trim();
    context.lineWidth = selected ? 1.6 : .75;
    context.beginPath();
    for (const triangle of part.triangles) {
      for (const [i, point] of triangle.entries()) {
        const relative = point.map((value, axis) => value - mid[axis] + offset[axis] - previous[axis]);
        const [x, y, z] = part.path ? relative : orientPoint(relative);
        const horizontal = width * anchorX + (c*x - s*z) * scale;
        const vertical = height * anchorY - (y*ce - (s*x + c*z)*se) * scale;
        if (i === 0) context.moveTo(horizontal, vertical);
        else context.lineTo(horizontal, vertical);
      }
      context.closePath();
    }
    context.stroke();
  }
}

function atlasPoint(event) {
  const rect = sourceCanvas.getBoundingClientRect();
  const {left, top, ratio, w, h} = atlasLayout;
  const x = ((event.clientX - rect.left) * sourceCanvas.width / rect.width - left) / ratio;
  const y = ((event.clientY - rect.top) * sourceCanvas.height / rect.height - top) / ratio;
  return [Math.min(w, Math.max(0, Math.round(x))), Math.min(h, Math.max(0, Math.round(y)))];
}

document.addEventListener('studio-theme-changed', drawSource);
sourceCanvas.addEventListener('pointerdown', (event) => {
  if (!inspection || (inspection.image_size && !atlasLayout)) return;
  sourceCanvas.setPointerCapture(event.pointerId);
  drag = {x: event.clientX, y: event.clientY, yaw: camera.yaw, pitch: camera.pitch,
    point: inspection.image_size ? atlasPoint(event) : null};
  if (!busy && event.shiftKey && sceneProjection && sceneTarget.value) {
    drag.move = {path: sceneTarget.value, offset: scenePositions.get(sceneTarget.value) || [0, 0, 0],
      projection: sceneProjection, rect: sourceCanvas.getBoundingClientRect()};
  }
});
sourceCanvas.addEventListener('pointermove', (event) => {
  if (!drag || drag.point) return;
  if (drag.move) {
    if (busy || sceneTarget.value !== drag.move.path) return;
    const {offset, projection: {c, s, ce, se, scale}, rect} = drag.move;
    const x = (event.clientX - drag.x) * sourceCanvas.width / rect.width / scale;
    const y = (event.clientY - drag.y) * sourceCanvas.height / rect.height / scale;
    updateSceneOffset([offset[0] + c*x + s*se*y, offset[1] - ce*y, offset[2] - s*x + c*se*y]
      .map((value) => Math.max(-100000, Math.min(100000, Number(value.toFixed(4))))));
    updatePlacement();
    return;
  }
  camera.yaw = ((drag.yaw + (event.clientX - drag.x) * .75) % 360 + 360) % 360;
  camera.pitch = Math.max(0, Math.min(90, drag.pitch - (event.clientY - drag.y) * .6));
  drawSource();
});
sourceCanvas.addEventListener('pointerup', (event) => {
  if (drag?.point) {
    const [x, y] = atlasPoint(event), [startX, startY] = drag.point;
    let box;
    if (Math.abs(event.clientX - drag.x) + Math.abs(event.clientY - drag.y) < 5) {
      const width = Number(byId('crop-width').value) || 1;
      const height = Number(byId('crop-height').value) || 1;
      const left = Math.min(Math.floor(x / width) * width, atlasLayout.w - 1);
      const top = Math.min(Math.floor(y / height) * height, atlasLayout.h - 1);
      box = [left, top, Math.min(width, atlasLayout.w - left), Math.min(height, atlasLayout.h - top)];
    } else {
      box = [Math.min(x, startX), Math.min(y, startY), Math.max(1, Math.abs(x - startX)), Math.max(1, Math.abs(y - startY))];
    }
    cropFields.forEach((field, index) => { field.value = box[index]; });
    byId('crop').checked = true;
    updateAssetControls();
    drawSource();
  }
  drag = undefined;
});
sourceCanvas.addEventListener('pointercancel', () => { drag = undefined; });
byId('grid').addEventListener('change', () => {
  if (byId('grid').checked) byId('crop').checked = true;
  updateAssetControls();
  drawSource();
});
byId('use-camera').addEventListener('click', () => {
  byId('azimuth').value = camera.yaw.toFixed(2);
  byId('elevation').value = camera.pitch.toFixed(2);
  showStatus('Orbit angle set for the next bake.');
});
for (const id of ['up-axis', 'anchor', 'anchor-x', 'anchor-y', 'scale', 'size', 'crop', 'grid', ...cropFields.map((field) => field.id)]) {
  byId(id).addEventListener('input', drawSource);
}
byId('up-axis').addEventListener('input', () => {
  if (workshopLibrary && sceneChecks.size && !byId('inspection').hidden) queueScenePreview();
});
