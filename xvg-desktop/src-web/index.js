import { initializeCollaboration } from '../pkg/xvg-collaboration.js';
import { initializeFileOperations } from '../pkg/xvg-file-operations.js';
import { initializeTools } from '../pkg/xvg-tools.js';
import { initializeTauriAdapter } from './tauri-adapter.js';

const isTauri = Boolean(window.__TAURI__);

function startDesktopIntegrations() {
    // xvg-core.js owns the editor instance and starts it from its own DOM-ready
    // handler. Do not construct a second editor here.
    if (window.XVGSystem) initializeTools(window.XVGSystem);
    initializeFileOperations();
    if (isTauri) initializeTauriAdapter();
    initializeCollaboration();
    window.dispatchEvent(new CustomEvent('xvg-desktop-ready', {
        detail: { tauri: isTauri },
    }));
}

if (document.readyState === 'loading') {
    document.addEventListener('DOMContentLoaded', startDesktopIntegrations, { once: true });
} else {
    startDesktopIntegrations();
}
