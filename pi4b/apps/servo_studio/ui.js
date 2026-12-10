/**
 * Overlander 4 Touch Controller - Servo Calibration Studio App Module
 */

import * as api from '/js/api.js?v=4.5';
import { openAppsSubView } from '/js/ui.js?v=4.5';

const STUDIO_APP_NAME = 'servo_studio_app';
const SERVOS = [
    { id: 1, name: '1: shoulder_pan' },
    { id: 2, name: '2: shoulder_lift' },
    { id: 3, name: '3: elbow_flex' },
    { id: 4, name: '4: wrist_flex' },
    { id: 5, name: '5: wrist_roll' },
    { id: 6, name: '6: gripper' }
];

const activeDragMap = {};
let studioPollTimer = null;
let cachedCalib = {};

function setStudioStatus(msg, color = '#00e5ff') {
    const bar = document.getElementById('studioStatusBar');
    if (bar) {
        bar.textContent = msg;
        bar.style.color = color;
    }
}

async function fetchCalibrationSnapshot() {
    try {
        const res = await api.safeFetch('/api/arm/calibration', {}, 1500);
        if (!res.ok) return;
        const data = await res.json();
        cachedCalib = data.calibration || {};
        for (const s of SERVOS) {
            const c = cachedCalib[String(s.id)];
            const calEl = document.getElementById(`studioCal_${s.id}`);
            if (calEl && c) {
                calEl.textContent = `min:${c.range_min} max:${c.range_max} hom:${c.homing_offset}`;
            }
        }
    } catch (err) {
        console.debug('[Studio Calib]', err);
    }
}

async function runCalibAction(path, servoId, label) {
    setStudioStatus(`S${servoId}: ${label}...`, '#ffaa00');
    try {
        const res = await api.safeFetch(path, {
            method: 'POST',
            headers: { 'Content-Type': 'application/json' },
            body: JSON.stringify({ servo_id: servoId })
        }, 5000);
        const data = await res.json();
        if (!res.ok) {
            throw new Error(data.detail || `HTTP ${res.status}`);
        }
        if (path.endsWith('/set_home')) {
            setStudioStatus(`S${servoId} MIDPOINT SET: offset=${data.homing_offset}, readback=${data.readback} (limits 0..4095 saved)`, '#00ff66');
        } else if (path.endsWith('/set_min')) {
            setStudioStatus(`S${servoId} MIN SAVED TO follower.json: raw=${data.raw} (range ${data.range_min}..${data.range_max}, EEPROM unchanged)`, '#00ff66');
        } else if (path.endsWith('/set_max')) {
            setStudioStatus(`S${servoId} MAX SAVED TO follower.json: raw=${data.raw} (range ${data.range_min}..${data.range_max}, EEPROM unchanged)`, '#00ff66');
        } else if (path.endsWith('/commit')) {
            setStudioStatus(`S${servoId} EEPROM FLASHED & VERIFIED`, '#00ff66');
        }
        await fetchCalibrationSnapshot();
        await refreshServoReadouts();
    } catch (err) {
        setStudioStatus(`S${servoId} ERROR: ${err.message}`, '#ff3344');
    }
}

async function ensureLock() {
    const res = await api.safeFetch('/api/apps/lock', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ app_name: STUDIO_APP_NAME, priority: 10 })
    }, 1500);
    if (!res.ok) {
        throw new Error(`Lock request failed (HTTP ${res.status})`);
    }
    return res.json();
}

async function releaseLock() {
    await api.sendAppStop(STUDIO_APP_NAME)
        .catch(err => console.debug('[Studio Stop]', err));
}

function resetStudioState() {
    for (const s of SERVOS) {
        delete activeDragMap[s.id];
        const valEl = document.getElementById(`studioVal_${s.id}`);
        if (valEl) valEl.textContent = '--%';
    }
}

async function setServoTorque(servoId, enable) {
    await ensureLock();
    const res = await api.safeFetch('/api/motor/torque', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ app_name: STUDIO_APP_NAME, servo_id: servoId, enable })
    }, 1500);
    if (!res.ok) {
        throw new Error(`Torque toggle failed (HTTP ${res.status})`);
    }
    refreshServoReadouts();
}

async function setServoTarget(servoId, targetPct) {
    const clamped = Math.max(0, Math.min(100, Number(targetPct)));
    await ensureLock();
    const res = await api.safeFetch('/api/motor/servo', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ app_name: STUDIO_APP_NAME, servo_id: servoId, target: clamped })
    }, 1500);
    if (!res.ok) {
        throw new Error(`Servo move failed (HTTP ${res.status})`);
    }
}

async function refreshServoReadouts() {
    const view = document.getElementById('appsViewStudio');
    if (!view || view.style.display === 'none') {
        resetStudioState();
        return;
    }
    try {
        const res = await api.fetchStatus();
        if (!res.ok) return;
        const data = await res.json();
        const servosMap = data.hardware_telemetry.servos.servos;
        for (const s of SERVOS) {
            const info = servosMap[String(s.id)];
            if (!info) continue;
            const valEl = document.getElementById(`studioVal_${s.id}`);
            const sliderEl = document.getElementById(`studioSlider_${s.id}`);
            const torqueBtn = document.getElementById(`studioTorque_${s.id}`);
            const pct = Number(info.normalized);
            if (valEl) valEl.textContent = `${pct.toFixed(1)}% (${info.raw})`;
            if (sliderEl && !activeDragMap[s.id]) {
                sliderEl.value = pct.toFixed(1);
            }
            if (torqueBtn) {
                torqueBtn.dataset.enabled = info.torque ? '1' : '0';
                torqueBtn.textContent = info.torque ? 'TORQUE ON' : 'TORQUE OFF';
                torqueBtn.style.borderColor = info.torque ? '#00ff66' : '#666666';
                torqueBtn.style.color = info.torque ? '#00ff66' : '#aaaaaa';
            }
        }
    } catch (err) {
        console.debug('[Studio Telemetry]', err);
    }
}

function renderServoCards() {
    const grid = document.getElementById('studioServosGrid');
    if (!grid) return;
    grid.innerHTML = SERVOS.map(s => `
        <div style="background: #141820; border: 1px solid #2c3444; border-radius: 10px; padding: 10px; display: flex; flex-direction: column; gap: 8px;">
            <div style="display: flex; justify-content: space-between; align-items: center;">
                <span style="font-weight: 700; color: #e2e8f0; font-size: 14px;">${s.name}</span>
                <span id="studioVal_${s.id}" style="font-family: monospace; color: #00e5ff; font-size: 13px;">--%</span>
            </div>
            <div id="studioCal_${s.id}" style="font-family: monospace; color: #94a3b8; font-size: 11px;">min:-- max:-- hom:--</div>
            <div style="display: flex; align-items: center; gap: 8px;">
                <button id="studioMinus_${s.id}" class="btn-action" style="padding: 6px 10px; font-size: 13px;">-5%</button>
                <input id="studioSlider_${s.id}" type="range" min="0" max="100" step="0.5" value="50" style="flex: 1; accent-color: #00e5ff;">
                <button id="studioPlus_${s.id}" class="btn-action" style="padding: 6px 10px; font-size: 13px;">+5%</button>
            </div>
            <div style="display: grid; grid-template-columns: repeat(4, 1fr); gap: 6px;">
                <button id="studioHome_${s.id}" class="btn-action" style="padding: 6px 4px; font-size: 11px; border-color: #38bdf8; color: #38bdf8;">MIDPOINT</button>
                <button id="studioMin_${s.id}" class="btn-action" style="padding: 6px 4px; font-size: 11px; border-color: #f59e0b; color: #f59e0b;">SET MIN</button>
                <button id="studioMax_${s.id}" class="btn-action" style="padding: 6px 4px; font-size: 11px; border-color: #f59e0b; color: #f59e0b;">SET MAX</button>
                <button id="studioFlash_${s.id}" class="btn-action" style="padding: 6px 4px; font-size: 11px; border-color: #00ff66; color: #00ff66;">FLASH</button>
            </div>
            <button id="studioTorque_${s.id}" class="btn-action" data-enabled="0" style="padding: 6px 10px; font-size: 12px; border-color: #666666; color: #aaaaaa;">
                TORQUE OFF
            </button>
        </div>
    `).join('');

    for (const s of SERVOS) {
        const slider = document.getElementById(`studioSlider_${s.id}`);
        const minusBtn = document.getElementById(`studioMinus_${s.id}`);
        const plusBtn = document.getElementById(`studioPlus_${s.id}`);
        const torqueBtn = document.getElementById(`studioTorque_${s.id}`);

        if (slider) {
            slider.addEventListener('pointerdown', () => { activeDragMap[s.id] = true; });
            slider.addEventListener('pointerup', () => { activeDragMap[s.id] = false; });
            slider.addEventListener('change', (e) => {
                activeDragMap[s.id] = false;
                setServoTarget(s.id, e.target.value).catch(err => console.error(err));
            });
        }
        if (minusBtn && slider) {
            minusBtn.addEventListener('click', () => {
                const next = Math.max(0, Number(slider.value) - 5);
                slider.value = next.toFixed(1);
                setServoTarget(s.id, next).catch(err => console.error(err));
            });
        }
        if (plusBtn && slider) {
            plusBtn.addEventListener('click', () => {
                const next = Math.min(100, Number(slider.value) + 5);
                slider.value = next.toFixed(1);
                setServoTarget(s.id, next).catch(err => console.error(err));
            });
        }
        if (torqueBtn) {
            torqueBtn.addEventListener('click', () => {
                const currentlyOn = torqueBtn.dataset.enabled === '1';
                setServoTorque(s.id, !currentlyOn).catch(err => console.error(err));
            });
        }
        const homeBtn = document.getElementById(`studioHome_${s.id}`);
        const minBtn = document.getElementById(`studioMin_${s.id}`);
        const maxBtn = document.getElementById(`studioMax_${s.id}`);
        const flashBtn = document.getElementById(`studioFlash_${s.id}`);
        if (homeBtn) homeBtn.addEventListener('click', () => runCalibAction('/api/arm/calibration/set_home', s.id, 'Capturing MIDPOINT'));
        if (minBtn) minBtn.addEventListener('click', () => runCalibAction('/api/arm/calibration/set_min', s.id, 'Capturing MIN'));
        if (maxBtn) maxBtn.addEventListener('click', () => runCalibAction('/api/arm/calibration/set_max', s.id, 'Capturing MAX'));
        if (flashBtn) flashBtn.addEventListener('click', () => runCalibAction('/api/arm/calibration/commit', s.id, 'Flashing EEPROM'));
    }
}

export function updateServoStudioButtons() {
    refreshServoReadouts();
}

export function toggleServoStudio() {
    ensureLock()
        .then(() => fetchCalibrationSnapshot())
        .then(() => refreshServoReadouts())
        .catch(err => console.debug('[Studio Lock]', err));
}

export function bindServoStudioEvents() {
    renderServoCards();
    const studioBackBtn = document.getElementById('studioBackBtn');
    const allOffBtn = document.getElementById('studioAllTorqueOffBtn');

    if (studioBackBtn) {
        studioBackBtn.addEventListener('click', () => {
            resetStudioState();
            releaseLock();
            openAppsSubView('launcher');
        });
    }
    if (allOffBtn) {
        allOffBtn.addEventListener('click', async () => {
            await ensureLock();
            await api.safeFetch('/api/motor/torque', {
                method: 'POST',
                headers: { 'Content-Type': 'application/json' },
                body: JSON.stringify({ app_name: STUDIO_APP_NAME, enable: false })
            }, 1500);
            refreshServoReadouts();
        });
    }
    if (!studioPollTimer) {
        studioPollTimer = setInterval(refreshServoReadouts, 500);
    }
}
