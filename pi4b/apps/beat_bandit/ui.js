/**
 * Overlander 4 Touch Controller - Beat Bandit (beat_bandit) UI & Controller Module
 */

import {
    isBeatBanditAppRunning,
    setIsBeatBanditAppRunning,
    isBeatBanditDancing,
    setIsBeatBanditDancing,
    beatBanditTrackPage,
    setBeatBanditTrackPage,
    selectedBeatBanditTrackId,
    setSelectedBeatBanditTrackId,
    cachedBeatBanditTracks,
    setCachedBeatBanditTracks,
    isFetchingTracks,
    setIsFetchingTracks,
    bbStudioTab,
    activeChoreoData,
    setActiveChoreoData,
    activeProbabilitiesData,
    setActiveProbabilitiesData,
    selectedMoveBlock,
    selectedMoveChannel,
    timelinePlayheadTime,
    setTimelinePlayheadTime,
    timelinePixelsPerSec,
    setTimelinePixelsPerSec,
    timelineInTime,
    setTimelineInTime,
    timelineOutTime,
    setTimelineOutTime,
    timelineLoopEnabled,
    setTimelineLoopEnabled,
    timelineIsPlaying,
    setTimelineIsPlaying,
    selectedPoseName,
    setSelectedPoseName,
    currentCustomPoseJoints,
    gantryLimits,
    activeDirectorSessionId,
    setActiveDirectorSessionId,
    setActiveDirectorBrief
} from '/js/state.js';

import * as api from '/js/api.js?v=4.5';
import { openAppsSubView, renderButtonStates, setHeaderAlert } from '/js/ui.js?v=4.5';
import {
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
} from './studio_ui.js?v=4.5';

export {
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
};

// ==========================================
// Player UI & Telemetry Rendering
// ==========================================

export function updateBeatBanditButtons() {
    const bbAppToggleBtn = document.getElementById('bbAppToggleBtn');
    const bbAppToggleBtnText = document.getElementById('bbAppToggleBtnText');
    const bbAppToggleBtnSub = document.getElementById('bbAppToggleBtnSub');
    if (bbAppToggleBtn) {
        bbAppToggleBtn.style.borderColor = isBeatBanditAppRunning ? '#a855f7' : '#444444';
        bbAppToggleBtn.style.color = isBeatBanditAppRunning ? '#e9d5ff' : '#ffffff';
        bbAppToggleBtn.style.background = isBeatBanditAppRunning ? 'linear-gradient(135deg, #4c1d95, #2e1065)' : '#181818';
        if (bbAppToggleBtnText) bbAppToggleBtnText.innerText = isBeatBanditAppRunning ? '🛑 STOP BEAT BANDIT' : '🎧 START BEAT BANDIT';
        if (bbAppToggleBtnSub) {
            bbAppToggleBtnSub.innerText = isBeatBanditAppRunning ? 'Engine Active & Ready' : 'Audio Choreography & Timeline Engine';
            bbAppToggleBtnSub.style.color = isBeatBanditAppRunning ? '#d8b4fe' : '#888';
        }
    }

    const bbMainDanceBtn = document.getElementById('bbMainDanceBtn');
    const bbMainDanceIcon = document.getElementById('bbMainDanceIcon');
    const bbMainDanceText = document.getElementById('bbMainDanceText');
    if (bbMainDanceBtn) {
        if (isBeatBanditDancing || timelineIsPlaying) {
            bbMainDanceBtn.style.background = 'linear-gradient(135deg, #dc2626, #991b1b)';
            bbMainDanceBtn.style.borderColor = '#ef4444';
            bbMainDanceBtn.style.boxShadow = '0 4px 14px rgba(239,68,68,0.5)';
            if (bbMainDanceIcon) bbMainDanceIcon.innerText = '🛑';
            if (bbMainDanceText) bbMainDanceText.innerText = 'STOP';
        } else {
            bbMainDanceBtn.style.background = 'linear-gradient(135deg, #7928ca, #ff0080)';
            bbMainDanceBtn.style.borderColor = '#ff00cc';
            bbMainDanceBtn.style.boxShadow = '0 4px 14px rgba(255,0,128,0.35)';
            if (bbMainDanceIcon) bbMainDanceIcon.innerText = '⚡';
            if (bbMainDanceText) bbMainDanceText.innerText = 'DANCE';
        }
    }

    const badgeBeatBandit = document.getElementById('badgeBeatBandit');
    if (badgeBeatBandit) {
        badgeBeatBandit.innerText = isBeatBanditAppRunning ? 'RUNNING' : 'IDLE';
        const card = document.getElementById('launchBeatBanditBtn');
        if (card) {
            if (isBeatBanditAppRunning) card.classList.add('running');
            else card.classList.remove('running');
        }
    }
}

export function updateBeatBanditTelemetry(bbData) {
    const isDancingState = !!(bbData.is_dancing || bbData.is_playing || bbData.state === 'DANCING' || bbData.state === 'PLAYING');
    setIsBeatBanditDancing(isDancingState);
    if (!isDancingState && timelineIsPlaying) {
        setTimelineIsPlaying(false);
    }

    const bbBadge = document.getElementById('bbStateBadge');
    if (bbBadge) {
        const st = bbData.state || (isBeatBanditDancing ? 'DANCING' : (isBeatBanditAppRunning ? 'ACTIVE' : 'IDLE'));
        if (bbBadge.innerText !== st) {
            bbBadge.innerText = st;
            if (st === 'DANCING' || st === 'PLAYING') {
                bbBadge.style.background = '#113311';
                bbBadge.style.color = '#00ff66';
            } else if (st === 'ANALYZING' || st === 'DOWNLOADING') {
                bbBadge.style.background = '#332200';
                bbBadge.style.color = '#ffaa00';
            } else {
                bbBadge.style.background = '#222222';
                bbBadge.style.color = '#888888';
            }
        }
    }

    const trackObj = bbData.track || (bbData.active_track ? { title: bbData.active_track, artist: bbData.artist || '' } : null);
    if (trackObj) {
        const tTitle = document.getElementById('bbTrackTitle');
        const tArtist = document.getElementById('bbTrackArtist');
        if (tTitle && trackObj.title && tTitle.innerText !== trackObj.title) tTitle.innerText = trackObj.title;
        if (tArtist && trackObj.artist && tArtist.innerText !== trackObj.artist) tArtist.innerText = trackObj.artist;
    }

    const bbProg = document.getElementById('bbProgressBar');
    const bbBeatCtr = document.getElementById('bbBeatCounter');
    const progVal = (bbData.progress !== undefined) ? bbData.progress : bbData.progress_pct;
    if (bbProg && progVal !== undefined) bbProg.style.width = progVal + '%';
    if (bbBeatCtr && bbData.current_beat !== undefined) {
        let totalB = '--';
        if (bbData.total_beats !== undefined && bbData.total_beats !== null) {
            totalB = bbData.total_beats;
        } else if (activeChoreoData && activeChoreoData.beat_times) {
            totalB = activeChoreoData.beat_times.length;
        }
        bbBeatCtr.innerText = `Beat: ${bbData.current_beat} / ${totalB}`;
    }

    if (bbData.time_sec !== undefined && (isDancingState || timelineIsPlaying)) {
        setTimelinePlayheadTime(bbData.time_sec);
        if (bbStudioTab === 'timeline') {
            updateTimelinePlayhead(bbData.time_sec);
        }
    }

    const bbBpm = document.getElementById('bbBpmDisplay');
    const bbJaw = document.getElementById('bbJawDisplay');
    const bbS7 = document.getElementById('bbS7Display');
    const bbMove = document.getElementById('bbMoveDisplay');

    const tempoVal = (bbData.tempo !== undefined) ? bbData.tempo : bbData.bpm;
    if (bbBpm && tempoVal) bbBpm.innerText = Number(tempoVal).toFixed(1) + ' BPM';
    if (bbJaw && bbData.vocal_power !== undefined) bbJaw.innerText = (Number(bbData.vocal_power) * 100).toFixed(0) + '%';
    const s7Val = (bbData.s7_angle_deg !== undefined) ? bbData.s7_angle_deg : bbData.pedestal_angle_deg;
    if (bbS7 && s7Val !== undefined && s7Val !== null) {
        const s7num = Number(s7Val);
        bbS7.innerText = (s7num > 0 ? '+' : '') + s7num.toFixed(1) + '°';
    }
    if (bbMove && bbData.current_move) bbMove.innerText = bbData.current_move;
}

export function handleBeatBanditPageToggle() {
    const totalTracks = (cachedBeatBanditTracks || []).length;
    const totalPages = Math.max(1, Math.ceil(totalTracks / 4));
    if (beatBanditTrackPage < totalPages - 1) {
        setBeatBanditTrackPage(beatBanditTrackPage + 1);
    } else {
        setBeatBanditTrackPage(0);
    }
    renderBeatBanditTracksList(cachedBeatBanditTracks);
}

export function renderBeatBanditTracksList(tracks) {
    const listEl = document.getElementById('bbTracksList');
    const pageBtn = document.getElementById('bbPageBtn');
    if (!listEl) return;
    if (!tracks || tracks.length === 0) {
        listEl.innerHTML = '<div style="grid-column: span 2; font-size: 11.5px; color: #888; text-align: center; padding: 20px;">No offline tracks cached yet.</div>';
        if (pageBtn) pageBtn.style.display = 'none';
        return;
    }

    const totalPages = Math.max(1, Math.ceil(tracks.length / 4));
    if (beatBanditTrackPage >= totalPages) setBeatBanditTrackPage(0);

    if (pageBtn) {
        if (totalPages <= 1) {
            pageBtn.style.display = 'none';
        } else {
            pageBtn.style.display = 'inline-block';
            pageBtn.innerText = (beatBanditTrackPage < totalPages - 1) ? 'NEXT ⏭️' : 'FIRST ⏮️';
        }
    }

    const startIndex = beatBanditTrackPage * 4;
    const pageTracks = tracks.slice(startIndex, startIndex + 4);

    let html = '';
    pageTracks.forEach(t => {
        const isSelected = (t.track_id === selectedBeatBanditTrackId);
        const mins = Math.floor((t.duration !== undefined && t.duration !== null ? t.duration : 0) / 60);
        const secs = Math.floor((t.duration !== undefined && t.duration !== null ? t.duration : 0) % 60).toString().padStart(2, '0');
        const timeStr = `${mins}:${secs}`;
        const bpmVal = t.tempo ? t.tempo : t.bpm;
        const bpmStr = bpmVal ? `${Math.round(bpmVal)} BPM` : '-- BPM';
        const cardBorder = isSelected ? '2px solid #ff00cc' : '1.5px solid #333348';
        const cardBg = isSelected ? 'linear-gradient(135deg, #2e1040, #180924)' : '#161622';
        const titleSafe = encodeURIComponent(t.title || '');
        const artistSafe = encodeURIComponent(t.artist || '');

        html += `
            <div class="bb-track-card" data-track-id="${t.track_id}" data-title="${titleSafe}" data-artist="${artistSafe}"
                 style="background: ${cardBg}; border: ${cardBorder}; border-radius: 6px; padding: 5px 8px; cursor: pointer; display: flex; flex-direction: column; justify-content: space-between; height: 62px; user-select: none; box-sizing: border-box; min-width: 0;">
                <div style="display: flex; justify-content: space-between; align-items: center; gap: 4px; pointer-events: none;">
                    <span style="font-size: 12px; font-weight: 900; color: #ffffff; white-space: nowrap; overflow: hidden; text-overflow: ellipsis;">${t.title || 'Unknown Track'}</span>
                    <span style="background: ${isSelected ? '#ff00cc' : '#2a2a3a'}; color: ${isSelected ? '#000' : '#888'}; font-size: 8px; font-weight: 900; padding: 1.5px 5px; border-radius: 3px; flex-shrink: 0;">${isSelected ? 'SELECTED' : 'SELECT'}</span>
                </div>
                <div style="font-size: 10px; color: #d8b4fe; font-weight: 600; white-space: nowrap; overflow: hidden; text-overflow: ellipsis; pointer-events: none;">
                    ${t.artist || 'Artist'} - ${timeStr} - ${bpmStr}
                </div>
            </div>
        `;
    });
    listEl.innerHTML = html;
}

export function selectBeatBanditTrack(trackId, encTitle, encArtist) {
    setSelectedBeatBanditTrackId(trackId);
    const title = decodeURIComponent(encTitle || '');
    const artist = decodeURIComponent(encArtist || '');
    const tTitle = document.getElementById('bbTrackTitle');
    const tArtist = document.getElementById('bbTrackArtist');
    const inp = document.getElementById('bbUrlInput');
    const bpmDisplay = document.getElementById('bbBpmDisplay');
    const beatCounter = document.getElementById('bbBeatCounter');
    const stateBadge = document.getElementById('bbStateBadge');

    if (tTitle && title) tTitle.innerText = title;
    if (tArtist && artist) tArtist.innerText = artist;
    if (inp) inp.value = trackId;

    const selectedTrack = (cachedBeatBanditTracks || []).find(t => t.track_id === trackId);
    if (selectedTrack) {
        if (bpmDisplay && selectedTrack.tempo) bpmDisplay.innerText = Math.round(selectedTrack.tempo) + ' BPM';
        if (beatCounter && selectedTrack.total_beats) beatCounter.innerText = `Beat 0/${selectedTrack.total_beats}`;
    }
    if (stateBadge && !isBeatBanditDancing) {
        stateBadge.innerText = 'SELECTED';
        stateBadge.style.background = '#2e1040';
        stateBadge.style.color = '#ff00cc';
    }
    renderBeatBanditTracksList(cachedBeatBanditTracks);
}

// ==========================================
// Action & Controller Functions
// ==========================================

export function toggleBeatBanditApp() {
    const action = isBeatBanditAppRunning ? 'stop' : 'start';
    const btn = document.getElementById('bbAppToggleBtn');
    const txt = document.getElementById('bbAppToggleBtnText');
    if (btn) {
        btn.style.opacity = '0.5';
        if (txt) txt.innerText = action === 'start' ? '⌛ STARTING...' : '⌛ STOPPING...';
    }
    if (action === 'start') {
        api.sendAppStart('beat_bandit_app')
            .then(r => r.json())
            .then(d => {
                if (d.running !== undefined) setIsBeatBanditAppRunning(d.running);
                if (btn) btn.style.opacity = '1.0';
                renderButtonStates();
            })
            .catch(() => {
                if (btn) btn.style.opacity = '1.0';
                setHeaderAlert('START FAILED');
                api.sendPlaySound({ event: 'incorrect', stop_previous: false, delay_sec: 0.0, wav_path: '' }).catch(err => console.debug('[UI Dispatch]', err));
            });
    } else {
        setTimelineIsPlaying(false);
        setIsBeatBanditDancing(false);
        api.sendAppStop('beat_bandit_app')
            .then(r => r.json())
            .then(() => {
                setIsBeatBanditAppRunning(false);
                setIsBeatBanditDancing(false);
                if (btn) btn.style.opacity = '1.0';
                renderButtonStates();
            })
            .catch(() => {
                if (btn) btn.style.opacity = '1.0';
                setHeaderAlert('STOP FAILED');
                api.sendPlaySound({ event: 'incorrect', stop_previous: false, delay_sec: 0.0, wav_path: '' }).catch(err => console.debug('[UI Dispatch]', err));
            });
    }
}

export function handleMainDanceBtnClick() {
    if (isBeatBanditDancing || timelineIsPlaying) {
        stopBeatBanditDance();
    } else {
        startBeatBanditFromInput();
    }
}

export function startBeatBanditFromInput() {
    const inp = document.getElementById('bbUrlInput');
    let val = (inp && inp.value) ? inp.value.trim() : '';
    if (!val) {
        val = selectedBeatBanditTrackId;
    }
    if (!val) {
        setHeaderAlert('NO TRACK SELECTED');
        return;
    }
    startBeatBanditTrack(val);
}

export function startBeatBanditTrack(urlOrId) {
    const btn = document.getElementById('bbMainDanceBtn');
    const txt = document.getElementById('bbMainDanceText');
    if (btn) btn.style.opacity = '0.7';
    if (txt) txt.innerText = 'STARTING...';

    api.sendBeatBanditStart(urlOrId)
        .then(r => r.json())
        .then(d => {
            if (btn) btn.style.opacity = '1.0';
            if (d && d.status === 'error') {
                setHeaderAlert(d.message || 'PLAYBACK ERROR');
                api.sendPlaySound({ event: 'incorrect', stop_previous: false, delay_sec: 0.0, wav_path: '' }).catch(err => console.debug('[UI Dispatch]', err));
                return;
            }
            setIsBeatBanditAppRunning(true);
            setIsBeatBanditDancing(true);
            renderButtonStates();
            fetchBeatBanditTracks(undefined);
        })
        .catch(() => {
            if (btn) btn.style.opacity = '1.0';
            setHeaderAlert('PLAYBACK ERROR');
            api.sendPlaySound({ event: 'incorrect', stop_previous: false, delay_sec: 0.0, wav_path: '' }).catch(err => console.debug('[UI Dispatch]', err));
        });
}

export function stopBeatBanditDance() {
    const btn = document.getElementById('bbMainDanceBtn');
    const txt = document.getElementById('bbMainDanceText');
    if (btn) btn.style.opacity = '0.5';
    if (txt) txt.innerText = 'STOPPING...';

    setTimelineIsPlaying(false);
    setIsBeatBanditDancing(false);
    api.sendBeatBanditStop()
        .then(r => r.json())
        .then(() => {
            setIsBeatBanditDancing(false);
            if (btn) btn.style.opacity = '1.0';
            renderButtonStates();
            renderTimeline();
        })
        .catch(() => {
            if (btn) btn.style.opacity = '1.0';
            api.sendPlaySound({ event: 'incorrect', stop_previous: false, delay_sec: 0.0, wav_path: '' }).catch(err => console.debug('[UI Dispatch]', err));
        });
}

export function startBeatBanditSectionPlay() {
    const tid = selectedBeatBanditTrackId || (activeChoreoData && activeChoreoData.track_id);
    if (!tid) {
        setHeaderAlert('NO TRACK SELECTED');
        return;
    }

    let start_sec = timelineInTime !== null ? timelineInTime : timelinePlayheadTime;
    let end_sec = timelineOutTime !== null ? timelineOutTime : null;

    api.sendBeatBanditStart(tid, { start_sec: start_sec, end_sec: end_sec, loop: timelineLoopEnabled })
        .then(r => r.json())
        .then(d => {
            if (d && d.status === 'error') {
                setHeaderAlert(d.message || 'SECTION PLAY ERROR');
                api.sendPlaySound({ event: 'incorrect', stop_previous: false, delay_sec: 0.0, wav_path: '' }).catch(err => console.debug('[UI Dispatch]', err));
                return;
            }
            setIsBeatBanditAppRunning(true);
            setTimelineIsPlaying(true);
            setIsBeatBanditDancing(true);
            renderTimeline();
            renderButtonStates();
        })
        .catch(() => {
            setHeaderAlert('PLAY ERROR');
            api.sendPlaySound({ event: 'incorrect', stop_previous: false, delay_sec: 0.0, wav_path: '' }).catch(err => console.debug('[UI Dispatch]', err));
        });
}

export function fetchBeatBanditTracks(targetTrackId) {
    if (isFetchingTracks) return;
    setIsFetchingTracks(true);
    api.fetchBeatBanditTracksApi()
        .then(r => r.json())
        .then(d => {
            const tracks = d.tracks || [];
            setCachedBeatBanditTracks(tracks);
            renderBeatBanditTracksList(tracks);
            loadBeatBanditProbabilities();
            if (typeof targetTrackId === 'string' && targetTrackId.length > 0) {
                const trk = tracks.find(t => t.track_id === targetTrackId);
                if (trk) {
                    selectBeatBanditTrack(trk.track_id, trk.title, trk.artist);
                    loadChoreographyForTrack(trk.track_id);
                }
            } else if ((!selectedBeatBanditTrackId || !activeChoreoData) && tracks.length > 0) {
                const selId = selectedBeatBanditTrackId || tracks[0].track_id;
                const trk = tracks.find(t => t.track_id === selId) || tracks[0];
                selectBeatBanditTrack(trk.track_id, trk.title, trk.artist);
                loadChoreographyForTrack(trk.track_id);
            }
        })
        .catch(err => console.debug('[UI Dispatch]', err))
        .finally(() => { setIsFetchingTracks(false); });
}

export function loadChoreographyForTrack(trackId) {
    const tid = trackId || selectedBeatBanditTrackId;
    if (!tid) return;

    api.fetchBeatBanditChoreo(tid)
        .then(r => r.json())
        .then(d => {
            if (d.choreography) {
                setActiveChoreoData(d.choreography);
                if (bbStudioTab === 'timeline') renderTimeline();
                else if (bbStudioTab === 'poses') renderPosesList();
                else if (bbStudioTab === 'settings') renderSettingsView();
            }
        })
        .catch(err => {
            console.error('Failed to load track choreography:', err);
            setHeaderAlert('CHOREO LOAD ERROR');
        });
}

export function loadBeatBanditProbabilities() {
    api.fetchBeatBanditProbabilities()
        .then(r => r.json())
        .then(d => {
            if (d && d.status === 'ok' && d.probabilities) {
                setActiveProbabilitiesData(d.probabilities);
                if (bbStudioTab === 'settings') renderSettingsView();
            }
        })
        .catch(err => {
            console.error('Failed to load probabilities:', err);
            setHeaderAlert('PROBABILITIES LOAD ERROR');
        });
}

export async function saveAndRecompileSettings() {
    const tid = selectedBeatBanditTrackId || (activeChoreoData && activeChoreoData.track_id);
    const saveSettingsBtn = document.getElementById('bbSaveSettingsBtn');
    if (saveSettingsBtn) saveSettingsBtn.innerText = '⌛ RECOMPILING...';

    if (!activeProbabilitiesData) {
        console.error('FAIL-FAST: activeProbabilitiesData is missing during save');
        setHeaderAlert('NO PROBABILITIES');
        return;
    }

    try {
        if (activeChoreoData && tid) {
            await api.saveBeatBanditChoreo(tid, activeChoreoData);
        }

        const res = await api.saveBeatBanditProbabilities(activeProbabilitiesData, tid);
        const d = await res.json();

        if (!d || d.status !== 'ok') {
            throw new Error(d?.message || 'Server returned error status during save');
        }

        const verifyRes = await api.fetchBeatBanditProbabilities();
        const verifyData = await verifyRes.json();
        if (!verifyData || verifyData.status !== 'ok' || !verifyData.probabilities) {
            throw new Error('Bi-directional verification failed: unable to read back saved probabilities');
        }

        setActiveProbabilitiesData(verifyData.probabilities);
        if (d.choreography) {
            setActiveChoreoData(d.choreography);
            renderTimeline();
        }

        await api.sendPlaySound({ event: 'smw_save_menu', stop_previous: false, delay_sec: 0.0, wav_path: '' })
            .catch(err => console.warn('Sound FX error:', err));

        if (saveSettingsBtn) {
            saveSettingsBtn.innerText = '✅ RECOMPILED!';
            setTimeout(() => { saveSettingsBtn.innerText = '💾 SAVE & RECOMPILE'; }, 1500);
        }
    } catch (err) {
        console.error('Save & recompile verification failed:', err);
        setHeaderAlert('RECOMPILE ERROR');
        if (saveSettingsBtn) {
            saveSettingsBtn.innerText = '❌ ERROR';
            setTimeout(() => { saveSettingsBtn.innerText = '💾 SAVE & RECOMPILE'; }, 2000);
        }
    }
}

export function saveCurrentChoreography() {
    if (!activeChoreoData) return;
    const tid = selectedBeatBanditTrackId;
    api.saveBeatBanditChoreo(tid, activeChoreoData)
        .then(r => r.json())
        .then(() => {
            api.sendPlaySound({ event: 'smw_save_menu', stop_previous: false, delay_sec: 0.0, wav_path: '' })
                .catch(err => console.warn('Sound FX error:', err));
            const saveBtn = document.getElementById('bbSaveChoreoBtn');
            if (saveBtn) {
                saveBtn.innerText = '✅ SAVED!';
                setTimeout(() => { saveBtn.innerText = '💾 SAVE'; }, 1500);
            }
        })
        .catch(err => {
            console.error('Failed to save choreography:', err);
            setHeaderAlert('CHOREO SAVE ERROR');
        });
}

export function openAIDirectorModalFlow() {
    const tid = selectedBeatBanditTrackId || (activeChoreoData && activeChoreoData.track_id);
    if (!tid) {
        setHeaderAlert('NO TRACK SELECTED');
        return;
    }
    const tracks = cachedBeatBanditTracks || [];
    const track = tracks.find(t => t.track_id === tid || t.id === tid);
    if (!track && !activeChoreoData) {
        setHeaderAlert('TRACK METADATA UNAVAILABLE');
        return;
    }
    const title = (track && track.title) || (activeChoreoData && activeChoreoData.title);
    const dur = (track && track.duration) || (activeChoreoData && activeChoreoData.duration);
    const tempo = (track && (track.tempo || track.bpm)) || (activeChoreoData && activeChoreoData.settings && activeChoreoData.settings.bpm);
    if (!title || !dur || !tempo) {
        setHeaderAlert('INCOMPLETE TRACK METADATA');
        return;
    }
    const durMins = Math.floor(dur / 60);
    const durSecs = Math.floor(dur % 60).toString().padStart(2, '0');
    const meta = `${tempo} BPM • ${durMins}:${durSecs}`;

    openDirectorModal();
    renderDirectorLoading('Querying Ornith 35B for Preliminary Stage Proposal...');

    api.startStageDirectorSession(tid)
        .then(r => r.json())
        .then(d => {
            if (d && d.status === 'ok') {
                setActiveDirectorSessionId(d.session_id);
                setActiveDirectorBrief(d.stage_brief);
                renderDirectorBrief(d.stage_brief, title, meta);
            } else {
                console.error('Failed to start AI director session:', d);
                renderDirectorLoading('Error: ' + (d.message || 'Failed to start AI director session.'));
                setTimeout(() => closeDirectorModal(), 4000);
            }
        })
        .catch(err => {
            console.error('AI Stage Director Error:', err);
            renderDirectorLoading('Error: ' + err.message);
            setTimeout(() => closeDirectorModal(), 4000);
        });
}

export function submitDirectorFeedbackFlow(acceptAsIs = false) {
    const sid = activeDirectorSessionId;
    if (!sid) return;

    const feedbackInput = document.getElementById('bbDirectorFeedbackInput');
    const feedbackText = (feedbackInput && feedbackInput.value) ? feedbackInput.value.trim() : '';

    renderDirectorLoading(acceptAsIs ? 'Synthesizing 5-Track Timeline with Ornith 35B...' : 'Synthesizing Directed 5-Track Timeline with Ornith 35B...');

    api.sendStageDirectorFeedback(sid, feedbackText, acceptAsIs)
        .then(r => r.json())
        .then(d => {
            if (d && d.status === 'ok' && d.choreography) {
                setActiveChoreoData(d.choreography);
                closeDirectorModal();
                renderTimeline();
                api.sendPlaySound({ event: 'smw_save_menu', stop_previous: false, delay_sec: 0.0, wav_path: '' }).catch(err => console.debug('[UI Dispatch]', err));
            } else {
                console.error('Failed to synthesize choreography:', d);
                renderDirectorLoading('Error: ' + (d.message || 'Failed to synthesize choreography.'));
                setTimeout(() => closeDirectorModal(), 4000);
            }
        })
        .catch(err => {
            console.error('Choreography Synthesis Error:', err);
            renderDirectorLoading('Error: ' + err.message);
            setTimeout(() => closeDirectorModal(), 4000);
        });
}

export function autoGenerateChoreography() {
    openAIDirectorModalFlow();
}

// ==========================================
// Event Listener Bindings
// ==========================================

export function bindBeatBanditEvents() {
    const bbBackBtn = document.getElementById('bbBackBtn');
    const bbAppToggleBtn = document.getElementById('bbAppToggleBtn');
    const bbFetchBtn = document.getElementById('bbFetchBtn');
    const bbPageBtn = document.getElementById('bbPageBtn');
    const bbTracksList = document.getElementById('bbTracksList');
    const bbMainDanceBtn = document.getElementById('bbMainDanceBtn');

    if (bbBackBtn) bbBackBtn.addEventListener('click', () => openAppsSubView('launcher'));
    if (bbAppToggleBtn) bbAppToggleBtn.addEventListener('click', () => toggleBeatBanditApp());
    if (bbFetchBtn) bbFetchBtn.addEventListener('click', () => startBeatBanditFromInput());
    if (bbPageBtn) bbPageBtn.addEventListener('click', () => handleBeatBanditPageToggle());
    if (bbMainDanceBtn) bbMainDanceBtn.addEventListener('click', () => handleMainDanceBtnClick());

    if (bbTracksList) {
        bbTracksList.addEventListener('click', (e) => {
            const trackCard = e.target.closest('.bb-track-card');
            if (trackCard) {
                const trackId = trackCard.getAttribute('data-track-id');
                const title = trackCard.getAttribute('data-title');
                const artist = trackCard.getAttribute('data-artist');
                if (trackId) {
                    selectBeatBanditTrack(trackId, title, artist);
                    if (bbStudioTab !== 'player') {
                        loadChoreographyForTrack(trackId);
                    }
                }
            }
        });
    }

    const navPlayer = document.getElementById('bbNavPlayer');
    const navTimeline = document.getElementById('bbNavTimeline');
    const navPoses = document.getElementById('bbNavPoses');
    const navSettings = document.getElementById('bbNavSettings');

    if (navPlayer) navPlayer.addEventListener('click', () => switchBbStudioTab('player'));
    if (navTimeline) navTimeline.addEventListener('click', () => {
        switchBbStudioTab('timeline');
        loadChoreographyForTrack(selectedBeatBanditTrackId);
    });
    if (navPoses) navPoses.addEventListener('click', () => {
        switchBbStudioTab('poses');
        loadChoreographyForTrack(selectedBeatBanditTrackId);
    });
    if (navSettings) navSettings.addEventListener('click', () => {
        switchBbStudioTab('settings');
        loadChoreographyForTrack(selectedBeatBanditTrackId);
    });

    const rewindBtn = document.getElementById('bbRewindBtn');
    const playSectionBtn = document.getElementById('bbPlaySectionBtn');
    const stopChoreoBtn = document.getElementById('bbStopChoreoBtn');
    const loopSectionBtn = document.getElementById('bbLoopSectionBtn');
    const setInBtn = document.getElementById('bbSetInBtn');
    const setOutBtn = document.getElementById('bbSetOutBtn');
    const clearInOutBtn = document.getElementById('bbClearInOutBtn');

    if (rewindBtn) rewindBtn.addEventListener('click', () => {
        setTimelinePlayheadTime(timelineInTime !== null ? timelineInTime : 0.0);
        renderTimeline();
    });
    if (playSectionBtn) playSectionBtn.addEventListener('click', () => startBeatBanditSectionPlay());
    if (stopChoreoBtn) stopChoreoBtn.addEventListener('click', () => stopBeatBanditDance());
    if (loopSectionBtn) loopSectionBtn.addEventListener('click', () => {
        setTimelineLoopEnabled(!timelineLoopEnabled);
        renderTimeline();
    });
    if (setInBtn) setInBtn.addEventListener('click', () => {
        setTimelineInTime(Number(timelinePlayheadTime.toFixed(1)));
        if (timelineOutTime !== null && timelineOutTime <= timelinePlayheadTime) {
            setTimelineOutTime(null);
        }
        renderTimeline();
        api.sendPlaySound({ event: 'smw_save_menu', stop_previous: false, delay_sec: 0.0, wav_path: '' }).catch(err => console.debug('[UI Dispatch]', err));
    });
    if (setOutBtn) setOutBtn.addEventListener('click', () => {
        if (timelineInTime !== null && timelinePlayheadTime <= timelineInTime) {
            setTimelineInTime(0.0);
        }
        setTimelineOutTime(Number(timelinePlayheadTime.toFixed(1)));
        renderTimeline();
        api.sendPlaySound({ event: 'smw_save_menu', stop_previous: false, delay_sec: 0.0, wav_path: '' }).catch(err => console.debug('[UI Dispatch]', err));
    });
    if (clearInOutBtn) clearInOutBtn.addEventListener('click', () => {
        setTimelineInTime(null);
        setTimelineOutTime(null);
        renderTimeline();
    });

    const zoomInBtn = document.getElementById('bbZoomInBtn');
    const zoomOutBtn = document.getElementById('bbZoomOutBtn');
    const addMoveBtn = document.getElementById('bbAddMoveBtn');
    const autoChoreoBtn = document.getElementById('bbAutoChoreoBtn');
    const saveChoreoBtn = document.getElementById('bbSaveChoreoBtn');

    if (zoomInBtn) zoomInBtn.addEventListener('click', () => {
        setTimelinePixelsPerSec(Math.min(120, timelinePixelsPerSec + 10));
        renderTimeline();
    });
    if (zoomOutBtn) zoomOutBtn.addEventListener('click', () => {
        setTimelinePixelsPerSec(Math.max(15, timelinePixelsPerSec - 10));
        renderTimeline();
    });
    if (addMoveBtn) addMoveBtn.addEventListener('click', () => {
        if (!activeChoreoData || !activeChoreoData.duration) {
            setHeaderAlert('NO CHOREOGRAPHY LOADED');
            return;
        }
        const tracks = activeChoreoData.tracks;
        if (!tracks) {
            setHeaderAlert('CHOREOGRAPHY HAS NO TRACKS');
            return;
        }
        const ch = selectedMoveChannel || 'spine_gaze';
        if (!tracks[ch]) tracks[ch] = [];
        
        const newId = 'move_' + Date.now();
        const st = timelinePlayheadTime;
        const et = Math.min(activeChoreoData.duration, st + 3.0);
        let newBlock = { id: newId, name: 'New Move', start_sec: st, end_sec: et };

        if (ch === 'body_pose' || ch === 'spine_gaze') {
            if (!selectedPoseName) {
                setHeaderAlert('NO POSE SELECTED');
                return;
            }
            newBlock.pose_name = selectedPoseName;
            newBlock.transition_sec = 0.5;
        } else if (ch === 's7_pedestal') {
            newBlock.target_deg = 0.0;
        } else if (ch === 's8_gantry') {
            newBlock.target_pos = 2400;
            newBlock.speed = 800;
        }

        tracks[ch].push(newBlock);
        tracks[ch].sort((a, b) => a.start_sec - b.start_sec);
        openMoveInspector(ch, newBlock);
    });
    if (autoChoreoBtn) autoChoreoBtn.addEventListener('click', () => openAIDirectorModalFlow());
    if (saveChoreoBtn) saveChoreoBtn.addEventListener('click', () => saveCurrentChoreography());

    const dirCloseBtn = document.getElementById('bbDirectorCloseBtn');
    const dirCancelBtn = document.getElementById('bbDirectorCancelBtn');
    const dirAcceptBtn = document.getElementById('bbDirectorAcceptBtn');
    const dirGenerateBtn = document.getElementById('bbDirectorGenerateBtn');

    if (dirCloseBtn) dirCloseBtn.addEventListener('click', () => closeDirectorModal());
    if (dirCancelBtn) dirCancelBtn.addEventListener('click', () => closeDirectorModal());
    if (dirAcceptBtn) dirAcceptBtn.addEventListener('click', () => submitDirectorFeedbackFlow(true));
    if (dirGenerateBtn) dirGenerateBtn.addEventListener('click', () => submitDirectorFeedbackFlow(false));

    const dirModal = document.getElementById('bbDirectorModal');
    if (dirModal) {
        dirModal.addEventListener('click', (e) => {
            const chip = e.target.closest('.bb-director-chip');
            if (chip) {
                const text = chip.getAttribute('data-text');
                const feedbackInput = document.getElementById('bbDirectorFeedbackInput');
                if (feedbackInput && text) {
                    const curr = feedbackInput.value.trim();
                    feedbackInput.value = curr ? `${curr}\n${text}` : text;
                    feedbackInput.focus();
                }
            }
        });
    }

    const timelineContainer = document.getElementById('bbTimelineTrackCanvas');
    if (timelineContainer) {
        timelineContainer.addEventListener('click', (e) => {
            const blockEl = e.target.closest('.bb-move-block');
            if (blockEl) {
                const channel = blockEl.getAttribute('data-channel');
                const blockId = blockEl.getAttribute('data-id');
                const tracks = (activeChoreoData && activeChoreoData.tracks) ? activeChoreoData.tracks[channel] : [];
                const block = (tracks || []).find(b => b.id === blockId);
                if (block) {
                    openMoveInspector(channel, block);
                }
                return;
            }

            const rect = timelineContainer.getBoundingClientRect();
            const clickX = e.clientX - rect.left;
            const targetTime = Math.max(0, (clickX - 100) / timelinePixelsPerSec);
            setTimelinePlayheadTime(Number(targetTime.toFixed(1)));
            renderTimeline();
        });
    }

    const inspPreviewBtn = document.getElementById('bbInspectorPreviewBtn');
    const inspDupBtn = document.getElementById('bbInspectorDuplicateBtn');
    const inspDelBtn = document.getElementById('bbInspectorDeleteBtn');
    const inspCloseBtn = document.getElementById('bbInspectorCloseBtn');
    const inspNameInp = document.getElementById('bbInspectorNameInput');
    const inspDynamicCtrls = document.getElementById('bbInspectorDynamicControls');

    if (inspCloseBtn) inspCloseBtn.addEventListener('click', () => closeMoveInspector());
    if (inspNameInp) inspNameInp.addEventListener('input', (e) => {
        if (selectedMoveBlock) {
            selectedMoveBlock.name = e.target.value;
            renderTimeline();
        }
    });

    if (inspPreviewBtn) inspPreviewBtn.addEventListener('click', () => {
        const activeTrackId = selectedBeatBanditTrackId || (activeChoreoData && activeChoreoData.track_id);
        if (!selectedMoveBlock || !activeTrackId) return;
        setTimelineIsPlaying(true);
        setTimelinePlayheadTime(selectedMoveBlock.start_sec);
        renderTimeline();
        api.previewBeatBanditBlock(activeTrackId, selectedMoveChannel, selectedMoveBlock)
            .then(d => {
                if (d && d.status === 'error') {
                    console.error('[BEAT BANDIT] Preview error:', d.message);
                    setHeaderAlert(d.message || 'PREVIEW ERROR');
                    api.sendPlaySound({ event: 'incorrect', stop_previous: false, delay_sec: 0.0, wav_path: '' }).catch(e => console.error('[AUDIO] Chime error:', e));
                    setTimelineIsPlaying(false);
                }
            })
            .catch(err => {
                console.error('[BEAT BANDIT] Preview network failure:', err);
                setHeaderAlert('PREVIEW FAILED: ' + (err.message || err));
                api.sendPlaySound({ event: 'incorrect', stop_previous: false, delay_sec: 0.0, wav_path: '' }).catch(e => console.error('[AUDIO] Chime error:', e));
                setTimelineIsPlaying(false);
            });
    });

    if (inspDupBtn) inspDupBtn.addEventListener('click', () => {
        if (!selectedMoveBlock || !activeChoreoData || !activeChoreoData.duration) return;
        const tracks = activeChoreoData.tracks[selectedMoveChannel] || [];
        const dur = selectedMoveBlock.end_sec - selectedMoveBlock.start_sec;
        const dup = Object.assign({}, selectedMoveBlock, {
            id: 'move_' + Date.now(),
            start_sec: selectedMoveBlock.end_sec,
            end_sec: Math.min(activeChoreoData.duration, selectedMoveBlock.end_sec + dur)
        });
        tracks.push(dup);
        tracks.sort((a, b) => a.start_sec - b.start_sec);
        openMoveInspector(selectedMoveChannel, dup);
    });

    if (inspDelBtn) inspDelBtn.addEventListener('click', () => {
        if (!selectedMoveBlock || !activeChoreoData) return;
        const tracks = activeChoreoData.tracks[selectedMoveChannel] || [];
        const idx = tracks.findIndex(b => b.id === selectedMoveBlock.id);
        if (idx !== -1) {
            tracks.splice(idx, 1);
        }
        closeMoveInspector();
    });

    function parseStrictTime(val, fieldName = "time") {
        if (val === undefined || val === null || val === "") {
            throw new TypeError(`Fail-Fast Error: ${fieldName} value cannot be empty or null.`);
        }
        const num = Number(val);
        if (!Number.isFinite(num) || Number.isNaN(num)) {
            throw new TypeError(`Fail-Fast Error: ${fieldName} '${val}' is not a valid finite number.`);
        }
        if (num < 0) {
            throw new RangeError(`Fail-Fast Error: ${fieldName} '${num}' cannot be negative.`);
        }
        return parseFloat(num.toFixed(2));
    }

    function propagateVocalTimeChange(lyricBlock, newStartSec, newEndSec) {
        if (!activeChoreoData || !lyricBlock) {
            throw new Error("Cannot propagate vocal time change: activeChoreoData or lyricBlock is null");
        }

        const startSec = parseStrictTime(newStartSec, "start_sec");
        const endSec = parseStrictTime(newEndSec, "end_sec");
        if (endSec <= startSec) {
            throw new RangeError(`Fail-Fast Error: end_sec (${endSec}) must be strictly greater than start_sec (${startSec})`);
        }

        const blockId = lyricBlock.id;
        if (!blockId) {
            throw new Error("Fail-Fast Error: lyricBlock missing mandatory 'id' field");
        }

        const dur = parseFloat((endSec - startSec).toFixed(2));
        const beatTimes = activeChoreoData.beat_times;
        if (!Array.isArray(beatTimes) || beatTimes.length === 0) {
            throw new Error("Fail-Fast Error: activeChoreoData.beat_times array is empty. Calibration sync required.");
        }

        const getBeatIdx = (sec) => {
            let closest = 0;
            let minDiff = Math.abs(beatTimes[0] - sec);
            for (let i = 1; i < beatTimes.length; i++) {
                const diff = Math.abs(beatTimes[i] - sec);
                if (diff < minDiff) {
                    minDiff = diff;
                    closest = i;
                }
            }
            return closest;
        };

        const sBeat = getBeatIdx(startSec);
        const eBeat = Math.max(sBeat + 1, getBeatIdx(endSec));
        const durBeats = eBeat - sBeat;
        const measure = Math.floor(sBeat / 4);

        lyricBlock.start_sec = startSec;
        lyricBlock.end_sec = endSec;
        lyricBlock.start_beat = sBeat;
        lyricBlock.end_beat = eBeat;
        lyricBlock.duration_beats = durBeats;
        lyricBlock.measure = measure;
        lyricBlock.is_user_edited = true;

        if (Array.isArray(activeChoreoData.blocks)) {
            const mb = activeChoreoData.blocks.find(b => b.id === blockId);
            if (mb) {
                mb.start_sec = startSec;
                mb.end_sec = endSec;
                mb.duration = dur;
                mb.start_beat = sBeat;
                mb.end_beat = eBeat;
                mb.duration_beats = durBeats;
                mb.measure = measure;
                mb.is_user_edited = true;
            }
        }

        const tracks = activeChoreoData.tracks;
        if (!tracks || typeof tracks !== "object") {
            throw new Error("Fail-Fast Error: activeChoreoData missing mandatory 'tracks' dictionary");
        }

        const jointChannels = [
            'spine_gaze', 'body_pose',
            's8_gantry',
            's7_pedestal',
            's1_torso',
            's5_head_tilt',
            's6_jaw', 'head_jaw'
        ];

        let matchedCount = 0;
        jointChannels.forEach(ch => {
            const list = tracks[ch];
            if (Array.isArray(list)) {
                list.forEach(b => {
                    const isMatch = (
                        b.block_id === blockId ||
                        b.id === blockId ||
                        b.id === `sp_${blockId}` ||
                        b.id === `s8_${blockId}` ||
                        b.id === `s7_${blockId}` ||
                        b.id === `s1_${blockId}` ||
                        b.id === `s5_${blockId}` ||
                        b.id === `jw_${blockId}` ||
                        (typeof b.id === 'string' && b.id.endsWith(`_${blockId}`))
                    );
                    if (isMatch) {
                        b.start_sec = startSec;
                        b.end_sec = endSec;
                        b.start_beat = sBeat;
                        b.end_beat = eBeat;
                        b.duration_beats = durBeats;
                        b.measure = measure;
                        b.is_user_edited = true;
                        matchedCount++;
                    }
                });
                list.sort((a, b) => Number(a.start_sec) - Number(b.start_sec));
            }
        });

        ['lyrics', 'lyrics_phrasing'].forEach(ch => {
            if (Array.isArray(tracks[ch])) {
                tracks[ch].sort((a, b) => Number(a.start_sec) - Number(b.start_sec));
            }
        });

        console.log(`[TELEMETRY_AUDIT] choreo_cascade_sync: Block ${blockId} timeframe synchronized to [${startSec}s - ${endSec}s] (${dur}s, ${durBeats} beats) across ${matchedCount} joint track blocks.`);
    }

    if (inspDynamicCtrls) {
        inspDynamicCtrls.addEventListener('input', (e) => {
            if (!selectedMoveBlock) return;
            const id = e.target.id;
            const val = e.target.value;

            if (id === 'inspStartSec') {
                const newStart = parseStrictTime(val, "inspStartSec");
                const isLyric = (selectedMoveChannel === 'lyrics' || selectedMoveChannel === 'lyrics_phrasing');
                const cascadeEl = document.getElementById('inspCascadeAllTracks');
                if (isLyric && !cascadeEl) {
                    throw new Error("Fail-Fast Error: Cascade toggle element #inspCascadeAllTracks not mounted.");
                }
                const shouldCascade = isLyric && cascadeEl.checked;
                if (shouldCascade) {
                    propagateVocalTimeChange(selectedMoveBlock, newStart, Number(selectedMoveBlock.end_sec));
                } else {
                    selectedMoveBlock.start_sec = newStart;
                    selectedMoveBlock.is_user_edited = true;
                }
                renderTimeline();
            } else if (id === 'inspEndSec') {
                const newEnd = parseStrictTime(val, "inspEndSec");
                const isLyric = (selectedMoveChannel === 'lyrics' || selectedMoveChannel === 'lyrics_phrasing');
                const cascadeEl = document.getElementById('inspCascadeAllTracks');
                if (isLyric && !cascadeEl) {
                    throw new Error("Fail-Fast Error: Cascade toggle element #inspCascadeAllTracks not mounted.");
                }
                const shouldCascade = isLyric && cascadeEl.checked;
                if (shouldCascade) {
                    propagateVocalTimeChange(selectedMoveBlock, Number(selectedMoveBlock.start_sec), newEnd);
                } else {
                    selectedMoveBlock.end_sec = newEnd;
                    selectedMoveBlock.is_user_edited = true;
                }
                renderTimeline();
            } else if (id === 'inspBasePose') {
                selectedMoveBlock.pose_name = val;
                selectedMoveBlock.mid_pose = val;
                selectedMoveBlock.is_user_edited = true;
                selectedMoveBlock.user_override = true;
                const ovChk = document.getElementById('inspUserOverride');
                if (ovChk) ovChk.checked = true;

                const spineList = (activeChoreoData && activeChoreoData.tracks)
                    ? (activeChoreoData.tracks.spine_gaze || activeChoreoData.tracks.body_pose || [])
                    : [];
                const curIdx = spineList.findIndex(b => b.id === selectedMoveBlock.id);
                const prevBlock = (curIdx > 0) ? spineList[curIdx - 1] : null;

                if (val === 'arch') {
                    selectedMoveBlock.pattern = 'arch_return_stand';
                    selectedMoveBlock.start_pose = 'arch';
                    selectedMoveBlock.end_pose = 'stand';
                    selectedMoveBlock.head_pitch = 'up';
                    selectedMoveBlock.neck_pitch_rom = 50.0;
                    const hpSel = document.getElementById('inspHeadPitch');
                    if (hpSel) hpSel.value = 'up';
                    if (prevBlock) {
                        prevBlock.pattern = 'lead_in_to_arch';
                        prevBlock.mid_pose = 'stand';
                        prevBlock.end_pose = 'arch';
                        prevBlock.pose_name = 'stand';
                        prevBlock.is_user_edited = true;
                        prevBlock.user_override = true;
                    }
                } else {
                    if (prevBlock && prevBlock.pattern === 'lead_in_to_arch') {
                        prevBlock.pattern = 'hold_stand';
                        prevBlock.mid_pose = 'stand';
                        prevBlock.end_pose = 'stand';
                        prevBlock.pose_name = 'stand';
                    }
                    if (val === 'stand') {
                        selectedMoveBlock.pattern = 'hold_stand';
                        selectedMoveBlock.start_pose = 'stand';
                        selectedMoveBlock.end_pose = 'stand';
                        selectedMoveBlock.head_pitch = 'level';
                        selectedMoveBlock.neck_pitch_rom = 70.0;
                        const hpSel = document.getElementById('inspHeadPitch');
                        if (hpSel) hpSel.value = 'level';
                    } else {
                        selectedMoveBlock.pattern = 'stand_to_pose';
                        selectedMoveBlock.end_pose = val;
                    }
                }
                renderTimeline();
            } else if (id === 'inspHeadPitch') {
                selectedMoveBlock.head_pitch = val;
                selectedMoveBlock.neck_pitch_rom = (val === 'up') ? 50.0 : ((val === 'down') ? 85.0 : 70.0);
                selectedMoveBlock.is_user_edited = true;
                selectedMoveBlock.user_override = true;
                const ovChk = document.getElementById('inspUserOverride');
                if (ovChk) ovChk.checked = true;
                renderTimeline();
            } else if (id === 'inspGantryMode') {
                selectedMoveBlock.mode = val;
                selectedMoveBlock.is_user_edited = true;
                renderTimeline();
            } else if (id === 'inspTransSlider') {
                const parsedVal = parseFloat(val);
                if (Number.isNaN(parsedVal)) {
                    throw new TypeError(`Invalid transition slider value: ${val}`);
                }
                selectedMoveBlock.transition_sec = parsedVal;
                selectedMoveBlock.is_user_edited = true;
                const v = document.getElementById('inspTransVal');
                if (v) v.innerText = `${parsedVal.toFixed(1)}s`;
                renderTimeline();
            } else if (id === 'inspS7Slider') {
                const s7Pct = parseFloat(val);
                selectedMoveBlock.target_pct = s7Pct;
                selectedMoveBlock.is_user_edited = true;
                const v = document.getElementById('inspS7Val');
                if (v) v.innerText = `${s7Pct.toFixed(0)}%`;
                renderTimeline();
            } else if (id === 'inspS8Slider') {
                const posTicks = parseInt(val, 10);
                selectedMoveBlock.target_pos = posTicks;
                const span = Math.max(1, Number(gantryLimits.max) - Number(gantryLimits.min));
                selectedMoveBlock.target_pos_rom = parseFloat(Math.max(0, Math.min(100, ((posTicks - Number(gantryLimits.min)) / span) * 100)).toFixed(1));
                selectedMoveBlock.is_user_edited = true;
                const v = document.getElementById('inspS8Val');
                if (v) v.innerText = `${val}`;
                renderTimeline();
            } else if (id === 'inspGrooveSlider') {
                selectedMoveBlock.groove_intensity = parseFloat((parseInt(val, 10) / 100).toFixed(2));
                selectedMoveBlock.is_user_edited = true;
                const v = document.getElementById('inspGrooveVal');
                if (v) v.innerText = `${val}%`;
                renderTimeline();
            } else if (id === 'inspTiltSlider') {
                selectedMoveBlock.tilt_deg = parseFloat(val);
                selectedMoveBlock.is_user_edited = true;
                const v = document.getElementById('inspTiltVal');
                if (v) v.innerText = `${val > 0 ? '+' : ''}${val}°`;
                renderTimeline();
            } else if (id === 'inspLyricTextInput') {
                selectedMoveBlock.text = val;
                selectedMoveBlock.name = val;
                selectedMoveBlock.is_user_edited = true;
                renderTimeline();
            } else if (id === 'inspLyricType') {
                selectedMoveBlock.type = val;
                selectedMoveBlock.is_scat = (val === 'scat');
                selectedMoveBlock.is_vocal = (val === 'lyric');
                selectedMoveBlock.is_user_edited = true;
                if (val === 'breath') {
                    selectedMoveBlock.text = '[breath]';
                    selectedMoveBlock.name = 'Breath Inhale';
                }
                if (activeChoreoData) {
                    const blkId = selectedMoveBlock.id;
                    if (Array.isArray(activeChoreoData.blocks)) {
                        const mBlk = activeChoreoData.blocks.find(b => b.id === blkId);
                        if (mBlk) {
                            mBlk.type = val;
                            mBlk.is_scat = (val === 'scat');
                            mBlk.is_vocal = (val === 'lyric');
                            mBlk.is_user_edited = true;
                        }
                    }
                    if (activeChoreoData.tracks && Array.isArray(activeChoreoData.tracks.s6_jaw)) {
                        const jBlk = activeChoreoData.tracks.s6_jaw.find(j => j.block_id === blkId || j.id === `jw_${blkId}`);
                        if (jBlk) {
                            jBlk.jaw_mode = (val === 'lyric') ? 'singing' : 'closed';
                            jBlk.is_user_edited = true;
                            jBlk.user_override = true;
                        }
                    }
                }
                renderTimeline();
            } else if (id === 'inspJawMode') {
                selectedMoveBlock.jaw_mode = val;
                selectedMoveBlock.is_user_edited = true;
                selectedMoveBlock.user_override = true;
                const chkOverride = document.getElementById('inspUserOverride');
                if (chkOverride) chkOverride.checked = true;
                renderTimeline();
            }
        });

        inspDynamicCtrls.addEventListener('change', (e) => {
            if (!selectedMoveBlock) return;
            const id = e.target.id;
            const val = e.target.value;
            if (id === 'inspLyricType') {
                selectedMoveBlock.type = val;
                selectedMoveBlock.is_scat = (val === 'scat');
                selectedMoveBlock.is_vocal = (val === 'lyric');
                selectedMoveBlock.is_user_edited = true;
                if (val === 'breath') {
                    selectedMoveBlock.text = '[breath]';
                    selectedMoveBlock.name = 'Breath Inhale';
                }
                if (activeChoreoData) {
                    const blkId = selectedMoveBlock.id;
                    if (Array.isArray(activeChoreoData.blocks)) {
                        const mBlk = activeChoreoData.blocks.find(b => b.id === blkId);
                        if (mBlk) {
                            mBlk.type = val;
                            mBlk.is_scat = (val === 'scat');
                            mBlk.is_vocal = (val === 'lyric');
                            mBlk.is_user_edited = true;
                        }
                    }
                    if (activeChoreoData.tracks && Array.isArray(activeChoreoData.tracks.s6_jaw)) {
                        const jBlk = activeChoreoData.tracks.s6_jaw.find(j => j.block_id === blkId || j.id === `jw_${blkId}`);
                        if (jBlk) {
                            jBlk.jaw_mode = (val === 'lyric') ? 'singing' : 'closed';
                            jBlk.is_user_edited = true;
                            jBlk.user_override = true;
                        }
                    }
                }
                renderTimeline();
            } else if (id === 'inspJawMode') {
                selectedMoveBlock.jaw_mode = val;
                selectedMoveBlock.is_user_edited = true;
                selectedMoveBlock.user_override = true;
                const chkOverride = document.getElementById('inspUserOverride');
                if (chkOverride) chkOverride.checked = true;
                renderTimeline();
            } else if (id === 'inspUserOverride') {
                selectedMoveBlock.user_override = e.target.checked;
                selectedMoveBlock.is_user_edited = e.target.checked;
                renderTimeline();
            } else if (id === 'inspBounceEnabled') {
                if (!selectedMoveBlock.bounce_modifier) {
                    selectedMoveBlock.bounce_modifier = { enabled: true, intensity: 0.12, target: 'body_bounce' };
                } else {
                    if (selectedMoveBlock.bounce_modifier.target === 'hip_sway') {
                        selectedMoveBlock.bounce_modifier.target = 'body_bounce';
                    }
                }
                selectedMoveBlock.bounce_modifier.enabled = e.target.checked;
                selectedMoveBlock.is_user_edited = true;
                renderTimeline();
            } else if (id === 'inspBasePose' || id === 'inspHeadPitch' || id === 'inspGantryMode') {
                renderTimeline();
            }
        });

        inspDynamicCtrls.addEventListener('click', (e) => {
            if (!selectedMoveBlock) return;

            const bounceDownBtn = e.target.closest('#inspBounceDownBtn');
            const bounceUpBtn = e.target.closest('#inspBounceUpBtn');
            if (bounceDownBtn || bounceUpBtn) {
                if (!selectedMoveBlock.bounce_modifier) {
                    selectedMoveBlock.bounce_modifier = { enabled: true, intensity: 0.12, target: 'body_bounce' };
                }
                let curInt = Math.round(Number((selectedMoveBlock.bounce_modifier.intensity !== undefined) ? selectedMoveBlock.bounce_modifier.intensity : 0.12) * 100);
                if (bounceDownBtn) {
                    curInt = Math.max(0, curInt - 1);
                } else if (bounceUpBtn) {
                    curInt = Math.min(100, curInt + 1);
                }
                selectedMoveBlock.bounce_modifier.intensity = parseFloat((curInt / 100).toFixed(2));
                selectedMoveBlock.bounce_modifier.enabled = (curInt > 0);
                selectedMoveBlock.is_user_edited = true;
                const valEl = document.getElementById('inspBounceIntensityVal');
                if (valEl) valEl.innerText = `${curInt}%`;
                const chkEl = document.getElementById('inspBounceEnabled');
                if (chkEl) chkEl.checked = selectedMoveBlock.bounce_modifier.enabled;
                renderTimeline();
                return;
            }

            const vocalStyleBtn = e.target.closest('.insp-vocal-style-btn');
            if (vocalStyleBtn) {
                const st = vocalStyleBtn.getAttribute('data-style');
                selectedMoveBlock.style = st;
                openMoveInspector(selectedMoveChannel, selectedMoveBlock);
                renderTimeline();
                return;
            }

            const nudgeBtn = e.target.closest('.insp-nudge-btn');
            if (nudgeBtn) {
                const nudgeRaw = nudgeBtn.getAttribute('data-nudge');
                if (nudgeRaw === null || nudgeRaw === undefined) {
                    throw new Error("Fail-Fast Error: nudge button missing mandatory 'data-nudge' attribute");
                }
                const nudge = Number(nudgeRaw);
                if (!Number.isFinite(nudge)) {
                    throw new TypeError(`Fail-Fast Error: Invalid finite nudge value: ${nudgeRaw}`);
                }
                const curStart = Number(selectedMoveBlock.start_sec);
                const curEnd = Number(selectedMoveBlock.end_sec);
                if (!Number.isFinite(curStart) || !Number.isFinite(curEnd)) {
                    throw new RangeError("Fail-Fast Error: selectedMoveBlock start_sec/end_sec must be finite numbers.");
                }
                const dur = Math.max(0.1, curEnd - curStart);
                const newStart = Math.max(0, parseFloat((curStart + nudge).toFixed(1)));
                const newEnd = parseFloat((newStart + dur).toFixed(1));
                const isLyric = (selectedMoveChannel === 'lyrics' || selectedMoveChannel === 'lyrics_phrasing');
                const cascadeEl = document.getElementById('inspCascadeAllTracks');
                if (isLyric && !cascadeEl) {
                    throw new Error("Fail-Fast Error: Cascade toggle element #inspCascadeAllTracks not mounted.");
                }
                const shouldCascade = isLyric && cascadeEl.checked;
                if (shouldCascade) {
                    propagateVocalTimeChange(selectedMoveBlock, newStart, newEnd);
                } else {
                    selectedMoveBlock.start_sec = newStart;
                    selectedMoveBlock.end_sec = newEnd;
                    selectedMoveBlock.is_user_edited = true;
                }
                openMoveInspector(selectedMoveChannel, selectedMoveBlock);
                return;
            }

            const snapBtn = e.target.closest('#inspSnapBeatBtn');
            if (snapBtn && activeChoreoData && activeChoreoData.beat_times) {
                const bts = activeChoreoData.beat_times;
                if (!Array.isArray(bts) || bts.length === 0) {
                    throw new Error("Fail-Fast Error: activeChoreoData.beat_times array is empty. Calibration sync required.");
                }
                const curStart = Number(selectedMoveBlock.start_sec);
                const curEnd = Number(selectedMoveBlock.end_sec);
                if (!Number.isFinite(curStart) || !Number.isFinite(curEnd)) {
                    throw new RangeError("Fail-Fast Error: selectedMoveBlock start_sec/end_sec must be finite numbers.");
                }
                let closest = bts[0];
                let minDiff = Math.abs(bts[0] - curStart);
                bts.forEach(bt => {
                    const diff = Math.abs(bt - curStart);
                    if (diff < minDiff) { minDiff = diff; closest = bt; }
                });
                const dur = Math.max(0.1, curEnd - curStart);
                const newStart = parseFloat(Number(closest).toFixed(2));
                const newEnd = parseFloat((newStart + dur).toFixed(2));
                const isLyric = (selectedMoveChannel === 'lyrics' || selectedMoveChannel === 'lyrics_phrasing');
                const cascadeEl = document.getElementById('inspCascadeAllTracks');
                if (isLyric && !cascadeEl) {
                    throw new Error("Fail-Fast Error: Cascade toggle element #inspCascadeAllTracks not mounted.");
                }
                const shouldCascade = isLyric && cascadeEl.checked;
                if (shouldCascade) {
                    propagateVocalTimeChange(selectedMoveBlock, newStart, newEnd);
                } else {
                    selectedMoveBlock.start_sec = newStart;
                    selectedMoveBlock.end_sec = newEnd;
                    selectedMoveBlock.is_user_edited = true;
                }
                openMoveInspector(selectedMoveChannel, selectedMoveBlock);
                return;
            }

            const s7Preset = e.target.closest('.insp-s7-preset');
            if (s7Preset) {
                const pct = parseFloat(s7Preset.getAttribute('data-pct') || '50');
                selectedMoveBlock.target_pct = pct;
                const sl = document.getElementById('inspS7Slider');
                const v = document.getElementById('inspS7Val');
                if (sl) sl.value = pct;
                if (v) v.innerText = `${pct.toFixed(0)}%`;
                renderTimeline();
                return;
            }

            const s8Preset = e.target.closest('.insp-s8-preset');
            if (s8Preset) {
                const pos = parseInt(s8Preset.getAttribute('data-pos') || '2425', 10);
                selectedMoveBlock.target_pos = pos;
                const span = Math.max(1, Number(gantryLimits.max) - Number(gantryLimits.min));
                selectedMoveBlock.target_pos_rom = parseFloat(Math.max(0, Math.min(100, ((pos - Number(gantryLimits.min)) / span) * 100)).toFixed(1));
                selectedMoveBlock.is_user_edited = true;
                const sl = document.getElementById('inspS8Slider');
                const v = document.getElementById('inspS8Val');
                if (sl) sl.value = pos;
                if (v) v.innerText = `${pos}`;
                renderTimeline();
                return;
            }

            const groovePreset = e.target.closest('.insp-groove-preset');
            if (groovePreset) {
                const gVal = parseInt(groovePreset.getAttribute('data-val') || '50', 10);
                selectedMoveBlock.groove_intensity = parseFloat((gVal / 100).toFixed(2));
                const sl = document.getElementById('inspGrooveSlider');
                const v = document.getElementById('inspGrooveVal');
                if (sl) sl.value = gVal;
                if (v) v.innerText = `${gVal}%`;
                renderTimeline();
                return;
            }

            const tiltPreset = e.target.closest('.insp-tilt-preset');
            if (tiltPreset) {
                const tDeg = parseFloat(tiltPreset.getAttribute('data-deg') || '0');
                selectedMoveBlock.tilt_deg = tDeg;
                const sl = document.getElementById('inspTiltSlider');
                const v = document.getElementById('inspTiltVal');
                if (sl) sl.value = tDeg;
                if (v) v.innerText = `${tDeg > 0 ? '+' : ''}${tDeg}°`;
                renderTimeline();
                return;
            }
        });
    }

    const posesContainer = document.getElementById('bbPosesListContainer');
    const previewPoseBtn = document.getElementById('bbPreviewPoseBtn');
    const capturePoseBtn = document.getElementById('bbCapturePoseBtn');
    const savePoseBtn = document.getElementById('bbSavePoseBtn');
    const newPoseBtn = document.getElementById('bbNewPoseBtn');

    if (posesContainer) {
        posesContainer.addEventListener('click', (e) => {
            const poseItem = e.target.closest('.bb-pose-item');
            if (poseItem) {
                const pName = poseItem.getAttribute('data-pose');
                if (pName) {
                    setSelectedPoseName(pName);
                    renderPosesList();
                }
            }
        });
    }

    function handlePoseSliderInput() {
        const uiPan = parseFloat(document.getElementById('bbSliderPan')?.value || '50');
        const uiLift = parseFloat(document.getElementById('bbSliderLift')?.value || '50');
        const uiElbow = parseFloat(document.getElementById('bbSliderElbow')?.value || '50');
        const uiWristF = parseFloat(document.getElementById('bbSliderWristFlex')?.value || '50');
        const uiWristR = parseFloat(document.getElementById('bbSliderWristRoll')?.value || '50');

        updatePoseSliders({
            shoulder_pan: uiPan,
            shoulder_lift: uiLift,
            elbow_flex: uiElbow,
            wrist_flex: uiWristF,
            wrist_roll: uiWristR
        });
    }

    ['bbSliderPan', 'bbSliderLift', 'bbSliderElbow', 'bbSliderWristFlex', 'bbSliderWristRoll'].forEach(id => {
        const el = document.getElementById(id);
        if (el) el.addEventListener('input', handlePoseSliderInput);
    });

    if (previewPoseBtn) previewPoseBtn.addEventListener('click', () => {
        api.previewBeatBanditPose(currentCustomPoseJoints).catch(err => console.debug('[UI Dispatch]', err));
    });

    if (capturePoseBtn) capturePoseBtn.addEventListener('click', () => {
        const btn = document.getElementById('bbCapturePoseBtn');
        if (btn) btn.innerText = '⌛ CAPTURING...';
        api.captureBeatBanditPose(selectedPoseName)
            .then(r => r.json())
            .then(d => {
                if (d.pose && activeChoreoData) {
                    activeChoreoData.poses[selectedPoseName] = d.pose;
                    updatePoseSliders(d.pose);
                    api.sendPlaySound({ event: 'smw_save_menu', stop_previous: false, delay_sec: 0.0, wav_path: '' }).catch(err => console.debug('[UI Dispatch]', err));
                }
                if (btn) btn.innerText = '🦾 CAPTURE FROM ARM';
            })
            .catch(() => {
                if (btn) btn.innerText = '🦾 CAPTURE FROM ARM';
            });
    });

    if (savePoseBtn) savePoseBtn.addEventListener('click', () => {
        if (!activeChoreoData) return;
        if (!activeChoreoData.poses) activeChoreoData.poses = {};
        activeChoreoData.poses[selectedPoseName] = Object.assign({}, currentCustomPoseJoints);
        saveCurrentChoreography();
        renderPosesList();
    });

    if (newPoseBtn) newPoseBtn.addEventListener('click', () => {
        if (!activeChoreoData) return;
        if (!activeChoreoData.poses) activeChoreoData.poses = {};
        const count = Object.keys(activeChoreoData.poses).length + 1;
        const newName = `custom_${count}`;
        activeChoreoData.poses[newName] = Object.assign({}, currentCustomPoseJoints);
        setSelectedPoseName(newName);
        renderPosesList();
    });

    const saveSettingsBtn = document.getElementById('bbSaveSettingsBtn');
    const resetSettingsBtn = document.getElementById('bbResetSettingsBtn');

    function handleSettingsSliderInput() {
        if (!activeChoreoData) return;
        if (!activeChoreoData.settings) activeChoreoData.settings = {};

        const elGate = document.getElementById('bbSliderJawGate');
        const elMaxO = document.getElementById('bbSliderJawMax');
        const elNod = document.getElementById('bbSliderNodDepth');
        const elVib = document.getElementById('bbSliderVibrato');
        const elSpd = document.getElementById('bbSliderGantrySpeed');
        const elAgil = document.getElementById('bbSliderAgility');

        if (!elGate || !elMaxO || !elNod || !elVib || !elSpd || !elAgil) {
            console.error('Missing Section 4 slider element in DOM');
            return;
        }

        const gate = parseFloat(elGate.value);
        const maxO = parseFloat(elMaxO.value);
        const nod = parseFloat(elNod.value);
        const vib = parseFloat(elVib.value);
        const spd = parseInt(elSpd.value, 10);
        const agil = parseFloat(elAgil.value);

        activeChoreoData.settings.jaw_gate_threshold = gate;
        activeChoreoData.settings.jaw_max_open = maxO;
        activeChoreoData.settings.head_nod_depth = nod;
        activeChoreoData.settings.vibrato_amplitude = vib;
        activeChoreoData.settings.gantry_default_speed = spd;
        if (!activeChoreoData.settings.joint_alphas) activeChoreoData.settings.joint_alphas = {};
        activeChoreoData.settings.joint_alphas.wrist_flex = agil;

        renderSettingsView();
    }

    function handleProbabilitiesSliderInput() {
        if (!activeProbabilitiesData) {
            console.error('FAIL-FAST: activeProbabilitiesData is not loaded from backend');
            setHeaderAlert('PROBABILITIES NOT LOADED');
            return;
        }
        const p = activeProbabilitiesData;

        const elPedShift = document.getElementById('bbSliderPedShiftProb');
        const elTorso = document.getElementById('bbSliderTorsoCounterProb');
        const elPedLeft = document.getElementById('bbSliderPedLeftRom');
        const elPedRight = document.getElementById('bbSliderPedRightRom');

        if (!elPedShift || !elTorso || !elPedLeft || !elPedRight) {
            console.error('Missing Section 1 slider element in DOM');
            return;
        }

        const pedShiftVal = parseFloat(elPedShift.value);
        const torsoCounterVal = parseFloat(elTorso.value);
        const pedLeftVal = parseFloat(elPedLeft.value);
        const pedRightVal = parseFloat(elPedRight.value);

        if (!p.pedestal_s7) p.pedestal_s7 = {};
        p.pedestal_s7.vocal_start_shift_probability = pedShiftVal / 100.0;
        if (!p.pedestal_s7.target_rom) p.pedestal_s7.target_rom = {};
        p.pedestal_s7.target_rom.shift_left = pedLeftVal;
        p.pedestal_s7.target_rom.shift_right = pedRightVal;

        if (!p.torso_s1) p.torso_s1 = {};
        p.torso_s1.audience_counter_probability = torsoCounterVal / 100.0;
        const elGrooveProb = document.getElementById('bbSliderGrooveProb');
        const elGrooveHold = document.getElementById('bbSliderGrooveHold');
        const elGrooveGlide = document.getElementById('bbSliderGrooveGlide');
        if (elGrooveProb) p.torso_s1.groove_probability = parseFloat(elGrooveProb.value) / 100.0;
        if (elGrooveHold) p.torso_s1.hold_groove_intensity = parseFloat(elGrooveHold.value) / 100.0;
        if (elGrooveGlide) p.torso_s1.glide_groove_intensity = parseFloat(elGrooveGlide.value) / 100.0;

        const elGanProb = document.getElementById('bbSliderGantryProb');
        const elGanDropSpd = document.getElementById('bbSliderGantryDropSpd');
        const elTiltCenter = document.getElementById('bbSliderHeadTiltCenterProb');
        const elTiltSnap = document.getElementById('bbSliderHeadTiltSnapProb');
        const elTiltRom = document.getElementById('bbSliderHeadTiltRom');
        const elRollSweep = document.getElementById('bbSliderHeadRollSweep');

        if (!elGanProb || !elGanDropSpd || !elTiltCenter || !elTiltSnap || !elTiltRom || !elRollSweep) {
            console.error('Missing Section 2 slider element in DOM');
            return;
        }

        const ganProbVal = parseFloat(elGanProb.value);
        const ganDropSpdVal = parseInt(elGanDropSpd.value, 10);
        const tiltCenterVal = parseFloat(elTiltCenter.value);
        const tiltSnapVal = parseFloat(elTiltSnap.value);
        const tiltDeltaVal = parseFloat(elTiltRom.value);
        const rollSweepVal = parseFloat(elRollSweep.value);

        if (!p.gantry_s8) p.gantry_s8 = {};
        p.gantry_s8.non_drop_move_probability = ganProbVal / 100.0;
        if (!p.gantry_s8.speeds) p.gantry_s8.speeds = {};
        p.gantry_s8.speeds.drop_glide = ganDropSpdVal;

        if (!p.head_tilt_s5) p.head_tilt_s5 = {};
        p.head_tilt_s5.center_probability = tiltCenterVal / 100.0;
        p.head_tilt_s5.snap_pulse_probability = tiltSnapVal / 100.0;
        p.head_tilt_s5.continuous_roll_probability = Math.max(0.0, 1.0 - (p.head_tilt_s5.center_probability + p.head_tilt_s5.snap_pulse_probability));
        p.head_tilt_s5.snap_pulse_left_rom = 50.0 - tiltDeltaVal;
        p.head_tilt_s5.snap_pulse_right_rom = 50.0 + tiltDeltaVal;
        p.head_tilt_s5.snap_pulse_duration_sec = 0.8;
        p.head_tilt_s5.continuous_roll_amplitude_rom = rollSweepVal;
        p.head_tilt_s5.continuous_roll_freq_hz = 1.0;
        p.head_tilt_s5.center_rom = 50.0;

        const elMaxArches = document.getElementById('bbSliderMaxArches');
        const elMinSep = document.getElementById('bbSliderMinSeparation');

        if (!elMaxArches || !elMinSep) {
            console.error('Missing Section 3 slider element in DOM');
            return;
        }

        const maxArchesVal = parseInt(elMaxArches.value, 10);
        const minSepVal = parseInt(elMinSep.value, 10);

        if (!p.spine_gaze) p.spine_gaze = {};
        p.spine_gaze.max_climax_arches = maxArchesVal;
        p.spine_gaze.min_separation_bars = minSepVal;

        renderSettingsView();
    }

    ['bbSliderJawGate', 'bbSliderJawMax', 'bbSliderNodDepth', 'bbSliderVibrato', 'bbSliderGantrySpeed', 'bbSliderAgility'].forEach(id => {
        const el = document.getElementById(id);
        if (el) el.addEventListener('input', handleSettingsSliderInput);
    });

    ['bbSliderPedShiftProb', 'bbSliderTorsoCounterProb', 'bbSliderPedLeftRom', 'bbSliderPedRightRom', 'bbSliderGrooveProb', 'bbSliderGrooveHold', 'bbSliderGrooveGlide', 'bbSliderGantryProb', 'bbSliderGantryDropSpd', 'bbSliderHeadTiltCenterProb', 'bbSliderHeadTiltSnapProb', 'bbSliderHeadTiltRom', 'bbSliderHeadRollSweep', 'bbSliderMaxArches', 'bbSliderMinSeparation'].forEach(id => {
        const el = document.getElementById(id);
        if (el) el.addEventListener('input', handleProbabilitiesSliderInput);
    });

    if (saveSettingsBtn) saveSettingsBtn.addEventListener('click', () => saveAndRecompileSettings());
    if (resetSettingsBtn) resetSettingsBtn.addEventListener('click', () => {
        if (activeChoreoData) {
            activeChoreoData.settings = {
                jaw_gate_threshold: 0.18,
                jaw_max_open: 45.0,
                head_nod_depth: 6.0,
                vibrato_amplitude: 20.0,
                gantry_default_speed: 800,
                joint_alphas: { shoulder_pan: 0.20, shoulder_lift: 0.18, elbow_flex: 0.22, wrist_flex: 0.35, wrist_roll: 0.28 }
            };
        }
        setActiveProbabilitiesData({
            pedestal_s7: { vocal_start_shift_probability: 0.55, target_rom: { shift_left: 42.0, shift_right: 58.0, center: 50.0 }, transition_beats: { vocal_shift: 1.0, return_center: 2.0, hold: 1.0 } },
            gantry_s8: { non_drop_move_probability: 0.65, move_type_probabilities: { full_glide: 0.40, early_step: 0.30, late_step: 0.30 }, drop_targets_rom: [85.0, 15.0], normal_targets_rom_left: [15.0, 40.0], normal_targets_rom_right: [60.0, 85.0], speeds: { drop_glide: 700, drop_hold: 600, hold: 250, min_glide: 350, max_glide: 700 } },
            torso_s1: { audience_counter_probability: 0.80, groove_probability: 0.40, hold_groove_intensity: 0.50, glide_groove_intensity: 0.35 },
            head_tilt_s5: { center_probability: 0.70, snap_pulse_probability: 0.20, continuous_roll_probability: 0.10, snap_pulse_left_rom: 42.0, snap_pulse_right_rom: 58.0, snap_pulse_duration_sec: 0.8, continuous_roll_amplitude_rom: 8.0, continuous_roll_freq_hz: 1.0, center_rom: 50.0 },
            neck_pitch_s4: { up_probability: 0.15, down_probability: 0.05, level_probability: 0.80, pitch_up_rom: 50.0, pitch_down_rom: 85.0, pitch_level_rom: 70.0 },
            spine_gaze: { max_climax_arches: 2, min_separation_bars: 4 },
            bounce_modifier: { default_intensity: 0.12, targets: ["hip_sway", "body_bounce", "head_bob"], max_rom: { hip_sway: 15.0, body_bounce_lift: 12.0, body_bounce_elbow_ratio: 1.15, head_bob_pitch: 10.0, head_tilt_roll: 6.0 } }
        });
        renderSettingsView();
    });
}
