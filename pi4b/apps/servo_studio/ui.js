/**
 * Overlander 4 Touch Controller - Servo Calibration Studio App Module
 */

import {
    isStudioRunning,
    setIsStudioRunning
} from '/js/state.js';

import * as api from '/js/api.js?v=4.5';
import { openAppsSubView } from '/js/ui.js?v=4.5';

// ==========================================
// UI Rendering Functions
// ==========================================

export function updateServoStudioButtons() {
    const studioBtn = document.getElementById('studioBtn');
    const studioBtnText = document.getElementById('studioBtnText');
    const studioBtnSub = document.getElementById('studioBtnSub');
    const studioBadge = document.getElementById('studioBadge');
    if (studioBtn) {
        studioBtn.style.borderColor = isStudioRunning ? '#00ff66' : '#ffaa00';
        studioBtn.style.color = isStudioRunning ? '#00ff66' : '#ffffff';
        studioBtn.style.background = isStudioRunning ? 'rgba(0, 255, 102, 0.15)' : '#181818';
        if (studioBtnText) studioBtnText.innerText = isStudioRunning ? 'STOP SERVO STUDIO' : 'START SERVO STUDIO';
        if (studioBtnSub) {
            studioBtnSub.innerText = isStudioRunning ? '(STUDIO RUNNING - PORT 8086)' : '(CALIBRATION ON PORT 8086)';
            studioBtnSub.style.color = isStudioRunning ? '#aaffcc' : '#ffcc88';
        }
    }
    if (studioBadge) {
        studioBadge.innerText = isStudioRunning ? 'RUNNING' : 'STOPPED';
        studioBadge.style.color = isStudioRunning ? '#00ff66' : '#888888';
        studioBadge.style.background = isStudioRunning ? '#113311' : '#222222';
    }
    const studioUrlLink = document.getElementById('studioUrlLink');
    const studioOpenBtn = document.getElementById('studioOpenBtn');
    if (studioUrlLink || studioOpenBtn) {
        const host = window.location.hostname;
        if (!host) {
            throw new Error("window.location.hostname unavailable for studio URL resolution");
        }
        const studioUrl = `http://${host}:8086`;
        if (studioUrlLink) {
            studioUrlLink.href = studioUrl;
            studioUrlLink.innerText = studioUrl;
        }
        if (studioOpenBtn) {
            studioOpenBtn.href = studioUrl;
            studioOpenBtn.style.display = isStudioRunning ? 'inline-flex' : 'none';
        }
    }

    const badgeStudio = document.getElementById('badgeStudio');
    if (badgeStudio) {
        badgeStudio.innerText = isStudioRunning ? 'RUNNING' : 'IDLE';
        const card = document.getElementById('launchStudioBtn');
        if (card) {
            if (isStudioRunning) card.classList.add('running');
            else card.classList.remove('running');
        }
    }
}

// ==========================================
// Action & Controller Functions
// ==========================================

export function toggleServoStudio() {
    const action = isStudioRunning ? 'stop' : 'start';
    const btn = document.getElementById('studioBtn');
    const txt = document.getElementById('studioBtnText');
    if (btn) {
        btn.style.borderColor = '#ffaa00';
        btn.style.color = '#ffaa00';
        if (txt) txt.innerText = action === 'stop' ? 'STOPPING...' : 'STARTING...';
    }
    setIsStudioRunning(action === 'start');
    api.sendServoStudioToggle(action).catch(err => console.debug('[UI Dispatch]', err));
}

// ==========================================
// Event Listener Bindings
// ==========================================

export function bindServoStudioEvents() {
    const studioBackBtn = document.getElementById('studioBackBtn');
    const studioBtn = document.getElementById('studioBtn');

    if (studioBackBtn) studioBackBtn.addEventListener('click', () => openAppsSubView('launcher'));
    if (studioBtn) studioBtn.addEventListener('click', () => toggleServoStudio());
}
