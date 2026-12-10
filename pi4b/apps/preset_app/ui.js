/**
 * Overlander 4 Touch Controller - Piranha Pose (preset_app) UI & Controller Module
 */

import {
    isClackPoseRunning,
    setIsClackPoseRunning,
    currentAppsMode,
    setCurrentAppsMode,
    currentPresetsPage,
    setCurrentPresetsPage,
    currentPresetMode,
    setCurrentPresetMode,
    isOverwriteModeActive,
    setIsOverwriteModeActive,
    cachedPresetsList,
    setCachedPresetsList,
    lastPresetsJsonStr,
    setLastPresetsJsonStr,
    isFetchingPresets,
    setIsFetchingPresets,
    currentConfig,
    setConfigSettlingLock,
    updateConfigKey
} from '/js/state.js';

import * as api from '/js/api.js?v=4.5';
import { openAppsSubView, renderButtonStates, updateConfigUI } from '/js/ui.js?v=4.5';

// ==========================================
// UI Rendering Functions
// ==========================================

export function updatePiranhaPoseButtons() {
    const clackPoseBtn = document.getElementById('clackPoseBtn');
    const clackPoseBadge = document.getElementById('clackPoseBadge');
    if (clackPoseBtn) {
        const clackPoseBtnText = document.getElementById('clackPoseBtnText');
        const clackPoseBtnSub = document.getElementById('clackPoseBtnSub');
        clackPoseBtn.style.borderColor = isClackPoseRunning ? '#00ff66' : '#444444';
        clackPoseBtn.style.color = isClackPoseRunning ? '#00ff66' : '#ffffff';
        clackPoseBtn.style.background = isClackPoseRunning ? 'rgba(0, 255, 102, 0.15)' : '#181818';
        if (clackPoseBtnText) clackPoseBtnText.innerText = isClackPoseRunning ? '🛑 STOP PIRANHA POSE' : '🪴 START PIRANHA POSE';
        if (clackPoseBtnSub) {
            clackPoseBtnSub.innerText = isClackPoseRunning ? 'Listening & Sequences Active' : 'Presets, Sequences & Clacks';
            clackPoseBtnSub.style.color = isClackPoseRunning ? '#aaffcc' : '#aaa';
        }
    }
    if (clackPoseBadge) {
        clackPoseBadge.innerText = isClackPoseRunning ? 'LISTENING' : 'STOPPED';
        clackPoseBadge.style.color = isClackPoseRunning ? '#00ff66' : '#888888';
        clackPoseBadge.style.background = isClackPoseRunning ? '#113311' : '#222222';
    }

    const seqPlayBtn = document.getElementById('seqPlayBtn');
    if (seqPlayBtn) {
        if (isClackPoseRunning) {
            seqPlayBtn.style.opacity = '1.0';
            seqPlayBtn.style.filter = 'none';
        } else {
            seqPlayBtn.style.opacity = '0.55';
            seqPlayBtn.style.filter = 'grayscale(0.4)';
        }
    }

    const badgeClacker = document.getElementById('badgeClacker');
    if (badgeClacker) {
        badgeClacker.innerText = isClackPoseRunning ? 'RUNNING' : 'IDLE';
        const card = document.getElementById('launchClackerBtn');
        if (card) {
            if (isClackPoseRunning) card.classList.add('running');
            else card.classList.remove('running');
        }
    }
}

export function updatePiranhaPoseTelemetry(data, servoDict) {
    const cpData = data.clack_pose || {};
    const peakEl = document.getElementById('clackPeakDisplay');
    const noiseEl = document.getElementById('clackNoiseDisplay');
    const threshEl = document.getElementById('clackThreshDisplay');
    if (peakEl) {
        if (cpData.current_mag !== undefined) peakEl.innerText = Number(cpData.current_mag).toFixed(2) + 'G';
        else if (cpData.current_peak !== undefined) peakEl.innerText = cpData.current_peak;
    }
    if (noiseEl) {
        if (cpData.baseline !== undefined) noiseEl.innerText = Number(cpData.baseline).toFixed(2) + 'G';
        else if (cpData.noise_floor !== undefined) noiseEl.innerText = cpData.noise_floor;
    }
    if (threshEl) {
        if (cpData.threshold !== undefined) threshEl.innerText = Number(cpData.threshold).toFixed(1) + 'G';
        else if (cpData.peak_threshold !== undefined) threshEl.innerText = cpData.peak_threshold;
    }

    if (servoDict) {
        for (let i = 1; i <= 8; i++) {
            const s = servoDict[i];
            const el = document.getElementById('telemServo' + i);
            let valText = '--';
            let valColor = '#666';

            if (s) {
                if (i <= 6) {
                    const norm = (s.normalized !== undefined && s.normalized !== null) ? s.normalized : s.norm;
                    if (norm !== undefined && norm !== null) {
                        let dispPct = Number(norm);
                        if (i <= 5) {
                            dispPct = (dispPct + 100) / 2.0;
                        }
                        dispPct = Math.max(0, Math.min(100, dispPct));
                        valText = dispPct.toFixed(0) + '%';
                        valColor = (i === 6) ? '#ff00cc' : '#00ff66';
                    }
                } else if (i === 7) {
                    const deg = (s.deg !== undefined && s.deg !== null) ? s.deg : '--';
                    const sign = Number(deg) > 0 ? '+' : '';
                    valText = deg !== '--' ? (sign + deg + '°') : '--';
                    valColor = '#ffaa00';
                } else if (i === 8) {
                    valText = (s.pos !== undefined && s.pos !== null) ? s.pos : '--';
                    valColor = '#00e5ff';
                }
            }

            if (el && el.innerText !== valText) {
                el.innerText = valText;
                el.style.color = valColor;
            }
        }
    }
}

export function switchAppsMode(mode) {
    setCurrentAppsMode(mode);
    try { localStorage.setItem('apps_mode', mode); } catch(e) { console.debug('[UI Catch]', e); }
    const controlsEl = document.getElementById('appsModeControls');
    const presetsEl = document.getElementById('appsModePresets');
    if (mode === 'presets') {
        if (controlsEl) controlsEl.style.display = 'none';
        if (presetsEl) presetsEl.style.display = 'flex';
        setCurrentPresetsPage(1);
    } else {
        if (controlsEl) controlsEl.style.display = 'flex';
        if (presetsEl) presetsEl.style.display = 'none';
    }
}

function getPresetModeLabel(mode) {
    return mode === 'angry' ? 'CALIBRATION' : String(mode || 'normal').toUpperCase();
}

export function setPresetsMode(mode) {
    const validModes = ['normal', 'demo', 'dance', 'scene', 'angry'];
    const cleanMode = validModes.includes(mode) ? mode : 'normal';
    setCurrentPresetMode(cleanMode);
    try { localStorage.setItem('preset_mode', cleanMode); } catch(e) { console.debug('[UI Catch]', e); }
    validModes.forEach(m => {
        const tab = document.getElementById('modeTab' + m.charAt(0).toUpperCase() + m.slice(1));
        if (tab) {
            if (m === cleanMode) {
                tab.style.background = m === 'scene' ? '#065f46' : '#004488';
                tab.style.border = m === 'scene' ? '2px solid #00ff66' : '2px solid #00e5ff';
                tab.style.color = '#ffffff';
            } else {
                tab.style.background = '#181818';
                tab.style.border = '2px solid #555555';
                tab.style.color = '#888888';
            }
        }
    });

    const seqBtn = document.getElementById('seqPlayBtn');
    if (seqBtn) {
        if (cleanMode === 'demo') {
            seqBtn.innerHTML = '☠️ 4-CLICK ATTACK DEMO';
            seqBtn.style.background = '#3b0d10';
            seqBtn.style.border = '2.5px solid #ff3344';
            seqBtn.style.color = '#ff4455';
        } else {
            seqBtn.innerHTML = `▶️ PLAY ${getPresetModeLabel(cleanMode)} SEQ`;
            seqBtn.style.background = '#0a3a1a';
            seqBtn.style.border = '2.5px solid #00ff66';
            seqBtn.style.color = '#00ff66';
        }
    }

    setCurrentPresetsPage(1);
}

export function toggleOverwriteMode() {
    setIsOverwriteModeActive(!isOverwriteModeActive);
    const btn = document.getElementById('overwriteModeBtn');
    const appsStatus = document.getElementById('appsStatus');
    if (btn) {
        if (isOverwriteModeActive) {
            btn.innerHTML = '⚠️ OVERWRITE: ON';
            btn.style.background = '#551100';
            btn.style.border = '2px solid #ff5500';
            btn.style.color = '#ffaa00';
            if (appsStatus) {
                appsStatus.innerText = 'OVERWRITE ACTIVE: CLICK SLOT TO REPLACE';
                appsStatus.style.color = '#ffaa00';
            }
        } else {
            btn.innerHTML = '✏️ OVERWRITE: OFF';
            btn.style.background = '#1c1c1c';
            btn.style.border = '2px solid #777777';
            btn.style.color = '#dddddd';
            if (appsStatus) {
                appsStatus.innerText = 'READY';
                appsStatus.style.color = '#00e5ff';
            }
        }
    }
    renderPresetsGrid();
}

export function getModeSlots(mode, presets) {
    const slots = [];
    if (mode === 'dance') {
        const danceDefs = [
            { key: 'stand', label: '1: STAND', num: 1 },
            { key: 'squat', label: '2: SQUAT', num: 2 },
            { key: 'tiptoe', label: '3: TIPTOE', num: 3 },
            { key: 'arch', label: '4: ARCH', num: 4 },
        ];
        danceDefs.forEach(d => {
            slots.push({
                key: d.key,
                label: d.label,
                num: d.num,
                isSaved: !!presets[d.key],
            });
        });
        for (let i = 5; i <= 11; i++) {
            const key = `pose_${i}`;
            slots.push({
                key: key,
                label: `${i}`,
                num: i,
                isSaved: !!presets[key],
            });
        }
    } else if (mode === 'scene') {
        const sceneDefs = [
            { key: 'stand', label: '1: STAND', num: 1 },
            { key: 'sit', label: '2: SIT', num: 2 },
            { key: 'squat', label: '3: SQUAT', num: 3 },
            { key: 'tiptoe', label: '4: TIPTOE', num: 4 },
            { key: 'arch', label: '5: ARCH', num: 5 },
            { key: 'tuck', label: '6: TUCK', num: 6 },
            { key: 'balloon_ready', label: '7: BALLOON READY', num: 7 },
            { key: 'balloon_strike', label: '8: BALLOON STRIKE', num: 8 },
        ];
        sceneDefs.forEach(d => {
            slots.push({
                key: d.key,
                label: d.label,
                num: d.num,
                isSaved: !!presets[d.key],
            });
        });
        for (let i = 9; i <= 11; i++) {
            const key = `pose_${i}`;
            slots.push({
                key: key,
                label: `${i}`,
                num: i,
                isSaved: !!presets[key],
            });
        }
    } else if (mode === 'demo') {
        const demoDefs = [
            { key: 'pose_1', label: '1: HOME', num: 1 },
            { key: 'lunge', label: '2: LUNGE', num: 2 },
            { key: 'ready', label: '3: READY', num: 3 },
            { key: 'roar', label: '4: ROAR', num: 4 },
        ];
        demoDefs.forEach(d => {
            slots.push({
                key: d.key,
                label: d.label,
                num: d.num,
                isSaved: !!presets[d.key],
            });
        });
        for (let i = 5; i <= 11; i++) {
            const key = `pose_${i}`;
            slots.push({
                key: key,
                label: `${i}`,
                num: i,
                isSaved: !!presets[key],
            });
        }
    } else {
        for (let i = 1; i <= 11; i++) {
            const key = `pose_${i}`;
            slots.push({
                key: key,
                label: `${i}`,
                num: i,
                isSaved: !!presets[key],
            });
        }
    }
    return slots;
}

export function renderPresetsGrid() {
    const container = document.getElementById('presetsGridContainer');
    if (!container) return;

    const presets = cachedPresetsList || {};
    const slots = getModeSlots(currentPresetMode, presets);

    let html = '';
    const btnBg = isOverwriteModeActive ? '#4a1500' : (isClackPoseRunning ? '#0066cc' : '#1e3f66');
    const btnBorder = isOverwriteModeActive ? '#ff5500' : (isClackPoseRunning ? '#3399ff' : '#2a5a88');
    const btnColor = isOverwriteModeActive ? '#ffaa00' : (isClackPoseRunning ? '#ffffff' : '#a0c4e8');
    const btnOpacity = isClackPoseRunning || isOverwriteModeActive ? '1.0' : '0.65';

    if (currentPresetsPage === 1) {
        slots.forEach(slot => {
            const isSaved = slot.isSaved;
            const displayLabel = isOverwriteModeActive ? `✏️ ${slot.label}` : slot.label;
            const fSize = slot.label.length > 3 ? '13px' : '22px';
            if (isSaved) {
                html += `<button class="btn-action preset-slot-btn" data-preset="${slot.key}" data-label="${slot.label}" style="background:${btnBg}; border:2.5px solid ${btnBorder}; color:${btnColor}; opacity:${btnOpacity}; font-size:${fSize}; font-weight:900; border-radius:8px; cursor:pointer; padding:2px;">${displayLabel}</button>`;
            } else if (isOverwriteModeActive) {
                html += `<button class="btn-action preset-slot-btn" data-preset="${slot.key}" data-label="${slot.label}" style="background:#2a1000; border:2px dashed #aa4400; color:#ff8833; font-size:${fSize}; font-weight:900; border-radius:8px; cursor:pointer; padding:2px;">+ ${slot.label}</button>`;
            } else {
                html += `<button class="btn-action preset-slot-btn" data-preset="${slot.key}" data-label="${slot.label}" disabled style="background:#181818; border:2px solid #3a3a3a; color:#777777; font-size:${fSize}; font-weight:900; border-radius:8px; cursor:not-allowed; padding:2px;">${slot.label}</button>`;
            }
        });

        let maxPoseNum = 0;
        for (const k of Object.keys(presets)) {
            if (k.startsWith('pose_')) {
                const num = parseInt(k.replace('pose_', ''), 10);
                if (!isNaN(num) && num > maxPoseNum) maxPoseNum = num;
            }
        }
        const hasNext = maxPoseNum >= 12;
        if (hasNext) {
            html += `<button class="btn-action preset-page-btn" data-page="2" style="background:#ff9900; border:2.5px solid #ffaa00; color:#000000; font-size:16px; font-weight:900; border-radius:8px; cursor:pointer;">Next ▶</button>`;
        } else {
            html += `<button class="btn-action" disabled style="background:#281808; border:2px solid #5a3810; color:#885520; font-size:16px; font-weight:900; border-radius:8px; cursor:not-allowed;">Next ▶</button>`;
        }
    } else {
        const startNum = 12 + (currentPresetsPage - 2) * 10;
        const endNum = 11 + (currentPresetsPage - 1) * 10;
        const nextStartNum = endNum + 1;

        for (let num = startNum; num <= startNum + 8; num++) {
            const key = `pose_${num}`;
            const isSaved = !!presets[key];
            const label = `${num}`;
            const displayLabel = isOverwriteModeActive ? `✏️ ${label}` : label;
            if (isSaved) {
                html += `<button class="btn-action preset-slot-btn" data-preset="${key}" data-label="${label}" style="background:${btnBg}; border:2.5px solid ${btnBorder}; color:${btnColor}; opacity:${btnOpacity}; font-size:22px; font-weight:900; border-radius:8px; cursor:pointer;">${displayLabel}</button>`;
            } else if (isOverwriteModeActive) {
                html += `<button class="btn-action preset-slot-btn" data-preset="${key}" data-label="${label}" style="background:#2a1000; border:2px dashed #aa4400; color:#ff8833; font-size:18px; font-weight:900; border-radius:8px; cursor:pointer;">+${label}</button>`;
            } else {
                html += `<button class="btn-action preset-slot-btn" data-preset="${key}" data-label="${label}" disabled style="background:#181818; border:2px solid #3a3a3a; color:#777777; font-size:22px; font-weight:900; border-radius:8px; cursor:not-allowed;">${label}</button>`;
            }
        }

        html += `<button class="btn-action preset-page-btn" data-page="${currentPresetsPage - 1}" style="background:#ff9900; border:2.5px solid #ffaa00; color:#000000; font-size:16px; font-weight:900; border-radius:8px; cursor:pointer;">◀ Prev</button>`;

        const num10 = endNum;
        const key10 = `pose_${num10}`;
        const isSaved10 = !!presets[key10];
        const label10 = `${num10}`;
        const displayLabel10 = isOverwriteModeActive ? `✏️ ${label10}` : label10;
        if (isSaved10) {
            html += `<button class="btn-action preset-slot-btn" data-preset="${key10}" data-label="${label10}" style="background:${btnBg}; border:2.5px solid ${btnBorder}; color:${btnColor}; opacity:${btnOpacity}; font-size:22px; font-weight:900; border-radius:8px; cursor:pointer;">${displayLabel10}</button>`;
        } else if (isOverwriteModeActive) {
            html += `<button class="btn-action preset-slot-btn" data-preset="${key10}" data-label="${label10}" style="background:#2a1000; border:2px dashed #aa4400; color:#ff8833; font-size:18px; font-weight:900; border-radius:8px; cursor:pointer;">+${label10}</button>`;
        } else {
            html += `<button class="btn-action preset-slot-btn" data-preset="${key10}" data-label="${label10}" disabled style="background:#181818; border:2px solid #3a3a3a; color:#777777; font-size:22px; font-weight:900; border-radius:8px; cursor:not-allowed;">${label10}</button>`;
        }

        let maxPoseNum = 0;
        for (const k of Object.keys(presets)) {
            if (k.startsWith('pose_')) {
                const num = parseInt(k.replace('pose_', ''), 10);
                if (!isNaN(num) && num > maxPoseNum) maxPoseNum = num;
            }
        }
        const hasNext = maxPoseNum >= nextStartNum;
        if (hasNext) {
            html += `<button class="btn-action preset-page-btn" data-page="${currentPresetsPage + 1}" style="background:#ff9900; border:2.5px solid #ffaa00; color:#000000; font-size:16px; font-weight:900; border-radius:8px; cursor:pointer;">Next ▶</button>`;
        } else {
            html += `<button class="btn-action" disabled style="background:#281808; border:2px solid #5a3810; color:#885520; font-size:16px; font-weight:900; border-radius:8px; cursor:not-allowed;">Next ▶</button>`;
        }
    }

    container.innerHTML = html;
}

export function changePresetsPage(newPage) {
    setCurrentPresetsPage(Math.max(1, newPage));
    renderPresetsGrid();
}

// ==========================================
// Action & Controller Functions
// ==========================================

export function toggleClackPose() {
    const action = isClackPoseRunning ? 'stop' : 'start';
    const btn = document.getElementById('clackPoseBtn');
    const txt = document.getElementById('clackPoseBtnText');
    if (btn) {
        btn.style.opacity = '0.5';
        if (txt) txt.innerText = action === 'start' ? '⌛ STARTING...' : '⌛ STOPPING...';
    }
    const req = action === 'start'
        ? api.sendAppStart('piranha_pose_app')
        : api.sendAppStop('piranha_pose_app');
    req
        .then(r => {
            if (!r.ok) throw new Error(`HTTP ${r.status}`);
            return r.json();
        })
        .then(d => {
            if (d.running !== undefined) {
                setIsClackPoseRunning(d.running);
            } else if (action === 'start') {
                setIsClackPoseRunning(d.status === 'started');
            } else {
                setIsClackPoseRunning(false);
            }
            if (btn) btn.style.opacity = '1.0';
            updatePiranhaPoseButtons();
            renderButtonStates();
        })
        .catch(() => {
            if (btn) btn.style.opacity = '1.0';
            updatePiranhaPoseButtons();
            renderButtonStates();
            api.sendPlaySound({ event: 'incorrect', stop_previous: false, delay_sec: 0.0, wav_path: '' }).catch(err => console.debug('[UI Dispatch]', err));
        });
}

export function setClackThreshold(val) {
    setConfigSettlingLock('clack_threshold', 800);
    const prevVal = currentConfig['clack_threshold'];
    updateConfigKey('clack_threshold', val);
    updateConfigUI();
    api.sendSetConfig({ clack_threshold: val })
        .catch(() => {
            updateConfigKey('clack_threshold', prevVal);
            updateConfigUI();
            api.sendPlaySound({ event: 'incorrect', stop_previous: false, delay_sec: 0.0, wav_path: '' }).catch(err => console.debug('[UI Dispatch]', err));
        });
}

export function armLimpMode() {
    api.sendArmTorque(false).catch(err => console.debug('[UI Dispatch]', err));
}

export function armSavePose() {
    api.sendArmCapturePose().catch(err => console.debug('[UI Dispatch]', err));
}

export function commitOfficialPreset() {
    api.sendArmCommitPreset(currentPresetMode)
        .then(r => r.json())
        .then(() => {
            fetchPresetsList(true);
        })
        .catch(err => console.debug('[UI Dispatch]', err));
}

export function armResumePose() {
    const appsStatus = document.getElementById('appsStatus');
    if (!isClackPoseRunning) {
        if (appsStatus) {
            appsStatus.innerText = '⚠️ START PIRANHA POSE FIRST';
            appsStatus.style.color = '#ffaa00';
        }
        api.sendPlaySound({ event: 'incorrect', stop_previous: false, delay_sec: 0.0, wav_path: '' }).catch(err => console.debug('[UI Dispatch]', err));
        return;
    }
    const dur = currentConfig.arm_speed_sec || 1.0;
    api.sendArmResumePose(dur, currentPresetMode).catch(err => console.debug('[UI Dispatch]', err));
}

export function triggerOverwritePreset(presetName, label) {
    const appsStatus = document.getElementById('appsStatus');
    if (appsStatus) {
        appsStatus.innerText = `OVERWRITING ${label}...`;
        appsStatus.style.color = '#ffaa00';
    }
    api.sendArmOverwritePreset(presetName, currentPresetMode)
        .then(r => r.json())
        .then(() => {
            api.sendPlaySound({ event: 'smw_save_menu', stop_previous: false, delay_sec: 0.0, wav_path: '' }).catch(err => console.debug('[UI Dispatch]', err));

            if (appsStatus) {
                appsStatus.innerText = `✅ OVERWROTE ${label} (${getPresetModeLabel(currentPresetMode)})`;
                appsStatus.style.color = '#00ff66';
            }
            toggleOverwriteMode();
            fetchPresetsList(true);
        })
        .catch(err => {
            if (appsStatus) {
                appsStatus.innerText = `OVERWRITE ERROR: ${err}`;
                appsStatus.style.color = '#ff3344';
            }
        });
}

export function triggerSequenceAction() {
    const appsStatus = document.getElementById('appsStatus');
    if (!isClackPoseRunning) {
        if (appsStatus) {
            appsStatus.innerText = '⚠️ START PIRANHA POSE FIRST';
            appsStatus.style.color = '#ffaa00';
        }
        api.sendPlaySound({ event: 'incorrect', stop_previous: false, delay_sec: 0.0, wav_path: '' }).catch(err => console.debug('[UI Dispatch]', err));
        return;
    }
    if (currentPresetMode === 'demo') {
        if (appsStatus) {
            appsStatus.innerText = '☠️ EXECUTING 4-CLICK ATTACK DEMO...';
            appsStatus.style.color = '#ff3344';
        }
        api.sendArmAttackSequence().catch(err => console.debug('[UI Dispatch]', err));
    } else {
        if (appsStatus) {
            appsStatus.innerText = `▶️ EXECUTING ${getPresetModeLabel(currentPresetMode)} SEQUENCE...`;
            appsStatus.style.color = '#00ff66';
        }
        api.sendArmExecuteSequence('sequence_' + currentPresetMode, currentPresetMode).catch(err => console.debug('[UI Dispatch]', err));
    }
}

export function triggerMoveToPreset(presetName, label) {
    if (isOverwriteModeActive) {
        triggerOverwritePreset(presetName, label);
        return;
    }
    const appsStatus = document.getElementById('appsStatus');
    if (!isClackPoseRunning) {
        if (appsStatus) {
            appsStatus.innerText = '⚠️ START PIRANHA POSE FIRST';
            appsStatus.style.color = '#ffaa00';
        }
        api.sendPlaySound({ event: 'incorrect', stop_previous: false, delay_sec: 0.0, wav_path: '' }).catch(err => console.debug('[UI Dispatch]', err));
        return;
    }
    if (appsStatus) {
        appsStatus.innerText = `MOVING TO ${label}...`;
        appsStatus.style.color = '#00ff66';
    }
    const dur = currentConfig.arm_speed_sec || 1.0;
    api.sendArmMoveToPreset(presetName, dur, currentPresetMode)
        .then(r => {
            if (!r.ok) {
                throw new Error(`HTTP ${r.status}`);
            }
            return r.json();
        })
        .then(() => {
            setTimeout(() => {
                if (appsStatus) {
                    appsStatus.innerText = `ARRIVED AT ${label}`;
                    appsStatus.style.color = '#00e5ff';
                }
            }, Math.round(dur * 1000));
        })
        .catch(() => {
            if (appsStatus) {
                appsStatus.innerText = `MOVE ERROR: ${label}`;
                appsStatus.style.color = '#ff3344';
            }
        });
}

export function fetchPresetsList(forceRender = false) {
    if (isFetchingPresets && !forceRender) return;
    setIsFetchingPresets(true);

    api.fetchArmPresets(currentPresetMode)
        .then(r => r.json())
        .then(data => {
            const newJsonStr = JSON.stringify(data.presets || {});
            if (newJsonStr !== lastPresetsJsonStr || forceRender) {
                setLastPresetsJsonStr(newJsonStr);
                setCachedPresetsList(data.presets || {});
                if (currentAppsMode === 'presets') {
                    renderPresetsGrid();
                }
            }
        })
        .catch(err => console.debug('[UI Dispatch]', err))
        .finally(() => { setIsFetchingPresets(false); });
}

// ==========================================
// Event Listener Bindings
// ==========================================

export function bindPiranhaPoseEvents() {
    const clackPoseBtn = document.getElementById('clackPoseBtn');
    const clackerBackBtn = document.getElementById('clackerBackBtn');
    const armLimpBtn = document.getElementById('armLimpBtn');
    const armSaveBtn = document.getElementById('armSaveBtn');
    const commitPresetBtn = document.getElementById('commitPresetBtn');
    const armResumeBtn = document.getElementById('armResumeBtn');
    const sensLowBtn = document.getElementById('sensLowBtn');
    const sensNormBtn = document.getElementById('sensNormBtn');
    const sensHiBtn = document.getElementById('sensHiBtn');
    const openPresetsModeBtn = document.getElementById('openPresetsModeBtn');

    if (clackPoseBtn) clackPoseBtn.addEventListener('click', () => toggleClackPose());
    if (clackerBackBtn) clackerBackBtn.addEventListener('click', () => openAppsSubView('launcher'));
    if (armLimpBtn) armLimpBtn.addEventListener('click', () => armLimpMode());
    if (armSaveBtn) armSaveBtn.addEventListener('click', () => armSavePose());
    if (commitPresetBtn) commitPresetBtn.addEventListener('click', () => commitOfficialPreset());
    if (armResumeBtn) armResumeBtn.addEventListener('click', () => armResumePose());
    if (sensLowBtn) sensLowBtn.addEventListener('click', () => setClackThreshold(7500));
    if (sensNormBtn) sensNormBtn.addEventListener('click', () => setClackThreshold(5200));
    if (sensHiBtn) sensHiBtn.addEventListener('click', () => setClackThreshold(3500));
    if (openPresetsModeBtn) openPresetsModeBtn.addEventListener('click', () => {
        switchAppsMode('presets');
        fetchPresetsList(true);
    });

    const modeTabNormal = document.getElementById('modeTabNormal');
    const modeTabDemo = document.getElementById('modeTabDemo');
    const modeTabDance = document.getElementById('modeTabDance');
    const modeTabScene = document.getElementById('modeTabScene');
    const modeTabAngry = document.getElementById('modeTabAngry');
    const presetsReleaseTorqueBtn = document.getElementById('presetsReleaseTorqueBtn');
    const overwriteModeBtn = document.getElementById('overwriteModeBtn');
    const seqPlayBtn = document.getElementById('seqPlayBtn');
    const presetsReturnBtn = document.getElementById('presetsReturnBtn');
    const presetsGridContainer = document.getElementById('presetsGridContainer');

    if (modeTabNormal) modeTabNormal.addEventListener('click', () => {
        setPresetsMode('normal');
        fetchPresetsList(true);
    });
    if (modeTabDemo) modeTabDemo.addEventListener('click', () => {
        setPresetsMode('demo');
        fetchPresetsList(true);
    });
    if (modeTabDance) modeTabDance.addEventListener('click', () => {
        setPresetsMode('dance');
        fetchPresetsList(true);
    });
    if (modeTabScene) modeTabScene.addEventListener('click', () => {
        setPresetsMode('scene');
        fetchPresetsList(true);
    });
    if (modeTabAngry) modeTabAngry.addEventListener('click', () => {
        setPresetsMode('angry');
        fetchPresetsList(true);
    });
    if (presetsReleaseTorqueBtn) presetsReleaseTorqueBtn.addEventListener('click', () => {
        armLimpMode();
        const appsStatus = document.getElementById('appsStatus');
        if (appsStatus) {
            appsStatus.innerText = '🔓 TORQUE RELEASED — POSE BY HAND';
            appsStatus.style.color = '#ff4455';
        }
    });
    if (overwriteModeBtn) overwriteModeBtn.addEventListener('click', () => toggleOverwriteMode());
    if (seqPlayBtn) seqPlayBtn.addEventListener('click', () => triggerSequenceAction());
    if (presetsReturnBtn) presetsReturnBtn.addEventListener('click', () => switchAppsMode('controls'));

    if (presetsGridContainer) {
        presetsGridContainer.addEventListener('click', (e) => {
            const slotBtn = e.target.closest('.preset-slot-btn');
            if (slotBtn) {
                const presetKey = slotBtn.getAttribute('data-preset');
                const presetLabel = slotBtn.getAttribute('data-label');
                if (presetKey && presetLabel) {
                    triggerMoveToPreset(presetKey, presetLabel);
                }
                return;
            }
            const pageBtn = e.target.closest('.preset-page-btn');
            if (pageBtn) {
                const newPage = parseInt(pageBtn.getAttribute('data-page'), 10);
                if (!isNaN(newPage)) {
                    changePresetsPage(newPage);
                }
            }
        });
    }
}
