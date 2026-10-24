/**
 * Overlander 4 Touch Controller - Scene Manager Client (scene_client_app) UI & Controller Module
 */

import {
    isSceneClientAppRunning,
    setIsSceneClientAppRunning
} from '/js/state.js';

import * as api from '/js/api.js?v=4.5';
import { openAppsSubView, renderButtonStates, setHeaderAlert } from '/js/ui.js?v=4.5';

// ==========================================
// UI Rendering Functions
// ==========================================

export function updateSceneClientButtons() {
    const toggleBtn = document.getElementById('sceneClientToggleBtn');
    const toggleBtnText = document.getElementById('sceneClientToggleBtnText');
    const toggleBtnSub = document.getElementById('sceneClientToggleBtnSub');
    if (toggleBtn) {
        toggleBtn.style.borderColor = isSceneClientAppRunning ? '#00ff66' : '#444444';
        toggleBtn.style.color = isSceneClientAppRunning ? '#aaffcc' : '#ffffff';
        toggleBtn.style.background = isSceneClientAppRunning ? 'linear-gradient(135deg, #0b3820, #051d10)' : '#181818';
        if (toggleBtnText) {
            toggleBtnText.innerText = isSceneClientAppRunning ? '🛑 STOP SCENE CLIENT' : '🎬 START SCENE CLIENT';
        }
        if (toggleBtnSub) {
            toggleBtnSub.innerText = isSceneClientAppRunning
                ? 'Scene Actor Active • Listening on ws://192.168.0.194:1025/ws'
                : 'WebSocket Scene Actor Endpoint (ws://192.168.0.194:1025/ws)';
            toggleBtnSub.style.color = isSceneClientAppRunning ? '#88ffbb' : '#888888';
        }
    }
}

export function updateSceneClientTelemetry(scData) {
    if (!scData || typeof scData !== 'object') {
        return;
    }

    const wsConnected = Boolean(scData.ws_connected);
    const stateStr = (typeof scData.state === 'string' && scData.state.length > 0)
        ? scData.state
        : (isSceneClientAppRunning ? 'CONNECTING' : 'IDLE');

    const stateEl = document.getElementById('sceneClientStateText');
    const pillEl = document.getElementById('sceneClientStatusPill');
    if (stateEl) {
        stateEl.innerText = stateStr;
    }
    if (pillEl) {
        if (stateStr === 'PLAYING') {
            pillEl.style.borderColor = '#ff00cc';
            pillEl.style.color = '#ff99ee';
            pillEl.style.background = 'rgba(255, 0, 204, 0.22)';
        } else if (stateStr === 'READY' || stateStr === 'STAGED') {
            pillEl.style.borderColor = '#00ff66';
            pillEl.style.color = '#00ff66';
            pillEl.style.background = 'rgba(0, 255, 102, 0.15)';
        } else if (stateStr === 'RECONNECTING') {
            pillEl.style.borderColor = '#ffaa00';
            pillEl.style.color = '#ffaa00';
            pillEl.style.background = 'rgba(255, 170, 0, 0.15)';
        } else {
            pillEl.style.borderColor = '#00e5ff';
            pillEl.style.color = '#00e5ff';
            pillEl.style.background = '#091a24';
        }
    }

    const wsDot = document.getElementById('sceneClientWsDot');
    const wsBadge = document.getElementById('sceneClientWsBadge');
    const speakerName = (typeof scData.speaker === 'string' && scData.speaker.length > 0) ? scData.speaker : 'rover';
    if (wsDot) {
        wsDot.className = wsConnected ? 'status-led led-green' : (isSceneClientAppRunning ? 'status-led led-amber' : 'status-led led-red');
    }
    if (wsBadge) {
        wsBadge.innerText = wsConnected
            ? `HUB CONNECTED (${speakerName.toUpperCase()})`
            : (isSceneClientAppRunning ? `CONNECTING TO HUB (${speakerName.toUpperCase()})...` : `HUB DISCONNECTED (${speakerName.toUpperCase()})`);
        wsBadge.style.color = wsConnected ? '#00ff66' : (isSceneClientAppRunning ? '#ffaa00' : '#888888');
    }

    const queueBadge = document.getElementById('sceneClientQueueBadge');
    if (queueBadge) {
        const staged = typeof scData.staged_count === 'number' ? scData.staged_count : 0;
        const done = typeof scData.turns_completed === 'number' ? scData.turns_completed : 0;
        const resets = typeof scData.reset_count === 'number' ? scData.reset_count : 0;
        queueBadge.innerText = `QUEUE: ${staged} STAGED | ${done} DONE | ${resets} RESETS`;
    }

    const moodEl = document.getElementById('sceneClientMoodVal');
    if (moodEl && typeof scData.last_mood === 'string') {
        moodEl.innerText = scData.last_mood.toUpperCase();
    }

    const gestureEl = document.getElementById('sceneClientGestureVal');
    if (gestureEl && typeof scData.last_gesture_label === 'string') {
        gestureEl.innerText = scData.last_gesture_label.toUpperCase();
    }

    const soundEl = document.getElementById('sceneClientSoundVal');
    if (soundEl && typeof scData.last_sound_event === 'string') {
        soundEl.innerText = scData.last_sound_event;
    }

    const textEl = document.getElementById('sceneClientTextDisplay');
    if (textEl) {
        if (typeof scData.last_text === 'string' && scData.last_text.length > 0) {
            textEl.innerText = scData.last_text;
            textEl.style.color = stateStr === 'PLAYING' ? '#00ff66' : '#ffffff';
        } else {
            textEl.innerText = 'Waiting for Scene Manager Hub...';
            textEl.style.color = '#888888';
        }
    }
}

// ==========================================
// Action & Controller Functions
// ==========================================

export function toggleSceneClientApp() {
    const action = isSceneClientAppRunning ? 'stop' : 'start';
    const btn = document.getElementById('sceneClientToggleBtn');
    const txt = document.getElementById('sceneClientToggleBtnText');
    if (btn) {
        btn.style.opacity = '0.5';
        if (txt) {
            txt.innerText = action === 'start' ? '⌛ STARTING SCENE CLIENT...' : '⌛ STOPPING SCENE CLIENT...';
        }
    }
    if (action === 'start') {
        api.sendAppStart('scene_client_app')
            .then(r => r.json())
            .then(d => {
                if (d && d.status === 'started') {
                    setIsSceneClientAppRunning(true);
                }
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
        api.sendAppStop('scene_client_app')
            .then(r => r.json())
            .then(() => {
                setIsSceneClientAppRunning(false);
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

export function triggerSceneClientTestReaction(mood, soundEvent, label, btnEl) {
    if (btnEl) {
        btnEl.style.opacity = '0.55';
    }
    api.sendSceneClientTestReaction({ mood, sound_event: soundEvent, label })
        .then(r => r.json())
        .then(() => {
            if (btnEl) btnEl.style.opacity = '1.0';
        })
        .catch(err => {
            console.error('Scene test reaction failed:', err);
            if (btnEl) btnEl.style.opacity = '1.0';
            setHeaderAlert('REACTION ERROR');
        });
}

// ==========================================
// Event Listener Bindings
// ==========================================

export function bindSceneClientEvents() {
    const backBtn = document.getElementById('sceneClientBackBtn');
    const toggleBtn = document.getElementById('sceneClientToggleBtn');
    if (backBtn) backBtn.addEventListener('click', () => openAppsSubView('launcher'));
    if (toggleBtn) toggleBtn.addEventListener('click', () => toggleSceneClientApp());

    for (let i = 0; i < 8; i++) {
        const testBtn = document.getElementById(`sceneTestBtn${i}`);
        if (testBtn) {
            testBtn.addEventListener('click', () => {
                const mood = testBtn.dataset.mood || 'neutral';
                const sound = testBtn.dataset.sound || 'smw_message_block';
                const label = testBtn.dataset.label || mood;
                triggerSceneClientTestReaction(mood, sound, label, testBtn);
            });
        }
    }
}
