/* Index archives without loading their payloads. */
const indexLimit = 150000;
const indexByteLimit = 48 * 1024 * 1024;
const utf8 = new TextDecoder();

function libraryPath(value) {
  const path = value.replaceAll('\\', '/');
  if (/^[\/]|[:\x00-\x1f]/.test(path) || path.split('/').includes('..')) return null;
  return path.split('/').filter((part) => part && part !== '.').join('/');
}

async function archiveView(source, at, length) {
  if (!Number.isSafeInteger(at) || !Number.isSafeInteger(length) ||
      at < 0 || length < 0 || at + length > source.size) {
    throw new Error('Archive directory points outside the file.');
  }
  return new DataView(await source.slice(at, at + length).arrayBuffer());
}

async function zipDirectory(source) {
  const start = Math.max(0, source.size - 65557);
  const tail = await archiveView(source, start, source.size - start);
  let footer = tail.byteLength - 22;
  while (footer >= 0 && (tail.getUint32(footer, true) !== 0x06054b50 ||
      footer + 22 + tail.getUint16(footer + 20, true) !== tail.byteLength)) footer--;
  if (footer < 0) throw new Error('No ZIP directory was found.');
  if (tail.getUint16(footer + 4, true) || tail.getUint16(footer + 6, true)) {
    throw new Error('Split ZIP archives are unsupported.');
  }
  let count = tail.getUint16(footer + 10, true);
  let bytes = tail.getUint32(footer + 12, true);
  let offset = tail.getUint32(footer + 16, true);
  let directoryEnd = start + footer;
  if (count === 0xffff || bytes === 0xffffffff || offset === 0xffffffff) {
    const locatorAt = directoryEnd - 20;
    const locator = await archiveView(source, locatorAt, 20);
    if (locator.getUint32(0, true) !== 0x07064b50 ||
        locator.getUint32(4, true) || locator.getUint32(16, true) !== 1) {
      throw new Error('Invalid or split ZIP64 directory.');
    }
    let recordAt = Number(locator.getBigUint64(8, true));
    let record = await archiveView(source, recordAt, 56);
    if (record.getUint32(0, true) !== 0x06064b50) {
      recordAt = locatorAt - 56;
      record = await archiveView(source, recordAt, 56);
    }
    if (record.getUint32(0, true) !== 0x06064b50 ||
        record.getUint32(16, true) || record.getUint32(20, true)) {
      throw new Error('Invalid or split ZIP64 directory.');
    }
    count = Number(record.getBigUint64(32, true));
    bytes = Number(record.getBigUint64(40, true));
    offset = Number(record.getBigUint64(48, true));
    directoryEnd = recordAt;
  }
  if (bytes > indexByteLimit || count > indexLimit) throw new Error('Archive index is too large.');
  // MojoSetup prefixes its game ZIP with a shell script and bootstrap archive.
  const physical = directoryEnd - bytes;
  let prefix = Math.max(0, physical - offset);
  let directory = await archiveView(source, offset + prefix, bytes);
  if (count && directory.byteLength >= 4 && directory.getUint32(0, true) !== 0x02014b50 && prefix) {
    prefix = 0;
    directory = await archiveView(source, offset, bytes);
  }
  return {count, directory, payloadEnd: offset + prefix, prefix};
}

async function asArchiveBlob(data) {
  return data instanceof Blob ? data : data.blob();
}

function zipMemberNumbers(directory, at, extra, end) {
  const values = [directory.getUint32(at + 24, true), directory.getUint32(at + 20, true),
    directory.getUint32(at + 42, true)];
  if (!values.includes(0xffffffff)) return values;
  for (let section = extra; section + 4 <= end;) {
    const kind = directory.getUint16(section, true);
    const length = directory.getUint16(section + 2, true);
    const stop = section + 4 + length;
    if (stop > end) break;
    if (kind === 1) {
      let position = section + 4;
      return values.map((value) => {
        if (value !== 0xffffffff) return value;
        if (position + 8 > stop) throw new Error('Incomplete ZIP64 member.');
        const number = Number(directory.getBigUint64(position, true));
        position += 8;
        if (!Number.isSafeInteger(number)) throw new Error('ZIP64 member is too large.');
        return number;
      });
    }
    section = stop;
  }
  throw new Error('Missing ZIP64 member information.');
}

async function unzipMember(source, member, payloadEnd, limit) {
  if (member.problem) throw new Error(member.problem);
  if (member.size > limit) throw new Error(`Asset exceeds the read limit: ${member.path}`);
  const header = await archiveView(source, member.offset, 30);
  if (header.getUint32(0, true) !== 0x04034b50) throw new Error('Invalid ZIP member header.');
  const begin = member.offset + 30 + header.getUint16(26, true) + header.getUint16(28, true);
  if (begin + member.compressed > payloadEnd) throw new Error('Truncated ZIP member.');
  const data = source.slice(begin, begin + member.compressed);
  if (member.method === 0) {
    if (data.size !== member.size) throw new Error('Invalid stored ZIP member.');
    return asArchiveBlob(data);
  }
  if (typeof DecompressionStream === 'undefined') throw new Error('Update your browser to open compressed assets.');
  const reader = data.stream().pipeThrough(new DecompressionStream('deflate-raw')).getReader();
  let length = 0;
  const chunks = [];
  try {
    while (true) {
      const {done, value} = await reader.read();
      if (done) break;
      length += value.length;
      if (length > member.size) throw new Error('ZIP member expanded past its declared size.');
      chunks.push(value);
    }
  } finally {
    await reader.cancel();
  }
  if (length !== member.size) throw new Error('Truncated ZIP member.');
  return new Blob(chunks);
}

async function zipLibrary(source) {
  const {count, directory, payloadEnd, prefix} = await zipDirectory(source);
  const entries = [];
  let skipped = 0;
  for (let index = 0, at = 0; index < count; index++) {
    if (at + 46 > directory.byteLength || directory.getUint32(at, true) !== 0x02014b50) {
      throw new Error('Invalid ZIP central directory entry.');
    }
    const flags = directory.getUint16(at + 8, true);
    const method = directory.getUint16(at + 10, true);
    const extra = at + 46 + directory.getUint16(at + 28, true);
    const extraEnd = extra + directory.getUint16(at + 30, true);
    const next = extraEnd + directory.getUint16(at + 32, true);
    if (next > directory.byteLength) throw new Error('Truncated ZIP central directory entry.');
    const raw = utf8.decode(new Uint8Array(directory.buffer, at + 46, extra - at - 46));
    const path = libraryPath(raw);
    if (!path) skipped++;
    else if (!raw.endsWith('/') && !path.split('/').includes('__MACOSX')) {
      const [size, compressed, offset] = zipMemberNumbers(directory, at, extra, extraEnd);
      let problem;
      if (flags & 1) problem = 'Encrypted ZIP member.';
      else if (method !== 0 && method !== 8) problem = 'Unsupported ZIP compression method.';
      else if (directory.getUint16(at + 34, true) !== 0) problem = 'Split ZIP member.';
      const member = {path, size, compressed, offset: offset + prefix, method, problem};
      entries.push({...member, read: (limit) => unzipMember(source, member, payloadEnd, limit)});
    }
    at = next;
  }
  return {entries, skipped};
}

async function quakePakLibrary(source) {
  if (source.size < 12) return null;
  const header = await archiveView(source, 0, 12);
  if (header.getUint32(0, true) !== 0x4b434150) return null;
  const length = header.getUint32(8, true);
  if (length % 64 || length / 64 > indexLimit) throw new Error('Invalid Quake PAK directory.');
  const directory = await archiveView(source, header.getUint32(4, true), length);
  const entries = [];
  let skipped = 0;
  for (let offset = 0; offset < length; offset += 64) {
    const raw = utf8.decode(new Uint8Array(directory.buffer, offset, 56)).split('\0', 1)[0];
    const path = libraryPath(raw);
    const start = directory.getUint32(offset + 56, true);
    const size = directory.getUint32(offset + 60, true);
    if (!path || start > source.size || start + size > source.size) {
      skipped++;
      continue;
    }
    entries.push({path, size, read: async (limit) => {
      if (size > limit) throw new Error(`Asset exceeds the read limit: ${path}`);
      return asArchiveBlob(source.slice(start, start + size));
    }});
  }
  return {entries, skipped};
}

async function doomWadLibrary(source) {
  if (source.size < 12) return null;
  const header = await archiveView(source, 0, 12);
  const type = utf8.decode(new Uint8Array(header.buffer, 0, 4));
  if (type !== 'IWAD' && type !== 'PWAD') return null;
  const count = header.getUint32(4, true);
  if (count > indexLimit) throw new Error('WAD directory is too large.');
  const directory = await archiveView(source, header.getUint32(8, true), count * 16);
  const entries = [];
  let namespace;
  let skipped = 0;
  function lumpName(index) {
    return utf8.decode(new Uint8Array(directory.buffer, index * 16 + 8, 8)).split('\0', 1)[0];
  }
  for (let index = 0; index < count; index++) {
    const name = lumpName(index);
    const start = directory.getUint32(index * 16, true);
    const size = directory.getUint32(index * 16 + 4, true);
    if (!libraryPath(name) || start + size > source.size) {
      skipped++;
      continue;
    }
    if (/^(?:F|FF|P|PP|S|SS|TX)[0-9]?_START$/.test(name)) namespace = 'Textures';
    if (/^(?:F|FF|P|PP|S|SS|TX)[0-9]?_END$/.test(name)) namespace = undefined;
    const next = index + 1 < count ? lumpName(index + 1) : '';
    let category = 'Other';
    let description = 'Doom WAD lump';
    if (/^(E\dM\d|MAP\d\d)$/.test(name) || (size === 0 && (next === 'THINGS' || next === 'TEXTMAP'))) {
      category = 'Maps';
      description = next === 'TEXTMAP' ? 'Doom UDMF map marker' : 'Doom map marker';
    } else if (size && (namespace || /^(TEXTURE[12]|PNAMES)$/.test(name))) category = 'Textures';
    else if (size && /^(DS|DP|D_)/.test(name)) category = 'Audio';
    entries.push({path: `lumps/${index}-${name}`, name, size, category,
      data: {type: description}, problem: undefined});
  }
  return {entries, skipped};
}
