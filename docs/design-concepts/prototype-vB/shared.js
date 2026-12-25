/* Shared navigation, theme toggle, formatting, and interactive SVG Bode chart helpers */
(function () {
  const THEME_KEY = 'fra-proto-vB-theme';

  function applyTheme(theme) {
    document.documentElement.setAttribute('data-theme', theme);
    try { localStorage.setItem(THEME_KEY, theme); } catch (_) {}
    document.querySelectorAll('[data-theme-icon]').forEach((el) => {
      el.innerHTML = theme === 'dark'
        ? '<circle cx="12" cy="12" r="4" stroke="currentColor" stroke-width="1.6" fill="none"/><path d="M12 2v2M12 20v2M4.93 4.93l1.41 1.41M17.66 17.66l1.41 1.41M2 12h2M20 12h2M4.93 19.07l1.41-1.41M17.66 6.34l1.41-1.41" stroke="currentColor" stroke-width="1.6" stroke-linecap="round"/>'
        : '<path d="M21 12.79A9 9 0 1 1 11.21 3 7 7 0 0 0 21 12.79z" stroke="currentColor" stroke-width="1.6" stroke-linejoin="round" fill="none"/>';
    });
    if (typeof window.onFraThemeChange === 'function') {
      window.onFraThemeChange(theme);
    }
  }

  function initTheme() {
    let saved = 'light';
    try { saved = localStorage.getItem(THEME_KEY) || 'light'; } catch (_) {}
    applyTheme(saved);
  }

  function toggleTheme() {
    const cur = document.documentElement.getAttribute('data-theme') || 'light';
    applyTheme(cur === 'dark' ? 'light' : 'dark');
  }

  function renderTopbar(activePage) {
    const items = [
      { id: 'workbench', label: 'Workbench', href: 'workbench.html' },
      { id: 'runs', label: 'Diagnostic Runs', href: 'runs.html' },
      { id: 'standards', label: 'Standards', href: 'standards.html' },
    ];
    return `
      <header class="topbar">
        <div class="topbar-inner">
          <a href="index.html" class="brand" aria-label="FRA Intelligence Home">
            <svg width="20" height="20" viewBox="0 0 24 24" fill="none" aria-hidden="true">
              <path d="M2 13h4l2.5-7 3.5 12 3-9 2 4h5" stroke="var(--accent)" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"/>
            </svg>
            <span>FRA Intelligence</span>
            <span class="brand-version">v2.0</span>
          </a>
          <nav class="topnav" aria-label="Primary">
            ${items.map(it => `<a href="${it.href}" class="${activePage === it.id ? 'active' : ''}">${it.label}</a>`).join('')}
          </nav>
          <div class="topbar-right">
            <button type="button" class="icon-btn" id="themeToggleBtn" aria-label="Toggle light/dark theme" title="Toggle theme">
              <svg width="17" height="17" viewBox="0 0 24 24" data-theme-icon></svg>
            </button>
            <button type="button" class="icon-btn mobile-menu-btn" id="mobileMenuBtn" aria-label="Toggle navigation menu" aria-expanded="false" aria-controls="mobileNav">
              <svg width="18" height="18" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round">
                <line x1="4" y1="7" x2="20" y2="7"/><line x1="4" y1="12" x2="20" y2="12"/><line x1="4" y1="17" x2="20" y2="17"/>
              </svg>
            </button>
          </div>
        </div>
      </header>
      <nav class="mobile-nav" id="mobileNav" aria-label="Mobile navigation">
        <a href="index.html" class="${activePage === '' ? 'active' : ''}">Overview</a>
        ${items.map(it => `<a href="${it.href}" class="${activePage === it.id ? 'active' : ''}">${it.label}</a>`).join('')}
      </nav>
    `;
  }

  function statusClass(status) {
    const s = (status || '').toLowerCase();
    if (s === 'healthy') return 'healthy';
    if (s === 'warning') return 'warning';
    if (s === 'danger') return 'danger';
    if (s === 'critical') return 'critical';
    return 'insufficient';
  }

  function fmtHz(f) {
    if (f == null || isNaN(f)) return '—';
    if (f >= 1e6) return (f / 1e6).toFixed(f % 1e6 === 0 ? 0 : 2) + ' MHz';
    if (f >= 1e3) return (f / 1e3).toFixed(f % 1e3 === 0 ? 0 : 1) + ' kHz';
    return Math.round(f) + ' Hz';
  }

  /* Crisp interactive logarithmic SVG Bode magnitude chart */
  function renderBodeChart(container, opts) {
    const {
      freq = [],
      healthy = [],
      faulty = [],
      range = 'ALL', // 'ALL' | 'LF' | 'MF' | 'HF'
      height = 360,
      compact = false,
      interactive = true,
      showZoneLabels = true,
      showBaseline = true,
      showTest = true,
      showDelta = false,
      testLabel = 'Test',
      animateKeys = null, // null = animate all visible; [] = none; ['delta'] = only delta
      onHover = null,
    } = opts;

    const bounds = {
      ALL: [Math.max(10, Math.min(...freq.filter(Boolean)) || 20), Math.max(1e6, ...freq.filter(Boolean))],
      LF: [15, 2000],
      MF: [2000, 100000],
      HF: [100000, Math.max(1e6, ...freq.filter(Boolean))],
    };
    let [fMin, fMax] = bounds[range] || bounds.ALL;
    if (range === 'ALL') { fMin = 20; fMax = 1000000; }

    const pts = [];
    for (let i = 0; i < freq.length; i++) {
      const f = freq[i];
      if (f == null || f <= 0) continue;
      if (f >= fMin * 0.9 && f <= fMax * 1.05) {
        const h = healthy[i];
        const t = faulty[i];
        const d = (h != null && t != null && isFinite(h) && isFinite(t)) ? Math.abs(t - h) : null;
        pts.push({ f, h, t, d });
      }
    }
    const allY = pts.flatMap(p => [
      showBaseline ? p.h : null,
      showTest ? p.t : null,
      showDelta ? p.d : null,
    ]).filter(v => v != null && isFinite(v));
    let yMin = allY.length ? Math.floor((Math.min(...allY) - 6) / 10) * 10 : -100;
    let yMax = allY.length ? Math.ceil((Math.max(...allY) + 6) / 10) * 10 : -10;
    if (yMax - yMin < 20) { yMin -= 10; yMax += 10; }

    const W = compact ? 520 : 1200;
    const H = height;
    const pad = compact
      ? { top: 28, right: 16, bottom: 28, left: 38 }
      : { top: 34, right: 24, bottom: 36, left: 52 };
    const pw = W - pad.left - pad.right;
    const ph = H - pad.top - pad.bottom;

    const logMin = Math.log10(fMin);
    const logMax = Math.log10(fMax);
    const xOf = (f) => pad.left + ((Math.log10(f) - logMin) / (logMax - logMin)) * pw;
    const yOf = (y) => pad.top + ((yMax - y) / (yMax - yMin)) * ph;

    // Decade & sub-decade ticks
    const tickCandidates = [20, 50, 100, 200, 500, 1000, 2000, 5000, 10000, 20000, 50000, 100000, 200000, 500000, 1000000];
    const xTicks = tickCandidates.filter(t => t >= fMin && t <= fMax);
    const yStep = (yMax - yMin) > 60 ? 20 : 10;
    const yTicks = [];
    for (let y = Math.ceil(yMin / yStep) * yStep; y <= yMax; y += yStep) yTicks.push(y);

    function pathFor(key) {
      let d = '';
      let started = false;
      for (const p of pts) {
        const v = p[key];
        if (v == null || !isFinite(v)) { started = false; continue; }
        const x = xOf(p.f).toFixed(1);
        const y = yOf(v).toFixed(1);
        d += (started ? ` L ${x} ${y}` : `M ${x} ${y}`);
        started = true;
      }
      return d;
    }

    // MF zone shading
    let zoneHtml = '';
    if (range === 'ALL') {
      const x2k = xOf(2000);
      const x100k = xOf(100000);
      zoneHtml += `<rect x="${x2k}" y="${pad.top}" width="${x100k - x2k}" height="${ph}" fill="var(--zone-mf)"/>`;
      zoneHtml += `<line x1="${x2k}" y1="${pad.top}" x2="${x2k}" y2="${pad.top + ph}" stroke="var(--grid-major)" stroke-dasharray="4 3" stroke-width="1.2"/>`;
      zoneHtml += `<line x1="${x100k}" y1="${pad.top}" x2="${x100k}" y2="${pad.top + ph}" stroke="var(--grid-major)" stroke-dasharray="4 3" stroke-width="1.2"/>`;
      if (showZoneLabels) {
        const yBand = pad.top - 12;
        zoneHtml += `
          <text x="${(pad.left + x2k) / 2}" y="${yBand}" text-anchor="middle" font-family="var(--font-mono)" font-size="${compact ? '9.5' : '10'}" fill="var(--ink-muted)">${compact ? 'LF &lt;2k' : 'LF &lt; 2 kHz'}</text>
          <text x="${(x2k + x100k) / 2}" y="${yBand}" text-anchor="middle" font-family="var(--font-mono)" font-size="${compact ? '9.5' : '10'}" fill="var(--ink-muted)">${compact ? 'MF 2–100k' : 'MF 2–100 kHz'}</text>
          <text x="${(x100k + pad.left + pw) / 2}" y="${yBand}" text-anchor="middle" font-family="var(--font-mono)" font-size="${compact ? '9.5' : '10'}" fill="var(--ink-muted)">${compact ? 'HF &gt;100k' : 'HF &gt; 100 kHz'}</text>
          ${compact ? '' : `
            <text x="${x2k}" y="${yBand}" text-anchor="middle" font-family="var(--font-mono)" font-size="10" font-weight="600" fill="var(--ink-secondary)">2 kHz</text>
            <text x="${x100k}" y="${yBand}" text-anchor="middle" font-family="var(--font-mono)" font-size="10" font-weight="600" fill="var(--ink-secondary)">100 kHz</text>
          `}
        `;
      }
    }

    const gridHtml = [
      ...yTicks.map(y => `
        <line x1="${pad.left}" y1="${yOf(y)}" x2="${pad.left + pw}" y2="${yOf(y)}" stroke="var(--grid-line)" stroke-width="1"/>
        <text x="${pad.left - 9}" y="${yOf(y) + 3.5}" text-anchor="end" font-family="var(--font-mono)" font-size="10.5" fill="var(--ink-muted)">${y}${compact ? '' : ' dB'}</text>
      `),
      ...xTicks.filter((_, idx) => compact ? idx % 2 === 0 : true).map(t => `
        <line x1="${xOf(t)}" y1="${pad.top}" x2="${xOf(t)}" y2="${pad.top + ph}" stroke="var(--grid-line)" stroke-width="1"/>
        <text x="${xOf(t)}" y="${pad.top + ph + 18}" text-anchor="middle" font-family="var(--font-mono)" font-size="10.5" fill="var(--ink-muted)">${fmtHz(t)}</text>
      `),
    ].join('');

    const uid = 'bode-' + Math.random().toString(36).slice(2, 8);
    const animSet = animateKeys === null
      ? new Set(['baseline', 'test', 'delta'])
      : new Set(animateKeys);
    const clipW = (key) => (animSet.has(key) ? 0 : pw);

    container.innerHTML = `
      <div class="bode-wrap" id="${uid}">
        <div class="bode-scroll" id="${uid}-scroll">
          <svg viewBox="0 0 ${W} ${H}" class="${compact ? 'bode-svg-compact' : 'bode-svg-full'}" role="img" aria-label="Bode magnitude frequency response plot">
            <defs>
              <clipPath id="${uid}-clip-h">
                <rect id="${uid}-rect-h" x="${pad.left}" y="${pad.top}" width="${clipW('baseline')}" height="${ph}"/>
              </clipPath>
              <clipPath id="${uid}-clip-t">
                <rect id="${uid}-rect-t" x="${pad.left}" y="${pad.top}" width="${clipW('test')}" height="${ph}"/>
              </clipPath>
              <clipPath id="${uid}-clip-d">
                <rect id="${uid}-rect-d" x="${pad.left}" y="${pad.top}" width="${clipW('delta')}" height="${ph}"/>
              </clipPath>
            </defs>
            ${zoneHtml}
            ${gridHtml}
            <rect x="${pad.left}" y="${pad.top}" width="${pw}" height="${ph}" fill="none" stroke="var(--border)" stroke-width="1"/>
            ${showDelta ? `<line x1="${pad.left}" y1="${yOf(0)}" x2="${pad.left + pw}" y2="${yOf(0)}" stroke="var(--amber)" stroke-opacity="0.28" stroke-dasharray="2 3" stroke-width="1"/>` : ''}
            ${showBaseline ? `<g clip-path="url(#${uid}-clip-h)"><path d="${pathFor('h')}" fill="none" stroke="var(--pine)" stroke-width="${compact ? 1.8 : 2}" stroke-dasharray="${showDelta ? '5 3' : 'none'}" stroke-linejoin="round" stroke-linecap="round"/></g>` : ''}
            ${showTest ? `<g clip-path="url(#${uid}-clip-t)"><path d="${pathFor('t')}" fill="none" stroke="var(--accent)" stroke-width="${compact ? 1.8 : 2}" stroke-linejoin="round" stroke-linecap="round"/></g>` : ''}
            ${showDelta ? `<g clip-path="url(#${uid}-clip-d)"><path d="${pathFor('d')}" fill="none" stroke="var(--amber)" stroke-width="${compact ? 1.6 : 1.9}" stroke-linejoin="round" stroke-linecap="round"/></g>` : ''}
            ${interactive ? `
              <line id="${uid}-cursor" x1="0" y1="${pad.top}" x2="0" y2="${pad.top + ph}" stroke="var(--ink-muted)" stroke-width="1" stroke-dasharray="3 3" opacity="0"/>
              <circle id="${uid}-dot-h" r="4" fill="var(--pine)" stroke="var(--surface)" stroke-width="1.5" opacity="0"/>
              <circle id="${uid}-dot-t" r="4" fill="var(--accent)" stroke="var(--surface)" stroke-width="1.5" opacity="0"/>
              <circle id="${uid}-dot-d" r="4" fill="var(--amber)" stroke="var(--surface)" stroke-width="1.5" opacity="0"/>
              <rect id="${uid}-hit" x="${pad.left}" y="${pad.top}" width="${pw}" height="${ph}" fill="transparent" style="cursor:crosshair;"/>
            ` : ''}
          </svg>
        </div>
        ${interactive ? `<div class="bode-tooltip" id="${uid}-tip"></div>` : ''}
      </div>
    `;

    // Animate ONLY the series requested in animSet (never redrawing already-drawn lines)
    const layers = [];
    let delayIdx = 0;
    if (showBaseline && animSet.has('baseline')) {
      layers.push({ el: document.getElementById(`${uid}-rect-h`), delay: delayIdx++ * 110, dur: 900 });
    }
    if (showTest && animSet.has('test')) {
      layers.push({ el: document.getElementById(`${uid}-rect-t`), delay: delayIdx++ * 110, dur: 960 });
    }
    if (showDelta && animSet.has('delta')) {
      layers.push({ el: document.getElementById(`${uid}-rect-d`), delay: delayIdx++ * 110, dur: 980 });
    }
    if (layers.length) {
      const t0 = performance.now();
      const easeOutCubic = (x) => 1 - Math.pow(1 - x, 3);
      function tick(now) {
        let alive = false;
        for (const layer of layers) {
          if (!layer.el || !layer.el.isConnected) continue;
          const elapsed = now - t0 - layer.delay;
          if (elapsed <= 0) {
            layer.el.setAttribute('width', '0');
            alive = true;
          } else if (elapsed < layer.dur) {
            const p = easeOutCubic(elapsed / layer.dur);
            layer.el.setAttribute('width', (pw * p).toFixed(1));
            alive = true;
          } else {
            layer.el.setAttribute('width', String(pw));
          }
        }
        if (alive) requestAnimationFrame(tick);
      }
      requestAnimationFrame(tick);
    }

    if (interactive && pts.length) {
      const wrap = document.getElementById(uid);
      const hit = document.getElementById(`${uid}-hit`);
      const svg = wrap.querySelector('svg');
      const cursor = document.getElementById(`${uid}-cursor`);
      const dotH = document.getElementById(`${uid}-dot-h`);
      const dotT = document.getElementById(`${uid}-dot-t`);
      const dotD = document.getElementById(`${uid}-dot-d`);
      const tip = document.getElementById(`${uid}-tip`);

      function hide() {
        cursor.setAttribute('opacity', '0');
        dotH.setAttribute('opacity', '0');
        dotT.setAttribute('opacity', '0');
        dotD.setAttribute('opacity', '0');
        tip.classList.remove('visible');
        if (typeof onHover === 'function') onHover(null);
      }

      hit.addEventListener('mouseleave', hide);
      hit.addEventListener('mousemove', (ev) => {
        const rect = svg.getBoundingClientRect();
        const mx = ((ev.clientX - rect.left) / rect.width) * W;
        const logF = logMin + ((mx - pad.left) / pw) * (logMax - logMin);
        const targetF = Math.pow(10, logF);
        let best = pts[0];
        let bestDiff = Infinity;
        for (const p of pts) {
          const d = Math.abs(Math.log10(p.f) - Math.log10(targetF));
          if (d < bestDiff) { bestDiff = d; best = p; }
        }
        const bx = xOf(best.f);
        cursor.setAttribute('x1', bx);
        cursor.setAttribute('x2', bx);
        cursor.setAttribute('opacity', '1');
        if (showBaseline && best.h != null) {
          dotH.setAttribute('cx', bx); dotH.setAttribute('cy', yOf(best.h)); dotH.setAttribute('opacity', '1');
        } else { dotH.setAttribute('opacity', '0'); }
        if (showTest && best.t != null) {
          dotT.setAttribute('cx', bx); dotT.setAttribute('cy', yOf(best.t)); dotT.setAttribute('opacity', '1');
        } else { dotT.setAttribute('opacity', '0'); }
        if (showDelta && best.d != null) {
          dotD.setAttribute('cx', bx); dotD.setAttribute('cy', yOf(best.d)); dotD.setAttribute('opacity', '1');
        } else { dotD.setAttribute('opacity', '0'); }
        if (typeof onHover === 'function') onHover(best);
        const delta = best.d != null ? best.d.toFixed(2) + ' dB' : '—';
        tip.innerHTML = `
          <div style="opacity:0.7;margin-bottom:2px;">f = ${fmtHz(best.f)}</div>
          <div><span style="color:var(--tip-h);">●</span> Baseline: ${best.h != null ? best.h.toFixed(2) + ' dB' : '—'}</div>
          <div><span style="color:var(--tip-t);">●</span> ${testLabel}: ${best.t != null ? best.t.toFixed(2) + ' dB' : '—'}</div>
          <div style="border-top:1px solid var(--tip-div);margin-top:3px;padding-top:2px;"><span style="color:var(--tip-d);">●</span> |ΔdB|: ${delta}</div>
        `;
        const pxX = ev.clientX - wrap.getBoundingClientRect().left;
        const pxY = ev.clientY - wrap.getBoundingClientRect().top;
        const tipLeft = pxX > wrap.clientWidth * 0.65 ? pxX - 180 : pxX + 16;
        tip.style.left = Math.max(8, tipLeft) + 'px';
        tip.style.top = Math.max(8, pxY - 24) + 'px';
        tip.classList.add('visible');
      });
    }
  }

  window.FRA_UI = {
    initTheme,
    toggleTheme,
    renderTopbar,
    mountTopbar(activePage) {
      const slot = document.getElementById('topbar-slot');
      if (slot) slot.innerHTML = renderTopbar(activePage);
      initTheme();
      const btn = document.getElementById('themeToggleBtn');
      if (btn) btn.addEventListener('click', toggleTheme);
      const menuBtn = document.getElementById('mobileMenuBtn');
      const mobileNav = document.getElementById('mobileNav');
      if (menuBtn && mobileNav) {
        menuBtn.addEventListener('click', () => {
          const isOpen = mobileNav.classList.toggle('open');
          menuBtn.setAttribute('aria-expanded', String(isOpen));
          menuBtn.innerHTML = isOpen
            ? '<svg width="18" height="18" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round"><line x1="6" y1="6" x2="18" y2="18"/><line x1="18" y1="6" x2="6" y2="18"/></svg>'
            : '<svg width="18" height="18" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round"><line x1="4" y1="7" x2="20" y2="7"/><line x1="4" y1="12" x2="20" y2="12"/><line x1="4" y1="17" x2="20" y2="17"/></svg>';
        });
        window.addEventListener('resize', () => {
          if (window.innerWidth > 680 && mobileNav.classList.contains('open')) {
            mobileNav.classList.remove('open');
            menuBtn.setAttribute('aria-expanded', 'false');
            menuBtn.innerHTML = '<svg width="18" height="18" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round"><line x1="4" y1="7" x2="20" y2="7"/><line x1="4" y1="12" x2="20" y2="12"/><line x1="4" y1="17" x2="20" y2="17"/></svg>';
          }
        });
      }
    },
    statusClass,
    fmtHz,
    renderBodeChart,
  };
})();
