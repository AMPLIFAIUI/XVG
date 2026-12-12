import init, { XVGRuntime } from '../modules/xvg_wasm.js';
import '../pkg/xvg-utilities.js';
import '../pkg/xvg-tools.js';
import '../pkg/xvg-file-operations.js';
import '../pkg/xvg-collaboration.js';
import '../pkg/xvg-core.js';

async function startXVGEditor() {
  try {
    await init();
    window.XVGRuntime = XVGRuntime;
    console.log('WebAssembly module initialized successfully.');
  } catch (error) {
    console.error('Failed to initialize WebAssembly module:', error);
  }
}

document.addEventListener('DOMContentLoaded', startXVGEditor, { once: true });
