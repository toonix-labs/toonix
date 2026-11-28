/* Fundo "Universo" da página inicial: céu escuro com nebulosas e estrelas em 3 camadas, e o nome TOONIX formado por
   partículas no topo da abertura (no lugar do logo). Canvas 2D, sem bibliotecas nem imagens.
   O modo vem de <html data-tx-sky> (definido antes da pintura em _includes/head/custom.html, salvo em localStorage
   "tx-sky"); o botão da barra superior alterna entre "universe" e "normal". No modo normal o canvas não existe.
   Com prefers-reduced-motion, desenha um quadro parado (redesenhado só ao rolar ou redimensionar). */
(() => {
  const root = document.documentElement;
  const slot = document.querySelector(".tx-universe-slot");
  const toggle = document.querySelector(".tx-sky-toggle");
  if (!slot) return;
  const reduce = matchMedia("(prefers-reduced-motion: reduce)");
  const TAU = Math.PI * 2;
  const rand = (a, b) => a + Math.random() * (b - a);
  const pick = arr => arr[(Math.random() * arr.length) | 0];

  let canvas = null, ctx = null, raf = 0, running = false;
  let W = 0, H = 0, letters = [], stars = [], nebula = null, spacing = 4, cell = 8, slotW = 0, slotH = 0;
  let start = 0, last = 0, pending = false;
  const grid = new Map();
  const pointer = { cx: 0, cy: 0, active: false, px: 0, py: 0 };

  /* ---------- Sprites de brilho (miolo nítido: cada partícula continua sendo um ponto) ---------- */
  function sprite(core, halo) {
    const c = document.createElement("canvas"); c.width = c.height = 64;
    const g = c.getContext("2d"), grad = g.createRadialGradient(32, 32, 0, 32, 32, 32);
    grad.addColorStop(0, core); grad.addColorStop(.22, core); grad.addColorStop(.34, halo); grad.addColorStop(1, "rgba(0,0,0,0)");
    g.fillStyle = grad; g.fillRect(0, 0, 64, 64); return c;
  }
  const SPRITES = {
    white: sprite("rgba(255,255,255,1)", "rgba(214,200,255,.35)"),
    lilac: sprite("rgba(246,238,255,1)", "rgba(178,150,255,.42)"),
    violet: sprite("rgba(236,226,255,1)", "rgba(146,104,255,.48)"),
    blue: sprite("rgba(240,246,255,1)", "rgba(140,176,255,.42)"),
  };
  const LETTER_TONES = ["white", "white", "lilac", "lilac", "lilac", "violet", "blue"];
  const STAR_TONES = ["white", "white", "blue", "lilac"];

  /* ---------- Letras: geometria pura (segmentos e elipse), nenhuma fonte; unidade = altura da letra ---------- */
  const GLYPHS = {
    T: { w: .74, strokes: [{ seg: [0, 0, .74, 0] }, { seg: [.37, 0, .37, 1] }] },
    O: { w: .8, strokes: [{ ell: [.4, .5, .4, .5] }] },
    N: { w: .72, strokes: [{ seg: [0, 1, 0, 0] }, { seg: [0, 0, .72, 1] }, { seg: [.72, 1, .72, 0] }] },
    I: { w: .14, strokes: [{ seg: [.07, 0, .07, 1] }] },
    X: { w: .76, strokes: [{ seg: [0, 0, .76, 1] }, { seg: [.76, 0, 0, 1] }] },
  };
  const WORD = "TOONIX", GAP = .3;

  function buildLetters() {
    const r = slot.getBoundingClientRect();
    slotW = r.width; slotH = r.height;
    const units = [...WORD].reduce((s, ch, i) => s + GLYPHS[ch].w + (i ? GAP : 0), 0);
    const narrow = W < 700;
    const h = Math.min(slotW * (narrow ? .92 : .8) / units, slotH * .82);
    spacing = Math.max(narrow ? 2.4 : 3.2, h / 17);
    cell = spacing * 2.2;
    const ox0 = (slotW - units * h) / 2, oy = (slotH - h) / 2, rows = [-.62, 0, .62];
    const out = [];
    const add = (x, y) => {
      const bright = Math.random() < .1;
      out.push({
        hx: x + rand(-.12, .12) * spacing, hy: y + rand(-.12, .12) * spacing,
        x: rand(0, W) - r.left, y: rand(0, H) - r.top, vx: 0, vy: 0,   // começam espalhadas pela tela e se juntam
        size: (bright ? rand(.42, .58) : rand(.22, .34)) * spacing, halo: Math.random() < .3,
        alpha: bright ? 1 : rand(.55, .9), tone: bright ? "white" : pick(LETTER_TONES),
        f1: rand(.35, .8), f2: rand(.25, .6), p1: rand(0, TAU), p2: rand(0, TAU), tw: rand(.6, 1.6),
        drift: 0, dx: 0, dy: 0, delay: rand(0, .9),
      });
    };
    let ox = ox0;
    for (const ch of WORD) {
      const g = GLYPHS[ch];
      for (const s of g.strokes) {
        if (s.seg) {
          const [x1, y1, x2, y2] = s.seg.map(v => v * h);
          const len = Math.hypot(x2 - x1, y2 - y1), n = Math.max(2, Math.round(len / spacing));
          const nx = -(y2 - y1) / len, ny = (x2 - x1) / len;
          for (let k = 0; k <= n; k++) for (const rr of rows) {
            const t = k / n; add(ox + x1 + (x2 - x1) * t + nx * rr * spacing, oy + y1 + (y2 - y1) * t + ny * rr * spacing);
          }
        } else {
          const [cx, cy, rx, ry] = s.ell.map(v => v * h);
          const per = Math.PI * (3 * (rx + ry) - Math.sqrt((3 * rx + ry) * (rx + 3 * ry))), n = Math.round(per / spacing);
          for (let k = 0; k < n; k++) for (const rr of rows) {
            const a = k / n * TAU;
            add(ox + cx + Math.cos(a) * (rx + rr * spacing), oy + cy + Math.sin(a) * (ry + rr * spacing));
          }
        }
      }
      ox += (g.w + GAP) * h;
    }
    letters = out;
  }

  function buildStars() {
    const count = Math.min(900, Math.round(W * H / 1700));
    stars = [];
    for (let i = 0; i < count; i++) {
      const depth = Math.random() < .55 ? 0 : Math.random() < .7 ? 1 : 2;   // 0 = longe, 2 = perto
      stars.push({
        x: rand(0, W), y: rand(0, H), depth,
        size: [rand(.5, 1.1), rand(.9, 1.7), rand(1.6, 2.8)][depth],
        speed: [3, 7, 14][depth] * rand(.6, 1.4), dir: rand(-.25, .25),
        alpha: [rand(.35, .7), rand(.5, .85), rand(.6, 1)][depth],
        tw: rand(.3, 1.8), tp: rand(0, TAU), tone: pick(STAR_TONES),
        par: [6, 14, 28][depth], scroll: [.04, .1, .2][depth],                 // paralaxe do ponteiro e da rolagem
      });
    }
  }

  function buildNebula() {
    const pad = .12, nw = Math.ceil(W * (1 + pad * 2)), nh = Math.ceil(H * (1 + pad * 2));
    const c = document.createElement("canvas"); c.width = nw; c.height = nh;
    const g = c.getContext("2d"), m = Math.max(nw, nh);
    const blob = (x, y, r, color, a) => {
      const grad = g.createRadialGradient(x, y, 0, x, y, r);
      grad.addColorStop(0, color.replace("A", a)); grad.addColorStop(.5, color.replace("A", a * .45)); grad.addColorStop(1, color.replace("A", 0));
      g.fillStyle = grad; g.fillRect(x - r, y - r, r * 2, r * 2);
    };
    g.globalCompositeOperation = "lighter";
    blob(nw * .5, nh * .3, m * .42, "rgba(110,70,210,A)", .24);    // brilho violeta atrás do nome
    blob(nw * .18, nh * .2, m * .36, "rgba(30,70,190,A)", .3);     // azul espacial profundo
    blob(nw * .84, nh * .76, m * .38, "rgba(140,50,190,A)", .28);  // violeta-magenta
    blob(nw * .9, nh * .15, m * .22, "rgba(190,60,150,A)", .12);   // magenta distante
    const tones = ["rgba(150,110,255,A)", "rgba(110,80,230,A)", "rgba(70,120,255,A)", "rgba(210,90,200,A)", "rgba(235,225,255,A)"];
    for (let i = 0; i < 80; i++) {                                    // braço da galáxia na diagonal
      const t = Math.random(), wob = Math.sin(t * Math.PI * 2.2) * .12;
      blob(nw * (-.05 + t * 1.1), nh * (.86 - t * .72 + wob) + rand(-1, 1) * nh * .09, m * rand(.03, .12), pick(tones), rand(.03, .1));
    }
    for (let i = 0; i < 30; i++) {                                    // filamentos finos
      const t = Math.random();
      g.save(); g.translate(nw * t, nh * (.8 - t * .6) + rand(-1, 1) * nh * .18); g.rotate(rand(-.9, -.3)); g.scale(rand(3, 6), 1);
      blob(0, 0, m * rand(.02, .05), pick(tones), rand(.04, .1)); g.restore();
    }
    g.globalCompositeOperation = "source-over";                       // faixas de poeira escura sobre o braço
    for (let i = 0; i < 26; i++) {
      const t = Math.random();
      blob(nw * t * 1.05, nh * (.9 - t * .7) + rand(-1, 1) * nh * .06, m * rand(.025, .07), "rgba(4,4,14,A)", rand(.2, .4));
    }
    for (let i = 0; i < nw * nh / 260; i++) {                         // poeira fina: textura sem custo por quadro
      g.fillStyle = `rgba(220,214,255,${Math.random() * .05 + .01})`;
      g.fillRect(Math.random() * nw, Math.random() * nh, 1, 1);
    }
    nebula = { canvas: c, pad };
  }

  function resize() {
    const dpr = Math.min(2, window.devicePixelRatio || 1);
    W = window.innerWidth; H = window.innerHeight;
    canvas.width = Math.round(W * dpr); canvas.height = Math.round(H * dpr);
    ctx.setTransform(dpr, 0, 0, dpr, 0, 0);
    buildStars(); buildNebula(); buildLetters();
    start = performance.now();
    if (reduce.matches) for (const p of letters) { p.x = p.hx; p.y = p.hy; }
  }

  /* ---------- Quadro ---------- */
  function drawSky(t, dt) {
    const k = reduce.matches ? 0 : 1, sy = window.scrollY;
    const sky = ctx.createLinearGradient(0, 0, W * .3, H);
    sky.addColorStop(0, "#060814"); sky.addColorStop(.5, "#0c0b22"); sky.addColorStop(1, "#140d2e");   // espaço profundo, não preto
    ctx.globalCompositeOperation = "source-over"; ctx.globalAlpha = 1;
    ctx.fillStyle = sky; ctx.fillRect(0, 0, W, H);
    const { canvas: n, pad } = nebula;
    const nx = Math.sin(t * .00004) * W * pad * .6 * k - pointer.px * 10;
    const ny = Math.cos(t * .00003) * H * pad * .5 * k - pointer.py * 10 - Math.min(sy * .03, H * pad * .8);
    ctx.drawImage(n, -W * pad + nx, -H * pad + ny, n.width, n.height);
    const v = ctx.createRadialGradient(W / 2, H * .4, Math.min(W, H) * .25, W / 2, H / 2, Math.max(W, H) * .75);
    v.addColorStop(0, "rgba(4,4,12,0)"); v.addColorStop(1, "rgba(3,3,10,.7)");
    ctx.fillStyle = v; ctx.fillRect(0, 0, W, H);

    ctx.globalCompositeOperation = "lighter";
    const links = [];
    for (const s of stars) {
      if (k) { s.x += s.speed * dt * (1 + s.dir * .5); s.y += s.speed * dt * s.dir; if (s.x > W + 4) s.x = -4; }
      const x = s.x - pointer.px * s.par, y = ((s.y - sy * s.scroll - pointer.py * s.par) % H + H) % H;
      const r = s.size * 3.2;
      ctx.globalAlpha = s.alpha * (k ? .55 + .45 * Math.sin(t * .001 * s.tw + s.tp) : .8);
      ctx.drawImage(SPRITES[s.tone], x - r, y - r, r * 2, r * 2);
      if (s.depth === 1) links.push(x, y);
    }
    ctx.globalCompositeOperation = "source-over"; ctx.lineWidth = .6;   // constelações discretas
    const max = Math.min(W, H) * .11;
    for (let i = 0; i < links.length; i += 2) for (let j = i + 2; j < links.length && j < i + 40; j += 2) {
      const d = Math.hypot(links[i] - links[j], links[i + 1] - links[j + 1]);
      if (d < max) {
        ctx.globalAlpha = 1; ctx.strokeStyle = `rgba(200,190,255,${(1 - d / max) * .12})`;
        ctx.beginPath(); ctx.moveTo(links[i], links[i + 1]); ctx.lineTo(links[j], links[j + 1]); ctx.stroke();
      }
    }
  }

  function updateLetters(t, dt, ox, oy) {
    const time = (t - start) / 1000, amp = spacing * .17, intro = Math.min(1, time / 2.6);
    let drifting = 0;
    for (const p of letters) if (p.drift > 0) drifting++;
    if (time > 3 && drifting < letters.length * .025 && Math.random() < .35) {   // às vezes uma partícula se solta
      const p = letters[(Math.random() * letters.length) | 0];
      if (p.drift <= 0) { const a = rand(0, TAU), v = rand(.6, 1.6) * spacing * 6; p.drift = rand(2.2, 4.2); p.dx = Math.cos(a) * v; p.dy = Math.sin(a) * v - spacing * 2; }
    }
    const rr = (spacing * 9) ** 2, lx = pointer.cx - ox, ly = pointer.cy - oy;
    for (const p of letters) {
      let tx = p.hx + Math.sin(time * p.f1 + p.p1) * amp + Math.sin(time * p.f2 * 1.7 + p.p2) * amp * .4;
      let ty = p.hy + Math.cos(time * p.f2 + p.p2) * amp + Math.cos(time * p.f1 * 1.3 + p.p1) * amp * .4;
      if (p.drift > 0) { p.drift -= dt; const k = Math.sin(Math.min(1, p.drift / 3) * Math.PI); tx += p.dx * k; ty += p.dy * k; }
      if (pointer.active) {
        const ddx = p.x - lx, ddy = p.y - ly, d2 = ddx * ddx + ddy * ddy;
        if (d2 < rr) { const f = (1 - d2 / rr) * spacing * 7, d = Math.sqrt(d2) || 1; tx += ddx / d * f; ty += ddy / d * f; }
      }
      const e = time < p.delay ? 0 : Math.min(1, intro * 1.4), stiff = (.9 + 3.2 * e) * dt;
      p.vx = (p.vx + (tx - p.x) * stiff * 4) * .86; p.vy = (p.vy + (ty - p.y) * stiff * 4) * .86;
      p.x += p.vx * dt * 12; p.y += p.vy * dt * 12;
    }
  }

  function drawLetters(t) {
    const time = (t - start) / 1000;
    grid.clear();
    for (let i = 0; i < letters.length; i++) {
      const p = letters[i], key = ((p.x / cell) | 0) * 100003 + ((p.y / cell) | 0);
      let b = grid.get(key); if (!b) grid.set(key, b = []); b.push(i);
    }
    ctx.globalCompositeOperation = "lighter"; ctx.globalAlpha = 1;
    ctx.lineWidth = .5; ctx.strokeStyle = "rgba(220,206,255,.07)"; ctx.beginPath();
    const maxD2 = (spacing * 1.9) ** 2, step = letters.length > 1400 ? 3 : 2;
    for (let i = 0; i < letters.length; i += step) {
      const p = letters[i], cx = (p.x / cell) | 0, cy = (p.y / cell) | 0;
      for (let gx = cx - 1; gx <= cx + 1; gx++) for (let gy = cy - 1; gy <= cy + 1; gy++) {
        const b = grid.get(gx * 100003 + gy); if (!b) continue;
        for (const j of b) if (j > i && (i + j) % 3 === 0) {
          const q = letters[j], dx = p.x - q.x, dy = p.y - q.y;
          if (dx * dx + dy * dy < maxD2) { ctx.moveTo(p.x, p.y); ctx.lineTo(q.x, q.y); }
        }
      }
    }
    ctx.stroke();
    for (const p of letters) if (p.halo && p.drift <= 0) {
      const r = spacing * 3.2; ctx.globalAlpha = .05; ctx.drawImage(SPRITES.violet, p.x - r, p.y - r, r * 2, r * 2);
    }
    for (const p of letters) {
      const r = p.size * 2.6;
      ctx.globalAlpha = p.alpha * (reduce.matches ? 1 : .7 + .3 * Math.sin(time * p.tw * 2 + p.p1)) * (p.drift > 0 ? .85 : 1);
      ctx.drawImage(SPRITES[p.tone], p.x - r, p.y - r, r * 2, r * 2);
    }
    ctx.globalAlpha = 1;
  }

  function frame(t, dt) {
    drawSky(t, dt);
    const r = slot.getBoundingClientRect();
    if (r.bottom < -H * .3 || r.top > H * 1.3) return;            // nome fora da tela: não gasta com ele
    if (!reduce.matches) updateLetters(t, dt, r.left, r.top);
    ctx.save(); ctx.translate(r.left, r.top); drawLetters(t); ctx.restore();
  }

  function loop(t) {
    const dt = Math.min(.05, (t - last) / 1000); last = t;
    pointer.px += ((pointer.active ? pointer.cx / W - .5 : 0) - pointer.px) * .04;
    pointer.py += ((pointer.active ? pointer.cy / H - .5 : 0) - pointer.py) * .04;
    frame(t, dt);
    raf = requestAnimationFrame(loop);
  }

  function redrawStill() {                                         // movimento reduzido: um quadro, só quando precisa
    if (pending || !running) return;
    pending = true;
    requestAnimationFrame(t => { pending = false; if (running) frame(t, 0); });
  }

  function run() {
    cancelAnimationFrame(raf);
    if (!running || document.hidden) return;
    if (reduce.matches) { redrawStill(); return; }
    last = performance.now(); raf = requestAnimationFrame(loop);
  }

  function startEngine() {
    if (running) return;
    canvas = document.createElement("canvas");
    canvas.className = "tx-universe"; canvas.setAttribute("aria-hidden", "true");
    document.body.prepend(canvas);
    ctx = canvas.getContext("2d");
    running = true; resize(); run();
  }

  function stopEngine() {
    running = false; cancelAnimationFrame(raf);
    if (canvas) { canvas.remove(); canvas = ctx = null; letters = []; stars = []; nebula = null; }
  }

  const mode = () => (root.dataset.txSky === "normal" ? "normal" : "universe");
  function sync() {
    const on = mode() === "universe";
    if (toggle) {
      toggle.setAttribute("aria-pressed", String(on));
      toggle.title = on ? "Fundo Universo ligado: clique para o fundo normal" : "Fundo normal: clique para o Universo";
    }
    on ? startEngine() : stopEngine();
  }
  if (toggle) toggle.addEventListener("click", () => {
    root.dataset.txSky = mode() === "universe" ? "normal" : "universe";
    try { localStorage.setItem("tx-sky", root.dataset.txSky); } catch (e) { /* armazenamento bloqueado: vale só nesta visita */ }
    sync();
  });

  addEventListener("pointermove", e => { pointer.cx = e.clientX; pointer.cy = e.clientY; pointer.active = e.pointerType === "mouse"; }, { passive: true });
  document.addEventListener("pointerleave", () => { pointer.active = false; });
  addEventListener("scroll", () => { if (reduce.matches) redrawStill(); }, { passive: true });
  let rt = 0;
  addEventListener("resize", () => { clearTimeout(rt); rt = setTimeout(() => { if (running) { resize(); run(); } }, 150); });
  reduce.addEventListener("change", () => { if (running) { resize(); run(); } });
  document.addEventListener("visibilitychange", () => { if (document.hidden) cancelAnimationFrame(raf); else run(); });

  sync();
})();
