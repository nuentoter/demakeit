const installerPanel = byId('installer-panel');
const installerStatus = byId('installer-status');
const installerProgress = byId('installer-progress');
const installerClose = byId('installer-close');
const installerReplace = byId('installer-replace');

let installerSession;
let installerPending;
let installerRetry;
let installerLibrary;
let installerUpload;
let installerCancelled = false;
let importingInstaller = false;

function showInstaller(message, progress = null) {
  installerPanel.hidden = false;
  installerStatus.textContent = message;
  installerProgress.hidden = progress === null;
  if (progress !== null) installerProgress.value = progress;
}

async function installerPost(path, options = {}) {
  const response = await fetch('/api/gog/' + path, {method: 'POST', ...options});
  const body = await response.json();
  if (!response.ok) {
    const error = new Error(body.error || 'Installer request failed.');
    error.active = body.active;
    throw error;
  }
  return body;
}

function copyInstallerPart(token, index, part, progress) {
  return new Promise((resolve, reject) => {
    const request = new XMLHttpRequest();
    installerUpload = request;
    request.open('POST', `/api/gog/part/${token}/${index}`);
    request.setRequestHeader('Content-Type', 'application/octet-stream');
    request.responseType = 'json';
    request.upload.onprogress = (event) => progress(event.loaded);
    request.onload = () => request.status === 200 ? resolve() : reject(
      new Error(request.response?.error || `Unable to copy ${part.name}.`));
    request.onerror = () => reject(new Error(`Connection lost while copying ${part.name}.`));
    request.onabort = () => reject(new Error('Installer import cancelled.'));
    request.send(part);
  });
}

function installerEntry(token, item, index) {
  const url = `/api/gog/file/${token}/${index}`;
  if (item.generated) {
    return {...item, data: item.metadata, read: async (limit) => {
      const response = await fetch(url);
      if (!response.ok) throw new Error((await response.json()).error || 'Could not convert this game asset.');
      if (Number(response.headers.get('Content-Length')) > limit) {
        await response.body.cancel();
        throw new Error(`Converted asset exceeds the read limit: ${item.path}`);
      }
      return response.blob();
    }};
  }
  const source = {
    size: item.size,
    slice(start, end) {
      const first = Math.max(0, start);
      const stop = Math.min(item.size, end);
      const size = Math.max(0, stop - first);
      const request = async () => {
        if (!size) return new Response(new Blob());
        const response = await fetch(url, {headers: {Range: `bytes=${first}-${stop - 1}`}});
        if (response.status !== 206) throw new Error('Could not read a cached installer asset.');
        return response;
      };
      return {
        size, blob: async () => (await request()).blob(),
        arrayBuffer: async () => (await request()).arrayBuffer(),
        text: async () => (await request()).text(),
        stream() {
          let reader;
          return new ReadableStream({
            async pull(controller) {
              reader ||= (await request()).body.getReader();
              const {done, value} = await reader.read();
              if (done) controller.close();
              else controller.enqueue(value);
            },
            cancel() { return reader?.cancel(); },
          });
        },
      };
    },
  };
  return {
    ...item, source,
    read: async (limit) => {
      if (item.size > limit) throw new Error(`Asset exceeds the read limit: ${item.path}`);
      return source.slice(0, item.size).blob();
    },
  };
}

function resetInstallerView() {
  installerSession = undefined;
  if (installerLibrary && workshopLibrary === installerLibrary) {
    resetLibraryWorkshop();
    files = [];
    asset.replaceChildren();
    bake.disabled = true;
    byId('asset-field').hidden = true;
    byId('files-note').hidden = true;
    clearPreview();
    updateAssetControls();
    resetTools();
  }
  if (installerLibrary && gameLibrary === installerLibrary) {
    manifestScan = undefined;
    gameLibrary = undefined;
    libraryPanel.hidden = true;
  }
  installerLibrary = undefined;
}

async function closeInstaller() {
  if (importingInstaller) {
    installerCancelled = true;
    installerUpload?.abort();
    if (installerPending) await installerPost('close/' + installerPending);
    showInstaller('Cancelling installer import…');
    return;
  }
  if (installerSession) await installerPost('close/' + installerSession);
  resetInstallerView();
  installerRetry = undefined;
  installerReplace.hidden = true;
  installerPanel.hidden = true;
}

async function startInstaller(parts, replace) {
  for (let attempt = 0; !installerCancelled; attempt++) {
    try {
      return await installerPost('start', {
        headers: {'Content-Type': 'application/json'},
        body: JSON.stringify({files: parts, replace}),
      });
    } catch (error) {
      if (!replace || error.active?.id !== replace || !error.active.closing || attempt >= 64) throw error;
      showInstaller('Waiting for the previous installer to close…');
      await new Promise((resolve) => setTimeout(resolve, 500));
    }
  }
  return null;
}

async function importGog(selected, replace) {
  if (busy || libraryLoading || importingInstaller || !selected.length) return;
  installerRetry = undefined;
  installerReplace.hidden = true;
  if (selected.length === 1 && /\.sh$/i.test(selected[0].name)) {
    await openGame([looseEntry(selected[0])], selected[0].name);
    return;
  }
  const executables = selected.filter((part) => /\.exe$/i.test(part.name));
  if (executables.length !== 1 || selected.some((part) => !/\.(exe|bin)$/i.test(part.name))) {
    showInstaller('Select one GOG offline setup EXE together with all matching BIN files.');
    installerClose.textContent = installerSession ? 'Close installer library' : 'Dismiss';
    return;
  }
  importingInstaller = true;
  installerCancelled = false;
  busy = true;
  bake.disabled = true;
  try {
    installerClose.textContent = 'Cancel';
    showInstaller('Checking installer files and cache space…');
    const opened = await startInstaller(selected.map((part) => ({name: part.name, size: part.size})), replace);
    if (!opened) return;
    const {id, reused} = opened;
    let extracted = opened.files;
    if (!reused) installerPending = id;
    if (installerCancelled) return;

    if (!reused) {
      const total = selected.reduce((sum, part) => sum + part.size, 0);
      let copied = 0;
      for (const [index, part] of selected.entries()) {
        if (installerCancelled) return;
        showInstaller(`Copying part ${index + 1} of ${selected.length}: ${part.name}`, copied / total);
        await copyInstallerPart(id, index, part, (count) => {
          installerProgress.value = (copied + count) / total;
        });
        installerUpload = undefined;
        copied += part.size;
      }
      if (installerCancelled) return;
      showInstaller('Unpacking into the local cache…');
      ({files: extracted} = await installerPost('extract/' + id));
      if (installerCancelled) return;
    }

    const alreadyVisible = installerSession === id && installerLibrary && gameLibrary === installerLibrary;
    if (!alreadyVisible) {
      if (installerSession !== id) resetInstallerView();
      busy = false;
      await openGame(extracted.map((item, index) => installerEntry(id, item, index)), executables[0].name);
      if (installerCancelled) return;
      installerLibrary = gameLibrary;
      if (!installerLibrary) throw new Error('The installer unpacked, but its game library could not be indexed.');
    }
    installerSession = id;
    installerPending = undefined;
    const generated = extracted.filter((item) => item.generated).length;
    const unpacked = (extracted.length - generated).toLocaleString();
    const discovered = generated ? ` · ${generated.toLocaleString()} assets in game archives` : '';
    const message = reused ? `Reopened cached library · ${unpacked} files` : `${unpacked} files unpacked`;
    showInstaller(`${message}${discovered}. Close the installer library to free its cache.`);
    installerClose.textContent = 'Close installer library';
  } catch (error) {
    if (!installerCancelled) {
      if (error.active) {
        installerRetry = {selected, token: error.active.id};
        installerReplace.hidden = false;
        showInstaller(`Studio already has an installer session for ${error.active.name}. Replace it to continue with these files.`);
      } else showInstaller(error.message);
      installerClose.textContent = installerSession ? 'Close installer library' : 'Dismiss';
    }
  } finally {
    if (installerPending) await installerPost('close/' + installerPending).catch(() => {});
    installerPending = undefined;
    installerUpload = undefined;
    importingInstaller = false;
    busy = false;
    bake.disabled = !asset.value;
    if (installerCancelled) {
      if (installerSession) {
        showInstaller('Import cancelled. The previous installer library is still open.');
        installerClose.textContent = 'Close installer library';
      } else installerPanel.hidden = true;
    }
  }
}

byId('open-installer').addEventListener('click', () => {
  if (!busy && !libraryLoading) byId('gog-picker').click();
});
byId('gog-picker').addEventListener('change', (event) => {
  importGog([...event.target.files]);
  event.target.value = '';
});
installerClose.addEventListener('click', async () => {
  try {
    await closeInstaller();
  } catch (error) {
    showInstaller(error.message);
  }
});
installerReplace.addEventListener('click', () => {
  if (!installerRetry || busy || libraryLoading) return;
  const {selected, token} = installerRetry;
  if (installerSession === token) resetInstallerView();
  importGog(selected, token);
});
window.addEventListener('pagehide', (event) => {
  if (!event.persisted && installerPending) navigator.sendBeacon('/api/gog/close/' + installerPending);
});
