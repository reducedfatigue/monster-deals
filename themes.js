/**
 * Monster Deal Finder – Sorten-Designs (themes.js)
 * -------------------------------------------------
 * Enthält 34 Designs, gruppiert nach 5 Kategorien:
 *  - Original, Zero & Nitro (9)
 *  - Monster Ultra (10)
 *  - Juiced & Punch (10)
 *  - Rehab (Tee + Energy) (3)
 *  - Reserve (2)
 *
 * Original steht als Standard-Fallback ganz oben (Index 0); die 5 Basis-Designs
 * (original, zero-ultra, mango-loco, pipeline-punch, pacific-punch) behalten über
 * keepCss: true ihr bestehendes CSS aus index.html.
 *
 * Hinweis zur Verfügbarkeit:
 *  Sortiment und einzelne Varianten können je nach Händler, Region und Zeitraum
 *  schwanken.
 *
 * Neue Sorte ergänzen (1 Zeile in LIST an der gewünschten Kategorie-Stelle):
 *  { id: 'meine-sorte', category: 'Monster Ultra', name: 'Name', sub: 'Kurzbeschreibung',
 *    bg: '#0c1620', card: '#142434', accent: '#38bdf8', text: '#dff3ff',
 *    tier: '#67e8f9', warn: '#fbbf24',
 *    can: ['#142434', '#38bdf8', '#0ea5e9', '#dff3ff', '#38bdf8', 'wave'] },
 *
 *  - light: true setzen für helle Dosen mit dunkler Schrift (wie The Doctor).
 *  - can-Format: [Dose, Muster/Oben, Unten/Akzent, Kralle, Deckel, Stil, Rahmen?]
 *  - Mögliche Stile: 'solid', 'facets', 'wave', 'stripe', 'split', 'camo', 'ring'
 *  - Nach Änderungen in index.html kurz ?v=2 auf ?v=3 erhöhen (Cache-Buster).
 */
(function () {
  const STORAGE_KEY = 'monster_deals_theme_v1';
  const LEGACY_ALIASES = {
    'lewis-hamilton': 'top-speed',
  };

  const hexToRgb = h => {
    const n = parseInt(h.slice(1), 16);
    return [(n >> 16) & 255, (n >> 8) & 255, n & 255];
  };

  const rgbToHex = (r, g, b) =>
    '#' + [r, g, b]
      .map(v => Math.max(0, Math.min(255, Math.round(v))).toString(16).padStart(2, '0'))
      .join('');

  const mix = (a, b, t) => {
    const x = hexToRgb(a);
    const y = hexToRgb(b);
    return rgbToHex(
      x[0] + (y[0] - x[0]) * t,
      x[1] + (y[1] - x[1]) * t,
      x[2] + (y[2] - x[2]) * t
    );
  };

  const rgba = (h, a) => {
    const [r, g, b] = hexToRgb(h);
    return `rgba(${r}, ${g}, ${b}, ${a})`;
  };

  const luminance = h => {
    const [r, g, b] = hexToRgb(h).map(v => {
      const c = v / 255;
      return c <= 0.03928 ? c / 12.92 : Math.pow((c + 0.055) / 1.055, 2.4);
    });
    return 0.2126 * r + 0.7152 * g + 0.0722 * b;
  };

  const contrastRatio = (a, b) => {
    const l1 = luminance(a);
    const l2 = luminance(b);
    return (Math.max(l1, l2) + 0.05) / (Math.min(l1, l2) + 0.05);
  };

  const autoFg = h =>
    contrastRatio('#101210', h) >= contrastRatio('#ffffff', h) ? '#101210' : '#ffffff';

  function makeCanSvg(c) {
    const [body, top, bot, claw, lid, style = 'solid', stroke = ''] = c;
    const clawMid = mix(claw, '#ffffff', 0.18);
    const st = stroke ? ` stroke="${stroke}" stroke-width="0.8"` : '';
    let deco = '';

    if (style === 'facets') {
      deco =
        `<polygon points="3,9 12,16 3,24" fill="${top}"/>` +
        `<polygon points="21,7 12,17 21,26" fill="${mix(top, body, 0.3)}"/>` +
        `<polygon points="6,31 12,23 18,31" fill="${mix(top, body, 0.5)}"/>` +
        `<rect x="3" y="27.4" width="18" height="1.7" fill="${bot}"/>`;
    } else if (style === 'wave') {
      deco =
        `<path d="M3 19 Q9 15 12 19 T21 18 V31.5 H3 Z" fill="${top}"/>` +
        `<path d="M3 25 Q9 22 14 26 T21 24 V31.5 H3 Z" fill="${bot}"/>`;
    } else if (style === 'stripe') {
      deco =
        `<rect x="3" y="10" width="18" height="17" fill="${top}"/>` +
        `<rect x="3" y="10" width="18" height="1.5" fill="${bot}"/>` +
        `<rect x="3" y="25.5" width="18" height="1.5" fill="${bot}"/>`;
    } else if (style === 'split') {
      deco =
        `<polygon points="3,5 21,5 21,12.5 3,18.5" fill="${top}"/>` +
        `<rect x="3" y="21" width="18" height="10.5" rx="1.8" fill="${bot}"/>`;
    } else if (style === 'camo') {
      deco =
        `<polygon points="3,8 10,13 3,20" fill="${top}"/>` +
        `<polygon points="21,10 13,17 21,26" fill="${mix(body, '#000000', 0.35)}"/>` +
        `<polygon points="5,31 12,23 19,31" fill="${bot}"/>`;
    } else if (style === 'ring') {
      deco =
        `<circle cx="12" cy="18.5" r="7.4" fill="none" stroke="${top}" stroke-width="1.3" opacity="0.72"/>` +
        `<rect x="3" y="6.8" width="18" height="2" fill="${top}"/>` +
        `<rect x="3" y="27.8" width="18" height="1.8" fill="${bot}"/>`;
    } else {
      deco =
        `<rect x="3" y="6.6" width="18" height="1.9" fill="${top}"/>` +
        `<rect x="3" y="28" width="18" height="2" fill="${bot}"/>`;
    }

    return (
      `<svg class="theme-can" width="18" height="27" viewBox="0 0 24 36" aria-hidden="true">` +
      `<rect x="4.5" y="31" width="15" height="2.8" rx="1.2" fill="#94a3b8"/>` +
      `<rect x="3" y="5" width="18" height="26.5" rx="2.6" fill="${body}"${st}/>` +
      deco +
      `<path d="M7.2 11.2 L8.7 13.5 L7.9 25 L7.1 13.5 Z" fill="${claw}"/>` +
      `<path d="M11.3 10.2 L12.9 13.2 L12 26.2 L11.1 13.2 Z" fill="${clawMid}"/>` +
      `<path d="M15.4 11.4 L16.8 13.7 L16 24.8 L15.2 13.7 Z" fill="${claw}"/>` +
      `<rect x="4.8" y="5.8" width="2.5" height="24.8" rx="1.1" fill="rgba(255,255,255,0.22)"/>` +
      `<rect x="17.1" y="5.8" width="2.6" height="24.8" rx="1" fill="rgba(0,0,0,0.25)"/>` +
      `<path d="M4.2 5.4 L5.9 2.4 H18.1 L19.8 5.4 Z" fill="#cbd5e1"/>` +
      `<rect x="5.2" y="1.4" width="13.6" height="1.8" rx="0.9" fill="${lid}"/>` +
      `</svg>`
    );
  }

  function buildThemeCss(t) {
    const isLight = Boolean(t.light);
    const { bg, card, accent, text } = t;
    const tier = t.tier || (isLight ? '#0e7490' : '#38bdf8');
    const warn = t.warn || (isLight ? '#b91c1c' : '#ffb020');
    const muted = t.muted || mix(text, isLight ? card : bg, isLight ? 0.34 : 0.36);
    const mutedDim = mix(text, isLight ? card : bg, isLight ? 0.44 : 0.48);

    const vars = [
      `color-scheme: ${isLight ? 'light' : 'dark'}`,
      `--bg: ${bg}`,
      `--bg-glow: ${isLight ? rgba('#ffffff', 0.72) : rgba(t.glow || accent, 0.2)}`,
      `--card: ${card}`,
      `--card-top: ${mix(card, accent, isLight ? 0.12 : 0.14)}`,
      `--card-inactive-border: ${mix(card, text, isLight ? 0.48 : 0.25)}`,
      `--border: ${mix(card, text, isLight ? 0.28 : 0.14)}`,
      `--input-bg: ${isLight ? mix(card, '#ffffff', 0.48) : mix(bg, '#000000', 0.18)}`,
      `--accent: ${accent}`,
      `--accent-fg: ${t.accentFg || autoFg(accent)}`,
      `--accent-soft: ${rgba(accent, isLight ? 0.12 : 0.15)}`,
      `--accent-border: ${rgba(accent, isLight ? 0.44 : 0.46)}`,
      `--accent-soft-text: ${isLight ? mix(accent, '#000000', 0.25) : mix(accent, '#ffffff', 0.45)}`,
      `--tier: ${tier}`,
      `--tier-bg: ${rgba(tier, isLight ? 0.12 : 0.16)}`,
      `--tier-border: ${rgba(tier, isLight ? 0.38 : 0.44)}`,
      `--warn: ${warn}`,
      `--warn-fg: ${autoFg(warn)}`,
      `--warn-bg: ${rgba(warn, isLight ? 0.1 : 0.14)}`,
      `--warn-border: ${rgba(warn, isLight ? 0.38 : 0.44)}`,
      `--text: ${text}`,
      `--text-soft: ${mix(text, isLight ? card : bg, 0.18)}`,
      `--text-sub: ${mix(text, isLight ? card : bg, 0.08)}`,
      `--muted: ${muted}`,
      `--muted-dim: ${mutedDim}`,
      `--surface-subtle: ${rgba(text, 0.07)}`,
      `--surface-hover: ${rgba(text, 0.14)}`,
      `--surface-line: ${rgba(text, isLight ? 0.16 : 0.1)}`,
      `--surface-border: ${rgba(text, isLight ? 0.28 : 0.18)}`,
      `--tier-box-bg: ${isLight ? rgba('#ffffff', 0.42) : rgba(mix(bg, '#000000', 0.5), 0.34)}`,
      `--panel-dark: ${isLight ? mix(bg, text, 0.08) : mix(bg, '#000000', 0.15)}`,
      `--menu-shadow: ${isLight ? '0 12px 28px rgba(15, 23, 42, 0.22)' : '0 12px 28px rgba(0, 0, 0, 0.62)'}`,
    ];

    let css = `html[data-theme="${t.id}"] { ${vars.join('; ')}; }\n`;
    css += `html[data-theme="${t.id}"] input::placeholder { color: ${mutedDim}; }\n`;
    if (isLight) {
      css += `html[data-theme="${t.id}"] .card { box-shadow: 0 2px 8px rgba(15, 23, 42, 0.08); }\n`;
    }
    return css;
  }

  const LIST = [
    // --- Original, Zero & Nitro (9) ---
    { id: 'original', category: 'Original, Zero & Nitro', name: 'Original', sub: 'Schwarz & Neon-Grün', metaBg: '#95d600', keepCss: true, can: ['#121412', '#95d600', '#65a30d', '#95d600', '#95d600'] },
    { id: 'zero-sugar', category: 'Original, Zero & Nitro', name: 'Zero Sugar', sub: 'Sattes Grün & Schwarz', bg: '#0b200e', card: '#123017', accent: '#74ff3d', text: '#d8ffcc', tier: '#38bdf8', warn: '#ffb020', can: ['#52b82a', '#101710', '#101710', '#0d140d', '#101710'] },
    { id: 'assault', category: 'Original, Zero & Nitro', name: 'Assault', sub: 'Camo-Oliv, Sand & Rot', bg: '#131611', card: '#1e221b', accent: '#ff525c', metaBg: '#d6323b', text: '#ebe6d4', muted: '#aba48d', tier: '#cfc08f', warn: '#f4a261', can: ['#2b3026', '#464d3d', '#ef3b45', '#ef3b45', '#ef3b45', 'camo'] },
    { id: 'lando-norris', category: 'Original, Zero & Nitro', name: 'Lando Norris Zero', sub: 'Neon-Lime, Schwarz & Melone', bg: '#11160d', card: '#1a2214', accent: '#d9ff00', metaBg: '#c8f000', text: '#f1ffba', muted: '#b2c478', tier: '#38e8b0', warn: '#ff7a45', can: ['#d9ff00', '#151a12', '#26331b', '#11160d', '#d9ff00', 'camo', '#8fa800'] },
    { id: 'nitro-cosmic-peach', category: 'Original, Zero & Nitro', name: 'Nitro Cosmic Peach', sub: 'Schwarz & Pfirsich-Orange', bg: '#140b09', card: '#23130f', accent: '#ff853d', text: '#ffe2cf', muted: '#cca085', tier: '#c084fc', warn: '#facc15', can: ['#18100d', '#361b12', '#ff7f32', '#ff914d', '#ff7f32'] },
    { id: 'nitro-super-dry', category: 'Original, Zero & Nitro', name: 'Nitro Super Dry', sub: 'Tiefschwarz & Gift-Limette', bg: '#080a06', card: '#12170e', accent: '#b8ff00', text: '#e7ffad', muted: '#a2bd6d', tier: '#2dd4bf', warn: '#ff9e2c', can: ['#0d110a', '#1f2e0d', '#96d600', '#b8ff00', '#b8ff00'] },
    { id: 'the-doctor', category: 'Original, Zero & Nitro', name: 'The Doctor', sub: 'Racing-Gelb & VR46-Blau', light: true, bg: '#f5d83b', card: '#fff39c', accent: '#1043ad', text: '#12234d', muted: '#2e426e', tier: '#0f6b56', warn: '#b91c1c', can: ['#f5d83b', '#1248b8', '#111827', '#111827', '#1248b8', 'ring', '#b59d00'] },
    { id: 'top-speed', category: 'Original, Zero & Nitro', name: 'Top Speed Zero', sub: 'ehem. Lewis Hamilton · Indigo', bg: '#120e28', card: '#1d173d', accent: '#ff7a5c', metaBg: '#6d4aff', text: '#e2d8ff', muted: '#aa98de', tier: '#7dd3fc', warn: '#facc15', can: ['#2d1f66', '#5e3fd1', '#ff6e54', '#e0d6ff', '#5e3fd1', 'split'] },
    { id: 'vr46-zero', category: 'Original, Zero & Nitro', name: 'VR46 Zero Sugar', sub: 'Motorsport-Blau, Weiß & Gelb', bg: '#081a38', card: '#0e2954', accent: '#ffe02e', metaBg: '#1557c0', text: '#eaf3ff', muted: '#9cb9e3', tier: '#38bdf8', warn: '#ff7f50', can: ['#1557c0', '#ffe02e', '#081e45', '#f8fafc', '#ffe02e', 'ring'] },

    // --- Monster Ultra (10) ---
    { id: 'zero-ultra', category: 'Monster Ultra', name: 'Zero Ultra', sub: 'Weiß, Silber & Eisblau', metaBg: '#cfd7e2', keepCss: true, can: ['#edf2f7', '#c7d2df', '#0074c2', '#64748b', '#0074c2', 'facets', '#94a3b8'] },
    { id: 'ultra-fantasy-ruby-red', category: 'Monster Ultra', name: 'Ultra Fantasy Ruby Red', sub: 'Ruby-Pink & Petrol', bg: '#190b1d', card: '#291330', accent: '#ff6682', metaBg: '#ff5470', text: '#ffe3ed', muted: '#cf9cb4', tier: '#2dd4bf', warn: '#fde047', can: ['#ff5470', '#14b8a6', '#4a154b', '#fef08a', '#2dd4bf', 'split'] },
    { id: 'ultra-fiesta-mango', category: 'Monster Ultra', name: 'Ultra Fiesta Mango', sub: 'Türkis & Mango-Gelb', bg: '#061b20', card: '#0b2a31', accent: '#ffa133', metaBg: '#00b8c9', text: '#d4faff', muted: '#82cdd9', tier: '#00e0f5', warn: '#ff6b6b', can: ['#00a3b5', '#00cfe0', '#ff9e2c', '#ffbe3d', '#00cfe0', 'split'] },
    { id: 'ultra-gold', category: 'Monster Ultra', name: 'Ultra Gold', sub: 'Anthrazit & Ananas-Gold', bg: '#161206', card: '#241e0b', accent: '#f5cc3b', text: '#fff4cc', muted: '#c9ba85', tier: '#fde68a', warn: '#ff8c42', can: ['#d4a017', '#f2cc4b', '#785206', '#241a04', '#e6b82e', 'facets', '#a37b10'] },
    { id: 'ultra-paradise', category: 'Monster Ultra', name: 'Ultra Paradise', sub: 'Kiwi-Limette & Gurke', bg: '#0a2214', card: '#11331f', accent: '#6eff5a', text: '#dcffe0', muted: '#8cd496', tier: '#38ef7d', warn: '#ffb020', can: ['#4cd93b', '#89f062', '#1f7a38', '#e6ffe8', '#6eff5a', 'wave'] },
    { id: 'ultra-peachy-keen', category: 'Monster Ultra', name: 'Ultra Peachy Keen', sub: 'Pfirsich & Retro-Orange', bg: '#211108', card: '#321a0d', accent: '#ff9e66', text: '#ffe8d6', muted: '#d4a68c', tier: '#5eead4', warn: '#fde047', can: ['#ff9466', '#ffb88c', '#c9542e', '#7a2810', '#ff8250', 'stripe'] },
    { id: 'ultra-rosa', category: 'Monster Ultra', name: 'Ultra Rosá', sub: 'Rosé-Pink & Grapefruit', bg: '#210c17', card: '#321323', accent: '#ff7aad', text: '#ffe3ee', muted: '#d49eb3', tier: '#f9a8d4', warn: '#facc15', can: ['#f27aa8', '#ff9ec2', '#9d174d', '#ffe6f0', '#f472b6', 'facets'] },
    { id: 'ultra-strawberry-dreams', category: 'Monster Ultra', name: 'Ultra Strawberry Dreams', sub: 'Pastell-Rosa & Erdbeere', light: true, bg: '#f7cad8', card: '#ffeaf1', accent: '#b01552', text: '#54112c', muted: '#752b48', tier: '#0f766e', warn: '#9a3412', can: ['#f4a6bc', '#ffd1df', '#d81b60', '#7a153a', '#d81b60', 'facets', '#c4768d'] },
    { id: 'ultra-violet', category: 'Monster Ultra', name: 'Ultra Violet', sub: 'Violett & Dunkelbeere', bg: '#150a26', card: '#23123d', accent: '#c994ff', metaBg: '#9b5de5', text: '#efe3ff', muted: '#b79ede', tier: '#67e8f9', warn: '#fbbf24', can: ['#6d28d9', '#9333ea', '#3b0764', '#e9d5ff', '#a855f7', 'facets'] },
    { id: 'ultra-watermelon', category: 'Monster Ultra', name: 'Ultra Watermelon', sub: 'Wassermelone & Limette', bg: '#20090d', card: '#310f15', accent: '#ff617d', metaBg: '#e63950', text: '#ffe0e6', muted: '#d69ca7', tier: '#4ade80', warn: '#fbbf24', can: ['#e63950', '#ff667d', '#228b22', '#ffe0e6', '#4ade80', 'wave'] },

    // --- Juiced & Punch (10) ---
    { id: 'aussie-lemonade', category: 'Juiced & Punch', name: 'Aussie Lemonade', sub: 'Ozean-Türkis & Zitrone', bg: '#061b25', card: '#0b2a39', accent: '#ffe600', metaBg: '#0ea5e9', text: '#daf7ff', muted: '#88c2d6', tier: '#38bdf8', warn: '#ff9f1c', can: ['#0284c7', '#0ea5e9', '#facc15', '#fde047', '#facc15', 'stripe'] },
    { id: 'bad-apple', category: 'Juiced & Punch', name: 'Bad Apple', sub: 'Tiefgrün & Apfelrot', bg: '#0d170b', card: '#172614', accent: '#ff5762', metaBg: '#d92b36', text: '#e2f5da', muted: '#9cb893', tier: '#a3e635', warn: '#facc15', can: ['#1b3d17', '#4d7c0f', '#991b1b', '#ef4444', '#e63946', 'split'] },
    { id: 'khaotic', category: 'Juiced & Punch', name: 'Khaotic', sub: 'Tropical-Orange & Petrol', bg: '#1e1005', card: '#2f1909', accent: '#ff851a', text: '#ffead1', muted: '#cf9e6e', tier: '#22d3ee', warn: '#facc15', can: ['#ff7b00', '#ffaa00', '#162129', '#0e171f', '#ff7b00', 'camo'] },
    { id: 'mango-loco', category: 'Juiced & Punch', name: 'Mango Loco', sub: 'Blau & Mango-Orange', metaBg: '#ffa41b', keepCss: true, can: ['#0d2f6b', '#ffa41b', '#00a8c6', '#ffa41b', '#ffa41b', 'split'] },
    { id: 'mixxd-punch', category: 'Juiced & Punch', name: 'MIXXD Punch', sub: 'Dunkelkirsche & Magenta', bg: '#1a0814', card: '#2b0e22', accent: '#ff59ad', metaBg: '#c72478', text: '#ffe0f1', muted: '#cf95b5', tier: '#fb7185', warn: '#fbbf24', can: ['#581c45', '#9d174d', '#be123c', '#f472b6', '#e83f96', 'wave'] },
    { id: 'monarch', category: 'Juiced & Punch', name: 'Monarch', sub: 'Pfirsich, Nektarine & Gold', bg: '#1b0f0a', card: '#2b1810', accent: '#ff9e42', text: '#ffe6d1', muted: '#cfa586', tier: '#f472b6', warn: '#fde047', can: ['#1a1210', '#ff9a3c', '#f472b6', '#ffbe76', '#ff9a3c', 'wave'] },
    { id: 'pacific-punch', category: 'Juiced & Punch', name: 'Pacific Punch', sub: 'Kirschrot & Retro-Creme', metaBg: '#ff525e', keepCss: true, can: ['#c1121f', '#f3d69b', '#780000', '#780000', '#f3d69b', 'stripe'] },
    { id: 'pipeline-punch', category: 'Juiced & Punch', name: 'Pipeline Punch', sub: 'Tropen-Pink & Guave', metaBg: '#ff5ca1', keepCss: true, can: ['#ec4899', '#9d174d', '#ff7a59', '#ffe4b5', '#ff66b2', 'wave'] },
    { id: 'rio-punch', category: 'Juiced & Punch', name: 'Rio Punch', sub: 'Tropen-Grün, Gelb & Coral', bg: '#081f16', card: '#0f3023', accent: '#ffc629', metaBg: '#00a86b', text: '#dbffed', muted: '#86cca8', tier: '#fb7185', warn: '#ff9248', can: ['#059669', '#facc15', '#e11d48', '#fef08a', '#ffbe0b', 'camo'] },
    { id: 'viking-berry', category: 'Juiced & Punch', name: 'Viking Berry', sub: 'Nordic Wildberry & Dunkelblau', bg: '#100c20', card: '#1b1433', accent: '#ff5c8a', metaBg: '#8b2cf5', text: '#f2e1ff', muted: '#b89fd4', tier: '#60a5fa', warn: '#fbbf24', can: ['#2b1a4d', '#9d174d', '#1e3a8a', '#f472b6', '#ff5c8a', 'camo'] },

    // --- Rehab (Tee + Energy) (3) ---
    { id: 'rehab-iced-tea-lemonade', category: 'Rehab (Tee + Energy)', name: 'Rehab Iced Tea & Lemonade', sub: 'Zitronen-Eistee & Schwarz', bg: '#171406', card: '#26210c', accent: '#ffd400', text: '#fff8c7', muted: '#cfc176', tier: '#f59e0b', warn: '#fb923c', can: ['#1c1917', '#eab308', '#a16207', '#1c1917', '#eab308', 'stripe'] },
    { id: 'rehab-peach-tea', category: 'Rehab (Tee + Energy)', name: 'Rehab Peach Tea', sub: 'Pfirsich-Eistee & Bernstein', bg: '#1b1008', card: '#2c1a0e', accent: '#ffa14a', text: '#ffecd9', muted: '#cfa582', tier: '#fcd34d', warn: '#fb7185', can: ['#d97706', '#f59e0b', '#1c1917', '#1c1917', '#f59e0b', 'stripe'] },
    { id: 'rehab-wild-berry', category: 'Rehab (Tee + Energy)', name: 'Rehab Wild Berry', sub: 'Waldbeere, Brombeere & Tee', bg: '#190a1e', card: '#291231', accent: '#e066ff', metaBg: '#a21caf', text: '#f6e0ff', muted: '#c799db', tier: '#fb7185', warn: '#fbbf24', can: ['#4a044e', '#c026d3', '#be123c', '#f5d0fe', '#e066ff', 'wave'] },

    // --- Reserve (2) ---
    { id: 'reserve-orange-dreamsicle', category: 'Reserve', name: 'Reserve Orange Dreamsicle', sub: 'Schwarz & Creme-Orange', bg: '#1a0f08', card: '#2b190e', accent: '#ff9f45', text: '#ffead6', muted: '#cfa480', tier: '#fde68a', warn: '#fb7185', can: ['#1a120d', '#ff8c2b', '#fff3e0', '#1a120d', '#ff8c2b', 'stripe'] },
    { id: 'reserve-white-pineapple', category: 'Reserve', name: 'Reserve White Pineapple', sub: 'Schwarz & Ananas-Gold', bg: '#141208', card: '#211e0e', accent: '#ffd166', text: '#fff4d4', muted: '#ccbe8d', tier: '#a3e635', warn: '#fb923c', can: ['#171612', '#ffd166', '#38321c', '#fff3c4', '#ffd166'] },
  ];

  // CSS für alle neuen Designs erzeugen und direkt im <head> injizieren
  const existing = document.getElementById('monster-themes-css');
  if (existing) existing.remove();
  const styleEl = document.createElement('style');
  styleEl.id = 'monster-themes-css';
  styleEl.textContent = LIST.filter(t => !t.keepCss).map(buildThemeCss).join('\n');
  document.head.appendChild(styleEl);

  // Themenliste inkl. Kategorie für das Dropdown in index.html bereitstellen
  const themes = LIST.map(t => ({
    id: t.id,
    category: t.category || 'Weitere',
    name: t.name,
    sub: t.sub,
    metaBg: t.metaBg || t.accent || '#0d0d0d',
    canSvg: makeCanSvg(t.can),
  }));
  window.MONSTER_THEMES = themes;

  // Gespeichertes Design + Statusleisten-Farbe sofort (ohne Flackern) anwenden
  let saved = 'original';
  try {
    const raw = localStorage.getItem(STORAGE_KEY) || 'original';
    saved = LEGACY_ALIASES[raw] || raw;
    if (LEGACY_ALIASES[raw]) {
      localStorage.setItem(STORAGE_KEY, saved);
    }
  } catch (e) {}

  const active = themes.find(t => t.id === saved) || themes[0];
  document.documentElement.setAttribute('data-theme', active.id);
  document.querySelectorAll('meta[name="theme-color"]').forEach(el => el.remove());
  const meta = document.createElement('meta');
  meta.name = 'theme-color';
  meta.id = 'theme-meta-color';
  meta.content = active.metaBg;
  document.head.appendChild(meta);
})();
