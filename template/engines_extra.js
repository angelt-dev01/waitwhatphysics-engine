/* WaitWhatPhysics v2.1 — Parameterized 3D Cosmic Paradox Engines
 * Shares cosmic parallax, 2.5D/3D perspective camera, hit-stops, motion blur,
 * borderless floating editorial callouts, and Bahnschrift SemiCondensed HUD
 * with template/index.html (zero pill boxes, zero 4-sided card borders).
 */
(() => {
  'use strict';

  function getShared() {
    if (!window.WWP_SHARED) throw new Error('WWP_SHARED missing');
    return window.WWP_SHARED;
  }

  function evalHitStop(spec, t) {
    let shakeMag = 0, flash = 0, chroma = 0, physT = t;
    for (const h of (spec.hit_stops || [])) {
      const dt = t - h.t;
      if (dt >= 0 && dt < h.dur) {
        physT = h.t;
        const p = dt / h.dur;
        shakeMag = Math.max(shakeMag, (h.shake || 14) * (1 - p * 0.45));
        flash = Math.max(flash, (h.flash || 0.16) * (1 - p));
        chroma = Math.max(chroma, (h.chroma || 8) * (1 - p * 0.35));
      } else if (dt >= h.dur && dt < h.dur + 0.30) {
        const d = (dt - h.dur) / 0.30;
        shakeMag = Math.max(shakeMag, (h.shake || 14) * 0.32 * (1 - d));
        chroma = Math.max(chroma, (h.chroma || 8) * 0.25 * (1 - d));
      }
    }
    return { physT, shakeMag, flash, chroma };
  }

  function evalGenericCamera(spec, t, amp = 1.0) {
    const dur = spec.meta.duration_s;
    const ev = spec.events || {};
    const S = getShared();
    const snip = ev.main_snip ?? 14.8;
    const proof = ev.proof_start ?? 21.5;
    const close = ev.close_start ?? 26.8;

    let x = Math.sin(t * 0.55) * 14 * amp;
    let y = Math.cos(t * 0.42) * 10 * amp;
    let z = 0;
    let tiltX = 0.05 + Math.sin(t * 0.35) * 0.03 * amp;
    let tiltY = Math.cos(t * 0.28) * 0.055 * amp;
    let roll = Math.sin(t * 0.4) * 0.012 * amp;

    // Act 1 hook punch-in
    if (t < 3.2) {
      const p = S.easeInOutCubic(S.invLerp(0.0, 1.8, t));
      const back = S.easeOutCubic(S.invLerp(1.85, 3.0, t));
      z = S.lerp(-40, 145, p) - back * 120;
      tiltY = S.lerp(-0.14, 0.07, p) * amp;
      tiltX = S.lerp(0.11, -0.02, p) * amp;
      roll = S.lerp(-0.025, 0.018, p) * amp;
    } else if (t < snip - 0.1) {
      const p = S.easeInOutCubic(S.invLerp(8.0, snip - 0.4, t));
      z = S.lerp(-18, 86, p);
      tiltY = Math.sin(t * 0.45) * 0.09 * amp;
      tiltX = 0.04 + Math.cos(t * 0.38) * 0.035 * amp;
      y = S.lerp(-20, 26, p);
    } else if (t < proof) {
      const p = S.easeOutCubic(S.invLerp(snip, snip + 0.65, t));
      const settle = S.easeInOutCubic(S.invLerp(snip + 1.2, proof - 0.4, t));
      z = S.lerp(130, 10, p) + settle * 18;
      tiltY = S.lerp(0.11, -0.05, p) * amp;
      roll = S.lerp(0.026, -0.008, p) * amp;
    } else if (t < close) {
      const p = S.easeOutCubic(S.invLerp(proof, proof + 0.8, t));
      z = S.lerp(18, -10, p);
      tiltY = S.lerp(-0.04, 0.02, p) * amp;
      tiltX = 0.03 * amp;
    } else {
      const p = S.easeOutCubic(S.invLerp(close, dur, t));
      z = S.lerp(-10, -45, p);
      tiltY = Math.sin(t * 0.25) * 0.03 * amp;
      tiltX = 0.025 * amp;
    }
    return { x: 493 + x, y: 910 + y, z, tiltX, tiltY, roll, dof: Math.max(0, (z - 40) / 140) };
  }

  function beginFrame(spec, t, focusDim, amp = 1.0) {
    const S = getShared();
    const hs = evalHitStop(spec, t);
    const cam = evalGenericCamera(spec, t, amp);
    const shakeX = hs.shakeMag > 0.2 ? Math.sin(t * 173.3) * hs.shakeMag : 0;
    const shakeY = hs.shakeMag > 0.2 ? Math.cos(t * 139.7) * hs.shakeMag : 0;

    S.drawCosmicBackground(t, cam, focusDim);
    const wc = S.wctx;
    wc.clearRect(0, 0, S.W, S.H);
    const proj = S.makeProjector(cam, shakeX, shakeY);
    return { S, hs, cam, wc, proj, shakeX, shakeY };
  }

  function finishFrame(S, spec, t, hs, focusDim, renderHudFn) {
    const ctx = S.ctx;
    ctx.drawImage(S.worldCanvas, 0, 0);

    if (hs.chroma > 0.8) {
      S.fctx.clearRect(0, 0, S.W, S.H);
      S.fctx.drawImage(S.worldCanvas, 0, 0);
      ctx.save();
      ctx.globalCompositeOperation = 'screen';
      ctx.globalAlpha = S.clamp(hs.chroma / 32, 0.08, 0.28);
      ctx.drawImage(S.fxCanvas, hs.chroma, 0);
      ctx.drawImage(S.fxCanvas, -hs.chroma, 0);
      ctx.restore();
    }

    // Soft top readability gradient scrim (edge-less)
    const topScrim = ctx.createLinearGradient(0, 140, 0, 415);
    topScrim.addColorStop(0, 'rgba(6, 9, 18, 0.84)');
    topScrim.addColorStop(0.60, 'rgba(6, 9, 18, 0.50)');
    topScrim.addColorStop(1, 'rgba(6, 9, 18, 0.0)');
    ctx.fillStyle = topScrim;
    ctx.fillRect(0, 0, S.W, 415);

    // Subtle top progress hairline inside safe zone
    const sz = spec.safe_zone, px = sz.x_min + 14, pw = sz.x_max - sz.x_min - 28, py = sz.y_min + 12;
    const frac = S.clamp(t / spec.meta.duration_s, 0, 1);
    ctx.save();
    S.roundRectOn(ctx, px, py, pw, 3, 1.5);
    ctx.fillStyle = 'rgba(166, 184, 206, 0.22)';
    ctx.fill();
    if (frac > 0.002) {
      S.roundRectOn(ctx, px, py, Math.max(6, pw * frac), 3, 1.5);
      const pg = ctx.createLinearGradient(px, py, px + pw, py);
      pg.addColorStop(0, spec.palette.cyan);
      pg.addColorStop(0.55, spec.palette.yellow);
      pg.addColorStop(1, spec.palette.coral);
      ctx.fillStyle = pg;
      ctx.fill();
    }
    ctx.restore();

    renderHudFn();

    if (hs.flash > 0.008) {
      ctx.save();
      ctx.globalAlpha = hs.flash;
      ctx.fillStyle = '#FFF5D1';
      ctx.fillRect(0, 0, S.W, S.H);
      ctx.restore();
    }

    const vig = ctx.createRadialGradient(540, 960, 480, 540, 960, 1180);
    vig.addColorStop(0, 'rgba(0,0,0,0)');
    vig.addColorStop(1, `rgba(2,4,10,${(0.46 + focusDim * 0.14).toFixed(3)})`);
    ctx.fillStyle = vig;
    ctx.fillRect(0, 0, S.W, S.H);
  }

  function drawClosingQuestion(S, spec, t) {
    const C = spec.copy, P = spec.palette, ev = spec.events;
    const ucx = spec.rig_layout?.ui_center_x ?? 493;
    const qa = S.easeOutCubic(S.invLerp(ev.close_start, ev.close_start + 0.55, t));
    S.drawFeatherScrim(ucx, 860, 480, 320, 0.72 * qa);
    S.drawFadingRule(ucx, 690, 180, P.cyan, P.yellow, qa * 0.88);
    S.drawEditorialText('close_l1', C.close_line1, ucx, 758, 42, 760, P.chalk, {
      weight: '600', alpha: qa, tracking: 0.4,
    });
    const qWords = (C.close_line2a || '').split(' ');
    const accentKey = (C.close_accent_word || '').toLowerCase();
    const acc = accentKey ? { [accentKey]: { color: P.yellow, glow: 'rgba(255,212,71,0.68)' } } : {};
    S.drawWordHighlightLine('close_l2a', qWords, ucx, 844, 54, 790, t, ev.close_start + 0.35, 0.14, {
      weight: '700', activeColor: P.chalk, idleColor: P.chalk_soft, alpha: qa, accentWords: acc,
    });
    S.drawEditorialText('close_l2b', C.close_line2b, ucx, 926, 56, 770, P.yellow, {
      weight: '700', alpha: qa, tracking: 0.3, glowColor: 'rgba(255,212,71,0.48)', glowBlur: 26,
    });
    S.drawFadingRule(ucx, 998, 180, P.yellow, P.cyan, qa * 0.82);
    if (t >= (ev.close_question ?? ev.close_start + 0.4)) {
      const pa = S.easeOutCubic(S.invLerp(ev.close_question ?? ev.close_start + 0.4, (ev.close_question ?? ev.close_start + 0.4) + 0.4, t));
      S.drawEditorialText('close_prompt', C.close_prompt, ucx, 1058, 24, 520, P.cyan, {
        weight: '600', alpha: pa, tracking: 2.2, glowColor: 'rgba(56,232,255,0.35)', glowBlur: 16,
      });
    }
    S.drawEditorialText('close_handle', C.handle_tag, ucx, 1480, 28, 500, P.slate, {
      weight: '600', alpha: qa * 0.96, tracking: 1.4,
    });
  }

  function drawActHeaderAndFooter(S, spec, t, act, eyebrow, line2, accentColor, footerText, accentWords = {}) {
    const ucx = spec.rig_layout?.ui_center_x ?? 493;
    const P = spec.palette;
    const startT = act?.start ?? 0;
    const ha = S.easeOutCubic(S.invLerp(startT, startT + 0.28, t));
    S.drawEditorialText('hdr_l1', eyebrow, ucx, 222, 23, 790, accentColor, {
      weight: '600', alpha: ha, tracking: 3.6,
    });
    S.drawWordHighlightLine('hdr_l2', String(line2).split(' '), ucx, 282, 48, 810, t, startT + 0.08, 0.13, {
      weight: '700', activeColor: P.chalk, idleColor: P.chalk_soft, alpha: ha, accentWords,
    });
    if (footerText) {
      S.drawEditorialFooter('bot_line', footerText, ucx, 1480, P.chalk, accentColor, ha);
    }
  }

  function drawGlowOrb(wc, x, y, r, color, alpha = 1) {
    wc.save();
    wc.globalAlpha = alpha;
    const glow = wc.createRadialGradient(x, y, 0, x, y, r * 3.1);
    glow.addColorStop(0, color);
    glow.addColorStop(0.32, color + '55');
    glow.addColorStop(1, 'rgba(0,0,0,0)');
    wc.fillStyle = glow;
    wc.beginPath();
    wc.arc(x, y, r * 3.1, 0, Math.PI * 2);
    wc.fill();
    const core = wc.createRadialGradient(x - r * 0.32, y - r * 0.32, r * 0.1, x, y, r);
    core.addColorStop(0, '#FFFFFF');
    core.addColorStop(0.45, color);
    core.addColorStop(1, '#101828');
    wc.fillStyle = core;
    wc.beginPath();
    wc.arc(x, y, r, 0, Math.PI * 2);
    wc.fill();
    wc.restore();
  }

  function drawGridFloor(wc, proj, yWorld, zMin, zMax, xMin, xMax, step = 120) {
    wc.save();
    wc.strokeStyle = 'rgba(116,152,192,0.12)';
    wc.lineWidth = 1.2;
    for (let x = xMin; x <= xMax; x += step) {
      const a = proj(x, yWorld, zMin), b = proj(x, yWorld, zMax);
      wc.beginPath(); wc.moveTo(a.x, a.y); wc.lineTo(b.x, b.y); wc.stroke();
    }
    for (let z = zMin; z <= zMax; z += step) {
      const a = proj(xMin, yWorld, z), b = proj(xMax, yWorld, z);
      wc.beginPath(); wc.moveTo(a.x, a.y); wc.lineTo(b.x, b.y); wc.stroke();
    }
    wc.restore();
  }

  // =========================================================================
  // ENGINE 2: BRACHISTOCHRONE (Cycloid beats Straight Line — 0.993s vs 1.178s)
  // =========================================================================
  function renderBrachistochrone3D(t) {
    const S = getShared(), spec = S.spec, ev = spec.events, P = spec.palette, C = spec.copy;
    const isClose = t >= ev.close_start;
    const closeFade = isClose ? S.easeOutCubic(S.invLerp(ev.close_start, ev.close_start + 0.5, t)) : 0;
    const { hs, wc, proj } = beginFrame(spec, t, closeFade, 1.0);
    const pt = hs.physT;

    const R = spec.physics?.radius_m ?? 1.0;
    const g = spec.physics?.gravity_m_s2 ?? 10.0;
    const tCyc = Math.PI * Math.sqrt(R / g);
    const Lline = Math.sqrt(Math.PI * Math.PI + 4) * R;
    const tLine = Lline / Math.sqrt(g * R);
    const x0 = 190, y0 = 610, sx = 200, sy = 240;

    // Race clock progresses in hook (0.4..2.0) and main race (14.8..18.5 slowed 2.2x)
    let raceU = 0;
    if (pt < 3.2) raceU = S.clamp((pt - 0.5) / 1.4, 0, 1) * tLine;
    else if (pt >= 8.2 && pt < 14.66) raceU = 0;
    else if (pt >= 14.8 && pt < 21.5) raceU = S.clamp((pt - 14.8) / 2.6, 0, 1) * tLine;
    else if (pt >= 21.5) raceU = tLine;

    const rigA = S.lerp(1, 0.25, closeFade);
    drawGridFloor(wc, proj, y0 + 2 * R * sy + 90, -240, 240, 140, 860, 120);

    // Draw 3 tracks: Straight (coral), Cycloid (cyan), Steep drop curve (slate)
    const steps = 64;
    const drawCurve = (fn, col, lw, glow) => {
      wc.save();
      wc.globalAlpha = rigA;
      if (glow > 0) { wc.shadowColor = col; wc.shadowBlur = glow; }
      wc.strokeStyle = col; wc.lineWidth = lw; wc.lineCap = 'round';
      wc.beginPath();
      for (let i = 0; i <= steps; i++) {
        const u = i / steps;
        const q = fn(u);
        const p = proj(x0 + q.x * sx, y0 + q.y * sy, q.z || 0);
        if (i === 0) wc.moveTo(p.x, p.y); else wc.lineTo(p.x, p.y);
      }
      wc.stroke();
      wc.restore();
    };
    const cycAt = (u) => { const phi = u * Math.PI; return { x: R * (phi - Math.sin(phi)), y: R * (1 - Math.cos(phi)), z: 12 }; };
    const lineAt = (u) => ({ x: Math.PI * R * u, y: 2 * R * u, z: -12 });
    const deepAt = (u) => ({ x: Math.PI * R * u, y: 2 * R * Math.sin(u * Math.PI * 0.5) * 1.18 + 0.14 * Math.sin(u * Math.PI) * 2.0, z: -30 });

    drawCurve(deepAt, 'rgba(166,184,206,0.34)', 3, 0);
    drawCurve(lineAt, P.coral, 5, 14);
    drawCurve(cycAt, P.cyan, 6.5, 22);

    // Anchor end posts
    const pStart = proj(x0, y0, 0), pEnd = proj(x0 + Math.PI * R * sx, y0 + 2 * R * sy, 0);
    drawGlowOrb(wc, pStart.x, pStart.y, 7, P.chalk, rigA);
    drawGlowOrb(wc, pEnd.x, pEnd.y, 8, P.yellow, rigA);

    // Exact beads
    const phiBead = Math.PI * S.clamp(raceU / tCyc, 0, 1);
    const cycPt = proj(x0 + R * (phiBead - Math.sin(phiBead)) * sx, y0 + R * (1 - Math.cos(phiBead)) * sy, 12);
    const uLine = S.clamp((raceU / tLine) * (raceU / tLine), 0, 1);
    const linePt = proj(x0 + Math.PI * R * uLine * sx, y0 + 2 * R * uLine * sy, -12);
    const uDeep = S.clamp((raceU / (tCyc * 1.09)), 0, 1);
    const dp = deepAt(S.easeInOutCubic(uDeep));
    const deepPt = proj(x0 + dp.x * sx, y0 + dp.y * sy, -30);

    drawGlowOrb(wc, deepPt.x, deepPt.y, 10, P.slate, rigA * 0.72);
    drawGlowOrb(wc, linePt.x, linePt.y, 15, P.coral, rigA);
    drawGlowOrb(wc, cycPt.x, cycPt.y, 17, P.cyan, rigA);

    finishFrame(S, spec, t, hs, closeFade, () => {
      if (isClose) { drawClosingQuestion(S, spec, t); return; }
      if (t < 3.2) {
        drawActHeaderAndFooter(S, spec, t, spec.acts[0], C.hook_eyebrow, C.hook_line2, P.yellow, '', { loses: { color: P.yellow } });
      } else if (t < 8.2) {
        drawActHeaderAndFooter(S, spec, t, spec.acts[1], C.setup_eyebrow, C.setup_line2, P.cyan, C.setup_bottom);
        S.drawEditorialCallout('lbl_line', 'Straight  3.72 m', linePt.x + 14, linePt.y - 10, 720, 660, { align: 'left', color: P.coral, accent: P.coral, fontSize: 22 });
        S.drawEditorialCallout('lbl_cyc', 'Cycloid  4.00 m', cycPt.x + 14, cycPt.y + 10, 290, 1060, { align: 'right', color: P.cyan, accent: P.cyan, fontSize: 22 });
      } else if (t < ev.main_snip) {
        drawActHeaderAndFooter(S, spec, t, spec.acts[2], C.xray_eyebrow, C.xray_line2, P.cyan, C.xray_bottom);
        S.drawEditorialCallout('lbl_steep', 'Steeper drop = instant speed', x0 + 95, y0 + 240, 108, 1055, { align: 'left', color: P.yellow, accent: P.yellow, fontSize: 22 });
      } else if (t < ev.proof_start) {
        drawActHeaderAndFooter(S, spec, t, spec.acts[3], C.cut_eyebrow, C.cut_line2, P.yellow, C.cut_bottom);
        S.drawEditorialCallout('lbl_c_t', `Cycloid  ${tCyc.toFixed(2)}s`, pEnd.x - 10, pEnd.y - 12, 710, 770, { align: 'left', color: P.cyan, accent: P.cyan, fontSize: 26, weight: '700' });
        S.drawEditorialCallout('lbl_l_t', `Straight  ${tLine.toFixed(2)}s`, linePt.x, linePt.y, 710, 930, { align: 'left', color: P.coral, accent: P.coral, fontSize: 24 });
      } else {
        drawActHeaderAndFooter(S, spec, t, spec.acts[4], C.proof_eyebrow, C.proof_line2, P.yellow, C.proof_bottom);
        S.drawEditorialText('win_stat', '16% FASTER', 493, 980, 68, 460, P.yellow, { weight: '700', glowColor: 'rgba(255,212,71,0.58)', glowBlur: 28 });
        S.drawFadingRule(493, 1022, 130, P.yellow, P.cyan, 0.85);
        S.drawEditorialText('win_sub', `${tCyc.toFixed(2)}s  vs  ${tLine.toFixed(2)}s  ·  even on a longer track`, 493, 1052, 23, 620, P.chalk, { weight: '600' });
      }
    });
  }

  // =========================================================================
  // ENGINE 3: FALLING SLINKY (Bottom hangs motionless until compression hits)
  // =========================================================================
  function renderFallingSlinky3D(t) {
    const S = getShared(), spec = S.spec, ev = spec.events, P = spec.palette, C = spec.copy;
    const isClose = t >= ev.close_start;
    const closeFade = isClose ? S.easeOutCubic(S.invLerp(ev.close_start, ev.close_start + 0.5, t)) : 0;
    const { hs, wc, proj } = beginFrame(spec, t, closeFade, 1.0);
    const pt = hs.physT;

    const L0 = spec.physics?.length_m ?? 2.2;
    const tCol = spec.physics?.collapse_s ?? 0.34;
    const yCeil = 470, pxM = 285, cx = 493;

    let dropAge = 0;
    if (pt < 3.2) dropAge = Math.max(0, pt - 1.35) * 0.48;
    else if (pt >= ev.main_snip && pt < ev.proof_start) dropAge = (pt - ev.main_snip) * 0.22;
    else if (pt >= ev.proof_start) dropAge = tCol + 0.16;

    const fTop = dropAge <= tCol ? (dropAge / tCol) : 1.0;
    const after = Math.max(0, dropAge - tCol);
    const yBotM = L0 + 0.5 * 9.8 * after * after * 0.85;
    const yTopM = dropAge <= tCol ? (L0 - 0.18) * (fTop * fTop * 0.65 + fTop * 0.35) : (yBotM - 0.18);
    const rigA = S.lerp(1, 0.24, closeFade);

    drawGridFloor(wc, proj, yCeil + (L0 + 0.6) * pxM, -240, 240, 180, 820, 110);

    // Reference bottom baseline
    const bl1 = proj(cx - 210, yCeil + L0 * pxM, 0), bl2 = proj(cx + 210, yCeil + L0 * pxM, 0);
    wc.save(); wc.globalAlpha = rigA * 0.85; wc.setLineDash([10, 8]);
    wc.strokeStyle = P.yellow; wc.lineWidth = 2.4;
    wc.beginPath(); wc.moveTo(bl1.x, bl1.y); wc.lineTo(bl2.x, bl2.y); wc.stroke();
    wc.restore();

    // Hand release bar above top
    const topP = proj(cx, yCeil + yTopM * pxM, 0);
    if (dropAge < 0.04) {
      const h1 = proj(cx - 70, yCeil - 10, 0), h2 = proj(cx + 70, yCeil - 10, 0);
      wc.save(); wc.globalAlpha = rigA; wc.strokeStyle = P.chalk; wc.lineWidth = 5;
      wc.beginPath(); wc.moveTo(h1.x, h1.y); wc.lineTo(h2.x, h2.y); wc.stroke(); wc.restore();
    }

    // Draw 3D helical slinky coils (compressed above wave front, unchanged below!)
    const coils = 22;
    wc.save(); wc.globalAlpha = rigA; wc.lineWidth = 4.2; wc.shadowColor = P.cyan; wc.shadowBlur = 16;
    wc.beginPath();
    for (let i = 0; i <= coils * 10; i++) {
      const u = i / (coils * 10);
      const yM = S.lerp(yTopM, yBotM, u);
      const ang = u * coils * Math.PI * 2;
      const rx = 56, rz = 26;
      const p = proj(cx + Math.cos(ang) * rx, yCeil + yM * pxM, Math.sin(ang) * rz);
      if (i === 0) wc.moveTo(p.x, p.y); else wc.lineTo(p.x, p.y);
    }
    wc.strokeStyle = dropAge >= tCol ? P.coral : P.cyan;
    wc.stroke();
    wc.restore();

    const botP = proj(cx, yCeil + yBotM * pxM, 0);
    drawGlowOrb(wc, topP.x, topP.y, 9, P.yellow, rigA);
    drawGlowOrb(wc, botP.x, botP.y, 11, dropAge >= tCol ? P.coral : P.yellow, rigA);

    finishFrame(S, spec, t, hs, closeFade, () => {
      if (isClose) { drawClosingQuestion(S, spec, t); return; }
      if (t < 3.2) {
        drawActHeaderAndFooter(S, spec, t, spec.acts[0], C.hook_eyebrow, C.hook_line2, P.yellow, '', { floats: { color: P.yellow } });
      } else if (t < 8.2) {
        drawActHeaderAndFooter(S, spec, t, spec.acts[1], C.setup_eyebrow, C.setup_line2, P.cyan, C.setup_bottom);
        S.drawEditorialCallout('s_bot', 'Tension = Gravity', botP.x + 18, botP.y, 700, 1085, { align: 'left', color: P.yellow, accent: P.yellow, fontSize: 22 });
      } else if (t < ev.main_snip) {
        drawActHeaderAndFooter(S, spec, t, spec.acts[2], C.xray_eyebrow, C.xray_line2, P.cyan, C.xray_bottom);
        S.drawEditorialCallout('s_top', 'Top accelerates > 2g', topP.x - 18, topP.y + 30, 310, 620, { align: 'right', color: P.coral, accent: P.coral, fontSize: 22 });
        S.drawEditorialCallout('s_net', 'Bottom net force = 0', botP.x + 18, botP.y, 690, 1120, { align: 'left', color: P.cyan, accent: P.cyan, fontSize: 22 });
      } else if (t < ev.proof_start) {
        drawActHeaderAndFooter(S, spec, t, spec.acts[3], C.cut_eyebrow, C.cut_line2, P.yellow, C.cut_bottom);
        const stateTxt = dropAge < tCol ? 'Still frozen!' : 'Now it drops!';
        S.drawEditorialCallout('s_state', stateTxt, botP.x + 18, botP.y, 700, Math.min(1220, Math.max(940, botP.y - 20)), { align: 'left', color: dropAge < tCol ? P.yellow : P.coral, accent: P.yellow, fontSize: 26, weight: '700' });
      } else {
        drawActHeaderAndFooter(S, spec, t, spec.acts[4], C.proof_eyebrow, C.proof_line2, P.yellow, C.proof_bottom);
        S.drawEditorialText('sl_stat', '0.00 m', 493, 740, 72, 420, P.yellow, { weight: '700', glowColor: 'rgba(255,212,71,0.55)', glowBlur: 28 });
        S.drawFadingRule(493, 782, 110, P.yellow, P.cyan, 0.85);
        S.drawEditorialText('sl_sub', `bottom drop until wave arrives (${tCol.toFixed(2)}s)`, 493, 814, 23, 560, P.chalk, { weight: '600' });
      }
    });
  }

  // =========================================================================
  // ENGINE 4: GALILEAN CANNON (Double ball drop -> tiny ball rockets ~7.9x)
  // =========================================================================
  function renderGalileanCannon3D(t) {
    const S = getShared(), spec = S.spec, ev = spec.events, P = spec.palette, C = spec.copy;
    const isClose = t >= ev.close_start;
    const closeFade = isClose ? S.easeOutCubic(S.invLerp(ev.close_start, ev.close_start + 0.5, t)) : 0;
    const { hs, wc, proj } = beginFrame(spec, t, closeFade, 1.0);
    const pt = hs.physT;

    const M = spec.physics?.heavy_kg ?? 1.0, m = spec.physics?.light_kg ?? 0.05;
    const ratio = (3 * M - m) / (M + m);
    const mult = ratio * ratio; // ~7.89x!
    const yFloor = 1320, cx = 493, dropPx = 280;
    let hM = 1.0, hm = 1.0;
    if (pt < 3.2) {
      if (pt < 1.8) { const u = S.clamp((pt - 0.8) / 1.0, 0, 1); hM = 1 - u * u; hm = hM; }
      else { const u = S.clamp((pt - 1.8) / 1.1, 0, 1); hM = 0.28 * Math.sin(u * Math.PI); hm = Math.min(2.7, 0.35 + u * 2.3); }
    } else if (pt >= ev.main_snip && pt < ev.proof_start) {
      const dt = pt - ev.main_snip;
      hM = Math.max(0.0, 0.55 * Math.sin(S.clamp(dt / 1.8, 0, 1) * Math.PI));
      hm = Math.min(2.85, 0.25 + dt * 1.15);
    } else if (pt >= ev.proof_start) {
      hM = 0.0; hm = 2.65;
    }

    const rigA = S.lerp(1, 0.24, closeFade);
    drawGridFloor(wc, proj, yFloor, -240, 240, 160, 840, 120);

    // Drop height ghost line
    const d1 = proj(cx - 210, yFloor - dropPx, 0), d2 = proj(cx + 210, yFloor - dropPx, 0);
    wc.save(); wc.globalAlpha = rigA * 0.78; wc.setLineDash([10, 8]); wc.strokeStyle = P.slate; wc.lineWidth = 2;
    wc.beginPath(); wc.moveTo(d1.x, d1.y); wc.lineTo(d2.x, d2.y); wc.stroke(); wc.restore();

    const pHeavy = proj(cx, yFloor - 54 - hM * dropPx, 0);
    const pLight = proj(cx, yFloor - 128 - hm * dropPx, 0);
    drawGlowOrb(wc, pHeavy.x, pHeavy.y, 48, P.coral, rigA);
    drawGlowOrb(wc, pLight.x, pLight.y, 20, P.cyan, rigA);

    finishFrame(S, spec, t, hs, closeFade, () => {
      if (isClose) { drawClosingQuestion(S, spec, t); return; }
      if (t < 3.2) drawActHeaderAndFooter(S, spec, t, spec.acts[0], C.hook_eyebrow, C.hook_line2, P.yellow, '', { rockets: { color: P.yellow } });
      else if (t < 8.2) {
        drawActHeaderAndFooter(S, spec, t, spec.acts[1], C.setup_eyebrow, C.setup_line2, P.cyan, C.setup_bottom);
        S.drawEditorialCallout('gc_m', `Light  ${m} kg`, pLight.x + 22, pLight.y, 700, 920, { align: 'left', color: P.cyan, accent: P.cyan, fontSize: 22 });
        S.drawEditorialCallout('gc_M', `Heavy  ${M.toFixed(1)} kg`, pHeavy.x - 46, pHeavy.y, 290, 1080, { align: 'right', color: P.coral, accent: P.coral, fontSize: 22 });
      } else if (t < ev.main_snip) {
        drawActHeaderAndFooter(S, spec, t, spec.acts[2], C.xray_eyebrow, C.xray_line2, P.cyan, C.xray_bottom);
        S.drawEditorialCallout('gc_v', `v' = ${ratio.toFixed(2)}× v`, pLight.x + 24, pLight.y, 690, 940, { align: 'left', color: P.yellow, accent: P.yellow, fontSize: 26, weight: '700' });
      } else if (t < ev.proof_start) {
        drawActHeaderAndFooter(S, spec, t, spec.acts[3], C.cut_eyebrow, C.cut_line2, P.yellow, C.cut_bottom);
      } else {
        drawActHeaderAndFooter(S, spec, t, spec.acts[4], C.proof_eyebrow, C.proof_line2, P.yellow, C.proof_bottom);
        S.drawEditorialText('gc_stat', `${mult.toFixed(1)}×`, 493, 760, 86, 420, P.yellow, { weight: '700', glowColor: 'rgba(255,212,71,0.58)', glowBlur: 30 });
        S.drawFadingRule(493, 810, 110, P.yellow, P.cyan, 0.85);
        S.drawEditorialText('gc_sub', 'higher than drop height (limit: 9×)', 493, 844, 24, 560, P.chalk, { weight: '600' });
      }
    });
  }

  // =========================================================================
  // ENGINE 5: COUPLED PENDULUMS (100% energy swaps between identical bobs)
  // =========================================================================
  function renderPendulumResonance3D(t) {
    const S = getShared(), spec = S.spec, ev = spec.events, P = spec.palette, C = spec.copy;
    const isClose = t >= ev.close_start;
    const closeFade = isClose ? S.easeOutCubic(S.invLerp(ev.close_start, ev.close_start + 0.5, t)) : 0;
    const { hs, wc, proj } = beginFrame(spec, t, closeFade, 0.9);
    const pt = hs.physT;

    const w0 = 3.2, wb = 0.22;
    const simT = pt >= ev.main_snip ? (pt - ev.main_snip + 1.2) : pt;
    const th1 = 0.42 * Math.cos(wb * simT) * Math.cos(w0 * simT);
    const th2 = 0.42 * Math.sin(wb * simT) * Math.sin(w0 * simT);
    const e1 = Math.cos(wb * simT) ** 2, e2 = Math.sin(wb * simT) ** 2;
    const rigA = S.lerp(1, 0.25, closeFade);

    const beamY = 530, L = 460, x1 = 350, x2 = 636;
    const sag = 34 + (th1 + th2) * 14;
    const cL = proj(220, beamY, 0), cR = proj(766, beamY, 0);
    const a1 = proj(x1, beamY + sag, 0), a2 = proj(x2, beamY + sag, 0);
    const b1 = proj(x1 + Math.sin(th1) * L, beamY + sag + Math.cos(th1) * L, 0);
    const b2 = proj(x2 + Math.sin(th2) * L, beamY + sag + Math.cos(th2) * L, 0);

    wc.save(); wc.globalAlpha = rigA; wc.strokeStyle = P.chalk; wc.lineWidth = 3;
    wc.beginPath(); wc.moveTo(cL.x, cL.y); wc.lineTo(a1.x, a1.y); wc.lineTo(a2.x, a2.y); wc.lineTo(cR.x, cR.y); wc.stroke();
    wc.strokeStyle = 'rgba(246,247,251,0.65)'; wc.lineWidth = 2.6;
    wc.beginPath(); wc.moveTo(a1.x, a1.y); wc.lineTo(b1.x, b1.y); wc.stroke();
    wc.beginPath(); wc.moveTo(a2.x, a2.y); wc.lineTo(b2.x, b2.y); wc.stroke();
    wc.restore();
    drawGlowOrb(wc, b1.x, b1.y, 26, P.cyan, rigA);
    drawGlowOrb(wc, b2.x, b2.y, 26, P.coral, rigA);

    finishFrame(S, spec, t, hs, closeFade, () => {
      if (isClose) { drawClosingQuestion(S, spec, t); return; }
      const actIdx = t < 3.2 ? 0 : t < 8.2 ? 1 : t < ev.main_snip ? 2 : t < ev.proof_start ? 3 : 4;
      const hd = [
        [C.hook_eyebrow, C.hook_line2, P.yellow, ''],
        [C.setup_eyebrow, C.setup_line2, P.cyan, C.setup_bottom],
        [C.xray_eyebrow, C.xray_line2, P.cyan, C.xray_bottom],
        [C.cut_eyebrow, C.cut_line2, P.yellow, C.cut_bottom],
        [C.proof_eyebrow, C.proof_line2, P.yellow, C.proof_bottom],
      ][actIdx];
      drawActHeaderAndFooter(S, spec, t, spec.acts[actIdx], hd[0], hd[1], hd[2], hd[3]);
      if (actIdx >= 2) {
        S.drawEditorialText('pe_1', `Bob 1  ${Math.round(e1 * 100)}%`, 340, 1210, 26, 220, P.cyan, { weight: '700' });
        S.drawEditorialText('pe_2', `Bob 2  ${Math.round(e2 * 100)}%`, 646, 1210, 26, 220, P.coral, { weight: '700' });
      }
    });
  }

  // =========================================================================
  // ENGINE 6: ORBIT FASTER BY BRAKING (Vis-Viva / Virial Paradox)
  // =========================================================================
  function renderOrbitFaster3D(t) {
    const S = getShared(), spec = S.spec, ev = spec.events, P = spec.palette, C = spec.copy;
    const isClose = t >= ev.close_start;
    const closeFade = isClose ? S.easeOutCubic(S.invLerp(ev.close_start, ev.close_start + 0.5, t)) : 0;
    const { hs, wc, proj } = beginFrame(spec, t, closeFade, 1.0);
    const pt = hs.physT;

    const r1 = spec.physics?.r_high ?? 1.60, r2 = spec.physics?.r_low ?? 1.05;
    const vRatio = Math.sqrt(r1 / r2); // ~1.234 (+23.4%)
    const cx = 493, cy = 890, rx1 = 300, rx2 = 205;
    const rigA = S.lerp(1, 0.25, closeFade);

    // Tilted 3D elliptical orbits
    const drawOrbit = (rx, col, dash) => {
      wc.save(); wc.globalAlpha = rigA; wc.strokeStyle = col; wc.lineWidth = 2.6;
      if (dash) wc.setLineDash([8, 8]);
      wc.beginPath();
      for (let i = 0; i <= 72; i++) {
        const a = (i / 72) * Math.PI * 2;
        const p = proj(cx + Math.cos(a) * rx, cy + Math.sin(a) * rx * 0.48, Math.sin(a) * rx * 0.45);
        if (i === 0) wc.moveTo(p.x, p.y); else wc.lineTo(p.x, p.y);
      }
      wc.stroke(); wc.restore();
    };
    drawOrbit(rx1, 'rgba(166,184,206,0.45)', true);
    drawOrbit(rx2, P.cyan, false);

    // Planet body
    const pCenter = proj(cx, cy, 0);
    drawGlowOrb(wc, pCenter.x, pCenter.y, 76, '#2A6BB0', rigA);

    const angSlow = pt * 0.95;
    const braked = pt >= ev.main_snip;
    const angFast = braked ? (ev.main_snip * 0.95 + (pt - ev.main_snip) * 0.95 * (vRatio ** 1.45)) : angSlow;
    const sGhost = proj(cx + Math.cos(angSlow) * rx1, cy + Math.sin(angSlow) * rx1 * 0.48, Math.sin(angSlow) * rx1 * 0.45);
    const rxCur = braked ? S.lerp(rx1, rx2, S.easeOutCubic(S.invLerp(ev.main_snip, ev.main_snip + 1.4, pt))) : rx1;
    const sHero = proj(cx + Math.cos(angFast) * rxCur, cy + Math.sin(angFast) * rxCur * 0.48, Math.sin(angFast) * rxCur * 0.45);
    if (braked) drawGlowOrb(wc, sGhost.x, sGhost.y, 10, P.slate, rigA * 0.7);
    drawGlowOrb(wc, sHero.x, sHero.y, 15, braked ? P.yellow : P.cyan, rigA);

    finishFrame(S, spec, t, hs, closeFade, () => {
      if (isClose) { drawClosingQuestion(S, spec, t); return; }
      const actIdx = t < 3.2 ? 0 : t < 8.2 ? 1 : t < ev.main_snip ? 2 : t < ev.proof_start ? 3 : 4;
      const hd = [
        [C.hook_eyebrow, C.hook_line2, P.yellow, ''],
        [C.setup_eyebrow, C.setup_line2, P.cyan, C.setup_bottom],
        [C.xray_eyebrow, C.xray_line2, P.cyan, C.xray_bottom],
        [C.cut_eyebrow, C.cut_line2, P.yellow, C.cut_bottom],
        [C.proof_eyebrow, C.proof_line2, P.yellow, C.proof_bottom],
      ][actIdx];
      drawActHeaderAndFooter(S, spec, t, spec.acts[actIdx], hd[0], hd[1], hd[2], hd[3]);
      if (actIdx === 4) {
        S.drawEditorialText('ob_stat', `+${Math.round((vRatio - 1) * 100)}%`, 493, 1188, 72, 360, P.yellow, { weight: '700', glowColor: 'rgba(255,212,71,0.55)', glowBlur: 26 });
        S.drawFadingRule(493, 1236, 115, P.yellow, P.cyan, 0.85);
        S.drawEditorialText('ob_sub', '6.2 km/s  →  7.7 km/s after braking', 493, 1268, 24, 520, P.chalk, { weight: '600' });
      }
    });
  }

  // =========================================================================
  // ENGINE 7: NEVER-FLAT ROPE (T = W / 2 sin θ -> infinity as θ -> 0)
  // =========================================================================
  function renderTautRope3D(t) {
    const S = getShared(), spec = S.spec, ev = spec.events, P = spec.palette, C = spec.copy;
    const isClose = t >= ev.close_start;
    const closeFade = isClose ? S.easeOutCubic(S.invLerp(ev.close_start, ev.close_start + 0.5, t)) : 0;
    const { hs, wc, proj } = beginFrame(spec, t, closeFade, 1.0);
    const pt = hs.physT;

    const W = spec.physics?.weight_n ?? 10.0;
    const pPull = S.clamp((pt < 3.2 ? S.invLerp(0.4, 2.2, pt) : S.invLerp(8.2, 20.5, pt)), 0, 1);
    const deg = S.lerp(32, 0.5, S.easeInOutCubic(pPull));
    const rad = Math.max(0.0087, (deg * Math.PI) / 180);
    const T = W / (2 * Math.sin(rad));
    const sagPx = Math.tan(rad) * 305;
    const rigA = S.lerp(1, 0.24, closeFade);

    const wL = proj(175, 820, 0), wR = proj(811, 820, 0), mid = proj(493, 820 + sagPx, 0);
    const ropeCol = T > 180 ? P.coral : (T > 40 ? P.yellow : P.cyan);

    wc.save(); wc.globalAlpha = rigA;
    wc.strokeStyle = ropeCol; wc.lineWidth = 5; wc.shadowColor = ropeCol; wc.shadowBlur = 18;
    wc.beginPath(); wc.moveTo(wL.x, wL.y); wc.lineTo(mid.x, mid.y); wc.lineTo(wR.x, wR.y); wc.stroke();
    wc.restore();
    // Anchor walls
    drawGlowOrb(wc, wL.x, wL.y, 12, P.chalk, rigA);
    drawGlowOrb(wc, wR.x, wR.y, 12, P.chalk, rigA);
    drawGlowOrb(wc, mid.x, mid.y + 46, 26, P.coral, rigA);
    wc.save(); wc.globalAlpha = rigA; wc.strokeStyle = P.chalk; wc.lineWidth = 2.6;
    wc.beginPath(); wc.moveTo(mid.x, mid.y); wc.lineTo(mid.x, mid.y + 46); wc.stroke(); wc.restore();

    finishFrame(S, spec, t, hs, closeFade, () => {
      if (isClose) { drawClosingQuestion(S, spec, t); return; }
      const actIdx = t < 3.2 ? 0 : t < 8.2 ? 1 : t < ev.main_snip ? 2 : t < ev.proof_start ? 3 : 4;
      const hd = [
        [C.hook_eyebrow, C.hook_line2, P.yellow, ''],
        [C.setup_eyebrow, C.setup_line2, P.cyan, C.setup_bottom],
        [C.xray_eyebrow, C.xray_line2, P.cyan, C.xray_bottom],
        [C.cut_eyebrow, C.cut_line2, P.yellow, C.cut_bottom],
        [C.proof_eyebrow, C.proof_line2, P.yellow, C.proof_bottom],
      ][actIdx];
      drawActHeaderAndFooter(S, spec, t, spec.acts[actIdx], hd[0], hd[1], hd[2], hd[3]);
      S.drawEditorialText('tr_t', `${Math.round(T)} N`, 493, 1110, 74, 420, ropeCol, {
        weight: '700', glowColor: 'rgba(255,107,74,0.48)', glowBlur: 24,
      });
      S.drawFadingRule(493, 1152, 110, ropeCol, P.cyan, 0.85);
      S.drawEditorialText('tr_deg', `Sag angle  ${deg.toFixed(1)}°  ·  Weight  ${W.toFixed(0)} N`, 493, 1184, 24, 540, P.chalk, { weight: '600' });
    });
  }

  if (window.SCENE_ENGINES) {
    Object.assign(window.SCENE_ENGINES, {
      brachistochrone_3d: renderBrachistochrone3D,
      falling_slinky_3d: renderFallingSlinky3D,
      galilean_cannon_3d: renderGalileanCannon3D,
      pendulum_resonance_3d: renderPendulumResonance3D,
      orbit_faster_3d: renderOrbitFaster3D,
      taut_rope_3d: renderTautRope3D,
    });
  }
})();
