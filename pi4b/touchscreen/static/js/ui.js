/**
 * Overlander 4 Touch Controller - Core Shell UI & DOM Management Module
 *
 * Per-application views and UI logic live in their respective `pi4b/apps/<app>/`
 * folders and are served dynamically via `/app_assets/<app>/`.
 */

import {
    isLeaderRunning,
    isFollowerRunning,
    isMasterDaemonRunning,
    isRobotReady,
    isDrivetrainConnected,
    isServosPowered,
    isStudioRunning,
    isClackPoseRunning,
    isBeatBanditAppRunning,
    isBeatBanditDancing,
    isListenerAppRunning,
    isSceneClientAppRunning,
    timelineIsPlaying,
    currentAppsSubView,
    currentConfig,
    selectedConfigKey,
    setConfigLimits,
    mergeConfigTelemetry,
    lastRenderedButtonsKey,
    lastRenderedConfigKey,
    lastRenderedSliderText,
    lastRenderedTeleopText,
    lastRenderedPowerText,
    setCurrentVerifiedPos,
    setIsLeaderRunning,
    setIsFollowerRunning,
    setIsMasterDaemonRunning,
    setIsRobotReady,
    setIsDrivetrainConnected,
    setIsServosPowered,
    setCurrentBusVoltage,
    setIsStudioRunning,
    setIsClackPoseRunning,
    setIsBeatBanditAppRunning,
    setIsListenerAppRunning,
    setIsSceneClientAppRunning,
    setCurrentAppsSubView,
    setCurrentBackendSubView,
    isDrawerOpen,
    setIsDrawerOpen,
    setRegisteredAppsList,
    setActiveBreadcrumbs,
    setAuxCalibrationData,
    currentCarouselIndex,
    setCurrentCarouselIndex,
    setLastRenderedButtonsKey,
    setLastRenderedConfigKey,
    setLastRenderedSliderText,
    setLastRenderedTeleopText,
    setLastRenderedPowerText
} from './state.js';

import {
    updatePiranhaPoseButtons,
    updatePiranhaPoseTelemetry,
    switchAppsMode,
    setPresetsMode,
    toggleOverwriteMode,
    getModeSlots,
    renderPresetsGrid,
    changePresetsPage
} from '/app_assets/preset_app/ui.js?v=4.5';

import {
    updateServoStudioButtons
} from '/app_assets/servo_studio/ui.js?v=4.5';

import {
    updateBeatBanditButtons,
    updateBeatBanditTelemetry,
    handleBeatBanditPageToggle,
    renderBeatBanditTracksList,
    selectBeatBanditTrack,
    switchBbStudioTab,
    renderTimeline,
    updateTimelinePlayhead,
    openMoveInspector,
    closeMoveInspector,
    renderPosesList,
    updatePoseSliders,
    renderSettingsView,
    openDirectorModal,
    closeDirectorModal,
    renderDirectorLoading,
    renderDirectorBrief
} from '/app_assets/beat_bandit/ui.js?v=4.5';

import {
    updateListenerButtons,
    renderListenerTracks
} from '/app_assets/listener_app/ui.js?v=4.5';

import {
    updateSceneClientButtons,
    updateSceneClientTelemetry
} from '/app_assets/scene_client_app/ui.js?v=4.5';

export {
    switchAppsMode,
    setPresetsMode,
    toggleOverwriteMode,
    getModeSlots,
    renderPresetsGrid,
    changePresetsPage,
    handleBeatBanditPageToggle,
    renderBeatBanditTracksList,
    selectBeatBanditTrack,
    switchBbStudioTab,
    renderTimeline,
    updateTimelinePlayhead,
    openMoveInspector,
    closeMoveInspector,
    renderPosesList,
    updatePoseSliders,
    renderSettingsView,
    openDirectorModal,
    closeDirectorModal,
    renderDirectorLoading,
    renderDirectorBrief,
    renderListenerTracks
};

export function setHeaderAlert(msg) {
    const el = document.getElementById('sliderValDisplay');
    if (el) {
        el.innerHTML = '<span style="color:#ff3344; font-weight:900;">⚡ ' + (msg || '12V POWER OFF') + '</span>';
    }
}

export function renderButtonStates() {
    const stateKey = `${isFollowerRunning}_${isLeaderRunning}_${isStudioRunning}_${isClackPoseRunning}_${isBeatBanditAppRunning}_${isBeatBanditDancing}_${timelineIsPlaying}_${isListenerAppRunning}_${isSceneClientAppRunning}_${isMasterDaemonRunning}_${isRobotReady}_${isDrivetrainConnected}_${isServosPowered}`;
    if (lastRenderedButtonsKey === stateKey) {
        return; // Zero DOM mutations when state is unchanged
    }
    setLastRenderedButtonsKey(stateKey);

    // Follower button
    const followerBtn = document.getElementById('followerBtn');
    const followerBtnText = document.getElementById('followerBtnText');
    if (followerBtn) {
        followerBtn.style.borderColor = isFollowerRunning ? '#00ff66' : '#444444';
        followerBtn.style.color = isFollowerRunning ? '#00ff66' : '#ffffff';
        if (followerBtnText) followerBtnText.innerText = isFollowerRunning ? 'STOP TELEOP' : 'START TELEOP';
    }

    // Leader button
    const leaderBtn = document.getElementById('leaderBtn');
    const leaderBtnText = document.getElementById('leaderBtnText');
    if (leaderBtn) {
        leaderBtn.style.borderColor = isLeaderRunning ? '#00e5ff' : '#444444';
        leaderBtn.style.color = isLeaderRunning ? '#00e5ff' : '#ffffff';
        if (leaderBtnText) leaderBtnText.innerText = isLeaderRunning ? 'STOP LEADER' : 'START LEADER';
    }

    // Teleop Submenu buttons
    const subFollowerBtn = document.getElementById('subFollowerBtn');
    const subFollowerBtnText = document.getElementById('subFollowerBtnText');
    if (subFollowerBtn) {
        subFollowerBtn.style.borderColor = isFollowerRunning ? '#00ff66' : '#444444';
        subFollowerBtn.style.color = isFollowerRunning ? '#00ff66' : '#ffffff';
        if (subFollowerBtnText) subFollowerBtnText.innerText = isFollowerRunning ? 'STOP FOLLOWER ARM' : 'START FOLLOWER ARM';
    }
    const subLeaderBtn = document.getElementById('subLeaderBtn');
    const subLeaderBtnText = document.getElementById('subLeaderBtnText');
    if (subLeaderBtn) {
        subLeaderBtn.style.borderColor = isLeaderRunning ? '#00e5ff' : '#444444';
        subLeaderBtn.style.color = isLeaderRunning ? '#00e5ff' : '#ffffff';
        if (subLeaderBtnText) subLeaderBtnText.innerText = isLeaderRunning ? 'STOP LEADER ARM' : 'START LEADER ARM';
    }

    // Delegate per-app button state rendering
    updateServoStudioButtons();
    updatePiranhaPoseButtons();
    updateBeatBanditButtons();
    updateListenerButtons();
    updateSceneClientButtons();

    // Apps status readout
    const appsStatus = document.getElementById('appsStatus');
    if (appsStatus) {
        if (isBeatBanditDancing) {
            appsStatus.innerText = 'BEAT BANDIT DANCING';
            appsStatus.style.color = '#ff00cc';
        } else if (isBeatBanditAppRunning) {
            appsStatus.innerText = 'BEAT BANDIT ACTIVE';
            appsStatus.style.color = '#a855f7';
        } else if (isSceneClientAppRunning) {
            appsStatus.innerText = 'SCENE CLIENT ACTIVE';
            appsStatus.style.color = '#00ff66';
        } else if (isListenerAppRunning) {
            appsStatus.innerText = 'VOICE LISTENER ACTIVE';
            appsStatus.style.color = '#00f2fe';
        } else if (isClackPoseRunning) {
            appsStatus.innerText = 'PIRANHA POSE ACTIVE';
            appsStatus.style.color = '#00ff66';
        } else if (isStudioRunning) {
            appsStatus.innerText = 'CALIBRATION STUDIO ACTIVE';
            appsStatus.style.color = '#ffaa00';
        } else {
            appsStatus.innerText = 'ROBOT APPS IDLE';
            appsStatus.style.color = '#888888';
        }
    }

    // Robot backend button
    const masterBtn = document.getElementById('masterDaemonBtn');
    const masterBtnText = document.getElementById('masterDaemonBtnText');
    const masterBtnSub = document.getElementById('masterDaemonBtnSub');
    if (masterBtn) {
        if (isMasterDaemonRunning) {
            masterBtn.style.borderColor = '#00ff66';
            masterBtn.style.color = '#00ff66';
            masterBtn.style.background = 'rgba(0, 255, 102, 0.12)';
            if (masterBtnText) masterBtnText.innerText = '🟢 STOP ROBOT BACKEND';
            if (masterBtnSub) {
                masterBtnSub.innerText = '(PORT 8085 RUNNING)';
                masterBtnSub.style.color = '#aaffcc';
            }
        } else {
            masterBtn.style.borderColor = '#ffaa00';
            masterBtn.style.color = '#ffffff';
            masterBtn.style.background = '#181818';
            if (masterBtnText) masterBtnText.innerText = '🤖 START ROBOT BACKEND';
            if (masterBtnSub) {
                masterBtnSub.innerText = '(BACKEND STOPPED)';
                masterBtnSub.style.color = '#ffcc88';
            }
        }
    }

    // Drawer Teleop & Input Buttons
    const drawerFollowerBtn = document.getElementById('drawerFollowerBtn');
    const drawerFollowerText = document.getElementById('drawerFollowerText');
    if (drawerFollowerBtn) {
        drawerFollowerBtn.style.borderColor = isFollowerRunning ? '#00ff66' : '#444444';
        drawerFollowerBtn.style.color = isFollowerRunning ? '#00ff66' : '#ffffff';
        if (drawerFollowerText) drawerFollowerText.innerText = isFollowerRunning ? 'STOP TELEOP' : 'START TELEOP';
    }
    const drawerLeaderBtn = document.getElementById('drawerLeaderBtn');
    const drawerLeaderText = document.getElementById('drawerLeaderText');
    if (drawerLeaderBtn) {
        drawerLeaderBtn.style.borderColor = isLeaderRunning ? '#00e5ff' : '#444444';
        drawerLeaderBtn.style.color = isLeaderRunning ? '#00e5ff' : '#ffffff';
        if (drawerLeaderText) drawerLeaderText.innerText = isLeaderRunning ? 'STOP LEADER' : 'START LEADER';
    }

    // Top Bar Status Pill
    const topStatusDot = document.getElementById('topStatusDot');
    const topStatusText = document.getElementById('topStatusText');
    if (topStatusDot && topStatusText) {
        if (isBeatBanditDancing) {
            topStatusDot.className = 'status-led led-green';
            topStatusText.innerText = 'BEAT BANDIT DANCING';
        } else if (isBeatBanditAppRunning) {
            topStatusDot.className = 'status-led led-green';
            topStatusText.innerText = 'BEAT BANDIT ACTIVE';
        } else if (isClackPoseRunning) {
            topStatusDot.className = 'status-led led-green';
            topStatusText.innerText = 'PIRANHA POSE ACTIVE';
        } else if (isSceneClientAppRunning) {
            topStatusDot.className = 'status-led led-green';
            topStatusText.innerText = 'SCENE CLIENT ACTIVE';
        } else if (isListenerAppRunning) {
            topStatusDot.className = 'status-led led-green';
            topStatusText.innerText = 'VOICE LISTENER ACTIVE';
        } else if (isFollowerRunning) {
            topStatusDot.className = 'status-led led-green';
            topStatusText.innerText = 'TELEOP ACTIVE';
        } else if (!isMasterDaemonRunning) {
            topStatusDot.className = 'status-led led-red';
            topStatusText.innerText = 'BACKEND OFFLINE';
        } else if (isRobotReady) {
            topStatusDot.className = 'status-led led-green';
            topStatusText.innerText = 'ROBOT READY';
        } else if (!isServosPowered && !isDrivetrainConnected) {
            topStatusDot.className = 'status-led led-red';
            topStatusText.innerText = 'HARDWARE UNPLUGGED';
        } else if (!isServosPowered) {
            topStatusDot.className = 'status-led led-amber';
            topStatusText.innerText = 'NO 12V / SERVOS';
        } else if (!isDrivetrainConnected) {
            topStatusDot.className = 'status-led led-amber';
            topStatusText.innerText = 'NO KB2040';
        } else {
            topStatusDot.className = 'status-led led-amber';
            topStatusText.innerText = 'INITIALIZING...';
        }
    }
}

export function updateConfigUI() {
    const s = currentConfig.clack_threshold || 5200;
    const v = currentConfig.volume_pct !== undefined ? currentConfig.volume_pct : 100;
    const sp = currentConfig.rover_max_speed_pct || 35;
    const a = currentConfig.arm_speed_sec || 1.0;
    const sel = selectedConfigKey || 'volume_pct';

    const stateKey = `${s}_${v}_${sp}_${a}_${sel}`;
    if (lastRenderedConfigKey === stateKey) {
        return; // Zero DOM churn
    }
    setLastRenderedConfigKey(stateKey);

    // Active Card Selection Highlight
    const cardVol = document.getElementById('cfgCardVol');
    const cardSpeed = document.getElementById('cfgCardSpeed');
    const cardArm = document.getElementById('cfgCardArm');
    const cardSens = document.getElementById('cfgCardSens');
    if (cardVol) cardVol.classList.toggle('selected', sel === 'volume_pct');
    if (cardSpeed) cardSpeed.classList.toggle('selected', sel === 'rover_max_speed_pct');
    if (cardArm) cardArm.classList.toggle('selected', sel === 'arm_speed_sec');
    if (cardSens) cardSens.classList.toggle('selected', sel === 'clack_threshold');

    // 1. Sensitivity Threshold
    const elSens = document.getElementById('cfgSensVal');
    if (elSens) elSens.innerText = s;
    const bLow = document.getElementById('cfgSensLow');
    const bNorm = document.getElementById('cfgSensNorm');
    const bHi = document.getElementById('cfgSensHi');
    if (bLow) bLow.classList.toggle('active', s >= 7000);
    if (bNorm) bNorm.classList.toggle('active', s >= 4500 && s < 7000);
    if (bHi) bHi.classList.toggle('active', s < 4500);

    const slBtn = document.getElementById('sensLowBtn');
    const snBtn = document.getElementById('sensNormBtn');
    const shBtn = document.getElementById('sensHiBtn');
    if (slBtn) { slBtn.style.borderColor = (s >= 7000) ? '#00e5ff' : '#555'; slBtn.style.color = (s >= 7000) ? '#00e5ff' : '#fff'; }
    if (snBtn) { snBtn.style.borderColor = (s >= 4500 && s < 7000) ? '#00e5ff' : '#555'; snBtn.style.color = (s >= 4500 && s < 7000) ? '#00e5ff' : '#fff'; }
    if (shBtn) { shBtn.style.borderColor = (s < 4500) ? '#00e5ff' : '#555'; shBtn.style.color = (s < 4500) ? '#00e5ff' : '#fff'; }

    // 2. Volume
    const elVol = document.getElementById('cfgVolVal');
    if (elVol) elVol.innerText = v + '%';
    const bV50 = document.getElementById('cfgVol50');
    const bV75 = document.getElementById('cfgVol75');
    const bV100 = document.getElementById('cfgVol100');
    const bV150 = document.getElementById('cfgVol150');
    if (bV50) bV50.classList.toggle('active', v === 50);
    if (bV75) bV75.classList.toggle('active', v === 75);
    if (bV100) bV100.classList.toggle('active', v === 100);
    if (bV150) bV150.classList.toggle('active', v === 150);

    // 3. Rover Speed
    const off = Math.round(500 * (sp / 100));
    const elSp = document.getElementById('cfgSpeedVal');
    if (elSp) elSp.innerText = sp + '% (' + off + 'µs)';
    const bS35 = document.getElementById('cfgSpeed35');
    const bS50 = document.getElementById('cfgSpeed50');
    const bS70 = document.getElementById('cfgSpeed70');
    const bS100 = document.getElementById('cfgSpeed100');
    if (bS35) bS35.classList.toggle('active', sp === 35);
    if (bS50) bS50.classList.toggle('active', sp === 50);
    if (bS70) bS70.classList.toggle('active', sp === 70);
    if (bS100) bS100.classList.toggle('active', sp === 100);

    // 4. Arm Move Speed
    const elArm = document.getElementById('cfgArmVal');
    if (elArm) elArm.innerText = a.toFixed(1) + 's';
    const bA03 = document.getElementById('cfgArm03');
    const bA06 = document.getElementById('cfgArm06');
    const bA10 = document.getElementById('cfgArm10');
    const bA15 = document.getElementById('cfgArm15');
    if (bA03) bA03.classList.toggle('active', Math.abs(a - 0.3) < 0.05);
    if (bA06) bA06.classList.toggle('active', Math.abs(a - 0.6) < 0.05);
    if (bA10) bA10.classList.toggle('active', Math.abs(a - 1.0) < 0.05);
    if (bA15) bA15.classList.toggle('active', Math.abs(a - 1.5) < 0.05);
}

export function updateBreadcrumbs(crumbs) {
    if (!Array.isArray(crumbs)) return;
    setActiveBreadcrumbs(crumbs);
    const nav = document.getElementById('breadcrumbNav');
    if (!nav) return;
    nav.innerHTML = '';
    crumbs.forEach((crumb, idx) => {
        if (idx > 0) {
            const sep = document.createElement('span');
            sep.className = 'separator';
            sep.innerText = '>';
            nav.appendChild(sep);
        }
        const span = document.createElement('span');
        const isLast = (idx === crumbs.length - 1);
        span.className = 'crumb' + (isLast ? ' active' : '');
        span.innerText = crumb.name;
        if (crumb.action && !isLast) {
            span.style.cursor = 'pointer';
            span.addEventListener('click', crumb.action);
        }
        nav.appendChild(span);
    });
}

export function toggleQuickControlDrawer(forceState) {
    const newState = (typeof forceState === 'boolean') ? forceState : !isDrawerOpen;
    setIsDrawerOpen(newState);

    const drawer = document.getElementById('quickControlDrawer');
    const backdrop = document.getElementById('drawerBackdrop');
    const toggleBtn = document.getElementById('drawerToggleBtn');

    if (drawer) {
        if (newState) {
            drawer.classList.add('open');
            drawer.setAttribute('aria-hidden', 'false');
        } else {
            drawer.classList.remove('open');
            drawer.setAttribute('aria-hidden', 'true');
        }
    }
    if (backdrop) {
        if (newState) {
            backdrop.classList.add('active');
            backdrop.setAttribute('aria-hidden', 'false');
        } else {
            backdrop.classList.remove('active');
            backdrop.setAttribute('aria-hidden', 'true');
        }
    }
    if (toggleBtn) {
        toggleBtn.setAttribute('aria-expanded', newState ? 'true' : 'false');
        if (newState) {
            toggleBtn.classList.add('active');
        } else {
            toggleBtn.classList.remove('active');
        }
    }
}

export function renderAppCarousel(appsList, activeIndex, onCardClick) {
    if (!Array.isArray(appsList) || appsList.length === 0) return;
    setRegisteredAppsList(appsList);
    const stage = document.getElementById('carouselStage');
    const dotsContainer = document.getElementById('carouselDots');
    const counterEl = document.getElementById('carouselCounter');
    if (!stage) return;

    const total = appsList.length;
    const idx = ((activeIndex % total) + total) % total;
    setCurrentCarouselIndex(idx);
    const app = appsList[idx];

    // 1. Build Hero Card for Active App
    stage.innerHTML = '';
    const heroCard = document.createElement('div');
    heroCard.className = 'carousel-hero-card' + (app.is_running ? ' running' : '');
    heroCard.id = 'carouselHeroCard_' + app.name;
    heroCard.dataset.app = app.name;

    const header = document.createElement('div');
    header.className = 'carousel-hero-header';

    const iconSpan = document.createElement('span');
    iconSpan.className = 'carousel-hero-icon';
    iconSpan.innerText = app.icon || '🤖';

    const titleGroup = document.createElement('div');
    titleGroup.className = 'carousel-hero-title-group';

    const titleDiv = document.createElement('div');
    titleDiv.className = 'carousel-hero-title';
    titleDiv.innerText = (app.title || app.name).toUpperCase();

    const descDiv = document.createElement('div');
    descDiv.className = 'carousel-hero-desc';
    descDiv.innerText = app.description || '';

    titleGroup.appendChild(titleDiv);
    titleGroup.appendChild(descDiv);
    header.appendChild(iconSpan);
    header.appendChild(titleGroup);

    const badge = document.createElement('span');
    badge.className = 'app-card-badge';
    badge.innerText = app.is_running ? 'RUNNING' : 'IDLE';
    header.appendChild(badge);

    const footer = document.createElement('div');
    footer.className = 'carousel-hero-footer';

    const tagsDiv = document.createElement('div');
    tagsDiv.className = 'carousel-hero-tags';
    const tags = Array.isArray(app.tags) ? app.tags.slice(0, 3) : [];
    tags.forEach(t => {
        const tagSpan = document.createElement('span');
        tagSpan.className = 'carousel-tag';
        tagSpan.innerText = t;
        tagsDiv.appendChild(tagSpan);
    });

    const actionDiv = document.createElement('div');
    actionDiv.className = 'carousel-hero-action';
    actionDiv.innerHTML = app.is_running 
        ? '<span>⚡</span><span>RUNNING (TAP TO OPEN)</span>'
        : '<span>🚀</span><span>TAP TO LAUNCH</span>';

    footer.appendChild(tagsDiv);
    footer.appendChild(actionDiv);

    heroCard.appendChild(header);
    heroCard.appendChild(footer);

    if (typeof onCardClick === 'function') {
        heroCard.addEventListener('click', () => onCardClick(app));
    }
    stage.appendChild(heroCard);

    // 2. Render Pagination Dots
    if (dotsContainer) {
        dotsContainer.innerHTML = '';
        appsList.forEach((a, i) => {
            const dot = document.createElement('div');
            dot.className = 'carousel-dot' + (i === idx ? ' active' : '');
            dot.title = a.title || a.name;
            dot.addEventListener('click', (e) => {
                e.stopPropagation();
                renderAppCarousel(appsList, i, onCardClick);
            });
            dotsContainer.appendChild(dot);
        });
    }

    // 3. Update Counter
    if (counterEl) {
        counterEl.innerText = `APP ${idx + 1} OF ${total}: ${(app.title || app.name).toUpperCase()}`;
    }
}

export function renderDynamicAppLauncher(appsList, onCardClick) {
    if (!Array.isArray(appsList) || appsList.length === 0) return;
    setRegisteredAppsList(appsList);
    renderAppCarousel(appsList, currentCarouselIndex, onCardClick);
}

export function switchTab(tabId) {
    try { localStorage.setItem('active_tab', tabId); } catch(e) { console.debug('[UI Catch]', e); }
    document.querySelectorAll('.tab-panel').forEach(p => p.classList.remove('active'));

    const bPower = document.getElementById('topBtnPower');
    if (bPower) {
        if (tabId === 'power') bPower.classList.add('active');
        else bPower.classList.remove('active');
    }

    if (tabId === 'gantry') {
        const p = document.getElementById('panelGantry');
        if (p) p.classList.add('active');
        updateBreadcrumbs([
            { name: 'APPS', action: () => { switchTab('apps'); openAppsSubView('launcher'); } },
            { name: 'GANTRY', action: null }
        ]);
    } else if (tabId === 'controls') {
        const p = document.getElementById('panelControls');
        if (p) p.classList.add('active');
        updateBreadcrumbs([
            { name: 'APPS', action: () => { switchTab('apps'); openAppsSubView('launcher'); } },
            { name: 'CONTROLS', action: null }
        ]);
    } else if (tabId === 'apps') {
        const p = document.getElementById('panelApps');
        if (p) p.classList.add('active');
        updateBreadcrumbs([
            { name: 'APPS', action: () => openAppsSubView('launcher') }
        ]);
    } else if (tabId === 'power') {
        const p = document.getElementById('panelPower');
        if (p) p.classList.add('active');
        updateBreadcrumbs([
            { name: 'APPS', action: () => { switchTab('apps'); openAppsSubView('launcher'); } },
            { name: 'BACKEND', action: null }
        ]);
    }
}

export function openAppsSubView(subview) {
    setCurrentAppsSubView(subview);
    try { localStorage.setItem('apps_subview', subview); } catch(e) { console.debug('[UI Catch]', e); }
    const vLauncher = document.getElementById('appsViewLauncher');
    const vClacker = document.getElementById('appsViewClacker');
    const vStudio = document.getElementById('appsViewStudio');
    const vBeatBandit = document.getElementById('appsViewBeatBandit');
    const vListener = document.getElementById('appsViewListener');
    const vSceneClient = document.getElementById('appsViewSceneClient');
    const vTeleop = document.getElementById('appsViewTeleop');

    if (vLauncher) vLauncher.style.display = (subview === 'launcher') ? 'block' : 'none';
    if (vClacker) vClacker.style.display = (subview === 'clacker') ? 'block' : 'none';
    if (vStudio) vStudio.style.display = (subview === 'studio') ? 'flex' : 'none';
    if (vBeatBandit) vBeatBandit.style.display = (subview === 'beat_bandit') ? 'flex' : 'none';
    if (vListener) vListener.style.display = (subview === 'listener') ? 'flex' : 'none';
    if (vSceneClient) vSceneClient.style.display = (subview === 'scene_client') ? 'flex' : 'none';
    if (vTeleop) vTeleop.style.display = (subview === 'teleop') ? 'flex' : 'none';

    if (subview === 'launcher') {
        updateBreadcrumbs([{ name: 'APPS', action: null }]);
    } else if (subview === 'clacker') {
        updateBreadcrumbs([
            { name: 'APPS', action: () => openAppsSubView('launcher') },
            { name: 'PIRANHA POSE', action: null }
        ]);
    } else if (subview === 'studio') {
        updateBreadcrumbs([
            { name: 'APPS', action: () => openAppsSubView('launcher') },
            { name: 'SERVO STUDIO', action: null }
        ]);
    } else if (subview === 'beat_bandit') {
        updateBreadcrumbs([
            { name: 'APPS', action: () => openAppsSubView('launcher') },
            { name: 'BEAT BANDIT', action: null }
        ]);
    } else if (subview === 'listener') {
        updateBreadcrumbs([
            { name: 'APPS', action: () => openAppsSubView('launcher') },
            { name: 'VOICE LISTENER', action: null }
        ]);
    } else if (subview === 'scene_client') {
        updateBreadcrumbs([
            { name: 'APPS', action: () => openAppsSubView('launcher') },
            { name: 'SCENE CLIENT', action: null }
        ]);
    } else if (subview === 'teleop') {
        updateBreadcrumbs([
            { name: 'APPS', action: () => openAppsSubView('launcher') },
            { name: 'TELEOP', action: null }
        ]);
    }
}

export function openBackendSubView(subview) {
    setCurrentBackendSubView(subview);
    try { localStorage.setItem('backend_subview', subview); } catch(e) { console.debug('[UI Catch]', e); }
    const vMain = document.getElementById('backendViewMain');
    const vPower = document.getElementById('backendViewPower');
    const vConfig = document.getElementById('backendViewConfig');

    if (vMain) vMain.style.display = (subview === 'main') ? 'flex' : 'none';
    if (vPower) vPower.style.display = (subview === 'power') ? 'flex' : 'none';
    if (vConfig) vConfig.style.display = (subview === 'config') ? 'flex' : 'none';
}

export function updateTelemetryUI(data) {
    if (!data) {
        const sliderEl = document.getElementById('sliderValDisplay');
        if (sliderEl && lastRenderedSliderText !== 'OFFLINE') {
            sliderEl.innerHTML = '<span style="color:#ff9900;">Pedestal: --°</span> <span style="color:#666;">|</span> <span style="color:#00e5ff;">Gantry: --</span>';
            setLastRenderedSliderText('OFFLINE');
        }
        const teleopEl = document.getElementById('teleopStatus');
        if (teleopEl && lastRenderedTeleopText !== 'DAEMON OFF') {
            teleopEl.innerText = 'DAEMON OFF';
            teleopEl.style.color = '#ff3344';
            setLastRenderedTeleopText('DAEMON OFF');
        }
        setIsFollowerRunning(false);
        setIsLeaderRunning(false);
        const topVoskDot = document.getElementById('topVoskDot');
        if (topVoskDot) topVoskDot.className = 'status-led led-red';
        const topVoskLabel = document.getElementById('topVoskLabel');
        if (topVoskLabel) topVoskLabel.style.color = '#888888';
        renderButtonStates();
        return;
    }

    // 1. Motor Position Readout (Tab 1 & Drawer)
    const ht = data.hardware_telemetry || {};
    const servoDict = (ht.servos && ht.servos.servos) ? ht.servos.servos : (ht.servos || data.servos || {});
    const m7 = servoDict['7'] || servoDict[7];
    const m8 = servoDict['8'] || servoDict[8];
    const m7Angle = (m7 && (m7.angle !== undefined ? m7.angle : (m7.normalized !== undefined && m7.normalized !== null ? Math.round(m7.normalized * 3.6) : null)));
    let m7Str = (m7Angle !== undefined && m7Angle !== null) ? m7Angle + '°' : '--°';
    const m8Pos = (m8 && (m8.pos !== undefined ? m8.pos : m8.raw));
    let m8Str = (m8Pos !== undefined && m8Pos !== null) ? m8Pos + ' ticks' : '--';
    if (m8Pos !== undefined && m8Pos !== null) setCurrentVerifiedPos(m8Pos);

    const sliderTextKey = `${m7Str}_${m8Str}`;
    const sliderEl = document.getElementById('sliderValDisplay');
    const isTempText = sliderEl && (sliderEl.innerText.includes('SENDING') || sliderEl.innerText.includes('STEPPING') || sliderEl.innerText.includes('SYNCING'));
    if (lastRenderedSliderText !== sliderTextKey || isTempText) {
        setLastRenderedSliderText(sliderTextKey);
        if (sliderEl) {
            sliderEl.innerHTML = `<span style="color:#ff9900;">Pedestal: ${m7Str}</span> <span style="color:#666;">|</span> <span style="color:#00e5ff;">Gantry: ${m8Str}</span>`;
        }
        const drawerSliderEl = document.getElementById('drawerSliderValDisplay');
        if (drawerSliderEl) {
            drawerSliderEl.innerHTML = `<span style="color:#ff9900;">Ped: ${m7Str}</span> | <span style="color:#00e5ff;">Gantry: ${m8Str}</span>`;
        }
    }

    // App Manager & Service State
    const ams = ht.app_manager_status || {};
    let activeAppName = (data && data.active_app) || ht.current_app || ams.current_app;
    if (!activeAppName && Array.isArray(ht.apps)) {
        const runningAppObj = ht.apps.find(a => a.is_running);
        if (runningAppObj) activeAppName = runningAppObj.name;
    }
    const currentApp = activeAppName;

    if (!currentApp) {
        window._lastAutoNavigatedApp = null;
    } else if (window._lastAutoNavigatedApp !== currentApp) {
        window._lastAutoNavigatedApp = currentApp;
        if (currentApp === 'beat_bandit_app' || currentApp === 'beat_bandit') {
            switchTab('apps');
            openAppsSubView('beat_bandit');
        } else if (currentApp === 'listener_app') {
            switchTab('apps');
            openAppsSubView('listener');
        } else if (currentApp === 'scene_client_app') {
            switchTab('apps');
            openAppsSubView('scene_client');
        } else if (currentApp === 'clack_pose_app' || currentApp === 'piranha_pose_app' || currentApp === 'preset_app') {
            switchTab('apps');
            openAppsSubView('clacker');
        }
    }
    const telemLeader = ht.leader;

    const wasStudioRunning = isStudioRunning;
    setIsStudioRunning(currentApp === 'servo_studio_app');
    if (wasStudioRunning && currentApp !== 'servo_studio_app' && currentAppsSubView === 'studio') {
        openAppsSubView('launcher');
    }
    setIsClackPoseRunning(currentApp === 'clack_pose_app' || currentApp === 'piranha_pose_app');
    setIsFollowerRunning(currentApp === 'teleop_app');
    setIsLeaderRunning(!!((data.leader && data.leader.running) || (telemLeader && telemLeader.running)));
    const wasListenerRunning = isListenerAppRunning;
    setIsListenerAppRunning(currentApp === 'listener_app');
    if (wasListenerRunning && currentApp !== 'listener_app' && currentAppsSubView === 'listener') {
        openAppsSubView('launcher');
    }
    setIsSceneClientAppRunning(currentApp === 'scene_client_app');

    let teleopStatusStr = 'DAEMON OFF';
    let teleopStatusColor = '#ff3344';
    if (isStudioRunning) {
        teleopStatusStr = 'CALIBRATION ACTIVE';
        teleopStatusColor = '#ffaa00';
    } else if (isFollowerRunning) {
        teleopStatusStr = 'TELEOP ACTIVE';
        teleopStatusColor = '#00ff66';
    } else if (currentApp === 'beat_bandit_app') {
        setIsBeatBanditAppRunning(true);
        teleopStatusStr = 'BEAT BANDIT ACTIVE';
        teleopStatusColor = '#a855f7';
    } else {
        setIsBeatBanditAppRunning(false);
    }
    if (currentApp === 'listener_app') {
        teleopStatusStr = 'LISTENER ACTIVE';
        teleopStatusColor = '#00f2fe';
    } else if (currentApp === 'scene_client_app') {
        teleopStatusStr = 'SCENE CLIENT ACTIVE';
        teleopStatusColor = '#00ff66';
    } else if (currentApp === 'clack_pose_app' || currentApp === 'piranha_pose_app') {
        teleopStatusStr = 'PIRANHA POSE ACTIVE';
        teleopStatusColor = '#00e5ff';
    } else if (data.daemon_running || data.backend_online) {
        teleopStatusStr = 'DAEMON READY';
        teleopStatusColor = '#00e5ff';
    }

    if (lastRenderedTeleopText !== teleopStatusStr) {
        setLastRenderedTeleopText(teleopStatusStr);
        const teleopEl = document.getElementById('teleopStatus');
        if (teleopEl) {
            teleopEl.innerText = teleopStatusStr;
            teleopEl.style.color = teleopStatusColor;
        }
        const drawerTeleopEl = document.getElementById('drawerTeleopStatus');
        if (drawerTeleopEl) {
            drawerTeleopEl.innerText = teleopStatusStr;
            drawerTeleopEl.style.color = teleopStatusColor;
        }
    }

    // Bus voltage & aux calibration telemetry
    const sTel = ht.servos || {};
    const dTel = ht.drivetrain || {};
    const busVoltVal = (data.bus_voltage !== undefined && data.bus_voltage !== null) ? data.bus_voltage : (sTel.bus_voltage !== undefined ? sTel.bus_voltage : null);
    const voltBadge = document.getElementById('topVoltageBadge');
    if (voltBadge) {
        if (busVoltVal !== null && busVoltVal >= 1.0) {
            voltBadge.innerText = `${busVoltVal.toFixed(1)}V`;
            voltBadge.style.borderColor = busVoltVal >= 11.5 ? '#00ff66' : (busVoltVal >= 10.5 ? '#ffaa00' : '#ff3344');
            voltBadge.style.color = busVoltVal >= 11.5 ? '#00ff66' : (busVoltVal >= 10.5 ? '#ffaa00' : '#ff3344');
        } else {
            voltBadge.innerText = '12V OFF';
            voltBadge.style.borderColor = '#ff3344';
            voltBadge.style.color = '#ff3344';
        }
    }
    if (data.aux_calibration || ht.aux_calibration) {
        setAuxCalibrationData(data.aux_calibration || ht.aux_calibration);
    }

    const isDtConnected = !!(data.drivetrain_connected !== undefined ? data.drivetrain_connected : (dTel.connected || dTel.mode === 'CONNECTED'));
    const isSrvPowered = !!(data.servos_powered !== undefined ? data.servos_powered : (sTel.active && busVoltVal !== null && busVoltVal >= 10.5));
    const isRbtReady = !!(data.robot_ready !== undefined ? data.robot_ready : (isDtConnected && isSrvPowered));

    setIsDrivetrainConnected(isDtConnected);
    setIsServosPowered(isSrvPowered);
    setIsRobotReady(isRbtReady);
    setCurrentBusVoltage(busVoltVal);
    setIsMasterDaemonRunning(!!data.backend_online);

    // Delegate app-specific telemetry updates
    updatePiranhaPoseTelemetry(data, servoDict);
    const bbData = ht.beat_bandit || data.beat_bandit || {};
    updateBeatBanditTelemetry(bbData);

    const listenerData = ht.listener !== undefined ? ht.listener : data.listener;
    if (listenerData) {
        renderListenerTracks(
            listenerData.query,
            listenerData.search_results,
            listenerData.selected_index,
            listenerData.state,
            listenerData.transcript,
            listenerData.action_taken
        );
    }

    const scData = ht.scene_client !== undefined ? ht.scene_client : data.scene_client;
    if (scData) {
        updateSceneClientTelemetry(scData);
    }

    // Vosk Standby Health LED Indicator
    const topVoskDot = document.getElementById('topVoskDot');
    const topVoskLabel = document.getElementById('topVoskLabel');
    const topVoskIndicator = document.getElementById('topVoskIndicator');
    const listenerCardVoskDot = document.getElementById('listenerCardVoskDot');
    const isVoskReady = Boolean(data.vosk_ready);
    if (topVoskDot) {
        topVoskDot.className = isVoskReady ? 'status-led led-green' : 'status-led led-red';
    }
    if (topVoskLabel) {
        topVoskLabel.style.color = isVoskReady ? '#00ff66' : '#888888';
    }
    if (topVoskIndicator) {
        topVoskIndicator.title = isVoskReady ? 'Vosk Standby Server (Ready)' : 'Vosk Standby Server (Offline/Loading)';
    }
    if (listenerCardVoskDot) {
        listenerCardVoskDot.className = isVoskReady ? 'status-led led-green' : 'status-led led-red';
        listenerCardVoskDot.title = isVoskReady ? 'Vosk Standby Server (Ready)' : 'Vosk Standby Server (Offline/Loading)';
    }

    renderButtonStates();

    // Power / Connection Mode Status (Tab 4)
    const pStatus = document.getElementById('powerStatus');
    const cm = data.connection_mode || {};
    const hostIp = data.pi4b_wlan_ip || '127.0.0.1';
    let ipBadge = ` [${hostIp}]`;

    let modeBadge = '🔵 OFFLINE (ETH)';
    if (cm.mode === 'IPHONE_HOTSPOT') {
        modeBadge = '🟢 IPHONE HOTSPOT' + ipBadge;
    } else if (cm.mode === 'HOME_WIFI') {
        modeBadge = '🟢 MAESTAS MANSION' + ipBadge;
    } else if (cm.ssid) {
        modeBadge = '🟢 ' + cm.ssid.toUpperCase() + ipBadge;
    }

    if (pStatus) {
        let pStatusHtml = '';
        const isDaemonUp = !!data.daemon_running;
        const isRobotUp = !!data.robot_ready;
        const daemonBadge = isDaemonUp ? '<span style="color:#00ff66;">DAEMON: ACTIVE</span>' : '<span style="color:#ff3344;">DAEMON: OFFLINE</span>';
        const robotBadge = isRobotUp ? '<span style="color:#00ff66;">ROBOT: ACTIVE</span>' : '<span style="color:#ff3344;">ROBOT: OFFLINE</span>';
        const volt = (ht.bus_voltage !== undefined) ? ht.bus_voltage.toFixed(1) + 'V' : '--V';
        const pogoState = (ht.pogo_connected) ? 'POGO: OK' : 'POGO: DISC';

        if (isRobotUp) {
            pStatusHtml = `HOST: PI 4B [${hostIp}] | ${modeBadge} | ${daemonBadge} | ${robotBadge} | 12V: ${volt} | ${pogoState}`;
            pStatus.style.color = ht.pogo_connected ? '#00ff66' : '#00e5ff';
        } else {
            pStatusHtml = `HOST: PI 4B [${hostIp}] | ${modeBadge} | ${daemonBadge} | ${robotBadge}`;
            pStatus.style.color = isDaemonUp ? '#00e5ff' : '#ffaa00';
        }
        if (lastRenderedPowerText !== pStatusHtml) {
            setLastRenderedPowerText(pStatusHtml);
            pStatus.innerHTML = pStatusHtml;
        }
    }

    if (data.config_limits) {
        setConfigLimits(data.config_limits);
    }
    if (data.config) {
        mergeConfigTelemetry(data.config);
        updateConfigUI();
    }
}
