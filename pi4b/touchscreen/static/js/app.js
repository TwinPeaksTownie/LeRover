/**
 * Overlander 4 Touch Controller - Main Application Shell & Dynamic App Loader
 *
 * Dynamically pulls each application's HTML view (`view.html`) and JS module (`ui.js`)
 * from `/app_assets/<app_folder>/` (served directly from `pi4b/apps/<app_folder>/`).
 */

import {
    currentVerifiedPos,
    isLeaderRunning,
    isFollowerRunning,
    isMasterDaemonRunning,
    isClackPoseRunning,
    selectedBeatBanditTrackId,
    cachedBeatBanditTracks,
    currentAppsMode,
    currentAppsSubView,
    currentConfig,
    selectedConfigKey,
    setSelectedConfigKey,
    configLimits,
    isPollingInProgress,
    setCurrentVerifiedPos,
    setIsLeaderRunning,
    setIsFollowerRunning,
    setIsMasterDaemonRunning,
    setBeatBanditTrackPage,
    setSelectedBeatBanditTrackId,
    setConfigSettlingLock,
    updateConfigKey,
    setIsPollingInProgress,
    currentCarouselIndex,
    registeredAppsList,
    gantryLimits
} from './state.js';

import * as api from './api.js?v=4.5';
import * as ui from './ui.js?v=4.5';

import {
    toggleClackPose,
    armLimpMode,
    armSavePose,
    commitOfficialPreset,
    armResumePose,
    triggerOverwritePreset,
    triggerSequenceAction,
    triggerMoveToPreset,
    fetchPresetsList,
    bindPiranhaPoseEvents
} from '/app_assets/preset_app/ui.js?v=4.5';

import {
    toggleServoStudio,
    bindServoStudioEvents
} from '/app_assets/servo_studio/ui.js?v=4.5';

import {
    toggleBeatBanditApp,
    handleMainDanceBtnClick,
    startBeatBanditFromInput,
    startBeatBanditTrack,
    stopBeatBanditDance,
    startBeatBanditSectionPlay,
    fetchBeatBanditTracks,
    loadChoreographyForTrack,
    loadBeatBanditProbabilities,
    saveAndRecompileSettings,
    saveCurrentChoreography,
    openAIDirectorModalFlow,
    submitDirectorFeedbackFlow,
    autoGenerateChoreography,
    bindBeatBanditEvents
} from '/app_assets/beat_bandit/ui.js?v=4.5';

import {
    toggleListenerApp,
    selectListenerTrack,
    triggerListenerAnalyze,
    bindListenerEvents
} from '/app_assets/listener_app/ui.js?v=4.5';

import {
    toggleSceneClientApp,
    bindSceneClientEvents
} from '/app_assets/scene_client_app/ui.js?v=4.5';

export {
    toggleClackPose,
    armLimpMode,
    armSavePose,
    commitOfficialPreset,
    armResumePose,
    triggerOverwritePreset,
    triggerSequenceAction,
    triggerMoveToPreset,
    fetchPresetsList,
    toggleServoStudio,
    toggleBeatBanditApp,
    handleMainDanceBtnClick,
    startBeatBanditFromInput,
    startBeatBanditTrack,
    stopBeatBanditDance,
    startBeatBanditSectionPlay,
    fetchBeatBanditTracks,
    loadChoreographyForTrack,
    loadBeatBanditProbabilities,
    saveAndRecompileSettings,
    saveCurrentChoreography,
    openAIDirectorModalFlow,
    submitDirectorFeedbackFlow,
    autoGenerateChoreography,
    toggleListenerApp,
    selectListenerTrack,
    triggerListenerAnalyze
};

let previousListenerState = 'IDLE';
let lastHandledAnalysisTimestamp = 0.0;
let lastPollStartTime = 0;
let lastCommandedGantryPos = null;
let lastCommandedGantryTime = 0;

// ==========================================
// Dynamic App View Loader
// ==========================================

const APP_VIEW_MOUNTS = [
    { folder: 'preset_app', mountId: 'appMountPiranhaPose' },
    { folder: 'servo_studio', mountId: 'appMountServoStudio' },
    { folder: 'beat_bandit', mountId: 'appMountBeatBandit' },
    { folder: 'listener_app', mountId: 'appMountListener' },
    { folder: 'scene_client_app', mountId: 'appMountSceneClient' },
    { folder: 'teleop_app', mountId: 'appMountTeleop' }
];

export async function loadAppViews() {
    await Promise.all(
        APP_VIEW_MOUNTS.map(async ({ folder, mountId }) => {
            const mountEl = document.getElementById(mountId);
            if (!mountEl) {
                throw new Error(`Fail-Fast Error: Missing DOM mount point #${mountId} for app '${folder}'`);
            }
            const res = await fetch(`/app_assets/${folder}/view.html?v=4.5`, { cache: 'no-store' });
            if (!res.ok) {
                throw new Error(`Fail-Fast Error: Failed to load /app_assets/${folder}/view.html (HTTP ${res.status})`);
            }
            mountEl.innerHTML = await res.text();
        })
    );
}

// ==========================================
// Core Shell Action Handlers
// ==========================================

export function rotatePedestal(direction) {
    const dirStr = direction === 'left' ? 'LEFT' : 'RIGHT';
    const displayEl = document.getElementById('sliderValDisplay');
    const drawerDisplayEl = document.getElementById('drawerSliderValDisplay');
    if (displayEl) {
        displayEl.innerText = 'STEPPING ' + dirStr + '...';
        displayEl.style.color = '#ff9900';
    }
    if (drawerDisplayEl) {
        drawerDisplayEl.innerText = 'STEPPING ' + dirStr + '...';
        drawerDisplayEl.style.color = '#ff9900';
    }
    api.sendPedestalStep(direction)
        .then(async r => {
            const data = await r.json().catch(() => ({}));
            if (!r.ok || data.status === 'error') {
                const errMsg = data.detail || data.message || data.error || 'SERVO UNRESPONSIVE';
                ui.setHeaderAlert(errMsg);
                if (drawerDisplayEl) {
                    drawerDisplayEl.innerText = errMsg;
                    drawerDisplayEl.style.color = '#ff3344';
                }
            } else {
                if (data.at_limit && data.message && data.message.includes('limit reached')) {
                    ui.setHeaderAlert(data.message.toUpperCase());
                }
            }
        })
        .catch(() => {
            ui.setHeaderAlert('NETWORK ERROR');
            if (drawerDisplayEl) {
                drawerDisplayEl.innerText = 'NETWORK ERROR';
                drawerDisplayEl.style.color = '#ff3344';
            }
        });
}

export function sendSliderMove(targetVal) {
    lastCommandedGantryPos = targetVal;
    lastCommandedGantryTime = Date.now();
    const displayEl = document.getElementById('sliderValDisplay');
    const drawerDisplayEl = document.getElementById('drawerSliderValDisplay');
    if (displayEl) {
        displayEl.innerText = targetVal + ' ticks (SENDING...)';
        displayEl.style.color = '#f8d800';
    }
    if (drawerDisplayEl) {
        drawerDisplayEl.innerText = `Gantry: ${targetVal} ticks (SENDING...)`;
        drawerDisplayEl.style.color = '#f8d800';
    }
    api.sendSliderMove(targetVal)
        .then(async r => {
            const data = await r.json().catch(() => ({}));
            if (!r.ok || data.status === 'error') {
                const errMsg = data.detail || data.message || data.error || 'GANTRY UNRESPONSIVE';
                ui.setHeaderAlert(errMsg);
                if (drawerDisplayEl) {
                    drawerDisplayEl.innerText = errMsg;
                    drawerDisplayEl.style.color = '#ff3344';
                }
            }
        })
        .catch(() => {
            ui.setHeaderAlert('NETWORK ERROR');
            if (drawerDisplayEl) {
                drawerDisplayEl.innerText = 'NETWORK ERROR';
                drawerDisplayEl.style.color = '#ff3344';
            }
        });
}

export function nudgeSlider(delta) {
    const direction = delta < 0 ? 'left' : 'right';
    const dirStr = direction === 'left' ? 'LEFT' : 'RIGHT';
    const displayEl = document.getElementById('sliderValDisplay');
    const drawerDisplayEl = document.getElementById('drawerSliderValDisplay');
    if (displayEl) {
        displayEl.innerText = 'STEPPING ' + dirStr + '...';
        displayEl.style.color = '#f8d800';
    }
    if (drawerDisplayEl) {
        drawerDisplayEl.innerText = 'Gantry: STEPPING ' + dirStr + '...';
        drawerDisplayEl.style.color = '#f8d800';
    }
    api.sendGantryStep(direction)
        .then(async r => {
            const data = await r.json().catch(() => ({}));
            if (!r.ok || data.status === 'error') {
                const errMsg = data.detail || data.message || data.error || 'GANTRY UNRESPONSIVE';
                ui.setHeaderAlert(errMsg);
                if (drawerDisplayEl) {
                    drawerDisplayEl.innerText = errMsg;
                    drawerDisplayEl.style.color = '#ff3344';
                }
            } else if (data.at_limit && data.message) {
                ui.setHeaderAlert(data.message.toUpperCase());
                if (drawerDisplayEl) {
                    drawerDisplayEl.innerText = data.message.toUpperCase();
                    drawerDisplayEl.style.color = '#ff3344';
                }
            }
        })
        .catch(() => {
            ui.setHeaderAlert('NETWORK ERROR');
            if (drawerDisplayEl) {
                drawerDisplayEl.innerText = 'NETWORK ERROR';
                drawerDisplayEl.style.color = '#ff3344';
            }
        });
}

export function syncGantryPosition(pos) {
    const displayEl = document.getElementById('sliderValDisplay');
    const drawerDisplayEl = document.getElementById('drawerSliderValDisplay');
    if (displayEl) {
        displayEl.innerText = pos + ' ticks (SYNCING...)';
        displayEl.style.color = '#f8d800';
    }
    if (drawerDisplayEl) {
        drawerDisplayEl.innerText = `Gantry: ${pos} ticks (SYNCING...)`;
        drawerDisplayEl.style.color = '#f8d800';
    }
    api.sendSyncPosition(8, pos)
        .then(async r => {
            const data = await r.json().catch(() => ({}));
            if (!r.ok || data.status === 'error') {
                const errMsg = data.detail || data.message || data.error || 'SYNC FAILED';
                ui.setHeaderAlert(errMsg);
                if (drawerDisplayEl) {
                    drawerDisplayEl.innerText = errMsg;
                    drawerDisplayEl.style.color = '#ff3344';
                }
            } else {
                setCurrentVerifiedPos(pos);
            }
        })
        .catch(() => {
            ui.setHeaderAlert('NETWORK ERROR');
            if (drawerDisplayEl) {
                drawerDisplayEl.innerText = 'NETWORK ERROR';
                drawerDisplayEl.style.color = '#ff3344';
            }
        });
}

export function moveGantryMaxLeft() {
    sendSliderMove(gantryLimits.min);
}

export function moveGantryCenter() {
    sendSliderMove(gantryLimits.center);
}

export function moveGantryMaxRight() {
    sendSliderMove(gantryLimits.max);
}

export function toggleMacLeader() {
    const action = isLeaderRunning ? 'stop' : 'start';
    const label = action === 'stop' ? 'STOPPING...' : 'STARTING...';
    const resetLabel = isLeaderRunning ? 'STOP LEADER' : 'START LEADER';
    const resetSubLabel = isLeaderRunning ? 'STOP LEADER ARM' : 'START LEADER ARM';
    for (const [btnId, txtId] of [['leaderBtn', 'leaderBtnText'], ['subLeaderBtn', 'subLeaderBtnText']]) {
        const btn = document.getElementById(btnId);
        const txt = document.getElementById(txtId);
        if (btn) {
            btn.style.borderColor = '#ffaa00';
            btn.style.color = '#ffaa00';
            if (txt) txt.innerText = label;
        }
    }
    const restoreButtons = () => {
        for (const [btnId, txtId, fallbackTxt] of [
            ['leaderBtn', 'leaderBtnText', resetLabel],
            ['subLeaderBtn', 'subLeaderBtnText', resetSubLabel]
        ]) {
            const btn = document.getElementById(btnId);
            const txt = document.getElementById(txtId);
            if (btn) {
                btn.style.borderColor = '#ff3344';
                btn.style.color = '#ff3344';
                if (txt) txt.innerText = fallbackTxt;
            }
        }
    };
    api.sendMacLeaderToggle(action)
        .then(res => res.json())
        .then(data => {
            if (action === 'start' && !data.running) {
                restoreButtons();
            }
        })
        .catch(err => {
            console.debug('[UI Dispatch]', err);
            restoreButtons();
        });
}

export function toggleFollower() {
    const action = isFollowerRunning ? 'stop' : 'start';
    const label = action === 'stop' ? 'STOPPING...' : 'STARTING...';
    for (const [btnId, txtId] of [['followerBtn', 'followerBtnText'], ['subFollowerBtn', 'subFollowerBtnText']]) {
        const btn = document.getElementById(btnId);
        const txt = document.getElementById(txtId);
        if (btn) {
            btn.style.borderColor = '#ffaa00';
            btn.style.color = '#ffaa00';
            if (txt) txt.innerText = label;
        }
    }
    api.sendFollowerToggle(action).catch(err => console.debug('[UI Dispatch]', err));
}

export function setClackThreshold(val) {
    applyConfig('clack_threshold', val);
}

export function triggerConnectHotspot() {
    const btn = document.getElementById('connectHotspotBtn');
    const txt = document.getElementById('connectHotspotBtnText');
    const sub = document.getElementById('connectHotspotBtnSub');
    if (btn) btn.style.opacity = '0.5';
    if (txt) txt.innerText = '⌛ CONNECTING HOTSPOT...';
    if (sub) sub.innerText = '(SWITCHING TO IPHONE)';

    api.sendConnectHotspot()
        .then(r => {
            if (!r.ok) throw new Error(`HTTP ${r.status}`);
            return r.json();
        })
        .then(() => {
            if (btn) btn.style.opacity = '1.0';
            if (txt) txt.innerText = '📱 CONNECT HOTSPOT';
            if (sub) sub.innerText = '✅ HOTSPOT COMMAND SENT';
            setTimeout(() => {
                if (sub) sub.innerText = '(FORCE IPHONE WI-FI)';
            }, 5000);
        })
        .catch(err => {
            if (btn) btn.style.opacity = '1.0';
            if (txt) txt.innerText = '❌ HOTSPOT ERROR';
            if (sub) sub.innerText = err.message || 'FAILED';
            setTimeout(() => {
                if (txt) txt.innerText = '📱 CONNECT HOTSPOT';
                if (sub) sub.innerText = '(FORCE IPHONE WI-FI)';
            }, 4000);
        });
}

export function triggerBackendRestart() {
    const action = isMasterDaemonRunning ? 'stop' : 'start';
    const btn = document.getElementById('masterDaemonBtn');
    const txt = document.getElementById('masterDaemonBtnText');
    if (btn) {
        btn.style.opacity = '0.5';
        if (txt) txt.innerText = action === 'stop' ? '⌛ STOPPING ROBOT BACKEND...' : '⌛ STARTING ROBOT BACKEND...';
    }
    api.sendBackendRestart(action)
        .then(r => {
            if (!r.ok) throw new Error(`HTTP ${r.status}`);
            return r.json();
        })
        .then(() => {
            if (btn) btn.style.opacity = '1.0';
            setIsMasterDaemonRunning(action !== 'stop');
            ui.renderButtonStates();
        })
        .catch(() => {
            if (btn) {
                btn.style.opacity = '1.0';
                if (txt) txt.innerText = '❌ ROBOT BACKEND ERROR';
            }
        });
}

export function triggerKillAll() {
    api.sendKillAll().catch(err => console.debug('[UI Dispatch]', err));
}

export function triggerJoyconRepair() {
    const btn = document.getElementById('pairJoyconBtn');
    const txt = document.getElementById('pairJoyconBtnText');
    const sub = document.getElementById('pairJoyconBtnSub');
    const dBtn = document.getElementById('drawerPairJoyconBtn');

    if (btn) btn.style.opacity = '0.5';
    if (txt) txt.innerText = '⌛ PAIRING...';
    if (sub) sub.innerText = '(HOLD RAIL SYNC BUTTON)';
    if (dBtn) {
        dBtn.style.opacity = '0.5';
        dBtn.innerText = 'PAIRING...';
    }

    ui.setHeaderAlert('PAIRING JOY-CON: HOLD RAIL SYNC BUTTON...');

    api.sendJoyconRepair(45)
        .then(r => {
            if (!r.ok) throw new Error(`HTTP ${r.status}`);
            return r.json();
        })
        .then(() => {
            if (btn) btn.style.opacity = '1.0';
            if (dBtn) dBtn.style.opacity = '1.0';
        })
        .catch(err => {
            if (btn) {
                btn.style.opacity = '1.0';
                if (txt) txt.innerText = '❌ PAIRING FAILED';
                setTimeout(() => {
                    if (txt) txt.innerText = '🎮 RE-PAIR JOY-CON';
                    if (sub) sub.innerText = '(HOLD RAIL SYNC)';
                }, 3000);
            }
            if (dBtn) {
                dBtn.style.opacity = '1.0';
                dBtn.innerText = 'PAIR';
            }
            console.error('Joy-Con repair error:', err);
        });
}

export function triggerWifiRestore() {
    ui.setHeaderAlert('RESTORING WI-FI...');
    api.sendWifiRestore().catch(err => console.debug('[UI Dispatch]', err));
}

export function triggerWifiDisable() {
    if (window.confirm('Disable Wi-Fi on both Pis to test Direct Ethernet isolation? (10-min safety auto-restore active)')) {
        ui.setHeaderAlert('DISABLING WI-FI...');
        api.sendWifiDisable().catch(err => console.debug('[UI Dispatch]', err));
    }
}

export function applyConfig(key, val) {
    setConfigSettlingLock(key, 800);
    const prevVal = currentConfig[key];
    updateConfigKey(key, val);
    ui.updateConfigUI();
    api.sendSetConfig({ [key]: val })
        .then(r => {
            if (!r.ok) {
                throw new Error(`HTTP ${r.status}`);
            }
            return r.json();
        })
        .then(data => {
            if (data && data.config && data.config[key] !== undefined) {
                updateConfigKey(key, data.config[key]);
                ui.updateConfigUI();
            }
        })
        .catch(() => {
            updateConfigKey(key, prevVal);
            ui.updateConfigUI();
            api.sendPlaySound({ event: 'incorrect', stop_previous: false, delay_sec: 0.0, wav_path: '' }).catch(err => console.debug('[UI Dispatch]', err));
        });
}

export function stepConfigVariable(direction) {
    const key = selectedConfigKey || 'volume_pct';
    const limits = configLimits[key];
    const stepPct = currentConfig.config_step_pct || 5;

    let curVal = currentConfig[key];
    if (curVal === undefined || curVal === null) {
        if (key === 'volume_pct') curVal = 100;
        else if (key === 'rover_max_speed_pct') curVal = 35;
        else if (key === 'arm_speed_sec') curVal = 1.0;
        else if (key === 'clack_threshold') curVal = 5200;
    }

    let minVal = 0;
    let maxVal = 100;
    let stepDelta = 5;

    if (limits && typeof limits === 'object') {
        minVal = limits.min;
        maxVal = limits.max;
        if (limits.is_percentage) {
            stepDelta = stepPct;
        } else {
            const span = (limits.max - limits.min);
            stepDelta = span * (stepPct / 100.0);
        }
    } else {
        if (key === 'volume_pct') { minVal = 0; maxVal = 150; stepDelta = 5; }
        else if (key === 'rover_max_speed_pct') { minVal = 10; maxVal = 100; stepDelta = 5; }
        else if (key === 'arm_speed_sec') { minVal = 0.24; maxVal = 3.19; stepDelta = (3.19 - 0.24) * 0.05; }
        else if (key === 'clack_threshold') { minVal = 1000; maxVal = 10000; stepDelta = (10000 - 1000) * 0.05; }
    }

    let newVal = curVal + direction * stepDelta;
    newVal = Math.max(minVal, Math.min(maxVal, newVal));
    if (key === 'arm_speed_sec') {
        newVal = Math.round(newVal * 100) / 100;
    } else {
        newVal = Math.round(newVal);
    }

    applyConfig(key, newVal);
}

// ==========================================
// Sequential Telemetry Polling Loop
// ==========================================

let isFetchingAppsCatalog = false;
export function fetchAndRenderAppsCatalog() {
    if (isFetchingAppsCatalog) return Promise.resolve(false);
    isFetchingAppsCatalog = true;
    return api.fetchAppsListApi()
        .then(r => {
            if (!r.ok) throw new Error(`HTTP ${r.status}`);
            return r.json();
        })
        .then(d => {
            if (d && Array.isArray(d.apps) && d.apps.length > 0) {
                ui.renderDynamicAppLauncher(d.apps, handleAppCardClick);
                return true;
            }
            return false;
        })
        .catch(err => {
            console.warn('[Carousel] Apps catalog fetch deferred:', err);
            return false;
        })
        .finally(() => {
            isFetchingAppsCatalog = false;
        });
}

export function pollTelemetry() {
    const now = performance.now();
    if (isPollingInProgress && (now - lastPollStartTime < 4000)) return;
    setIsPollingInProgress(true);
    lastPollStartTime = now;

    try {
        api.fetchStatus()
            .then(r => {
                if (!r || !r.ok) {
                    setIsFollowerRunning(false);
                    setIsLeaderRunning(false);
                    ui.renderButtonStates();
                    return null;
                }
                return r.json().catch(() => null);
            })
            .then(data => {
                if (data) {
                    ui.updateTelemetryUI(data);

                    const amApps = (data.hardware_telemetry && data.hardware_telemetry.apps) || data.apps;
                    if (Array.isArray(amApps) && amApps.length > 0) {
                        ui.renderDynamicAppLauncher(amApps, handleAppCardClick);
                    } else if (!registeredAppsList || registeredAppsList.length === 0) {
                        fetchAndRenderAppsCatalog();
                    }

                    const lData = data.listener;
                    if (lData) {
                        const curState = lData.state;
                        const lastTrack = lData.last_analyzed_track;
                        const prevListeningState = previousListenerState;
                        previousListenerState = curState;

                        const completedByStateTransition = (prevListeningState === 'ANALYZING' && curState === 'IDLE');
                        let hasNewTrack = false;
                        if (lastTrack && typeof lastTrack.timestamp === 'number') {
                            if (lastTrack.timestamp > lastHandledAnalysisTimestamp) {
                                hasNewTrack = true;
                            }
                        }

                        if (completedByStateTransition || hasNewTrack) {
                            if (hasNewTrack) {
                                lastHandledAnalysisTimestamp = lastTrack.timestamp;
                            }
                            let newTrackId = undefined;
                            if (lastTrack && typeof lastTrack.track_id === 'string') {
                                newTrackId = lastTrack.track_id;
                            }
                            console.log(`[BeatBandit] Live update: Mac analysis finished (${newTrackId})`);
                            fetchBeatBanditTracks(newTrackId);
                            if (lastTrack && typeof lastTrack.title === 'string' && lastTrack.title.length > 0) {
                                ui.setHeaderAlert('READY: ' + lastTrack.title.toUpperCase());
                            }
                        }
                    }

                    if (currentAppsMode === 'presets' || isClackPoseRunning) {
                        fetchPresetsList(false);
                    }
                }
            })
            .catch(err => {
                console.debug('[Telemetry Poll Exception]', err);
                setIsFollowerRunning(false);
                setIsLeaderRunning(false);
                ui.renderButtonStates();
            })
            .finally(() => {
                setIsPollingInProgress(false);
                setTimeout(pollTelemetry, 350);
            });
    } catch (err) {
        console.error('[Telemetry Poll Synchronous Error]', err);
        setIsPollingInProgress(false);
        setTimeout(pollTelemetry, 1000);
    }
}

export function handleAppCardClick(app) {
    const name = (typeof app === 'string') ? app : (app && app.name ? app.name : '');
    if (name === 'piranha_pose_app' || name === 'preset_app') {
        ui.openAppsSubView('clacker');
        if (currentAppsMode === 'presets') fetchPresetsList(true);
    } else if (name === 'servo_studio_app' || name === 'servo_studio') {
        ui.openAppsSubView('studio');
        toggleServoStudio();
    } else if (name === 'beat_bandit_app' || name === 'beat_bandit') {
        ui.openAppsSubView('beat_bandit');
        fetchBeatBanditTracks(undefined);
    } else if (name === 'listener_app') {
        ui.openAppsSubView('listener');
    } else if (name === 'scene_client_app') {
        ui.openAppsSubView('scene_client');
    } else if (name === 'teleop_app') {
        ui.openAppsSubView('teleop');
    } else if (name) {
        if (app && app.is_running) {
            api.sendAppStop(name).catch(err => console.debug('[UI Dispatch]', err));
        } else {
            api.sendAppStart(name).catch(err => console.debug('[UI Dispatch]', err));
        }
    }
}
window.__handleAppCardClick = handleAppCardClick;

export function cycleAppCarousel(delta) {
    if (!registeredAppsList || registeredAppsList.length === 0) return;
    const total = registeredAppsList.length;
    const nextIdx = ((currentCarouselIndex + delta) % total + total) % total;
    ui.renderAppCarousel(registeredAppsList, nextIdx, handleAppCardClick);
}
window.__cycleAppCarousel = cycleAppCarousel;

function bindShellEventListeners() {
    // 1. Top Bar Navigation & Drawer
    const homeBtn = document.getElementById('navHomeBtn');
    if (homeBtn) {
        homeBtn.addEventListener('click', () => {
            ui.switchTab('apps');
            ui.openAppsSubView('launcher');
        });
    }
    const topPowerBtn = document.getElementById('topBtnPower');
    if (topPowerBtn) {
        topPowerBtn.addEventListener('click', () => ui.switchTab('power'));
    }
    const drawerToggleBtn = document.getElementById('drawerToggleBtn');
    if (drawerToggleBtn) {
        drawerToggleBtn.addEventListener('click', () => ui.toggleQuickControlDrawer());
    }
    const drawerCloseBtn = document.getElementById('drawerCloseBtn');
    if (drawerCloseBtn) {
        drawerCloseBtn.addEventListener('click', () => ui.toggleQuickControlDrawer(false));
    }
    const drawerBackdrop = document.getElementById('drawerBackdrop');
    if (drawerBackdrop) {
        drawerBackdrop.addEventListener('click', () => ui.toggleQuickControlDrawer(false));
    }

    // 1b. Carousel Arrows, Touch Swipe & Keyboard Navigation
    const prevBtn = document.getElementById('carouselPrevBtn');
    if (prevBtn) {
        prevBtn.addEventListener('click', () => cycleAppCarousel(-1));
    }
    const nextBtn = document.getElementById('carouselNextBtn');
    if (nextBtn) {
        nextBtn.addEventListener('click', () => cycleAppCarousel(1));
    }

    const stage = document.getElementById('carouselStage');
    if (stage) {
        let touchStartX = 0;
        let touchStartY = 0;
        stage.addEventListener('touchstart', (e) => {
            if (e.touches && e.touches.length === 1) {
                touchStartX = e.touches[0].clientX;
                touchStartY = e.touches[0].clientY;
            }
        }, { passive: true });

        stage.addEventListener('touchend', (e) => {
            if (e.changedTouches && e.changedTouches.length === 1) {
                const deltaX = e.changedTouches[0].clientX - touchStartX;
                const deltaY = e.changedTouches[0].clientY - touchStartY;
                if (Math.abs(deltaX) > 35 && Math.abs(deltaX) > Math.abs(deltaY) * 1.5) {
                    if (deltaX < 0) {
                        cycleAppCarousel(1);
                    } else {
                        cycleAppCarousel(-1);
                    }
                }
            }
        }, { passive: true });
    }

    window.addEventListener('keydown', (e) => {
        if (currentAppsSubView === 'launcher') {
            if (e.key === 'ArrowLeft') {
                cycleAppCarousel(-1);
            } else if (e.key === 'ArrowRight') {
                cycleAppCarousel(1);
            }
        }
    });

    // 2. Quick-Control Drawer Buttons
    const dPedLeft = document.getElementById('drawerPedLeftBtn');
    const dPedRight = document.getElementById('drawerPedRightBtn');
    const dGStepLeft = document.getElementById('drawerGantryStepLeftBtn');
    const dGStepRight = document.getElementById('drawerGantryStepRightBtn');
    const dGMaxLeft = document.getElementById('drawerGantryMaxLeftBtn');
    const dGCenter = document.getElementById('drawerGantryCenterBtn');
    const dGMaxRight = document.getElementById('drawerGantryMaxRightBtn');
    const dLeaderBtn = document.getElementById('drawerLeaderBtn');
    const dFollowerBtn = document.getElementById('drawerFollowerBtn');

    if (dPedLeft) dPedLeft.addEventListener('click', () => rotatePedestal('left'));
    if (dPedRight) dPedRight.addEventListener('click', () => rotatePedestal('right'));
    if (dGStepLeft) dGStepLeft.addEventListener('click', () => nudgeSlider(-500));
    if (dGStepRight) dGStepRight.addEventListener('click', () => nudgeSlider(500));
    if (dGMaxLeft) dGMaxLeft.addEventListener('click', () => moveGantryMaxLeft());
    if (dGCenter) dGCenter.addEventListener('click', () => moveGantryCenter());
    if (dGMaxRight) dGMaxRight.addEventListener('click', () => moveGantryMaxRight());
    if (dLeaderBtn) dLeaderBtn.addEventListener('click', () => toggleMacLeader());
    if (dFollowerBtn) dFollowerBtn.addEventListener('click', () => toggleFollower());

    // 3. Tab 1: Gantry & Pedestal (Tab Mode)
    const pedLeft = document.getElementById('pedestalLeftBtn');
    const pedRight = document.getElementById('pedestalRightBtn');
    const gStepLeft = document.getElementById('gantryStepLeftBtn');
    const gStepRight = document.getElementById('gantryStepRightBtn');
    const gMaxLeft = document.getElementById('gantryMaxLeftBtn');
    const gCenter = document.getElementById('gantryCenterBtn');
    const gMaxRight = document.getElementById('gantryMaxRightBtn');

    if (pedLeft) pedLeft.addEventListener('click', () => rotatePedestal('left'));
    if (pedRight) pedRight.addEventListener('click', () => rotatePedestal('right'));
    if (gStepLeft) gStepLeft.addEventListener('click', () => nudgeSlider(-500));
    if (gStepRight) gStepRight.addEventListener('click', () => nudgeSlider(500));
    if (gMaxLeft) gMaxLeft.addEventListener('click', () => moveGantryMaxLeft());
    if (gCenter) gCenter.addEventListener('click', () => moveGantryCenter());
    if (gMaxRight) gMaxRight.addEventListener('click', () => moveGantryMaxRight());

    // 4. Tab 2: Teleop Controllers (Tab Mode)
    const leaderBtn = document.getElementById('leaderBtn');
    const followerBtn = document.getElementById('followerBtn');

    if (leaderBtn) leaderBtn.addEventListener('click', () => toggleMacLeader());
    if (followerBtn) followerBtn.addEventListener('click', () => toggleFollower());

    const teleopBackBtn = document.getElementById('teleopBackBtn');
    const subLeaderBtn = document.getElementById('subLeaderBtn');
    const subFollowerBtn = document.getElementById('subFollowerBtn');
    if (teleopBackBtn) teleopBackBtn.addEventListener('click', () => ui.openAppsSubView('launcher'));
    if (subLeaderBtn) subLeaderBtn.addEventListener('click', () => toggleMacLeader());
    if (subFollowerBtn) subFollowerBtn.addEventListener('click', () => toggleFollower());

    // 5. Tab 3: Static App Cards
    const launchClacker = document.getElementById('launchClackerBtn');
    const launchStudio = document.getElementById('launchStudioBtn');
    const launchBeatBandit = document.getElementById('launchBeatBanditBtn');
    const launchListener = document.getElementById('launchListenerBtn');

    if (launchClacker) launchClacker.addEventListener('click', () => handleAppCardClick('piranha_pose_app'));
    if (launchStudio) launchStudio.addEventListener('click', () => handleAppCardClick('servo_studio_app'));
    if (launchBeatBandit) launchBeatBandit.addEventListener('click', () => handleAppCardClick('beat_bandit_app'));
    if (launchListener) launchListener.addEventListener('click', () => handleAppCardClick('listener_app'));

    // 6. Per-App Event Listeners (bound after dynamic view HTML is injected)
    bindPiranhaPoseEvents(applyConfig);
    bindServoStudioEvents();
    bindBeatBanditEvents();
    bindListenerEvents();
    bindSceneClientEvents();

    // 7. Tab 4: Power & Backend Tools
    const backendPowerMenuBtn = document.getElementById('backendPowerMenuBtn');
    const backendConfigMenuBtn = document.getElementById('backendConfigMenuBtn');

    if (backendPowerMenuBtn) backendPowerMenuBtn.addEventListener('click', () => ui.openBackendSubView('power'));
    if (backendConfigMenuBtn) backendConfigMenuBtn.addEventListener('click', () => ui.openBackendSubView('config'));

    const powerBackBtn = document.getElementById('powerBackBtn');
    const masterDaemonBtn = document.getElementById('masterDaemonBtn');
    const wifiRestoreBtn = document.getElementById('wifiRestoreBtn');
    const connectHotspotBtn = document.getElementById('connectHotspotBtn');
    const wifiDisableBtn = document.getElementById('wifiDisableBtn');
    const disarmAllBtn = document.getElementById('disarmAllBtn');
    const pairJoyconBtn = document.getElementById('pairJoyconBtn');
    const drawerPairJoyconBtn = document.getElementById('drawerPairJoyconBtn');

    if (powerBackBtn) powerBackBtn.addEventListener('click', () => ui.openBackendSubView('main'));
    if (masterDaemonBtn) masterDaemonBtn.addEventListener('click', () => triggerBackendRestart());
    if (wifiRestoreBtn) wifiRestoreBtn.addEventListener('click', () => triggerWifiRestore());
    if (connectHotspotBtn) connectHotspotBtn.addEventListener('click', () => triggerConnectHotspot());
    if (wifiDisableBtn) wifiDisableBtn.addEventListener('click', () => triggerWifiDisable());
    if (disarmAllBtn) disarmAllBtn.addEventListener('click', () => triggerKillAll());
    if (pairJoyconBtn) pairJoyconBtn.addEventListener('click', () => triggerJoyconRepair());
    if (drawerPairJoyconBtn) drawerPairJoyconBtn.addEventListener('click', () => triggerJoyconRepair());

    // Config Management
    const configBackBtn = document.getElementById('configBackBtn');
    const cfgSensLow = document.getElementById('cfgSensLow');
    const cfgSensNorm = document.getElementById('cfgSensNorm');
    const cfgSensHi = document.getElementById('cfgSensHi');
    const cfgVol50 = document.getElementById('cfgVol50');
    const cfgVol75 = document.getElementById('cfgVol75');
    const cfgVol100 = document.getElementById('cfgVol100');
    const cfgVol150 = document.getElementById('cfgVol150');
    const cfgSpeed35 = document.getElementById('cfgSpeed35');
    const cfgSpeed50 = document.getElementById('cfgSpeed50');
    const cfgSpeed70 = document.getElementById('cfgSpeed70');
    const cfgSpeed100 = document.getElementById('cfgSpeed100');
    const cfgArm03 = document.getElementById('cfgArm03');
    const cfgArm06 = document.getElementById('cfgArm06');
    const cfgArm10 = document.getElementById('cfgArm10');
    const cfgArm15 = document.getElementById('cfgArm15');

    const cardVol = document.getElementById('cfgCardVol');
    const cardSpeed = document.getElementById('cfgCardSpeed');
    const cardArm = document.getElementById('cfgCardArm');
    const cardSens = document.getElementById('cfgCardSens');

    if (cardVol) cardVol.addEventListener('click', (e) => {
        if (!e.target.classList.contains('cfg-btn')) {
            setSelectedConfigKey('volume_pct');
            ui.updateConfigUI();
        }
    });
    if (cardSpeed) cardSpeed.addEventListener('click', (e) => {
        if (!e.target.classList.contains('cfg-btn')) {
            setSelectedConfigKey('rover_max_speed_pct');
            ui.updateConfigUI();
        }
    });
    if (cardArm) cardArm.addEventListener('click', (e) => {
        if (!e.target.classList.contains('cfg-btn')) {
            setSelectedConfigKey('arm_speed_sec');
            ui.updateConfigUI();
        }
    });
    if (cardSens) cardSens.addEventListener('click', (e) => {
        if (!e.target.classList.contains('cfg-btn')) {
            setSelectedConfigKey('clack_threshold');
            ui.updateConfigUI();
        }
    });

    const cfgStepUpBtn = document.getElementById('cfgStepUpBtn');
    const cfgStepDownBtn = document.getElementById('cfgStepDownBtn');
    if (cfgStepUpBtn) cfgStepUpBtn.addEventListener('click', () => stepConfigVariable(1));
    if (cfgStepDownBtn) cfgStepDownBtn.addEventListener('click', () => stepConfigVariable(-1));

    if (configBackBtn) configBackBtn.addEventListener('click', () => ui.openBackendSubView('main'));
    if (cfgSensLow) cfgSensLow.addEventListener('click', () => { setSelectedConfigKey('clack_threshold'); applyConfig('clack_threshold', 7500); });
    if (cfgSensNorm) cfgSensNorm.addEventListener('click', () => { setSelectedConfigKey('clack_threshold'); applyConfig('clack_threshold', 5200); });
    if (cfgSensHi) cfgSensHi.addEventListener('click', () => { setSelectedConfigKey('clack_threshold'); applyConfig('clack_threshold', 3500); });

    if (cfgVol50) cfgVol50.addEventListener('click', () => { setSelectedConfigKey('volume_pct'); applyConfig('volume_pct', 50); });
    if (cfgVol75) cfgVol75.addEventListener('click', () => { setSelectedConfigKey('volume_pct'); applyConfig('volume_pct', 75); });
    if (cfgVol100) cfgVol100.addEventListener('click', () => { setSelectedConfigKey('volume_pct'); applyConfig('volume_pct', 100); });
    if (cfgVol150) cfgVol150.addEventListener('click', () => { setSelectedConfigKey('volume_pct'); applyConfig('volume_pct', 150); });

    if (cfgSpeed35) cfgSpeed35.addEventListener('click', () => { setSelectedConfigKey('rover_max_speed_pct'); applyConfig('rover_max_speed_pct', 35); });
    if (cfgSpeed50) cfgSpeed50.addEventListener('click', () => { setSelectedConfigKey('rover_max_speed_pct'); applyConfig('rover_max_speed_pct', 50); });
    if (cfgSpeed70) cfgSpeed70.addEventListener('click', () => { setSelectedConfigKey('rover_max_speed_pct'); applyConfig('rover_max_speed_pct', 70); });
    if (cfgSpeed100) cfgSpeed100.addEventListener('click', () => { setSelectedConfigKey('rover_max_speed_pct'); applyConfig('rover_max_speed_pct', 100); });

    if (cfgArm03) cfgArm03.addEventListener('click', () => { setSelectedConfigKey('arm_speed_sec'); applyConfig('arm_speed_sec', 0.3); });
    if (cfgArm06) cfgArm06.addEventListener('click', () => { setSelectedConfigKey('arm_speed_sec'); applyConfig('arm_speed_sec', 0.6); });
    if (cfgArm10) cfgArm10.addEventListener('click', () => { setSelectedConfigKey('arm_speed_sec'); applyConfig('arm_speed_sec', 1.0); });
    if (cfgArm15) cfgArm15.addEventListener('click', () => { setSelectedConfigKey('arm_speed_sec'); applyConfig('arm_speed_sec', 1.5); });
}

// ==========================================
// On-Screen Pointer & Touch Cursor Tracker
// ==========================================

function initTouchPointerTracker() {
    if (document.getElementById('touchPointerCursor')) {
        return;
    }
    const cursorEl = document.createElement('div');
    cursorEl.id = 'touchPointerCursor';
    cursorEl.className = 'touch-pointer-cursor';
    cursorEl.innerHTML = '<svg width="28" height="28" viewBox="0 0 28 28" xmlns="http://www.w3.org/2000/svg"><circle cx="4" cy="4" r="3.5" fill="rgba(0, 229, 255, 0.85)" stroke="#000000" stroke-width="1.2"/><path d="M4 4 L11 23 L14.8 15.8 L22 12 Z" fill="#ffffff" stroke="#000000" stroke-width="2" stroke-linejoin="round"/></svg>';
    document.body.appendChild(cursorEl);

    const moveCursor = (x, y) => {
        cursorEl.style.transform = `translate3d(${Math.round(x - 4)}px, ${Math.round(y - 4)}px, 0)`;
    };

    moveCursor(window.innerWidth / 2, window.innerHeight / 2);

    window.addEventListener('pointerdown', (e) => {
        cursorEl.classList.add('pressing');
        moveCursor(e.clientX, e.clientY);
    }, { passive: true, capture: true });

    window.addEventListener('pointermove', (e) => {
        moveCursor(e.clientX, e.clientY);
    }, { passive: true, capture: true });

    window.addEventListener('pointerup', () => {
        cursorEl.classList.remove('pressing');
    }, { passive: true, capture: true });

    window.addEventListener('touchstart', (e) => {
        if (e.touches && e.touches.length > 0) {
            cursorEl.classList.add('pressing');
            moveCursor(e.touches[0].clientX, e.touches[0].clientY);
        }
    }, { passive: true, capture: true });

    window.addEventListener('touchmove', (e) => {
        if (e.touches && e.touches.length > 0) {
            moveCursor(e.touches[0].clientX, e.touches[0].clientY);
        }
    }, { passive: true, capture: true });

    window.addEventListener('touchend', () => {
        cursorEl.classList.remove('pressing');
    }, { passive: true, capture: true });
}

// ==========================================
// Initialization on Load
// ==========================================

async function initApp() {
    if (window.location.hostname === '127.0.0.1' || window.location.hostname === 'localhost') {
        document.documentElement.classList.add('kiosk-touchscreen');
    }
    initTouchPointerTracker();
    await loadAppViews();
    bindShellEventListeners();

    try {
        const params = new URLSearchParams(window.location.search);
        const savedTab = params.get('tab') || localStorage.getItem('active_tab') || 'apps';
        if (['gantry', 'controls', 'apps', 'power'].includes(savedTab)) {
            ui.switchTab(savedTab);
        }
        const savedAppsSub = params.get('apps_sub') || localStorage.getItem('apps_subview') || 'launcher';
        ui.openAppsSubView(savedAppsSub);
        fetchBeatBanditTracks(undefined);
        const reqTrack = params.get('track');
        if (reqTrack) {
            setSelectedBeatBanditTrackId(reqTrack);
            loadChoreographyForTrack(reqTrack);
        }
        if (savedAppsSub === 'beat_bandit') {
            const savedStudioTab = params.get('bb_tab') || 'player';
            if (['player', 'timeline', 'poses', 'settings'].includes(savedStudioTab)) {
                ui.switchBbStudioTab(savedStudioTab);
                if (savedStudioTab !== 'player') {
                    loadChoreographyForTrack(reqTrack || selectedBeatBanditTrackId);
                }
            }
        }
        const savedBackendSub = params.get('backend_sub') || localStorage.getItem('backend_subview') || 'main';
        ui.openBackendSubView(savedBackendSub);
        const savedMode = params.get('mode') || localStorage.getItem('apps_mode') || 'controls';
        ui.switchAppsMode(savedMode);
        const savedPresetMode = params.get('preset_mode') || localStorage.getItem('preset_mode') || 'normal';
        if (['normal', 'demo', 'angry', 'dance'].includes(savedPresetMode)) {
            ui.setPresetsMode(savedPresetMode);
        }
        const savedBbPage = parseInt(params.get('bb_page') || localStorage.getItem('bb_page') || '0', 10);
        if (!isNaN(savedBbPage)) setBeatBanditTrackPage(savedBbPage);
        ui.renderBeatBanditTracksList(cachedBeatBanditTracks);
    } catch(e) { console.debug('[UI Catch]', e); }

    // Fetch dynamic motor bounds and limits from backend
    api.fetchMotorLimits();

    // Dynamic App Catalog Discovery with exponential retry
    const loadAppsWithRetry = (retries = 6, delayMs = 500) => {
        fetchAndRenderAppsCatalog().then(success => {
            if (!success && retries > 0) {
                setTimeout(() => loadAppsWithRetry(retries - 1, Math.min(delayMs * 1.5, 3000)), delayMs);
            }
        });
    };
    loadAppsWithRetry();

    // Start sequential telemetry loop
    pollTelemetry();
}

if (document.readyState === 'loading') {
    document.addEventListener('DOMContentLoaded', () => {
        initApp().catch(err => console.error('Failed to initialize app:', err));
    });
} else {
    initApp().catch(err => console.error('Failed to initialize app:', err));
}
