"use strict";
const $ = (s) => document.querySelector(s);
const $$ = (s) => [...document.querySelectorAll(s)];
const fmt = (t) => { t = Math.max(0, t || 0); const m = Math.floor(t / 60); return `${m}:${(t - m * 60).toFixed(1).padStart(4, "0")}`; };
const esc = (s) => String(s).replace(/[&<>"]/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;" }[c]));

async function api(path, body) {
  const r = await fetch(path, body === undefined ? {} : { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(body) });
  const j = await r.json().catch(() => ({}));
  if (!r.ok || j.error) throw new Error(j.error || `HTTP ${r.status}`);
  return j;
}

function showJob(el, state) {
  el.hidden = false;
  if (state.error) { el.className = "job err"; el.textContent = state.error; return; }
  el.className = "job";
  el.innerHTML = `<div class="bar"><i style="width:${Math.round((state.progress || 0) * 100)}%"></i></div><div class="lab">${esc(state.label || "Working…")} · ${Math.round((state.progress || 0) * 100)}%</div>`;
}

async function runJob(startPromise, el) {
  try {
    const { job } = await startPromise;
    showJob(el, { progress: 0, label: "Starting…" });
    for (;;) {
      await new Promise((r) => setTimeout(r, 400));
      const j = await api(`/api/job/${job}`);
      if (j.state === "running") { showJob(el, j); continue; }
      if (j.state === "error") { showJob(el, { error: j.error }); throw new Error(j.error); }
      el.hidden = true;
      return j.result;
    }
  } catch (e) {
    showJob(el, { error: e.message });
    throw e;
  }
}

function confirmBox(title, text) {
  return new Promise((res) => {
    $("#m-title").textContent = title; $("#m-text").textContent = text; $("#modal").hidden = false;
    const done = (v) => { $("#modal").hidden = true; $("#m-yes").onclick = $("#m-no").onclick = null; res(v); };
    $("#m-yes").onclick = () => done(true); $("#m-no").onclick = () => done(false);
  });
}

async function pickFile(kind, input, suggested) {
  const r = await api("/api/pick", { kind, suggested });
  if (!r.available) { input.focus(); input.placeholder = "Type or paste the full path here"; return ""; }
  if (r.path) input.value = r.path;
  return r.path;
}

/* ---------------------------------------------------------------- tabs & status */
function showTab(name) {
  $$(".tab").forEach((b) => b.classList.toggle("active", b.dataset.tab === name));
  $$(".panel").forEach((p) => p.classList.toggle("active", p.id === name));
  if (name === "flasher") Flasher.refresh();
  if (name === "player") Player.recent();
}
$$(".tab").forEach((b) => (b.onclick = () => showTab(b.dataset.tab)));

async function status() {
  try {
    const i = await api("/api/info");
    const ff = i.ffmpeg || {};
    $("#status").innerHTML =
      (ff.error ? `<span class="chip bad" title="${esc(ff.error)}">ffmpeg missing</span>`
        : `<span class="chip ${ff.mp3 ? "ok" : "bad"}">ffmpeg ${ff.mp3 ? "ready" : "has no MP3 encoder"}</span>`) +
      `<span class="chip" title="${esc(i.workspace)}">files: ${esc(i.workspace.split(/[\\/]/).slice(-1)[0])}</span>`;
  } catch (e) { $("#status").innerHTML = `<span class="chip bad">server not reachable</span>`; }
}

/* ---------------------------------------------------------------- PLAYER */
const Player = (() => {
  const cv = $("#screen"), ctx = cv.getContext("2d");
  let meta = null, imgs = [], audio = null, playing = false, t0 = 0, tBase = 0, seekT = 0, raf = 0;

  function dur() { return meta ? Math.max(meta.frames / meta.playback_fps, audio && isFinite(audio.duration) ? audio.duration : 0) : 0; }
  function now() {
    if (!playing) return seekT;
    if (audio && !audio.paused && !audio.ended) return audio.currentTime;
    return tBase + (performance.now() - t0) / 1000;
  }
  function frameAt(t) {
    let i = Math.min(meta.frames - 1, Math.floor(t * meta.playback_fps));
    if ($("#p-hold").checked) while (i > 0 && !meta.ok[i]) i--;
    return i;
  }
  function draw() {
    if (!meta) return;
    const t = now();
    if (playing && t >= dur()) { pause(); seekT = 0; }
    const im = imgs[frameAt(t)];
    if (im && im.complete && im.naturalWidth) ctx.drawImage(im, 0, 0, 160, 128);
    $("#p-time").textContent = `${fmt(t)} / ${fmt(dur())}`;
    if (!seeking) $("#p-seek").value = Math.round((t / (dur() || 1)) * 1000);
    raf = requestAnimationFrame(draw);
  }
  function play() {
    if (!meta) return;
    playing = true; tBase = seekT; t0 = performance.now();
    if (audio) { audio.currentTime = seekT; audio.play().catch(() => {}); }
    $("#p-play").textContent = "❚❚";
  }
  function pause() {
    seekT = now(); playing = false;
    if (audio) audio.pause();
    $("#p-play").textContent = "▶";
  }
  let seeking = false;
  $("#p-seek").oninput = () => { seeking = true; seekT = ($("#p-seek").value / 1000) * dur(); if (playing) { pause(); play(); } };
  $("#p-seek").onchange = () => (seeking = false);
  $("#p-play").onclick = () => (playing ? pause() : play());
  $("#p-smooth").onchange = () => cv.classList.toggle("smooth", $("#p-smooth").checked);
  document.addEventListener("keydown", (e) => {
    if (e.code === "Space" && $("#player").classList.contains("active") && e.target.tagName !== "INPUT") { e.preventDefault(); $("#p-play").click(); }
  });

  async function open(path) {
    if (!path) return;
    if (playing) pause();
    const m = await runJob(api("/api/player/open", { path }), $("#p-job"));
    meta = m; seekT = 0;
    const stamp = Date.now();
    imgs = Array.from({ length: m.frames }, (_, i) => { const im = new Image(); im.src = `/media/frame/${i}?${stamp}`; return im; });
    if (audio) audio.pause();
    audio = new Audio(`/media/audio.mp3?${stamp}`); audio.preload = "auto";
    $("#tv-empty").hidden = true;
    $("#p-play").disabled = $("#p-seek").disabled = false;
    $("#p-info-card").hidden = false;
    $("#p-title").textContent = m.tag || m.name;
    const bad = m.frames - m.good;
    $("#p-info").innerHTML = `<dt>File</dt><dd>${esc(m.name)}</dd><dt>Length</dt><dd>${fmt(m.duration)}</dd>
      <dt>Frames</dt><dd>${m.good} clean / ${m.frames}${bad ? ` <span class="dim">(${bad} damaged)</span>` : ""}</dd>
      <dt>Audio</dt><dd>${fmt(m.audio_seconds)} · ${m.audio_kbps} kbps mono</dd>
      <dt>Largest frame</dt><dd>${m.max_frame.toLocaleString()} bytes${m.max_frame > m.frame_limit ? ` <span style="color:var(--pink)">· too big for the TV (limit ${m.frame_limit.toLocaleString()})</span>` : ""}</dd>`;
    $("#p-strip").innerHTML = m.ok.map((o) => `<i class="${o ? "g" : "b"}"></i>`).join("");
    cancelAnimationFrame(raf); draw();
  }
  $("#p-browse").onclick = async () => { const p = await pickFile("dump", $("#p-path")); if (p) open(p).catch(() => {}); };
  $("#p-open").onclick = () => open($("#p-path").value.trim()).catch(() => {});
  $("#p-tape").onclick = async () => {
    const btn = $("#p-tape"), el = $("#p-tapejob");
    btn.disabled = true;
    try {
      const port = ($("#f-port") && $("#f-port").value) || "";
      const r = await runJob(api("/api/player/from_tape", { port }), el);
      el.hidden = false; el.className = "result";
      el.innerHTML = `Read <b>${esc(r.name || r.tag || "tape")}</b> · saved as ${esc(r.path)}`;
      $("#p-path").value = r.path;
      await open(r.path);
      play();
    } catch (e) {
      el.hidden = false; el.className = "job err";
      el.textContent = e.message + (/other breakout|not answering|find/i.test(e.message) ? "" : " If the tape isn't found, try the other breakout.");
    } finally { btn.disabled = false; }
  };
  $("#p-export").onclick = async () => {
    const out = await pickFile("save_mp4", { focus() {}, set value(v) {} }, (meta?.tag || "tape") + ".mp4");
    if (!out) return;
    const r = await runJob(api("/api/player/export", { path: out }), $("#p-job")).catch(() => null);
    if (r) { const el = $("#p-job"); el.hidden = false; el.className = "result"; el.innerHTML = `Saved <b>${esc(r.path)}</b>`; }
  };
  async function recent() {
    try {
      const files = await api("/api/files");
      $("#p-recent").innerHTML = files.slice(0, 30).map((f) =>
        `<button data-p="${esc(f.path)}">${esc(f.name)}<small>${f.kind}</small></button>`).join("") || `<span class="dim">Tapes you encode or back up show up here.</span>`;
      $$("#p-recent button").forEach((b) => (b.onclick = () => { $("#p-path").value = b.dataset.p; open(b.dataset.p).catch(() => {}); }));
    } catch (e) {}
  }
  return { open, recent };
})();

/* ---------------------------------------------------------------- ENCODER */
const Encoder = (() => {
  const v = $("#e-video");
  let src = null, D = 0, tin = 0, tout = 0, maxQ90 = 25, FACTORY = 35, qAt = {}, looping = false;

  const tl = $("#e-tl");
  const x2t = (x) => Math.max(0, Math.min(D, (x / tl.clientWidth) * D));
  const t2p = (t) => `${(t / (D || 1)) * 100}%`;
  const fit = () => $("input[name=fit]:checked").value;
  const autoFps = () => $("#e-fps").value === "auto";
  // Integer header for encoding, TV rate from the backend for timing.
  const rateFor = (f) => src?.timing[f].rate ?? f;
  const frameCount = (secs, f) => Math.max(1, Math.round(secs * rateFor(f)));
  const fpsFor = (secs, n = 1) => {
    if (!src) return 10;
    for (const f of src.auto_rates) {
      const {rate, limit} = src.timing[f];
      if (secs * n <= limit / rate + 1e-9 && frameCount(secs, f) * n <= limit) return f;
    }
    return src.auto_rates[src.auto_rates.length - 1];
  };
  // As in tapefmt.plan_repeat, "max" keeps the clip's own frame rate.
  const fps = () => {
    const r = $("#e-repeat").value;
    return autoFps() ? fpsFor(tout - tin, r === "max" ? 1 : +r) : +$("#e-fps").value;
  };
  const rate = () => rateFor(fps());
  const capacity = () => src.timing[fps()].limit;
  const per = () => frameCount(tout - tin, fps());
  const reps = () => {
    const r = $("#e-repeat").value;
    return r === "max" ? Math.max(1, Math.floor(capacity() / per())) : +r;
  };
  const total = () => per() * reps() / rate();

  function layout() {
    if (!src) return;
    const clipLen = tout - tin, n = reps(), len = total();      // len = what plays on the TV
    $("#e-sel").style.left = t2p(tin); $("#e-sel").style.width = t2p(clipLen);
    $("#e-hin").style.left = t2p(tin); $("#e-hout").style.left = t2p(tout);
    $("#e-sel").classList.toggle("over", per() * n > capacity());
    let note = `${fmt(tin)} → ${fmt(tout)}  (${clipLen.toFixed(1)} s${n > 1 ? ` × ${n} = ${len.toFixed(1)} s` : ""})`;
    $("#e-clip").textContent = note;
    const capEl = $("#e-cap");
    const correction = rate() === fps() ? "" : ` (${rate().toFixed(2)} fps on TV)`;
    $("#e-fpsnote").textContent = (autoFps() ? `→ ${fps()} fps` : "") + correction + (len > src.full_audio_seconds + 1e-9 ? " · 24 kbps audio" : "");
    $("#e-repnote") && ($("#e-repnote").textContent = n > 1 ? `plays ${n}× (${len.toFixed(1)} s in total)` : "");
    // rough quality the clip will land at
    let qNote = "full quality";
    if (len > maxQ90 * 1.02) {
      const qs = Object.keys(qAt).map(Number).sort((a, b) => b - a);
      const q = qs.find((k) => len <= qAt[k] * 1.02);
      qNote = q ? `quality about ${q}` : "very low quality";
    }
    const longNote = len > FACTORY + 0.01 ? ` · <span style="color:var(--sun1)">longer than any factory tape (${FACTORY} s): experimental</span>` : "";
    if (per() * n > capacity()) capEl.innerHTML = `<span style="color:var(--pink)">too long: at ${fps()} fps a tape holds at most ${(capacity() / rate()).toFixed(2)} s (${capacity()} frames)${n > 1 ? " — repeat it fewer times" : ""}${!autoFps() && fps() > 2 ? " or try Auto / a lower frame rate" : ""}</span>`;
    else if (len > maxQ90 * 1.02 && !Object.values(qAt).some((s) => len <= s * 1.02)) capEl.innerHTML = `<span style="color:var(--pink)">probably too long even at the lowest quality${fps() > 2 ? " — try a lower frame rate" : ""}</span>${longNote}`;
    else if (len > maxQ90 * 1.02) capEl.innerHTML = `<span style="color:var(--sun1)">${qNote}: picture quality will be lowered to fit</span>${longNote}`;
    else capEl.innerHTML = `about <b>${maxQ90.toFixed(0)} s</b> at full quality ✓${longNote}`;
    guide();
  }
  function guide() {
    const g = $("#e-frame");
    if (!v.videoWidth || fit() !== "crop") { g.style.display = "none"; return; }
    const W = v.clientWidth, H = v.clientHeight, ar = v.videoWidth / v.videoHeight;
    let vw = W, vh = W / ar; if (vh > H) { vh = H; vw = H * ar; }
    const ox = (W - vw) / 2, oy = (H - vh) / 2, tar = 160 / 128;
    let bw = vw, bh = vw / tar; if (bh > vh) { bh = vh; bw = vh * tar; }
    Object.assign(g.style, { display: "block", left: `${ox + (vw - bw) / 2}px`, top: `${oy + (vh - bh) / 2}px`, width: `${bw}px`, height: `${bh}px` });
  }
  window.addEventListener("resize", guide);
  $$("input[name=fit]").forEach((r) => (r.onchange = () => { guide(); estimate(); drawTape(true); }));
  $("#e-fps").onchange = () => { estimate(); drawTape(true); };
  $$("input[name=layout]").forEach((r) => (r.onchange = () => estimate()));

  async function estimate() {
    if (!src) return;
    $("#e-cap").textContent = "measuring…";
    try {
      const len = Math.max(1, tout - tin);
      const r = await api("/api/encoder/estimate", { start: tin, duration: len, total: total(), fit: fit(), fps: fps(), layout: $("input[name=layout]:checked").value });
      maxQ90 = r.max_seconds_q90; FACTORY = r.factory_max || FACTORY; qAt = r.seconds_at_q || {};
    } catch (e) {}
    layout();
    drawTape(true);
  }

  async function load(path) {
    if (!path) return;
    $("#e-trim").hidden = $("#e-go").hidden = true; $("#e-result").hidden = true;
    const r = await runJob(api("/api/encoder/load", { path }), $("#e-job"));
    src = r; D = r.duration;
    v.src = `${r.preview}?${Date.now()}`;
    $("#e-src").textContent = r.name; $("#e-len").textContent = fmt(D);
    $("#e-name").value = r.name.replace(/\.[^.]+$/, "").slice(0, 40);
    tin = 0; tout = Math.min(D, 30);
    $("#e-trim").hidden = $("#e-go").hidden = false;
    layout();
    await estimate();
    if (total() > maxQ90 && $("#e-repeat").value !== "max") { tout = Math.min(D, tin + Math.max(1, Math.floor(maxQ90 / reps()))); layout(); }
  }
  $("#e-browse").onclick = async () => { const p = await pickFile("video", $("#e-path")); if (p) load(p).catch(() => {}); };
  $("#e-load").onclick = () => load($("#e-path").value.trim()).catch(() => {});

  // timeline dragging
  let drag = null;
  $("#e-hin").onpointerdown = (e) => { drag = "in"; e.stopPropagation(); tl.setPointerCapture(e.pointerId); };
  $("#e-hout").onpointerdown = (e) => { drag = "out"; e.stopPropagation(); tl.setPointerCapture(e.pointerId); };
  tl.onpointerdown = (e) => { if (!drag) { v.currentTime = x2t(e.offsetX); drag = "seek"; tl.setPointerCapture(e.pointerId); } };
  tl.onpointermove = (e) => {
    if (!drag) return;
    const t = x2t(e.clientX - tl.getBoundingClientRect().left);
    if (drag === "in") { tin = Math.min(t, tout - 1); v.currentTime = tin; }
    else if (drag === "out") { tout = Math.max(t, tin + 1); v.currentTime = tout; }
    else v.currentTime = t;
    layout();
  };
  tl.onpointerup = () => { if (drag === "in" || drag === "out") estimate(); drag = null; };

  v.ontimeupdate = () => {
    { const f = +$("#e-fade").value, t = v.currentTime; v.volume = (!f || t <= tout - f || t > tout) ? 1 : Math.max(0, (tout - t) / f); }
    $("#e-head").style.left = t2p(v.currentTime);
    $("#e-now").textContent = fmt(v.currentTime);
    if (looping && v.currentTime >= tout) { v.currentTime = tin; }
  };
  v.onloadedmetadata = () => { guide(); drawTape(true); };

  // ---- tape view: draw the clip exactly as it will be encoded (160x128, framing, frame rate, ~quality)
  const tc = $("#e-tape"), tctx = tc.getContext("2d");
  const work = document.createElement("canvas"); work.width = 160; work.height = 128;
  const wctx = work.getContext("2d");
  let tapeView = true, lastIdx = -1, busy = false, pending = false;
  function estQ() {
    const len = Math.max(1, total());
    if (len <= maxQ90 * 1.02) return 90;
    const qs = Object.keys(qAt).map(Number).sort((a, b) => b - a);
    return qs.find((k) => len <= qAt[k] * 1.02) || 12;
  }
  function fadeLevel() {            // 1 = full picture/volume, 0 = black/silent (fade-out at the clip's end)
    const f = +$("#e-fade").value, t = tin + Math.floor((v.currentTime - tin) * rate() + 1e-6) / rate();
    if (!f || t <= tout - f || t > tout) return 1;     // only inside the clip's last f seconds
    return Math.max(0, (tout - t) / f);
  }
  function frameRect() {            // same maths as the encoder's ffmpeg filters
    const vw = v.videoWidth, vh = v.videoHeight, mode = fit();
    if (mode === "stretch") return { sx: 0, sy: 0, sw: vw, sh: vh, dx: 0, dy: 0, dw: 160, dh: 128 };
    if (mode === "fit") {
      const s = Math.min(160 / vw, 128 / vh), dw = Math.round(vw * s), dh = Math.round(vh * s);
      return { sx: 0, sy: 0, sw: vw, sh: vh, dx: Math.floor((160 - dw) / 2), dy: Math.floor((128 - dh) / 2), dw, dh };
    }
    const s = Math.max(160 / vw, 128 / vh), sw = 160 / s, sh = 128 / s;   // fill: cover, then crop the middle
    return { sx: (vw - sw) / 2, sy: (vh - sh) / 2, sw, sh, dx: 0, dy: 0, dw: 160, dh: 128 };
  }
  async function drawTape(force) {
    if (!tapeView || !v.videoWidth) return;
    const idx = Math.floor((v.currentTime - tin) * rate() + 1e-6);
    if (!force && idx === lastIdx) return;
    if (busy) { pending = true; return; }
    busy = true; lastIdx = idx;
    try {
      const r = frameRect();
      wctx.fillStyle = "#000"; wctx.fillRect(0, 0, 160, 128);
      wctx.imageSmoothingEnabled = true; wctx.imageSmoothingQuality = "high";
      wctx.drawImage(v, r.sx, r.sy, r.sw, r.sh, r.dx, r.dy, r.dw, r.dh);
      const fo = fadeLevel();
      if (fo < 1) { wctx.fillStyle = `rgba(0,0,0,${1 - fo})`; wctx.fillRect(0, 0, 160, 128); }
      if ($("#e-jpeg").checked) {
        const blob = await new Promise((res) => work.toBlob(res, "image/jpeg", estQ() / 100));
        const bmp = await createImageBitmap(blob);
        tctx.drawImage(bmp, 0, 0); bmp.close && bmp.close();
      } else tctx.drawImage(work, 0, 0);
    } catch (e) { /* frame not ready yet */ }
    busy = false;
    if (pending) { pending = false; drawTape(true); }
    tapeInfo();
  }
  function tapeInfo() {
    const names = { crop: "Fill (cropped)", fit: "Fit (black bars)", stretch: "Stretch" };
    $("#e-tapeinfo").textContent = tapeView
      ? `What gets encoded: 160×128 · ${names[fit()]} · ${fps()} fps${reps() > 1 ? ` · plays ${reps()}× (${total().toFixed(1)} s)` : ""}${+$("#e-fade").value ? ` · ${$("#e-fade").value} s fade-out${reps() > 1 ? " on the last pass" : ""}` : ""}${$("#e-jpeg").checked ? ` · quality about ${estQ()} (approximate)` : ""}`
      : "Original video. The dashed box shows what Fill keeps.";
  }
  function tick() { drawTape(false); (v.requestVideoFrameCallback ? v.requestVideoFrameCallback(tick) : requestAnimationFrame(tick)); }
  if (v.requestVideoFrameCallback) v.requestVideoFrameCallback(tick); else requestAnimationFrame(tick);
  v.addEventListener("seeked", () => drawTape(true));
  v.addEventListener("loadeddata", () => drawTape(true));
  function setView(tape) {
    tapeView = tape;
    $("#e-view-tape").classList.toggle("on", tape); $("#e-view-orig").classList.toggle("on", !tape);
    $("#e-tv").hidden = !tape; $("#e-orig").hidden = tape; $("#e-jpeg-wrap").hidden = !tape;
    if (tape) drawTape(true); else requestAnimationFrame(() => requestAnimationFrame(guide));
    tapeInfo();
  }
  $("#e-view-tape").onclick = () => setView(true);
  $("#e-view-orig").onclick = () => setView(false);
  $("#e-jpeg").onchange = () => drawTape(true);
  $("#e-fade").onchange = () => drawTape(true);
  $("#e-repeat").onchange = () => { layout(); estimate(); drawTape(true); };
  v.onplay = () => ($("#e-play").textContent = "❚❚");
  v.onpause = () => ($("#e-play").textContent = "▶");
  $("#e-play").onclick = () => { looping = false; v.paused ? v.play() : v.pause(); };
  $("#e-loop").onclick = () => { looping = true; v.currentTime = tin; v.play(); };
  $("#e-setin").onclick = () => { tin = Math.min(v.currentTime, tout - 1); layout(); estimate(); };
  $("#e-setout").onclick = () => { tout = Math.max(v.currentTime, tin + 1); layout(); estimate(); };
  $("#e-maxlen").onclick = () => { tout = Math.min(D, tin + Math.max(1, Math.floor(maxQ90 / ($("#e-repeat").value === "max" ? 1 : reps())))); layout(); estimate(); };

  $("#e-encode").onclick = async () => {
    v.pause();
    $("#e-result").hidden = true;
    if (per() * reps() > capacity()) { const el = $("#e-job2"); el.hidden = false; el.className = "job err"; el.textContent = `At ${fps()} fps a tape holds at most ${(capacity() / rate()).toFixed(2)} seconds${reps() > 1 ? ` (this is ${reps()} × ${(tout - tin).toFixed(1)} s)` : ""}. Drag the end handle in${reps() > 1 ? ", repeat it fewer times" : ""}${!autoFps() && fps() > 2 ? " or pick Auto / a lower frame rate" : ""}.`; return; }
    const body = { start: tin, duration: tout - tin, fit: fit(), fps: fps(), repeat: $("#e-repeat").value, fade_out: +$("#e-fade").value, layout: $("input[name=layout]:checked").value, normalize: $("#e-norm").checked,
                   title: +$("#e-title").value || 21, name: $("#e-name").value };
    $("#e-encode").disabled = true;
    try {
      const r = await runJob(api("/api/encoder/encode", body), $("#e-job2"));
      const el = $("#e-result");
      el.hidden = false;
      el.className = "result" + (r.quality < 90 || r.risky ? " warn" : "");
      el.innerHTML = `<div>Saved <b>${esc(r.name)}</b> · ${r.seconds} s · ${r.frames} frames at ${r.fps} fps · ${r.audio_kbps} kbps audio · picture quality ${r.quality}${r.quality < 90 ? " (lowered to fit)" : ""} · largest frame ${r.max_frame.toLocaleString()} bytes · ${r.free_kb} KB free</div>
        ${r.layout === "compact" ? `<div class="dim" style="margin-top:6px;color:var(--sun1)">Compact layout: factory-style placement with the recovered keystream. Not tested on a TV yet; tell us how it plays!</div>` : ""}
        ${r.repeat > 1 ? `<div class="dim" style="margin-top:6px">The ${r.clip_seconds} s clip plays ${r.repeat} times in a row (${r.seconds} s in total).</div>` : ""}
        ${r.fps !== 10 ? `<div class="dim" style="margin-top:6px">The ${r.fps} fps setting plays at about ${src.timing[r.fps].rate.toFixed(2)} fps on the TV.</div>` : ""}
        ${r.risky ? `<div class="dim" style="margin-top:6px">${r.risky} of ${r.frames} frames sit on parts of the tape where the scrambling key isn't fully confirmed yet. They may show small glitches on the TV.</div>` : `<div class="dim" style="margin-top:6px">Every frame is laid out around the unconfirmed parts of the tape.${r.squeezed ? ` ${r.squeezed} frame(s) had to be made lower quality to squeeze between them.` : ""}</div>`}
        <div class="row"><button class="btn ghost" id="e-toplayer">▶ Preview in Player</button><button class="btn hot" id="e-toflash">⚡ Send to Flasher</button></div>`;
      $("#e-toplayer").onclick = () => { showTab("player"); $("#p-path").value = r.path; Player.open(r.path).catch(() => {}); };
      $("#e-toflash").onclick = () => { Flasher.select(r.path); showTab("flasher"); };
    } catch (e) {} finally { $("#e-encode").disabled = false; }
  };
  return {};
})();

/* ---------------------------------------------------------------- FLASHER */
const Flasher = (() => {
  let wanted = null;
  async function refresh() {
    try {
      const files = await api("/api/files");
      const sel = $("#f-file"), cur = wanted || sel.value;
      sel.innerHTML = files.map((f) => `<option value="${esc(f.path)}">${esc(f.name)} — ${f.kind}</option>`).join("") || `<option value="">(no tape images yet: encode one first)</option>`;
      if (cur && ![...sel.options].some((o) => o.value === cur)) sel.insertAdjacentHTML("afterbegin", `<option value="${esc(cur)}">${esc(cur.split(/[\\/]/).pop())}</option>`);
      if (cur) sel.value = cur;
      wanted = null;
      info();
    } catch (e) {}
    try {
      const ports = await api("/api/ports");
      const ps = $("#f-port"), cur = ps.value;
      ps.innerHTML = `<option value="">Auto (RP2040)</option>` + ports.map((p) => `<option value="${esc(p.device)}">${esc(p.device)}${p.rp2040 ? " · RP2040" : ""}</option>`).join("");
      ps.value = cur;
    } catch (e) {}
  }
  function info() {
    const f = $("#f-file").value;
    $("#f-fileinfo").textContent = f ? f : "";
  }
  $("#f-file").onchange = info;
  $("#f-browse").onclick = async () => {
    const r = await api("/api/pick", { kind: "image" });
    if (r.path) { wanted = r.path; refresh(); }
  };
  function select(p) { wanted = p; }

  function tryOther(el, msg) {
    el.hidden = false; el.className = "result err";
    el.innerHTML = `<div>${esc(msg)}</div><div style="margin-top:8px"><b>Try the other version:</b> move the tape to the other breakout board, then press the button again.</div>`;
  }

  $("#f-detect").onclick = async () => {
    $("#f-chip").className = "chip"; $("#f-chip").textContent = "checking…";
    try {
      const r = await runJob(api("/api/flasher/detect", { port: $("#f-port").value }), $("#f-job"));
      $("#f-chip").className = "chip ok"; $("#f-chip").textContent = `found: ${r.name}`;
    } catch (e) { $("#f-chip").className = "chip bad"; $("#f-chip").textContent = "no tape"; tryOther($("#f-result"), e.message); }
  };
  $("#f-flash").onclick = async () => {
    const path = $("#f-file").value;
    if (!path) return;
    const doBk = $("#f-dobackup").checked;
    const ok = await confirmBox("Overwrite this tape?", `This replaces everything on the connected tape with "${path.split(/[\\/]/).pop()}". ` +
      (doBk ? "The current contents are backed up first." : "Backup is OFF: what's on the tape now will be gone for good."));
    if (!ok) return;
    $("#f-result").hidden = true;
    $("#f-flash").disabled = $("#f-backup").disabled = true;
    try {
      const r = await runJob(api("/api/flasher/flash", { path, port: $("#f-port").value, backup: doBk }), $("#f-job"));
      const el = $("#f-result"); el.hidden = false; el.className = "result";
      el.innerHTML = r.written === 0 ? `<b>Nothing to do:</b> ${esc(r.note)}`
        : `<b>Done!</b> Wrote and verified ${r.written} sectors. Pop the tape in the TV and press play.${r.backup ? `<div class="dim" style="margin-top:6px">Old contents saved as ${esc(r.backup)}</div>` : ""}`;
    } catch (e) { tryOther($("#f-result"), e.message); }
    finally { $("#f-flash").disabled = $("#f-backup").disabled = false; }
  };
  $("#f-backup").onclick = async () => {
    const out = $("#b-result"); out.hidden = true;
    $("#f-flash").disabled = $("#f-backup").disabled = true;
    try {
      const r = await runJob(api("/api/flasher/backup", { port: $("#f-port").value }), $("#b-job"));
      out.hidden = false; out.className = "result";
      const what = r.custom ? "One of your own encodes" : r.known ? `Show ${esc(r.tag || "")}` : r.tag ? `Factory title <b>${esc(r.tag)}</b> (not named yet)` : "Couldn't read a title from this tape";
      out.innerHTML = `<div class="row" style="align-items:flex-start;gap:14px">
          ${r.thumb ? `<img src="${r.thumb}" alt="" style="width:160px;border-radius:8px;border:1px solid var(--line)">` : ""}
          <div style="flex:1">
            <div><b>Backed up.</b> ${what}${r.seconds ? ` · ${r.seconds} s · ${r.frames} frames` : ""}</div>
            <div class="dim" style="margin:6px 0">Saved as <b id="b-path">${esc(r.path)}</b></div>
            ${r.custom ? "" : `<div class="row tight"><input id="b-name" placeholder="Name this tape, e.g. Saved by the Bell" value="${r.known ? esc(r.name) : ""}" style="flex:1">
              <button class="btn ghost" id="b-save">${r.known ? "Rename" : "Save name"}</button></div>
              <div class="dim" style="margin-top:4px">${r.tag ? `The name is remembered for ${esc(r.tag)}, so future backups of this show are named automatically.` : ""}</div>`}
            <div class="row" style="margin-top:8px"><button class="btn ghost" id="b-play">▶ Open in Player</button></div>
          </div></div>`;
      let path = r.path;
      $("#b-play").onclick = () => { showTab("player"); $("#p-path").value = path; Player.open(path).catch(() => {}); };
      const save = $("#b-save");
      if (save) save.onclick = async () => {
        try {
          const n = await api("/api/backup/name", { path, tag: r.tag, name: $("#b-name").value });
          path = n.path; $("#b-path").textContent = n.path; save.textContent = "Saved ✓"; refresh();
        } catch (e) { alert(e.message); }
      };
      refresh();
    } catch (e) { tryOther(out, e.message); }
    finally { $("#f-flash").disabled = $("#f-backup").disabled = false; }
  };
  return { refresh, select };
})();

status();
Player.recent();

// ---------------------------------------------------------------------------------------------- About
$("#about-btn").onclick = (e) => { e.stopPropagation(); $("#about").hidden = false; };
$("#about-close").onclick = () => ($("#about").hidden = true);
$("#about").onclick = (e) => { if (e.target.id === "about") $("#about").hidden = true; };
document.addEventListener("keydown", (e) => { if (e.key === "Escape") $("#about").hidden = true; });
