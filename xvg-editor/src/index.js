import init, * as wasm from '../modules/xvg_wasm.js';
import '../pkg/xvg-utilities.js';
import { xvgCoreRuntime } from '../pkg/xvg-core.js';
void xvgCoreRuntime;
import { initializeTools } from '../pkg/xvg-tools.js';
import { initializeFileOperations } from '../pkg/xvg-file-operations.js';
import { initializeCollaboration } from '../pkg/xvg-collaboration.js';

async function startXVGEditor() {
  try {
    await init('./modules/xvg_wasm_bg.wasm');
    window.xvg_wasm = wasm;
    window.XVGRuntime = wasm.XVGRuntime;
    window.XVGFile = wasm.XVGFile;
    const system = window.XVGSystem;
    if (!system) throw new Error('XVG core did not initialize XVGSystem');
    initializeTools(system);
    initializeFileOperations();
    initializeCollaboration();
    window.dispatchEvent(new CustomEvent('xvg-engine-ready', { detail: { wasm: true } }));
    console.info('[XVG] editor initialized');
  } catch (error) {
    window.dispatchEvent(new CustomEvent('xvg-engine-ready', { detail: { wasm: false, error: error.message } }));
    console.error('[XVG] initialization failed:', error);
  }
}

if (document.readyState === 'loading') document.addEventListener('DOMContentLoaded', startXVGEditor, { once: true });
else startXVGEditor();
