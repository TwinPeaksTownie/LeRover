/**
 * Overlander 4 Touch Controller - Voice Listener (listener_app) UI & Controller Module
 */

import {
    isListenerAppRunning,
    setIsListenerAppRunning
} from '/js/state.js';

import * as api from '/js/api.js?v=4.5';
import { openAppsSubView, renderButtonStates, setHeaderAlert } from '/js/ui.js?v=4.5';

// ==========================================
// UI Rendering Functions
// ==========================================

export function updateListenerButtons() {
    const listenerAppToggleBtn = document.getElementById('listenerAppToggleBtn');
    const listenerAppToggleBtnText = document.getElementById('listenerAppToggleBtnText');
    const listenerAppToggleBtnSub = document.getElementById('listenerAppToggleBtnSub');
    if (listenerAppToggleBtn) {
        listenerAppToggleBtn.style.borderColor = isListenerAppRunning ? '#00f2fe' : '#444444';
        listenerAppToggleBtn.style.color = isListenerAppRunning ? '#9dfbfa' : '#ffffff';
        listenerAppToggleBtn.style.background = isListenerAppRunning ? 'linear-gradient(135deg, #0e3538, #051d1f)' : '#181818';
        if (listenerAppToggleBtnText) listenerAppToggleBtnText.innerText = isListenerAppRunning ? '🛑 STOP LISTENER APP' : '👂 START LISTENER APP';
        if (listenerAppToggleBtnSub) {
            listenerAppToggleBtnSub.innerText = isListenerAppRunning ? 'Voice Hotword & Speech Pipeline Active' : 'Voice Hotword & Speech-to-Intent Pipeline';
            listenerAppToggleBtnSub.style.color = isListenerAppRunning ? '#9dfbfa' : '#888';
        }
    }

    const badgeListener = document.getElementById('badgeListener');
    if (badgeListener) {
        badgeListener.innerText = isListenerAppRunning ? 'RUNNING' : 'IDLE';
        const card = document.getElementById('launchListenerBtn');
        if (card) {
            if (isListenerAppRunning) card.classList.add('running');
            else card.classList.remove('running');
        }
    }
}

export function renderListenerTracks(query, tracks, selectedIndex, stateStr, transcriptStr, actionStr) {
    const transcriptEl = document.getElementById('listenerTranscriptDisplay');
    if (transcriptEl) {
        if (typeof transcriptStr === 'string' && transcriptStr.trim().length > 0 && transcriptStr !== '(none)') {
            transcriptEl.innerText = `"${transcriptStr}"`;
            transcriptEl.style.color = '#ffffff';
        } else {
            transcriptEl.innerText = '(none)';
            transcriptEl.style.color = '#888888';
        }
    }

    const actionEl = document.getElementById('listenerActionDisplay');
    if (actionEl) {
        const act = (typeof actionStr === 'string' && actionStr.trim().length > 0) ? actionStr : 'Awaiting voice command';
        actionEl.innerText = act;
        if (act === 'No action taken') {
            actionEl.className = 'action-badge badge-unmatched';
        } else if (act === 'Awaiting voice command') {
            actionEl.className = 'action-badge badge-idle';
        } else {
            actionEl.className = 'action-badge badge-success';
        }
    }

    const queryEl = document.getElementById('listenerQueryDisplay');
    if (queryEl) {
        if (typeof query === 'string' && query.length > 0) {
            queryEl.innerText = `"${query}"`;
        } else {
            queryEl.innerText = '(speak "download [song] by [artist]")';
        }
    }

    const stateEl = document.getElementById('listenerStateText');
    const pillEl = document.getElementById('listenerStatusPill');
    if (stateEl && typeof stateStr === 'string') {
        stateEl.innerText = stateStr;
    }
    if (pillEl && typeof stateStr === 'string') {
        if (stateStr === 'SELECTING') {
            pillEl.style.borderColor = '#00ff66';
            pillEl.style.color = '#00ff66';
            pillEl.style.background = 'rgba(0, 255, 102, 0.15)';
        } else if (stateStr === 'ANALYZING') {
            pillEl.style.borderColor = '#d533ff';
            pillEl.style.color = '#f2a8ff';
            pillEl.style.background = 'rgba(213, 51, 255, 0.25)';
        } else if (stateStr === 'ERROR') {
            pillEl.style.borderColor = '#ff3344';
            pillEl.style.color = '#ff3344';
            pillEl.style.background = 'rgba(255, 51, 68, 0.15)';
        } else {
            pillEl.style.borderColor = '#00f2fe';
            pillEl.style.color = '#9dfbfa';
            pillEl.style.background = '#091a1c';
        }
    }

    const macBtn = document.getElementById('listenerAnalyzeMacBtn');
    if (macBtn) {
        if (stateStr === 'SELECTING' && Array.isArray(tracks) && tracks.length > 0) {
            macBtn.style.display = 'flex';
            macBtn.disabled = false;
            macBtn.innerText = '⚡ ANALYZE ON MAC';
        } else if (stateStr === 'ANALYZING') {
            macBtn.style.display = 'flex';
            macBtn.disabled = true;
            macBtn.innerText = '⌛ ANALYZING ON MAC...';
        } else {
            macBtn.style.display = 'none';
        }
    }

    const emptyEl = document.getElementById('listenerEmptyState');
    if (!Array.isArray(tracks) || tracks.length === 0) {
        if (emptyEl) emptyEl.style.display = 'flex';
        if (macBtn) macBtn.style.display = 'none';
        for (let i = 0; i < 4; i++) {
            const rowBtn = document.getElementById(`listenerTrackRow${i}`);
            if (rowBtn) rowBtn.style.display = 'none';
        }
        return;
    }

    if (emptyEl) emptyEl.style.display = 'none';

    for (let i = 0; i < 4; i++) {
        const rowBtn = document.getElementById(`listenerTrackRow${i}`);
        if (!rowBtn) continue;
        if (i >= tracks.length) {
            rowBtn.style.display = 'none';
            continue;
        }
        const item = tracks[i];
        if (!item || typeof item !== 'object') {
            rowBtn.style.display = 'none';
            continue;
        }

        rowBtn.style.display = 'flex';
        const isSelected = (i === selectedIndex);
        if (isSelected) {
            rowBtn.style.borderColor = '#00f2fe';
            rowBtn.style.background = 'linear-gradient(90deg, rgba(0, 242, 254, 0.25), #0c1b1e)';
            rowBtn.style.boxShadow = '0 0 14px rgba(0, 242, 254, 0.45)';
        } else {
            rowBtn.style.borderColor = '#19464d';
            rowBtn.style.background = '#0c1b1e';
            rowBtn.style.boxShadow = 'none';
        }

        const titleEl = rowBtn.querySelector('.track-row-title');
        const metaEl = rowBtn.querySelector('.track-row-meta');
        const badgeEl = rowBtn.querySelector('.track-row-badge');

        if (titleEl && item.title) {
            titleEl.innerText = item.title;
        }
        if (metaEl && item.uploader) {
            metaEl.innerText = `${i + 1}. ${item.uploader}`;
        }
        if (badgeEl && item.duration) {
            badgeEl.innerText = item.duration;
        }
    }
}

// ==========================================
// Action & Controller Functions
// ==========================================

export function toggleListenerApp() {
    const action = isListenerAppRunning ? 'stop' : 'start';
    const btn = document.getElementById('listenerAppToggleBtn');
    const txt = document.getElementById('listenerAppToggleBtnText');
    if (btn) {
        btn.style.opacity = '0.5';
        if (txt) txt.innerText = action === 'start' ? '⌛ STARTING...' : '⌛ STOPPING...';
    }
    if (action === 'start') {
        api.sendAppStart('listener_app')
            .then(r => r.json())
            .then(d => {
                if (d.running !== undefined) setIsListenerAppRunning(d.running);
                if (btn) btn.style.opacity = '1.0';
                renderButtonStates();
            })
            .catch(() => {
                if (btn) btn.style.opacity = '1.0';
                setHeaderAlert('START FAILED');
                api.sendPlaySound({ event: 'incorrect', stop_previous: false, delay_sec: 0.0, wav_path: '' })
                    .catch(soundErr => console.error('Audio cue dispatch failed:', soundErr));
            });
    } else {
        api.sendAppStop('listener_app')
            .then(r => r.json())
            .then(() => {
                setIsListenerAppRunning(false);
                if (btn) btn.style.opacity = '1.0';
                renderButtonStates();
            })
            .catch(() => {
                if (btn) btn.style.opacity = '1.0';
                setHeaderAlert('STOP FAILED');
                api.sendPlaySound({ event: 'incorrect', stop_previous: false, delay_sec: 0.0, wav_path: '' })
                    .catch(soundErr => console.error('Audio cue dispatch failed:', soundErr));
            });
    }
}

export function selectListenerTrack(index) {
    const rowBtn = document.getElementById(`listenerTrackRow${index}`);
    if (rowBtn) {
        rowBtn.style.opacity = '0.5';
    }
    for (let i = 0; i < 4; i++) {
        const r = document.getElementById(`listenerTrackRow${i}`);
        if (r) {
            if (i === index) {
                r.style.borderColor = '#00f2fe';
                r.style.background = 'linear-gradient(90deg, rgba(0, 242, 254, 0.25), #0c1b1e)';
                r.style.boxShadow = '0 0 14px rgba(0, 242, 254, 0.45)';
            } else {
                r.style.borderColor = '#19464d';
                r.style.background = '#0c1b1e';
                r.style.boxShadow = 'none';
            }
        }
    }
    const macBtn = document.getElementById('listenerAnalyzeMacBtn');
    if (macBtn) {
        macBtn.style.display = 'flex';
        macBtn.disabled = false;
        macBtn.innerText = '⚡ ANALYZE ON MAC';
    }

    api.sendListenerSelect(index)
        .then(r => r.json())
        .then(() => {
            if (rowBtn) rowBtn.style.opacity = '1.0';
            api.sendPlaySound({ event: 'correct', stop_previous: false, delay_sec: 0.0, wav_path: '' })
                .catch(soundErr => console.error('Audio cue dispatch failed:', soundErr));
        })
        .catch(() => {
            if (rowBtn) rowBtn.style.opacity = '1.0';
            api.sendPlaySound({ event: 'incorrect', stop_previous: false, delay_sec: 0.0, wav_path: '' })
                .catch(soundErr => console.error('Audio cue dispatch failed:', soundErr));
        });
}

export function triggerListenerAnalyze() {
    const macBtn = document.getElementById('listenerAnalyzeMacBtn');
    if (macBtn) {
        macBtn.disabled = true;
        macBtn.innerText = '⌛ ANALYZING ON MAC...';
    }
    let selectedIdx = 0;
    for (let i = 0; i < 4; i++) {
        const r = document.getElementById(`listenerTrackRow${i}`);
        if (r && r.style.boxShadow && r.style.boxShadow !== 'none') {
            selectedIdx = i;
            break;
        }
    }
    api.sendListenerAnalyze(selectedIdx)
        .then(r => r.json())
        .then(() => {
            api.sendPlaySound({ event: 'correct', stop_previous: false, delay_sec: 0.0, wav_path: '' })
                .catch(soundErr => console.error('Audio cue dispatch failed:', soundErr));
        })
        .catch(err => {
            console.error('Trigger analyze failed:', err);
            if (macBtn) {
                macBtn.disabled = false;
                macBtn.innerText = '⚡ ANALYZE ON MAC';
            }
            api.sendPlaySound({ event: 'incorrect', stop_previous: false, delay_sec: 0.0, wav_path: '' })
                .catch(soundErr => console.error('Audio cue dispatch failed:', soundErr));
        });
}

// ==========================================
// Event Listener Bindings
// ==========================================

export function bindListenerEvents() {
    const listenerBackBtn = document.getElementById('listenerBackBtn');
    const listenerAppToggleBtn = document.getElementById('listenerAppToggleBtn');
    if (listenerBackBtn) listenerBackBtn.addEventListener('click', () => openAppsSubView('launcher'));
    if (listenerAppToggleBtn) listenerAppToggleBtn.addEventListener('click', () => toggleListenerApp());

    for (let i = 0; i < 4; i++) {
        const rowBtn = document.getElementById(`listenerTrackRow${i}`);
        if (rowBtn) {
            rowBtn.addEventListener('click', () => selectListenerTrack(i));
        }
    }

    const listenerAnalyzeMacBtn = document.getElementById('listenerAnalyzeMacBtn');
    if (listenerAnalyzeMacBtn) {
        listenerAnalyzeMacBtn.addEventListener('click', () => triggerListenerAnalyze());
    }
}
