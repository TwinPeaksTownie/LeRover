/**
 * Overlander 4 Touch Controller - Beat Bandit Studio UI Rendering Module
 * (Timeline, Inspector, Poses, Settings, and AI Stage Director Modal)
 */

import {
    selectedBeatBanditTrackId,
    activeChoreoData,
    activeProbabilitiesData,
    selectedMoveBlock,
    timelinePlayheadTime,
    timelinePixelsPerSec,
    timelineInTime,
    timelineOutTime,
    timelineLoopEnabled,
    selectedPoseName,
    gantryLimits,
    setBbStudioTab,
    setSelectedMoveBlock,
    setSelectedMoveChannel,
    setCurrentCustomPoseJoints
} from '/js/state.js';

export function switchBbStudioTab(tab) {
    setBbStudioTab(tab);
    
    const navPlayer = document.getElementById('bbNavPlayer');
    const navTimeline = document.getElementById('bbNavTimeline');
    const navPoses = document.getElementById('bbNavPoses');
    const navSettings = document.getElementById('bbNavSettings');

    if (navPlayer) navPlayer.classList.toggle('active', tab === 'player');
    if (navTimeline) navTimeline.classList.toggle('active', tab === 'timeline');
    if (navPoses) navPoses.classList.toggle('active', tab === 'poses');
    if (navSettings) navSettings.classList.toggle('active', tab === 'settings');

    const vPlayer = document.getElementById('bbSubViewPlayer');
    const vTimeline = document.getElementById('bbSubViewTimeline');
    const vPoses = document.getElementById('bbSubViewPoses');
    const vSettings = document.getElementById('bbSubViewSettings');

    if (vPlayer) vPlayer.style.display = (tab === 'player') ? 'flex' : 'none';
    if (vTimeline) vTimeline.style.display = (tab === 'timeline') ? 'flex' : 'none';
    if (vPoses) vPoses.style.display = (tab === 'poses') ? 'flex' : 'none';
    if (vSettings) vSettings.style.display = (tab === 'settings') ? 'flex' : 'none';

    if (tab === 'timeline') {
        renderTimeline();
    } else if (tab === 'poses') {
        renderPosesList();
    } else if (tab === 'settings') {
        renderSettingsView();
    }
}

export function renderTimeline() {
    if (!activeChoreoData || !activeChoreoData.duration || activeChoreoData.duration <= 0) return;

    const duration = activeChoreoData.duration;
    const pps = timelinePixelsPerSec;
    const labelOffset = 100;
    const totalWidth = Math.max(900, duration * pps + labelOffset + 50);

    const canvas = document.getElementById('bbTimelineTrackCanvas');
    if (canvas) canvas.style.width = `${totalWidth}px`;

    const headerPill = document.getElementById('bbHeaderTrackTitle');
    if (headerPill) headerPill.innerText = activeChoreoData.title || selectedBeatBanditTrackId;

    const rulerTicks = document.getElementById('bbTimelineRulerTicks');
    const rulerSections = document.getElementById('bbTimelineRulerSections');
    
    if (rulerTicks) {
        let ticksHtml = '';
        const stepSec = (duration > 120) ? 5 : 2;
        for (let t = 0; t <= duration; t += stepSec) {
            const leftPx = labelOffset + (t * pps);
            const isMajor = (t % 10 === 0);
            const mins = Math.floor(t / 60);
            const secs = (t % 60).toString().padStart(2, '0');
            const timeLabel = (t >= 60) ? `${mins}:${secs}` : `${t}s`;
            ticksHtml += `
                <div class="bb-ruler-tick ${isMajor ? 'major' : ''}" style="left: ${leftPx}px;" title="${timeLabel}">
                    ${timeLabel}
                </div>
            `;
        }
        rulerTicks.innerHTML = ticksHtml;
    }

    if (rulerSections) {
        let sectionsHtml = '';
        const sections = activeChoreoData.sections || [];
        const secColors = {
            'BEATLESS_INTRO': 'linear-gradient(90deg, #1e3a8a, #1d4ed8)',
            'VERSE_GROOVE': 'linear-gradient(90deg, #6b21a8, #581c87)',
            'SNARE_BUILDUP': 'linear-gradient(90deg, #c2410c, #9a3412)',
            'PRE_DROP_VACUUM': 'linear-gradient(90deg, #be123c, #881337)',
            'DROP_BURST': 'linear-gradient(90deg, #047857, #065f46)',
            'CLIMACTIC_BELT': 'linear-gradient(90deg, #be185d, #831843)',
        };

        sections.forEach(s => {
            const leftPx = labelOffset + (s.start_sec * pps);
            const widthPx = Math.max(30, (s.end_sec - s.start_sec) * pps);
            const bg = secColors[s.type] || 'linear-gradient(90deg, #374151, #1f2937)';
            sectionsHtml += `
                <div class="bb-ruler-sec" style="left: ${leftPx}px; width: ${widthPx}px; background: ${bg};" title="${s.name} (${s.start_sec}s - ${s.end_sec}s)">
                    ${s.name} (${s.start_sec}s)
                </div>
            `;
        });
        rulerSections.innerHTML = sectionsHtml;
    }

    function renderLaneBlocks(laneEl, blockList, channelKey, blockClass) {
        if (!laneEl) return;
        let html = '';
        let runningPedDeg = null;
        let prevGantryPos = null;
        const singerColorMap = new Map();

        function extractBlockVocalist(blk) {
            if (!blk) return '';
            if (blk.vocalist && String(blk.vocalist).trim()) {
                return String(blk.vocalist).trim();
            }
            if (blk.section_header && String(blk.section_header).includes(':')) {
                return String(blk.section_header).split(':').slice(1).join(':').trim();
            }
            return '';
        }

        if (channelKey === 'lyrics' || channelKey === 'lyrics_phrasing') {
            (blockList || []).forEach((b) => {
                const voc = extractBlockVocalist(b);
                if (voc && !singerColorMap.has(voc)) {
                    singerColorMap.set(voc, singerColorMap.size % 5);
                }
            });
        }

        function formatConciseBlockLabel(channelKey, blk, st) {
            if (channelKey === 'lyrics' || channelKey === 'lyrics_phrasing') {
                if (blk.type === 'breath') return '[breath]';
                const voc = extractBlockVocalist(blk);
                const txt = blk.text || blk.name || '';
                if (blk.type === 'scat' || blk.is_scat) {
                    return voc ? `[Scat · ${voc}] ${txt}` : `[Scat] ${txt}`;
                }
                return voc ? `[${voc}] ${txt}` : txt;
            }

            const rawName = blk.name || '';

            if (channelKey === 's7_pedestal') {
                let endDeg = 0;
                if (blk.target_deg !== undefined && blk.target_deg !== null) {
                    endDeg = Math.round(Number(blk.target_deg));
                } else if (blk.target_pos_rom !== undefined && blk.target_pos_rom !== null) {
                    endDeg = Math.round((Number(blk.target_pos_rom) - 50.0) * 2.7);
                } else if (runningPedDeg !== null) {
                    endDeg = runningPedDeg;
                }

                const deltaDeg = (runningPedDeg !== null) ? endDeg - runningPedDeg : 0;
                runningPedDeg = endDeg;

                const endHeadingStr = (endDeg > 0) ? `+${endDeg}°` : `${endDeg}°`;

                if (deltaDeg === 0) {
                    if (endDeg === 0) return `Center (0°)`;
                    return `Hold (${endHeadingStr})`;
                } else if (deltaDeg > 0) {
                    return `Left +${deltaDeg}° (${endHeadingStr})`;
                } else {
                    return `Right ${deltaDeg}° (${endHeadingStr})`;
                }
            }

            if (channelKey === 's8_gantry') {
                const pos = (blk.target_pos !== undefined && blk.target_pos !== null) ? parseInt(blk.target_pos, 10) : null;
                const mode = String(blk.mode || 'hold').toLowerCase();
                const pPos = prevGantryPos;
                if (pos !== null) prevGantryPos = pos;

                if (mode === 'full_glide' || mode === 'glide') {
                    if (pos !== null && pPos !== null && pos > pPos) return `Glide Right (${pos})`;
                    if (pos !== null && pPos !== null && pos < pPos) return `Glide Left (${pos})`;
                    return pos !== null ? `Glide (${pos})` : 'Glide';
                }
                if (mode === 'hold_to_drop_glide' || mode.includes('drop')) return pos !== null ? `Drop Peak (${pos})` : 'Drop Peak';
                if (mode === 'late_move' || mode === 'late_step') return pos !== null ? `Late Settle (${pos})` : 'Late Settle';
                if (mode === 'early_settle' || mode === 'early_step') return pos !== null ? `Early Settle (${pos})` : 'Early Settle';
                if (mode === 'hold') return pos !== null ? `Hold (${pos})` : 'Hold';
                return pos !== null ? `${mode.replace(/_/g, ' ')} (${pos})` : mode.replace(/_/g, ' ');
            }

            if (channelKey === 'spine_gaze' || channelKey === 'body_pose') {
                const pose = String(blk.pose_name || blk.mid_pose || blk.end_pose || 'Stand');
                const poseName = pose.charAt(0).toUpperCase() + pose.slice(1);
                if (blk.bounce_modifier && blk.bounce_modifier.enabled) {
                    const bInt = Math.round(Number(blk.bounce_modifier.intensity || 0.12) * 100);
                    return `${poseName} (${bInt}% ↕)`;
                }
                return poseName;
            }

            if (channelKey === 's1_torso') {
                if (blk.groove_intensity !== undefined) {
                    const gPct = Math.round(Number(blk.groove_intensity) * 100);
                    if (gPct === 100) return `Counter (100%)`;
                    if (gPct === 75) return `Hold (75%)`;
                    if (gPct === 60) return `Glide (60%)`;
                    if (gPct === 50) return `Hold (50%)`;
                    if (gPct === 45) return `Glide (45%)`;
                    if (gPct === 35) return `Glide (35%)`;
                    if (gPct === 0) return `Still (0%)`;
                    return `${gPct}%`;
                }
                return 'Glide (35%)';
            }

            if (channelKey === 's5_head_tilt') {
                let tiltDeg = 0;
                if (blk.tilt_deg !== undefined) {
                    tiltDeg = Math.round(Number(blk.tilt_deg));
                } else if (blk.tilt_rom !== undefined) {
                    tiltDeg = Math.round((Number(blk.tilt_rom) - 50.0) * 0.5);
                }
                if (tiltDeg === 0 || blk.tilt_mode === 'center') return 'Level (0°)';
                if (tiltDeg > 0) return `Snap Right (+${tiltDeg}°)`;
                return `Snap Left (${tiltDeg}°)`;
            }

            if (channelKey === 's6_jaw' || channelKey === 'head_jaw') {
                if (blk.jaw_mode === 'nod') return 'Beat Nod';
                if (blk.jaw_mode === 'closed') return 'Closed';
                const isSinging = (blk.jaw_mode === 'singing' || (blk.jaw_mode === undefined && (blk.is_vocal === true || blk.type === 'lyric')));
                return isSinging ? 'Singing' : 'Closed';
            }

            return rawName || blk.text || (blk.measure !== undefined && blk.start_beat !== undefined ? `M${blk.measure + 1} B${blk.start_beat + 1}` : `${st.toFixed(1)}s`);
        }

        (blockList || []).forEach((blk) => {
            const st = Number(blk.start_sec !== undefined ? blk.start_sec : (blk.time_sec !== undefined ? blk.time_sec : 0));
            const et = Number(blk.end_sec !== undefined ? blk.end_sec : st);
            const dur = Math.max(0.05, et - st);

            const leftPx = st * pps;
            const widthPx = Math.max(4, dur * pps);
            const isSel = selectedMoveBlock && selectedMoveBlock.id === blk.id;

            let label = formatConciseBlockLabel(channelKey, blk, st);
            let effectiveClass = blockClass;

            if (channelKey === 'lyrics' || channelKey === 'lyrics_phrasing') {
                const isMutedLyric = (blk.type === 'breath' || blk.type === 'scat' || blk.is_scat);
                const voc = extractBlockVocalist(blk);
                if (isMutedLyric) {
                    effectiveClass = 'block-lyric-breath';
                } else if (voc && singerColorMap.has(voc)) {
                    effectiveClass = `block-singer-${singerColorMap.get(voc)}`;
                } else if (blk.style === 'belting') {
                    effectiveClass = 'block-vocal-belting';
                } else if (blk.style === 'conversational') {
                    effectiveClass = 'block-vocal-conversational';
                } else {
                    effectiveClass = 'block-lyric-vocal';
                }
            } else if (channelKey === 'spine_gaze' || channelKey === 'body_pose') {
                const pose = String(blk.pose_name || blk.mid_pose || blk.end_pose || 'stand').toLowerCase();
                if (pose === 'squat') {
                    effectiveClass = 'block-spine-squat';
                } else if (pose === 'tiptoe') {
                    effectiveClass = 'block-spine-tiptoe';
                } else if (pose === 'arch') {
                    effectiveClass = 'block-spine-arch';
                } else {
                    effectiveClass = 'block-spine-stand';
                }
            } else if (channelKey === 's8_gantry') {
                const mode = String(blk.mode || 'hold').toLowerCase();
                const isDrop = (blk.drop_sec !== null && blk.drop_sec !== undefined) || mode.includes('drop');
                if (isDrop) {
                    effectiveClass = 'block-s8-drop';
                } else if (mode === 'full_glide') {
                    effectiveClass = 'block-s8-full_glide';
                } else if (mode === 'early_step' || mode === 'early_settle') {
                    effectiveClass = 'block-s8-early_step';
                } else if (mode === 'late_step' || mode === 'late_move') {
                    effectiveClass = 'block-s8-late_step';
                } else {
                    effectiveClass = 'block-s8-hold';
                }
            } else if (channelKey === 's7_pedestal') {
                if (blk.target_deg !== undefined) {
                    const tdeg = Number(blk.target_deg);
                    effectiveClass = tdeg > 5 ? 'block-s7-left' : (tdeg < -5 ? 'block-s7-right' : 'block-s7-center');
                } else if (blk.mode) {
                    const m = String(blk.mode).toLowerCase();
                    effectiveClass = m.includes('left') ? 'block-s7-left' : (m.includes('right') ? 'block-s7-right' : 'block-s7-center');
                } else {
                    effectiveClass = 'block-s7-center';
                }
            } else if (channelKey === 's1_torso') {
                if (blk.groove_intensity !== undefined) {
                    const groove = Number(blk.groove_intensity);
                    effectiveClass = groove <= 0.05 ? 'block-s1-still' : (groove >= 0.50 ? 'block-s1-dance' : 'block-s1-verse');
                } else if (blk.facing_mode === 'audience_counter') {
                    effectiveClass = 'block-s1-dance';
                } else {
                    effectiveClass = 'block-s1-verse';
                }
            } else if (channelKey === 's5_head_tilt') {
                if (blk.tilt_mode === 'continuous_roll') {
                    effectiveClass = 'block-s5-roll';
                } else if (blk.tilt_deg !== undefined) {
                    const tilt = Number(blk.tilt_deg);
                    effectiveClass = tilt < -2 ? 'block-s5-left' : (tilt > 2 ? 'block-s5-right' : 'block-s5-level');
                } else if (blk.tilt_mode) {
                    const tm = String(blk.tilt_mode).toLowerCase();
                    effectiveClass = tm.includes('left') ? 'block-s5-left' : (tm.includes('right') ? 'block-s5-right' : 'block-s5-level');
                } else {
                    effectiveClass = 'block-s5-level';
                }
            } else if (channelKey === 's6_jaw' || channelKey === 'head_jaw') {
                const isSinging = (blk.jaw_mode === 'singing' || (blk.jaw_mode === undefined && (blk.is_vocal === true || blk.type === 'lyric')));
                effectiveClass = isSinging ? 'block-jaw-singing' : 'block-jaw-closed';
            }
            const isUserEdited = !!blk.is_user_edited;

            html += `
                <div class="bb-move-block ${effectiveClass} ${isSel ? 'selected' : ''} ${isUserEdited ? 'user-edited' : ''}"
                     data-channel="${channelKey}" data-id="${blk.id}"
                     style="left: ${leftPx}px; width: ${widthPx}px;"
                     title="${label} [${st.toFixed(1)}s - ${et.toFixed(1)}s] ${isUserEdited ? '(Edited)' : ''}">
                    ${label}
                </div>
            `;
        });

        laneEl.innerHTML = html;
    }

    const tracks = activeChoreoData.tracks || {};
    renderLaneBlocks(document.getElementById('bbLaneLyrics'), tracks.lyrics || tracks.lyrics_phrasing, 'lyrics', 'block-lyric-female');
    renderLaneBlocks(document.getElementById('bbLaneBody'), tracks.spine_gaze || tracks.body_pose, 'spine_gaze', 'block-body');
    renderLaneBlocks(document.getElementById('bbLaneS8'), tracks.s8_gantry, 's8_gantry', 'block-s8');
    renderLaneBlocks(document.getElementById('bbLaneS7'), tracks.s7_pedestal, 's7_pedestal', 'block-s7');
    renderLaneBlocks(document.getElementById('bbLaneS1'), tracks.s1_torso, 's1_torso', 'block-s1');
    renderLaneBlocks(document.getElementById('bbLaneS5'), tracks.s5_head_tilt, 's5_head_tilt', 'block-s5');
    renderLaneBlocks(document.getElementById('bbLaneHeadJaw'), tracks.s6_jaw || tracks.head_jaw, 's6_jaw', 'block-head');

    const ampCanvas = document.getElementById('bbWaveformCanvas') || document.getElementById('bbAmpWaveformCanvas');
    if (ampCanvas) {
        const laneW = totalWidth - labelOffset;
        const laneH = 40;
        ampCanvas.width = laneW;
        ampCanvas.height = laneH;
        ampCanvas.style.left = '0px';
        ampCanvas.style.width = `${laneW}px`;
        ampCanvas.style.height = `${laneH}px`;

        const ctx = ampCanvas.getContext('2d');
        if (ctx) {
            ctx.clearRect(0, 0, laneW, laneH);

            const midY = laneH / 2;
            const maxH = laneH * 0.45;

            ctx.fillStyle = '#0f2744';
            ctx.fillRect(0, midY - 0.5, laneW, 1);

            const ampEnv = activeChoreoData.amplitude_envelope_50hz;
            const drops = activeChoreoData.drops;

            if (Array.isArray(ampEnv) && ampEnv.length > 0) {
                const totalSamples = ampEnv.length;
                const fps = 50.0;

                for (let x = 0; x < laneW; x += 3) {
                    const timeAtX = x / pps;
                    const sampleIdx = Math.floor(timeAtX * fps);
                    if (sampleIdx < totalSamples) {
                        let rawVal = ampEnv[sampleIdx];
                        if (rawVal > 1.0) rawVal = rawVal / 45.0;
                        const amp = Math.max(0.06, Math.min(1.0, rawVal));
                        const barH = amp * maxH;
                        ctx.fillStyle = '#38bdf8';
                        ctx.fillRect(x, midY - barH, 2, barH * 2);
                    }
                }
            }
            if (Array.isArray(drops)) {
                drops.forEach(d => {
                    const dropSec = Number(d.drop_sec || 0);
                    const dropX = dropSec * pps;

                    ctx.fillStyle = 'rgba(239, 68, 68, 0.9)';
                    ctx.fillRect(dropX - 1, 0, 2, laneH);

                    ctx.fillStyle = '#ef4444';
                    ctx.beginPath();
                    ctx.moveTo(dropX - 4, 0);
                    ctx.lineTo(dropX + 4, 0);
                    ctx.lineTo(dropX, 6);
                    ctx.fill();
                });
            }
        }
    }

    const vocalCanvas = document.getElementById('bbVocalWaveformCanvas');
    if (vocalCanvas) {
        const laneW = totalWidth - labelOffset;
        const laneH = 40;
        vocalCanvas.width = laneW;
        vocalCanvas.height = laneH;
        vocalCanvas.style.left = '0px';
        vocalCanvas.style.width = `${laneW}px`;
        vocalCanvas.style.height = `${laneH}px`;

        const ctx = vocalCanvas.getContext('2d');
        if (ctx) {
            ctx.clearRect(0, 0, laneW, laneH);

            const midY = laneH / 2;
            const maxH = laneH * 0.45;

            ctx.fillStyle = '#380e45';
            ctx.fillRect(0, midY - 0.5, laneW, 1);

            const vocalEnv = activeChoreoData.mouth_envelope_50hz;

            if (Array.isArray(vocalEnv) && vocalEnv.length > 0) {
                const totalSamples = vocalEnv.length;
                const fps = 50.0;

                for (let x = 0; x < laneW; x += 3) {
                    const timeAtX = x / pps;
                    const sampleIdx = Math.floor(timeAtX * fps);
                    if (sampleIdx < totalSamples) {
                        let rawVal = vocalEnv[sampleIdx];
                        if (rawVal > 1.0) rawVal = rawVal / 45.0;
                        const amp = Math.max(0.03, Math.min(1.0, rawVal));
                        const barH = amp * maxH;
                        ctx.fillStyle = '#ec4899';
                        ctx.fillRect(x, midY - barH, 2, barH * 2);
                    }
                }
            }
        }
    }

    const inMarkerEl = document.getElementById('bbInMarker');
    const outMarkerEl = document.getElementById('bbOutMarker');
    const highlightEl = document.getElementById('bbSectionHighlight');

    if (inMarkerEl) {
        if (timelineInTime !== null) {
            inMarkerEl.style.display = 'block';
            inMarkerEl.style.left = `${labelOffset + (timelineInTime * pps)}px`;
        } else {
            inMarkerEl.style.display = 'none';
        }
    }

    if (outMarkerEl) {
        if (timelineOutTime !== null) {
            outMarkerEl.style.display = 'block';
            outMarkerEl.style.left = `${labelOffset + (timelineOutTime * pps)}px`;
        } else {
            outMarkerEl.style.display = 'none';
        }
    }

    if (highlightEl) {
        if (timelineInTime !== null && timelineOutTime !== null && timelineOutTime > timelineInTime) {
            highlightEl.style.display = 'block';
            const hLeft = labelOffset + (timelineInTime * pps);
            const hWidth = (timelineOutTime - timelineInTime) * pps;
            highlightEl.style.left = `${hLeft}px`;
            highlightEl.style.width = `${hWidth}px`;
        } else {
            highlightEl.style.display = 'none';
        }
    }

    const rangeDisplay = document.getElementById('bbTimelineRangeDisplay');
    const playBtn = document.getElementById('bbPlaySectionBtn');
    const loopBtn = document.getElementById('bbLoopSectionBtn');

    if (rangeDisplay) {
        const inStr = (timelineInTime !== null) ? `${timelineInTime.toFixed(1)}s` : '--';
        const outStr = (timelineOutTime !== null) ? `${timelineOutTime.toFixed(1)}s` : '--';
        let diffStr = '';
        if (timelineInTime !== null && timelineOutTime !== null && timelineOutTime > timelineInTime) {
            diffStr = ` (${(timelineOutTime - timelineInTime).toFixed(1)}s)`;
        }
        rangeDisplay.innerText = `IN: ${inStr} | OUT: ${outStr}${diffStr}`;
    }

    if (playBtn) {
        if (timelineInTime !== null && timelineOutTime !== null && timelineOutTime > timelineInTime) {
            playBtn.innerText = `▶️ PLAY (${(timelineOutTime - timelineInTime).toFixed(1)}s)`;
        } else if (timelineInTime !== null) {
            playBtn.innerText = `▶️ PLAY FROM ${timelineInTime.toFixed(1)}s`;
        } else {
            playBtn.innerText = `▶️ PLAY`;
        }
    }

    if (loopBtn) {
        loopBtn.classList.toggle('active', !!timelineLoopEnabled);
    }

    updateTimelinePlayhead(timelinePlayheadTime);
}

export function updateTimelinePlayhead(timeSec = timelinePlayheadTime) {
    const pps = timelinePixelsPerSec;
    const labelOffset = 100;
    const playhead = document.getElementById('bbPlayheadLine');
    if (playhead) {
        const phLeft = labelOffset + (timeSec * pps);
        playhead.style.left = `${phLeft}px`;
    }

    const timeDisplay = document.getElementById('bbTimelineTimeDisplay');
    if (timeDisplay) {
        const mins = Math.floor(timeSec / 60);
        const secs = (timeSec % 60).toFixed(1).padStart(4, '0');
        const beatTimes = (activeChoreoData && activeChoreoData.beat_times) || [];
        let currBeat = 0;
        for (let i = 0; i < beatTimes.length; i++) {
            if (beatTimes[i] <= timeSec) currBeat = i + 1;
            else break;
        }
        timeDisplay.innerText = `⏱️ ${mins}:${secs} (B ${currBeat}/${beatTimes.length || '--'})`;
    }
}

export function openMoveInspector(channel, block) {
    setSelectedMoveChannel(channel);
    setSelectedMoveBlock(block);

    const drawer = document.getElementById('bbInspectorDrawer');
    if (!drawer) return;
    drawer.style.display = 'flex';

    const typeBadge = document.getElementById('bbInspectorTypeBadge');
    const nameInp = document.getElementById('bbInspectorNameInput');
    const dynamicCtrls = document.getElementById('bbInspectorDynamicControls');

    const channelNames = {
        'lyrics': 'LYRICS',
        'lyrics_phrasing': 'LYRICS',
        'spine_gaze': 'SPINE (S2-4)',
        'body_pose': 'SPINE (S2-4)',
        's8_gantry': 'GANTRY (S8)',
        's7_pedestal': 'PEDESTAL (S7)',
        's1_torso': 'GROOVE (S1)',
        's5_head_tilt': 'HEAD TILT (S5)',
        's6_jaw': 'LIP-SYNC JAW (S6)',
        'head_jaw': 'LIP-SYNC JAW (S6)'
    };

    if (typeBadge) typeBadge.innerText = channelNames[channel] || channel.toUpperCase();
    if (nameInp) nameInp.value = block.name || '';

    const st = Number(block.start_sec || 0).toFixed(1);
    const et = Number(block.end_sec || 0).toFixed(1);
    const dur = Math.max(0.1, et - st).toFixed(1);

    let controlsHtml = `
        <div style="display: flex; flex-direction: column; gap: 4px;">
            <div style="display: flex; align-items: center; gap: 6px;">
                <span style="font-size: 10px; color: #888; font-weight: 700;">START:</span>
                <input type="number" id="inspStartSec" step="0.1" value="${st}" style="width: 55px; background: #1a1a26; border: 1px solid #444; color: #fff; font-size: 11px; font-family: monospace; padding: 2px 4px; border-radius: 4px;">
                <span style="font-size: 10px; color: #888; font-weight: 700;">END:</span>
                <input type="number" id="inspEndSec" step="0.1" value="${et}" style="width: 55px; background: #1a1a26; border: 1px solid #444; color: #fff; font-size: 11px; font-family: monospace; padding: 2px 4px; border-radius: 4px;">
                <span style="font-size: 10px; color: #a855f7; font-weight: 800;">(${dur}s)</span>
            </div>
            <div style="display: flex; gap: 3px;">
                <button class="btn-action insp-nudge-btn" data-nudge="-1.0" style="padding: 1px 5px; font-size: 9px; height: 18px; min-height: 0; background: #1f1f2e; border: 1px solid #444; border-radius: 3px;">-1s</button>
                <button class="btn-action insp-nudge-btn" data-nudge="-0.1" style="padding: 1px 5px; font-size: 9px; height: 18px; min-height: 0; background: #1f1f2e; border: 1px solid #444; border-radius: 3px;">-0.1s</button>
                <button class="btn-action insp-nudge-btn" data-nudge="+0.1" style="padding: 1px 5px; font-size: 9px; height: 18px; min-height: 0; background: #1f1f2e; border: 1px solid #444; border-radius: 3px;">+0.1s</button>
                <button class="btn-action insp-nudge-btn" data-nudge="+1.0" style="padding: 1px 5px; font-size: 9px; height: 18px; min-height: 0; background: #1f1f2e; border: 1px solid #444; border-radius: 3px;">+1s</button>
                <button id="inspSnapBeatBtn" class="btn-action" style="padding: 1px 6px; font-size: 9px; font-weight: 800; height: 18px; min-height: 0; background: #2e1065; border: 1px solid #a855f7; color: #e9d5ff; border-radius: 3px;">SNAP BEAT</button>
            </div>
            <div style="display: flex; align-items: center; gap: 8px; margin-top: 2px;">
                ${(channel === 'lyrics' || channel === 'lyrics_phrasing') ? `
                <label style="display: flex; align-items: center; gap: 4px; font-size: 9px; color: #ec4899; font-weight: 700; cursor: pointer;" title="Automatically synchronize start/end times across all joint tracks (Spine, Rail, Pedestal, Torso, Tilt, Jaw)">
                    <input type="checkbox" id="inspCascadeAllTracks" checked style="cursor: pointer;">
                    🔗 CASCADE ALL TRACKS
                </label>
                ` : `
                <label style="display: flex; align-items: center; gap: 4px; font-size: 9px; color: #38bdf8; font-weight: 700; cursor: pointer;">
                    <input type="checkbox" id="inspUserOverride" ${(block.user_override || block.is_user_edited) ? 'checked' : ''} style="cursor: pointer;">
                    OVERRIDE
                </label>
                <div style="display: flex; align-items: center; gap: 3px; background: #1a1500; border: 1px solid #78350f; padding: 1px 4px; border-radius: 4px;">
                    <label style="display: flex; align-items: center; gap: 3px; font-size: 9px; color: #f59e0b; font-weight: 700; cursor: pointer;">
                        <input type="checkbox" id="inspBounceEnabled" ${(block.bounce_modifier && block.bounce_modifier.enabled !== false) ? 'checked' : ''} style="cursor: pointer;">
                        BOUNCE
                    </label>
                    <button id="inspBounceDownBtn" class="btn-action" style="padding: 0 4px; font-size: 8px; height: 16px; min-height: 0; background: #291b00; border: 1px solid #d97706; border-radius: 2px; color: #fbbf24; cursor: pointer;" title="Decrease bounce intensity by 1%">▼</button>
                    <span id="inspBounceIntensityVal" style="font-size: 9px; font-family: monospace; font-weight: 800; color: #fbbf24; min-width: 22px; text-align: center;">${(block.bounce_modifier && block.bounce_modifier.intensity !== undefined) ? Math.round(Number(block.bounce_modifier.intensity) * 100) + '%' : '--'}</span>
                    <button id="inspBounceUpBtn" class="btn-action" style="padding: 0 4px; font-size: 8px; height: 16px; min-height: 0; background: #291b00; border: 1px solid #d97706; border-radius: 2px; color: #fbbf24; cursor: pointer;" title="Increase bounce intensity by 1%">▲</button>
                </div>
                `}
            </div>
        </div>
    `;

    if (channel === 'spine_gaze' || channel === 'body_pose') {
        const poses = activeChoreoData.poses || {};
        const poseKeys = Object.keys(poses);
        let poseOpts = '';
        poseKeys.forEach(pk => {
            const sel = (block.pose_name === pk) ? 'selected' : '';
            poseOpts += `<option value="${pk}" ${sel}>${pk.toUpperCase()}</option>`;
        });

        const transSec = Number(block.transition_sec !== undefined ? block.transition_sec : 0.5);
        const pitch = block.head_pitch || 'level';

        controlsHtml += `
            <div style="display: flex; gap: 12px; align-items: center;">
                <div style="display: flex; flex-direction: column; gap: 2px;">
                    <span style="font-size: 9px; color: #aaa; font-weight: 700;">STANCE:</span>
                    <select id="inspBasePose" style="background: #1a1a26; border: 1px solid #60a5fa; color: #fff; font-size: 11px; padding: 2px 6px; border-radius: 4px;">
                        ${poseOpts}
                    </select>
                </div>
                <div style="display: flex; flex-direction: column; gap: 2px;">
                    <span style="font-size: 9px; color: #aaa; font-weight: 700;">HEAD PITCH:</span>
                    <select id="inspHeadPitch" style="background: #1a1a26; border: 1px solid #a855f7; color: #fff; font-size: 11px; padding: 2px 6px; border-radius: 4px;">
                        <option value="level" ${pitch === 'level' ? 'selected' : ''}>Level (Audience)</option>
                        <option value="up" ${pitch === 'up' ? 'selected' : ''}>Up (Power Belt)</option>
                        <option value="down" ${pitch === 'down' ? 'selected' : ''}>Down (Introspective)</option>
                    </select>
                </div>
                <div style="display: flex; flex-direction: column; gap: 2px; flex: 1;">
                    <div style="display: flex; justify-content: space-between; font-size: 9px; color: #aaa;">
                        <span>TRANSITION:</span><span id="inspTransVal" style="color: #00e5ff;">${transSec.toFixed(1)}s</span>
                    </div>
                    <input type="range" id="inspTransSlider" min="0.1" max="2.0" step="0.1" value="${transSec}">
                </div>
            </div>
        `;
    } else if (channel === 's8_gantry') {
        const pos = Number(block.target_pos);
        const mode = block.mode;
        controlsHtml += `
            <div style="display: flex; gap: 8px; align-items: center;">
                <div style="display: flex; flex-direction: column; gap: 2px;">
                    <span style="font-size: 9px; color: #aaa; font-weight: 700;">MODE:</span>
                    <select id="inspGantryMode" style="background: #1a1a26; border: 1px solid #60a5fa; color: #fff; font-size: 11px; padding: 2px 6px; border-radius: 4px;">
                        <option value="hold" ${mode === 'hold' ? 'selected' : ''}>Hold</option>
                        <option value="full_glide" ${mode === 'full_glide' ? 'selected' : ''}>Full Glide</option>
                        <option value="late_step" ${(mode === 'late_step' || mode === 'late_move') ? 'selected' : ''}>Late Step</option>
                        <option value="early_step" ${(mode === 'early_step' || mode === 'early_settle') ? 'selected' : ''}>Early Step</option>
                        <option value="hold_to_drop_glide" ${mode === 'hold_to_drop_glide' ? 'selected' : ''}>Hold to Drop Glide</option>
                        <option value="glide_to_drop_hold" ${mode === 'glide_to_drop_hold' ? 'selected' : ''}>Glide to Drop Hold</option>
                    </select>
                </div>
                <div style="display: flex; flex-direction: column; gap: 2px; flex: 1;">
                    <div style="display: flex; justify-content: space-between; font-size: 10px; color: #ccc;">
                        <span>POSITION:</span><strong id="inspS8Val" style="color: #00e5ff;">${pos}</strong>
                    </div>
                    <input type="range" id="inspS8Slider" min="${gantryLimits.min}" max="${gantryLimits.max}" step="50" value="${pos}">
                </div>
                <div style="display: flex; gap: 2px;">
                    <button class="btn-action insp-s8-preset" data-pos="${gantryLimits.min}" style="padding: 2px 4px; font-size: 8.5px; height: 22px; min-height: 0; background: #1f1f2e; border: 1px solid #444; border-radius: 3px;">Min</button>
                    <button class="btn-action insp-s8-preset" data-pos="${gantryLimits.center}" style="padding: 2px 4px; font-size: 8.5px; height: 22px; min-height: 0; background: #1f1f2e; border: 1px solid #444; border-radius: 3px;">Center</button>
                    <button class="btn-action insp-s8-preset" data-pos="${gantryLimits.max}" style="padding: 2px 4px; font-size: 8.5px; height: 22px; min-height: 0; background: #1f1f2e; border: 1px solid #444; border-radius: 3px;">Max</button>
                </div>
            </div>
        `;
    } else if (channel === 's7_pedestal') {
        const pctVal = Number(block.target_pct);
        const pct = Math.max(0, Math.min(100, pctVal));
        const dispPct = Number.isFinite(pctVal) ? `${pct.toFixed(0)}%` : '--';
        controlsHtml += `
            <div style="display: flex; gap: 8px; align-items: center;">
                <div style="display: flex; flex-direction: column; gap: 2px; flex: 1;">
                    <div style="display: flex; justify-content: space-between; font-size: 10px; color: #ccc;">
                        <span>STAGE FACING:</span><strong id="inspS7Val" style="color: #00ff66;">${dispPct}</strong>
                    </div>
                    <input type="range" id="inspS7Slider" min="0" max="100" step="1" value="${pct}">
                </div>
                <div style="display: flex; gap: 3px;">
                    <button class="btn-action insp-s7-preset" data-pct="0" style="padding: 2px 6px; font-size: 9px; height: 22px; min-height: 0; background: #1f1f2e; border: 1px solid #444; border-radius: 3px;">0% Right</button>
                    <button class="btn-action insp-s7-preset" data-pct="50" style="padding: 2px 6px; font-size: 9px; height: 22px; min-height: 0; background: #1f1f2e; border: 1px solid #444; border-radius: 3px;">50% Center</button>
                    <button class="btn-action insp-s7-preset" data-pct="100" style="padding: 2px 6px; font-size: 9px; height: 22px; min-height: 0; background: #1f1f2e; border: 1px solid #444; border-radius: 3px;">100% Left</button>
                </div>
            </div>
        `;
    } else if (channel === 's1_torso') {
        const groovePct = Math.round(Number(block.groove_intensity !== undefined ? block.groove_intensity : 0.35) * 100);
        controlsHtml += `
            <div style="display: flex; gap: 12px; align-items: center; flex: 1;">
                <div style="display: flex; flex-direction: column; gap: 2px; flex: 1;">
                    <div style="display: flex; justify-content: space-between; font-size: 10px; color: #ccc;">
                        <span>GROOVE MODIFIER INTENSITY:</span><strong id="inspGrooveVal" style="color: #fbbf24;">${groovePct}%</strong>
                    </div>
                    <input type="range" id="inspGrooveSlider" min="0" max="50" step="5" value="${groovePct}">
                </div>
                <div style="display: flex; gap: 3px;">
                    <button class="btn-action insp-groove-preset" data-val="0" style="padding: 2px 6px; font-size: 9px; height: 22px; min-height: 0; background: #1f1f2e; border: 1px solid #444; border-radius: 3px;">0% Still</button>
                    <button class="btn-action insp-groove-preset" data-val="35" style="padding: 2px 6px; font-size: 9px; height: 22px; min-height: 0; background: #1f1f2e; border: 1px solid #444; border-radius: 3px;">35% Glide</button>
                    <button class="btn-action insp-groove-preset" data-val="50" style="padding: 2px 6px; font-size: 9px; height: 22px; min-height: 0; background: #1f1f2e; border: 1px solid #444; border-radius: 3px;">50% Hold</button>
                </div>
            </div>
        `;
    } else if (channel === 's5_head_tilt') {
        const tilt = Number(block.tilt_deg || 0);
        controlsHtml += `
            <div style="display: flex; gap: 12px; align-items: center; flex: 1;">
                <div style="display: flex; flex-direction: column; gap: 2px; flex: 1;">
                    <div style="display: flex; justify-content: space-between; font-size: 10px; color: #ccc;">
                        <span>HEAD TILT ROLL:</span><strong id="inspTiltVal" style="color: #2dd4bf;">${tilt > 0 ? '+' : ''}${tilt}°</strong>
                    </div>
                    <input type="range" id="inspTiltSlider" min="-25" max="25" step="1" value="${tilt}">
                </div>
                <div style="display: flex; gap: 3px;">
                    <button class="btn-action insp-tilt-preset" data-deg="-12" style="padding: 2px 6px; font-size: 9px; height: 22px; min-height: 0; background: #1f1f2e; border: 1px solid #444; border-radius: 3px;">-12° Left</button>
                    <button class="btn-action insp-tilt-preset" data-deg="0" style="padding: 2px 6px; font-size: 9px; height: 22px; min-height: 0; background: #1f1f2e; border: 1px solid #444; border-radius: 3px;">0° Level</button>
                    <button class="btn-action insp-tilt-preset" data-deg="12" style="padding: 2px 6px; font-size: 9px; height: 22px; min-height: 0; background: #1f1f2e; border: 1px solid #444; border-radius: 3px;">+12° Right</button>
                </div>
            </div>
        `;
    } else if (channel === 's6_jaw' || channel === 'head_jaw') {
        const jawMode = block.jaw_mode || ((block.is_vocal || block.type === 'lyric') ? 'singing' : 'closed');
        controlsHtml += `
            <div style="display: flex; align-items: center; gap: 12px; flex: 1;">
                <div style="display: flex; flex-direction: column; gap: 2px;">
                    <span style="font-size: 9px; color: #aaa; font-weight: 700;">JAW MODE:</span>
                    <select id="inspJawMode" style="background: #1a1a26; border: 1px solid #f472b6; color: #fff; font-size: 11px; padding: 2px 6px; border-radius: 4px;">
                        <option value="singing" ${jawMode === 'singing' ? 'selected' : ''}>🎤 Singing (50Hz Lip-Sync)</option>
                        <option value="closed" ${jawMode === 'closed' ? 'selected' : ''}>🤐 Closed (Muted)</option>
                        <option value="nod" ${jawMode === 'nod' ? 'selected' : ''}>🎵 Beat Nod</option>
                    </select>
                </div>
                <span style="font-size: 10px; color: #aaa;">(Set to "Closed (Muted)" to keep jaw shut during scatting or hooks)</span>
            </div>
        `;
    } else if (channel === 'lyrics' || channel === 'lyrics_phrasing') {
        const lyricText = block.text || '';
        const curLyricType = (block.type === 'breath') ? 'breath' : ((block.type === 'scat' || block.is_scat) ? 'scat' : 'lyric');
        const origText = block.original_asr_text || lyricText;
        const vocName = (block.vocalist && String(block.vocalist).trim())
            ? String(block.vocalist).trim()
            : ((block.section_header && String(block.section_header).includes(':')) ? String(block.section_header).split(':').slice(1).join(':').trim() : '');
        const vocBadgeHtml = vocName
            ? `<span style="font-size: 9px; font-weight: 800; color: #38bdf8; background: #0c4a6e; border: 1px solid #38bdf8; padding: 1px 6px; border-radius: 3px;">🎤 ${vocName}</span>`
            : '';
        controlsHtml += `
            <div style="display: flex; gap: 8px; align-items: center; flex: 1;">
                <div style="display: flex; flex-direction: column; gap: 2px;">
                    <span style="font-size: 9px; color: #aaa; font-weight: 700;">TYPE:</span>
                    <select id="inspLyricType" style="background: #1a1a26; border: 1px solid #ec4899; color: #fff; font-size: 11px; padding: 2px 6px; border-radius: 4px;">
                        <option value="lyric" ${curLyricType === 'lyric' ? 'selected' : ''}>🎤 Lyric (Singing)</option>
                        <option value="scat" ${curLyricType === 'scat' ? 'selected' : ''}>🎶 Scat / Hook (No Sing)</option>
                        <option value="breath" ${curLyricType === 'breath' ? 'selected' : ''}>💨 Breath (Grey)</option>
                    </select>
                </div>
                <div style="display: flex; flex-direction: column; gap: 2px; flex: 1;">
                    <div style="display: flex; justify-content: space-between; align-items: center; gap: 6px;">
                        <div style="display: flex; align-items: center; gap: 6px;">
                            <span style="font-size: 9px; color: #aaa; font-weight: 700;">LYRIC TEXT:</span>
                            ${vocBadgeHtml}
                        </div>
                        <span class="insp-original-ref-badge" title="Original ASR: ${origText.replace(/"/g, '&quot;')}">ORIG: "${origText.replace(/"/g, '&quot;')}"</span>
                    </div>
                    <input type="text" id="inspLyricTextInput" value="${lyricText.replace(/"/g, '&quot;')}" placeholder="Enter lyric text..." style="background: #1a1a26; border: 1px solid #60a5fa; color: #fff; font-size: 11px; padding: 2px 6px; border-radius: 4px; width: 100%; box-sizing: border-box;">
                </div>
            </div>
        `;
    }

    if (dynamicCtrls) dynamicCtrls.innerHTML = controlsHtml;
    renderTimeline();
}

export function closeMoveInspector() {
    setSelectedMoveBlock(null);
    const drawer = document.getElementById('bbInspectorDrawer');
    if (drawer) drawer.style.display = 'none';
    renderTimeline();
}

export function renderPosesList() {
    if (!activeChoreoData) return;
    const poses = activeChoreoData.poses || {};
    const container = document.getElementById('bbPosesListContainer');
    if (!container) return;

    let html = '';
    Object.keys(poses).forEach(k => {
        const isSel = (k === selectedPoseName);
        const bg = isSel ? 'linear-gradient(135deg, #4c1d95, #6d28d9)' : '#161622';
        const border = isSel ? '2px solid #a855f7' : '1.5px solid #2a2a3a';
        html += `
            <div class="bb-pose-item" data-pose="${k}" style="background: ${bg}; border: ${border}; border-radius: 6px; padding: 6px 10px; cursor: pointer; display: flex; justify-content: space-between; align-items: center;">
                <span style="font-size: 13px; font-weight: 800; color: #fff;">${k.toUpperCase()}</span>
                <span style="font-size: 9px; color: ${isSel ? '#a7f3d0' : '#888'}; font-weight: 700;">${isSel ? 'ACTIVE' : 'SELECT'}</span>
            </div>
        `;
    });
    container.innerHTML = html;

    const currPose = poses[selectedPoseName] || poses['stand'] || {};
    updatePoseSliders(currPose);
}

export function updatePoseSliders(poseDict) {
    if (!poseDict) return;
    const nameDisplay = document.getElementById('bbCurrentPoseNameDisplay');
    if (nameDisplay) nameDisplay.innerText = selectedPoseName.toUpperCase();

    const rawPan = Number(poseDict.shoulder_pan);
    const rawLift = Number(poseDict.shoulder_lift);
    const rawElbow = Number(poseDict.elbow_flex);
    const rawWristF = Number(poseDict.wrist_flex);
    const rawWristR = Number(poseDict.wrist_roll);

    const uiPan = Math.max(0, Math.min(100, rawPan));
    const uiLift = Math.max(0, Math.min(100, rawLift));
    const uiElbow = Math.max(0, Math.min(100, rawElbow));
    const uiWristF = Math.max(0, Math.min(100, rawWristF));
    const uiWristR = Math.max(0, Math.min(100, rawWristR));

    const sPan = document.getElementById('bbSliderPan');
    const sLift = document.getElementById('bbSliderLift');
    const sElbow = document.getElementById('bbSliderElbow');
    const sWristF = document.getElementById('bbSliderWristFlex');
    const sWristR = document.getElementById('bbSliderWristRoll');

    if (sPan) sPan.value = uiPan;
    if (sLift) sLift.value = uiLift;
    if (sElbow) sElbow.value = uiElbow;
    if (sWristF) sWristF.value = uiWristF;
    if (sWristR) sWristR.value = uiWristR;

    const vPan = document.getElementById('bbValPan');
    const vLift = document.getElementById('bbValLift');
    const vElbow = document.getElementById('bbValElbow');
    const vWristF = document.getElementById('bbValWristFlex');
    const vWristR = document.getElementById('bbValWristRoll');

    if (vPan) vPan.innerText = `${uiPan.toFixed(1)}%`;
    if (vLift) vLift.innerText = `${uiLift.toFixed(1)}%`;
    if (vElbow) vElbow.innerText = `${uiElbow.toFixed(1)}%`;
    if (vWristF) vWristF.innerText = `${uiWristF.toFixed(1)}%`;
    if (vWristR) vWristR.innerText = `${uiWristR.toFixed(1)}%`;

    setCurrentCustomPoseJoints({
        shoulder_pan: uiPan,
        shoulder_lift: uiLift,
        elbow_flex: uiElbow,
        wrist_flex: uiWristF,
        wrist_roll: uiWristR
    });
}

export function renderSettingsView() {
    if (activeChoreoData) {
        const s = activeChoreoData.settings || {};
        const jawGate = s.jaw_gate_threshold !== undefined ? s.jaw_gate_threshold : 0.18;
        const jawMax = s.jaw_max_open !== undefined ? s.jaw_max_open : 45.0;
        const nodDepth = s.head_nod_depth !== undefined ? s.head_nod_depth : 6.0;
        const vibrato = s.vibrato_amplitude !== undefined ? s.vibrato_amplitude : 20.0;
        const gantrySpd = s.gantry_default_speed !== undefined ? s.gantry_default_speed : 800;
        const agility = (s.joint_alphas && s.joint_alphas.wrist_flex) ? s.joint_alphas.wrist_flex : 0.35;

        const elGate = document.getElementById('bbSliderJawGate');
        const elMax = document.getElementById('bbSliderJawMax');
        const elNod = document.getElementById('bbSliderNodDepth');
        const elVib = document.getElementById('bbSliderVibrato');
        const elGSpd = document.getElementById('bbSliderGantrySpeed');
        const elAgil = document.getElementById('bbSliderAgility');

        if (elGate) elGate.value = jawGate;
        if (elMax) elMax.value = jawMax;
        if (elNod) elNod.value = nodDepth;
        if (elVib) elVib.value = vibrato;
        if (elGSpd) elGSpd.value = gantrySpd;
        if (elAgil) elAgil.value = agility;

        const vGate = document.getElementById('bbValJawGate');
        const vMax = document.getElementById('bbValJawMax');
        const vNod = document.getElementById('bbValNodDepth');
        const vVib = document.getElementById('bbValVibrato');
        const vGSpd = document.getElementById('bbValGantrySpeed');
        const vAgil = document.getElementById('bbValAgility');

        if (vGate) vGate.innerText = Number(jawGate).toFixed(2);
        if (vMax) vMax.innerText = `${Math.round(jawMax)}%`;
        if (vNod) vNod.innerText = `${Number(nodDepth).toFixed(1)}°`;
        if (vVib) vVib.innerText = `${Number(vibrato).toFixed(1)}°`;
        if (vGSpd) vGSpd.innerText = `${gantrySpd}`;
        if (vAgil) vAgil.innerText = `${Number(agility).toFixed(2)}`;
    }

    const p = activeProbabilitiesData;
    if (p) {
        const pedShiftP = Math.round(Number(p.pedestal_s7.vocal_start_shift_probability) * 100);
        const torsoCounterP = Math.round(Number(p.torso_s1.audience_counter_probability) * 100);
        const pedLeftRom = Number(p.pedestal_s7.target_rom.shift_left);
        const pedRightRom = Number(p.pedestal_s7.target_rom.shift_right);
        const grooveProbP = (p.torso_s1 && p.torso_s1.groove_probability !== undefined) ? Math.round(Number(p.torso_s1.groove_probability) * 100) : 40;
        const grooveHoldP = (p.torso_s1 && p.torso_s1.hold_groove_intensity !== undefined) ? Math.round(Number(p.torso_s1.hold_groove_intensity) * 100) : 50;
        const grooveGlideP = (p.torso_s1 && p.torso_s1.glide_groove_intensity !== undefined) ? Math.round(Number(p.torso_s1.glide_groove_intensity) * 100) : 35;

        const elPedShift = document.getElementById('bbSliderPedShiftProb');
        const elTorso = document.getElementById('bbSliderTorsoCounterProb');
        const elPedLeft = document.getElementById('bbSliderPedLeftRom');
        const elPedRight = document.getElementById('bbSliderPedRightRom');
        const elGrooveProb = document.getElementById('bbSliderGrooveProb');
        const elGrooveHold = document.getElementById('bbSliderGrooveHold');
        const elGrooveGlide = document.getElementById('bbSliderGrooveGlide');

        if (elPedShift) elPedShift.value = pedShiftP;
        if (elTorso) elTorso.value = torsoCounterP;
        if (elPedLeft) elPedLeft.value = pedLeftRom;
        if (elPedRight) elPedRight.value = pedRightRom;
        if (elGrooveProb) elGrooveProb.value = grooveProbP;
        if (elGrooveHold) elGrooveHold.value = grooveHoldP;
        if (elGrooveGlide) elGrooveGlide.value = grooveGlideP;

        const vPedShift = document.getElementById('bbValPedShiftProb');
        const vTorso = document.getElementById('bbValTorsoCounterProb');
        const vPedLeft = document.getElementById('bbValPedLeftRom');
        const vPedRight = document.getElementById('bbValPedRightRom');
        const vGrooveProb = document.getElementById('bbValGrooveProb');
        const vGrooveHold = document.getElementById('bbValGrooveHold');
        const vGrooveGlide = document.getElementById('bbValGrooveGlide');

        if (vPedShift) vPedShift.innerText = `${pedShiftP}%`;
        if (vTorso) vTorso.innerText = `${torsoCounterP}%`;
        if (vPedLeft) vPedLeft.innerText = `${Number(pedLeftRom).toFixed(1)}%`;
        if (vPedRight) vPedRight.innerText = `${Number(pedRightRom).toFixed(1)}%`;
        if (vGrooveProb) vGrooveProb.innerText = `${grooveProbP}%`;
        if (vGrooveHold) vGrooveHold.innerText = `${grooveHoldP}%`;
        if (vGrooveGlide) vGrooveGlide.innerText = `${grooveGlideP}%`;

        const ganP = (p.gantry_s8 && p.gantry_s8.non_drop_move_probability !== undefined) ? Math.round(p.gantry_s8.non_drop_move_probability * 100) : 65;
        const ganDropSpd = (p.gantry_s8 && p.gantry_s8.speeds && p.gantry_s8.speeds.drop_glide !== undefined) ? p.gantry_s8.speeds.drop_glide : 700;
        const tiltCenterP = (p.head_tilt_s5 && p.head_tilt_s5.center_probability !== undefined) ? Math.round(p.head_tilt_s5.center_probability * 100) : 70;
        const tiltSnapP = (p.head_tilt_s5 && p.head_tilt_s5.snap_pulse_probability !== undefined) ? Math.round(p.head_tilt_s5.snap_pulse_probability * 100) : 20;
        const tiltLeftRom = (p.head_tilt_s5 && p.head_tilt_s5.snap_pulse_left_rom !== undefined) ? p.head_tilt_s5.snap_pulse_left_rom : (p.head_tilt_s5 && p.head_tilt_s5.tilt_left_rom !== undefined ? p.head_tilt_s5.tilt_left_rom : 42.0);
        const tiltDelta = Math.round(50 - tiltLeftRom);
        const rollSweep = (p.head_tilt_s5 && p.head_tilt_s5.continuous_roll_amplitude_rom !== undefined) ? p.head_tilt_s5.continuous_roll_amplitude_rom : 8.0;

        const elGanP = document.getElementById('bbSliderGantryProb');
        const elGanDropSpd = document.getElementById('bbSliderGantryDropSpd');
        const elTiltCenter = document.getElementById('bbSliderHeadTiltCenterProb');
        const elTiltSnap = document.getElementById('bbSliderHeadTiltSnapProb');
        const elTiltRom = document.getElementById('bbSliderHeadTiltRom');
        const elRollSweep = document.getElementById('bbSliderHeadRollSweep');

        if (elGanP) elGanP.value = ganP;
        if (elGanDropSpd) elGanDropSpd.value = ganDropSpd;
        if (elTiltCenter) elTiltCenter.value = tiltCenterP;
        if (elTiltSnap) elTiltSnap.value = tiltSnapP;
        if (elTiltRom) elTiltRom.value = tiltDelta;
        if (elRollSweep) elRollSweep.value = rollSweep;

        const vGanP = document.getElementById('bbValGantryProb');
        const vGanDropSpd = document.getElementById('bbValGantryDropSpd');
        const vTiltCenter = document.getElementById('bbValHeadTiltCenterProb');
        const vTiltSnap = document.getElementById('bbValHeadTiltSnapProb');
        const vTiltRom = document.getElementById('bbValHeadTiltRom');
        const vRollSweep = document.getElementById('bbValHeadRollSweep');

        if (vGanP) vGanP.innerText = `${ganP}%`;
        if (vGanDropSpd) vGanDropSpd.innerText = `${ganDropSpd}`;
        if (vTiltCenter) vTiltCenter.innerText = `${tiltCenterP}%`;
        if (vTiltSnap) vTiltSnap.innerText = `${tiltSnapP}%`;
        if (vTiltRom) vTiltRom.innerText = `${50 - tiltDelta}% / ${50 + tiltDelta}%`;
        if (vRollSweep) vRollSweep.innerText = `${Number(rollSweep).toFixed(1)}%`;

        const maxArches = (p.spine_gaze && p.spine_gaze.max_climax_arches !== undefined) ? p.spine_gaze.max_climax_arches : 2;
        const minSep = (p.spine_gaze && p.spine_gaze.min_separation_bars !== undefined) ? p.spine_gaze.min_separation_bars : 4;

        const elMaxArches = document.getElementById('bbSliderMaxArches');
        const elMinSep = document.getElementById('bbSliderMinSeparation');

        if (elMaxArches) elMaxArches.value = maxArches;
        if (elMinSep) elMinSep.value = minSep;

        const vMaxArches = document.getElementById('bbValMaxArches');
        const vMinSep = document.getElementById('bbValMinSeparation');

        if (vMaxArches) vMaxArches.innerText = `${maxArches}`;
        if (vMinSep) vMinSep.innerText = `${minSep} Bars`;
    }
}

export function openDirectorModal() {
    const modal = document.getElementById('bbDirectorModal');
    if (modal) modal.style.display = 'flex';
}

export function closeDirectorModal() {
    const modal = document.getElementById('bbDirectorModal');
    if (modal) modal.style.display = 'none';
}

export function renderDirectorLoading(text = 'Querying Ornith 35B on LM Studio...') {
    const loadingView = document.getElementById('bbDirectorLoadingView');
    const briefView = document.getElementById('bbDirectorBriefView');
    const loadingText = document.getElementById('bbDirectorLoadingText');
    const genBtn = document.getElementById('bbDirectorGenerateBtn');
    const acceptBtn = document.getElementById('bbDirectorAcceptBtn');

    if (loadingView) loadingView.style.display = 'flex';
    if (briefView) briefView.style.display = 'none';
    if (loadingText) loadingText.innerText = text;
    if (genBtn) genBtn.disabled = true;
    if (acceptBtn) acceptBtn.disabled = true;
}

export function renderDirectorBrief(briefData, trackTitle = 'Current Track', trackMeta = '') {
    const loadingView = document.getElementById('bbDirectorLoadingView');
    const briefView = document.getElementById('bbDirectorBriefView');
    const titleEl = document.getElementById('bbDirectorSongTitle');
    const metaEl = document.getElementById('bbDirectorSongMeta');
    const climaxList = document.getElementById('bbDirectorClimaxList');
    const genBtn = document.getElementById('bbDirectorGenerateBtn');
    const acceptBtn = document.getElementById('bbDirectorAcceptBtn');

    if (loadingView) loadingView.style.display = 'none';
    if (briefView) briefView.style.display = 'flex';
    if (titleEl) titleEl.innerText = trackTitle;
    if (metaEl) metaEl.innerText = trackMeta;
    if (genBtn) genBtn.disabled = false;
    if (acceptBtn) acceptBtn.disabled = false;

    if (climaxList && briefData) {
        const climaxes = briefData.climax_candidates || [];
        let html = '';
        if (climaxes.length === 0) {
            html = '<span style="font-size: 11px; color: #888;">No distinct climax candidates identified.</span>';
        } else {
            climaxes.forEach((c) => {
                const mins = Math.floor((c.start_sec || 0) / 60);
                const secs = ((c.start_sec || 0) % 60).toFixed(0).padStart(2, '0');
                const timeStr = `${mins}:${secs} (${c.start_sec}s - ${c.end_sec}s)`;
                const isMax = (c.energy >= 9.5);
                html += `
                    <div style="background: ${isMax ? '#451a03' : '#1e1b4b'}; border: 1px solid ${isMax ? '#f97316' : '#6366f1'}; border-radius: 4px; padding: 4px 8px; display: flex; justify-content: space-between; align-items: center;">
                        <div style="display: flex; align-items: center; gap: 6px;">
                            <span style="font-size: 12px;">${isMax ? '🔥' : '✨'}</span>
                            <div>
                                <strong style="font-size: 11px; color: #fff;">${c.name || 'Climax Candidate'}</strong>
                                <span style="font-size: 9.5px; color: ${isMax ? '#fdba74' : '#a5b4fc'}; margin-left: 4px;">⏱️ ${timeStr} • ${c.description || c.type || ''}</span>
                            </div>
                        </div>
                        <span style="font-size: 10px; font-weight: 800; color: ${isMax ? '#ffaa00' : '#38bdf8'}; font-family: monospace;">E: ${c.energy || '--'}/10</span>
                    </div>
                `;
            });
        }
        climaxList.innerHTML = html;
    }
}
