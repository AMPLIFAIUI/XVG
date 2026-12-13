// XVG v3 file operations. The browser uses the same binary container contract as xvg-core.
const MAGIC = new TextEncoder().encode('XVG\u0003');
const FOOTER = new TextEncoder().encode('XVGEOF');
const HEADER_LEN = 24;
const SECTION_VECTOR = 3;
const MAX_FILE_LEN = 512 * 1024 * 1024;

function stateOf() {
  const system = window.XVGSystem;
  const state = system?.state?.appState || system?.appState;
  if (!state) throw new Error('XVG editor state is not initialized');
  return state;
}
function notify(type, message) {
  if (typeof window.notify === 'function') window.notify(type, message);
  else if (window.XVGUtils?.notify) window.XVGUtils.notify(type, message);
}
function u32le(value) { const b = new Uint8Array(4); new DataView(b.buffer).setUint32(0, value >>> 0, true); return b; }
function u16le(value) { const b = new Uint8Array(2); new DataView(b.buffer).setUint16(0, value >>> 0, true); return b; }
function concat(...parts) { const out = new Uint8Array(parts.reduce((n, p) => n + p.length, 0)); let o = 0; for (const p of parts) { out.set(p, o); o += p.length; } return out; }
function crc32(bytes) { let crc = 0xffffffff; for (const byte of bytes) { crc ^= byte; for (let bit = 0; bit < 8; bit++) crc = (crc >>> 1) ^ (0xedb88320 & -(crc & 1)); } return (crc ^ 0xffffffff) >>> 0; }
function equalBytes(a, b) { return a.length === b.length && a.every((v, i) => v === b[i]); }

function pointDataFromPath(path) {
  if (path?.data instanceof Uint8Array) return Array.from(path.data);
  if (Array.isArray(path?.data) && path.data.every(Number.isInteger)) return path.data;
  const points = []; const token = /([MLHVZmlhvz])|(-?(?:\d+\.?\d*|\.\d+)(?:e[-+]?\d+)?)/gi;
  let command = null, pending = [], current = [0, 0], match;
  while ((match = token.exec(String(path?.data || '')))) {
    if (/[a-z]/i.test(match[0])) { command = match[0]; pending = []; continue; }
    pending.push(Number(match[0]));
    const upper = command?.toUpperCase();
    if (upper === 'M' || upper === 'L') {
      if (pending.length >= 2) { let x = pending.shift(), y = pending.shift(); if (command === command.toLowerCase()) { x += current[0]; y += current[1]; } current = [x, y]; points.push(current); if (upper === 'M') command = command === 'm' ? 'l' : 'L'; }
    } else if (upper === 'H') { let x = pending.shift(); if (command === command.toLowerCase()) x += current[0]; current = [x, current[1]]; points.push(current); }
    else if (upper === 'V') { let y = pending.shift(); if (command === command.toLowerCase()) y += current[1]; current = [current[0], y]; points.push(current); }
  }
  const bytes = new Uint8Array(points.length * 8); const view = new DataView(bytes.buffer);
  points.forEach(([x, y], i) => { view.setFloat32(i * 8, x, true); view.setFloat32(i * 8 + 4, y, true); });
  return Array.from(bytes);
}
function normalizeStyle(style = {}) {
  const color = value => Array.isArray(value) ? value : [0, 0, 0, 1];
  return {
    fill: style.fill ? { color: color(style.fill.color), rule: style.fill.rule || 'NonZero' } : null,
    stroke: style.stroke ? { color: color(style.stroke.color), width: Number(style.stroke.width || 1), cap: style.stroke.cap || 'Butt', join: style.stroke.join || 'Miter', dash_array: style.stroke.dash_array || [] } : null,
    opacity: Number(style.opacity ?? 1), blend_mode: style.blend_mode || 'Normal'
  };
}
function editorPaths(state) { return (state.paths || []).map(path => ({ data: pointDataFromPath(path), tf: [1, 0, 0, 1, Number(path.tx || 0), Number(path.ty || 0)], style: normalizeStyle(path.style), original_svg: typeof path.data === 'string' ? path.data : null, layer_id: Number.isInteger(path.layerIndex) ? path.layerIndex : null })); }

export function encodeEditorState(state = stateOf()) {
  const width = Math.max(1, Math.min(65535, Math.round(state.canvasWidth || state.canvas?.width || 800)));
  const height = Math.max(1, Math.min(65535, Math.round(state.canvasHeight || state.canvas?.height || 600)));
  const payload = new TextEncoder().encode(JSON.stringify(editorPaths(state)));
  const rate = new Uint8Array(4); new DataView(rate.buffer).setFloat32(0, 0, false);
  const header = concat(MAGIC, new Uint8Array([0, HEADER_LEN]), u16le(width), u16le(height), u16le(0), u32le(0), rate, u32le(0));
  const section = concat(new Uint8Array([SECTION_VECTOR]), u32le(payload.length), payload);
  const body = concat(header, section); const checksum = new Uint8Array(4); new DataView(checksum.buffer).setUint32(0, crc32(body), false);
  return concat(body, checksum, FOOTER);
}

export function decodeEditorState(bytes) {
  const data = bytes instanceof Uint8Array ? bytes : new Uint8Array(bytes);
  if (data.length < HEADER_LEN + 9 || data.length > MAX_FILE_LEN) throw new Error('Invalid XVG file length');
  if (!equalBytes(data.subarray(0, 4), MAGIC)) throw new Error('Unsupported XVG magic or version');
  if (!equalBytes(data.subarray(data.length - FOOTER.length), FOOTER)) throw new Error('Missing XVG footer');
  const crcStart = data.length - FOOTER.length - 4; const view = new DataView(data.buffer, data.byteOffset);
  if (view.getUint32(crcStart, false) !== crc32(data.subarray(0, crcStart))) throw new Error('XVG checksum mismatch');
  const headerLen = view.getUint16(4, false); if (headerLen < HEADER_LEN || headerLen > crcStart) throw new Error('Invalid XVG header length');
  let offset = headerLen, paths = [];
  while (offset < crcStart) { if (offset + 5 > crcStart) throw new Error('Truncated XVG section header'); const id = data[offset++]; const length = view.getUint32(offset, true); offset += 4; if (offset + length > crcStart) throw new Error('Truncated XVG section payload'); if (id === SECTION_VECTOR) paths = JSON.parse(new TextDecoder().decode(data.subarray(offset, offset + length))); offset += length; }
  return { width: view.getUint16(6, true), height: view.getUint16(8, true), paths };
}
export function hydrateEditorState(state, decoded, filename) {
  state.canvasWidth = decoded.width; state.canvasHeight = decoded.height; if (state.canvas) { state.canvas.width = decoded.width; state.canvas.height = decoded.height; }
  state.paths = (decoded.paths || []).map((p, index) => ({ id: crypto.randomUUID ? crypto.randomUUID() : `path-${Date.now()}-${index}`, type: 'path', data: p.original_svg || '', style: p.style || normalizeStyle(), tx: p.tf?.[4] || 0, ty: p.tf?.[5] || 0, visible: true, locked: false, layerIndex: p.layer_id || 0 }));
  state.selectedPaths = []; state.selectedImages = []; state.currentFilename = filename; state.isModified = false; window.XVGSystem?.renderCanvas?.();
}
export async function saveFile(filename = null) { const state = stateOf(); const name = filename || state.currentFilename || 'untitled.xvg'; const bytes = encodeEditorState(state); const url = URL.createObjectURL(new Blob([bytes], { type: 'application/octet-stream' })); const link = document.createElement('a'); link.href = url; link.download = name.endsWith('.xvg') ? name : `${name}.xvg`; document.body.appendChild(link); link.click(); link.remove(); URL.revokeObjectURL(url); state.currentFilename = link.download; state.isModified = false; saveToLocalStorage(state); notify('success', `Saved ${state.currentFilename}`); }
export async function saveFileAs() { const state = stateOf(); const name = window.prompt('Save as:', state.currentFilename || 'untitled.xvg'); if (name) await saveFile(name); }
export async function openFile() { const input = document.createElement('input'); input.type = 'file'; input.accept = '.xvg'; input.onchange = async () => { const file = input.files?.[0]; if (!file) return; hydrateEditorState(stateOf(), decodeEditorState(new Uint8Array(await file.arrayBuffer())), file.name); notify('success', `Loaded ${file.name}`); }; input.click(); }
export function newFile() { const state = stateOf(); if (state.isModified && !window.confirm('You have unsaved changes. Create a new file anyway?')) return; state.paths = []; state.images = []; state.selectedPaths = []; state.selectedImages = []; state.currentFilename = 'untitled.xvg'; state.isModified = false; window.XVGSystem?.renderCanvas?.(); notify('info', 'New file created'); }
export function saveToLocalStorage(state = stateOf()) { localStorage.setItem('xvg-autosave-v3', JSON.stringify({ state, savedAt: Date.now() })); }
export function restoreFromLocalStorage() { const raw = localStorage.getItem('xvg-autosave-v3'); if (!raw) return false; const saved = JSON.parse(raw); if (!saved.state || !window.confirm('Restore the autosaved session?')) return false; Object.assign(stateOf(), saved.state); window.XVGSystem?.renderCanvas?.(); notify('success', 'Autosaved session restored'); return true; }
export function initializeFileOperations() { Object.assign(window, { saveFile, saveFileAs, openFile, newFile, encodeEditorState, decodeEditorState }); window.addEventListener('load', () => { try { restoreFromLocalStorage(); } catch (error) { console.warn('[FileOps] Autosave restore skipped:', error); } }, { once: true }); }
