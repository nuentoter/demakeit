const assert = require('node:assert/strict');
const fs = require('node:fs');
const path = require('node:path');
const {test} = require('node:test');
const vm = require('node:vm');
const {deflateRawSync} = require('node:zlib');

const browser = vm.createContext({
  Blob, TextDecoder, DecompressionStream, Uint8Array, DataView, Map, Set, Promise,
  modelExtension: /\.(obj|gltf|glb|json)$/i, imageExtension: /\.png$/i,
});
for (const filename of ['library-archive.js', 'library-index.js']) {
  vm.runInContext(fs.readFileSync(path.join(__dirname, '../ui', filename), 'utf8'), browser);
}

function zipMember(name, payload, {zip64 = false, actualSize = payload.length} = {}) {
  const filename = Buffer.from(name);
  const compressed = deflateRawSync(payload);
  const local = Buffer.alloc(30);
  local.writeUInt32LE(0x04034b50);
  local.writeUInt16LE(filename.length, 26);
  const extra = Buffer.alloc(zip64 ? 28 : 0);
  if (zip64) {
    extra.writeUInt16LE(1);
    extra.writeUInt16LE(24, 2);
    extra.writeBigUInt64LE(BigInt(actualSize), 4);
    extra.writeBigUInt64LE(BigInt(compressed.length), 12);
    extra.writeBigUInt64LE(0n, 20);
  }
  const central = Buffer.alloc(46);
  central.writeUInt32LE(0x02014b50);
  central.writeUInt16LE(8, 10);
  central.writeUInt32LE(zip64 ? 0xffffffff : compressed.length, 20);
  central.writeUInt32LE(zip64 ? 0xffffffff : actualSize, 24);
  central.writeUInt16LE(filename.length, 28);
  central.writeUInt16LE(extra.length, 30);
  central.writeUInt32LE(zip64 ? 0xffffffff : 0, 42);
  const footer = Buffer.alloc(22);
  footer.writeUInt32LE(0x06054b50);
  footer.writeUInt16LE(zip64 ? 0xffff : 1, 8);
  footer.writeUInt16LE(zip64 ? 0xffff : 1, 10);
  const size = central.length + filename.length + extra.length;
  const offset = local.length + filename.length + compressed.length;
  footer.writeUInt32LE(zip64 ? 0xffffffff : size, 12);
  footer.writeUInt32LE(zip64 ? 0xffffffff : offset, 16);
  const record = Buffer.alloc(zip64 ? 76 : 0);
  if (zip64) {
    record.writeUInt32LE(0x06064b50);
    record.writeBigUInt64LE(44n, 4);
    record.writeBigUInt64LE(1n, 24);
    record.writeBigUInt64LE(1n, 32);
    record.writeBigUInt64LE(BigInt(size), 40);
    record.writeBigUInt64LE(BigInt(offset), 48);
    record.writeUInt32LE(0x07064b50, 56);
    record.writeBigUInt64LE(BigInt(offset + size), 64);
    record.writeUInt32LE(1, 72);
  }
  return new Blob([local, filename, compressed, central, filename, extra, record, footer]);
}

test('ZIP64 selects and inflates an individual nested member', async () => {
  const archive = zipMember('game/models/prop.obj', Buffer.from('o prop\n'), {zip64: true});
  const {entries} = await browser.zipLibrary(archive);
  assert.equal(entries[0].path, 'game/models/prop.obj');
  assert.equal(await (await entries[0].read(16)).text(), 'o prop\n');
  await assert.rejects(entries[0].read(1), /read limit/);
});

test('ZIP indexing skips traversal paths and bounds inflated bytes', async () => {
  const unsafe = await browser.zipLibrary(zipMember('../outside.obj', Buffer.from('x')));
  assert.equal(unsafe.skipped, 1);
  assert.equal(unsafe.entries.length, 0);
  const declared = zipMember('inside.obj', Buffer.from('longer'), {actualSize: 1});
  const {entries} = await browser.zipLibrary(declared);
  await assert.rejects(entries[0].read(10), /declared size/);
});

test('MojoSetup prefix is skipped for regular and ZIP64 game payloads', async () => {
  for (const zip64 of [false, true]) {
    const archive = new Blob(['#!/bin/sh\nexit 1\n',
      zipMember('data/noarch/game/model.obj', Buffer.from('example'), {zip64})]);
    const {entries} = await browser.zipLibrary(archive);
    assert.equal(entries[0].path, 'data/noarch/game/model.obj');
    assert.equal(await (await entries[0].read(20)).text(), 'example');
  }
});

test('a workshop selection includes the referenced MTL and texture only', async () => {
  const fixture = new Map([
    ['game/models/prop.obj', 'mtllib prop.mtl'],
    ['game/models/prop.mtl', 'map_Kd -s 1 1 1 ../textures/body.png'],
    ['game/textures/body.png', 'texture fixture'],
    ['game/textures/unused.png', 'unrelated texture'],
  ]);
  const files = Array.from(fixture, ([name, content]) => {
    const blob = new Blob([content]);
    return {path: name, size: blob.size, read: async () => blob};
  });
  const library = await browser.loadLibraryInventory(files, () => {});
  library.resolver = browser.libraryResolver(library);
  const data = await browser.selectLibraryFiles(library, 'game/models/prop.obj');
  assert.deepEqual([...data.keys()], [...fixture.keys()].slice(0, 3));
});

test('adding a workshop folder includes bakeable descendants and excludes sibling paths', () => {
  const entries = [
    {path: 'game/vehicle/body.obj', canBake: true},
    {path: 'game/vehicle/textures/body.png', canBake: true},
    {path: 'game/vehicle/textures/detail/decal.png', canBake: true},
    {path: 'game/vehicle/body.mtl', canBake: false},
    {path: 'game/vehicle-other/body.obj', canBake: true},
  ];
  assert.deepEqual(Array.from(browser.workshopFolderAssets(entries, 'game/vehicle')), entries.slice(0, 3));
});

test('PAK and WAD indexes recognize maps without reading map payloads', async () => {
  const pak = Buffer.alloc(76);
  pak.write('PACK');
  pak.writeUInt32LE(12, 4);
  pak.writeUInt32LE(64, 8);
  pak.write('maps/room.bsp', 12);
  pak.writeUInt32LE(12, 68);
  const pack = await browser.quakePakLibrary(new Blob([pak]));
  assert.equal(pack.entries[0].path, 'maps/room.bsp');

  const wad = Buffer.alloc(44);
  wad.write('PWAD');
  wad.writeUInt32LE(2, 4);
  wad.writeUInt32LE(12, 8);
  wad.write('MAP01', 20);
  wad.write('TEXTMAP', 36);
  const lumps = await browser.doomWadLibrary(new Blob([wad]));
  assert.equal(lumps.entries[0].name, 'MAP01');
  assert.equal(lumps.entries[0].category, 'Maps');
  assert.equal(lumps.entries[0].data.type, 'Doom UDMF map marker');
});
