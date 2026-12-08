// build-template.mjs — 运动教学视频字幕动效生成器模板
// 用法: node build.mjs          → public/index.html (1080×1920)
//       node build.mjs --k=2    → public/index-4k.html (2160×3840)
// 只需替换四个数据表(EDIT/S2/CIRCLES/STEPS)与片头卡内容; 结构勿动
import fs from "node:fs";
import path from "node:path";
import { fileURLToPath } from "node:url";

const __dirname = path.dirname(fileURLToPath(import.meta.url));
const K = process.argv.includes("--k=2") ? 2 : 1;
const W = 1080 * K, H = 1920 * K;
const DURATION = 129.75; // ← clamp 到 metadata.json duration
const FPS = 30;
const px = (n) => `${Math.round(n * K)}px`;

const captions = JSON.parse(fs.readFileSync(path.join(__dirname, "captions.json"), "utf8"));

// ===================== 数据表(唯一事实源, 按项目替换) =====================
// EDIT: 逐句字幕处理; text=替换显示文本(剔错词/语气词), kw=行内红词, rows=双行断句
const EDIT = {
  4:  { kw: "反提" },
  27: { text: "并手结束", kw: "并手" },
  29: { rows: ["我觉得比较难的地方是", "过去到那"] },
  37: { text: "这里要 pinch", kw: "pinch" },
};
const SKIP_S1 = new Set([22, 50]); // 由 S2 替代整句的行

// S2 考点红词(≤6 次): ctx=语境行(仅当该行无 S1 时用); breath:true 表示与 M5 画面呼吸同帧触发
const S2 = [
  { t0: 4.8, t1: 7.8, ctx: null, word: "反提", x: 774, y: 768, fs: 110 },
  { t0: 55.2, t1: 57.9, ctx: "这个时候", word: "倒重心", x: 540, y: 1400, fs: 100, breath: true },
];

// M3 圈注: cx/cy=圈心(1080 基准), r=半径, tr=轨道(同轨时间窗不可重叠)
const CIRCLES = [
  { id: "c-wide",  t0: 8.8,  t1: 10.3, cx: 454, cy: 1152, r: 110, tr: 5 },
  { id: "c-pinch", t0: 97.9, t1: 100.5, cx: 275, cy: 576, r: 105, tr: 5 },
];

// S4 步骤角标([时间, 文本], 首次 M4 入场, 后续 M6 换字)
const STEPS = [
  [4.8, "STEP 01/12 · 反提起步"],
  [8.3, "STEP 02/12 · 往左顶"],
];

// S3 术语标签(新术语首现才贴; 不需要则置 null)
const TERM_CHIP = { t0: 95.9, t1: 100.5, term: "PINCH", note: "捏点 · 指力锁定", x: 540, y: 1380 };

// 角标可见窗口 / REPLAY tag(可置 null)
const BADGE = { t0: 4.8, t1: 70.8 };
const REPLAY = { t0: 80.1, t1: 123.4, text: "REPLAY · 第二趟精讲" };

// 片头卡(可置 null 关闭)
const TITLE_CARD = {
  t0: 0.2, t1: 4.6, fade: 0.3,
  title: "保姆级 V3 精讲",
  tag: "mellow 七月 · 红色 V3",
  chip: "本期 12 步拆解",
  phrase: ["考验脚法", "的时候到了"], // 右下两行, 带红圈
};
// ========================================================================

const esc = (s) => s.replace(/&/g, "&amp;").replace(/</g, "&lt;").replace(/>/g, "&gt;");
function rowTspans(row, kw) {
  if (!kw || !row.includes(kw)) return esc(row);
  const [a, b] = row.split(kw);
  return `${esc(a)}<tspan fill="#f04438">${esc(kw)}</tspan>${esc(b)}`;
}
const els = []; const gsap = [];
const addEl = (id, cls, start, dur, track, style, html) => els.push({ id, cls, start, dur, track, style, html });
const q = (t) => Math.round(t * FPS) / FPS;
const CIRCLE_PATH = "M50,6 C78,5 96,22 95,48 C94,76 74,95 48,94 C22,93 5,74 6,47 C7,21 26,7 50,6 Z";

// ---- S1 字幕 ----
for (const c of captions) {
  if (SKIP_S1.has(c.idx)) continue;
  const e = EDIT[c.idx] || {};
  const rows = e.rows || [e.text ?? c.text];
  const id = `cap-${String(c.idx).padStart(2, "0")}`;
  const baselines = rows.length === 1 ? [170] : [95, 185];
  const texts = rows.map((r, i) =>
    `<text x="${540 * K}" y="${baselines[i] * K}" text-anchor="middle" class="ct">${rowTspans(r, rows.length === 1 ? e.kw : null)}</text>`);
  const svg = `<svg viewBox="0 0 ${1080 * K} ${240 * K}" width="${1080 * K}" height="${240 * K}" xmlns="http://www.w3.org/2000/svg">${texts.join("")}</svg>`;
  addEl(id, "cap", c.start, c.end - c.start, 3, `left:0;top:${px(1420)};width:${px(1080)};height:${px(240)};`, svg);
  gsap.push(`tl.fromTo('#${id} svg', {opacity:0, y:${16 * K}, scale:0.94}, {opacity:1, y:0, scale:1, duration:0.24, ease:'back.out(1.4)'}, ${q(c.start)});`);
}

// ---- S2 红词 ----
S2.forEach((s, i) => {
  const id = `s2-${i}`;
  const w = (s.word.length * s.fs + 80) * K, h = (s.fs * 1.6 + (s.ctx ? 70 : 0)) * K;
  const ctxRow = s.ctx ? `<text x="${w / 2}" y="${58 * K}" text-anchor="middle" class="s2ctx">${esc(s.ctx)}</text>` : "";
  const wordY = (s.ctx ? 70 + s.fs * 1.15 : s.fs * 1.15) * K;
  const html = `<svg viewBox="0 0 ${w} ${h}" width="${w}" height="${h}" xmlns="http://www.w3.org/2000/svg">${ctxRow}<text x="${w / 2}" y="${wordY}" text-anchor="middle" class="s2w" font-size="${s.fs * K}">${esc(s.word)}</text></svg>`;
  addEl(id, "s2", s.t0, s.t1 - s.t0, 4, `left:${s.x * K - w / 2}px;top:${s.y * K - h / 2}px;width:${w}px;height:${h}px;`, html);
  gsap.push(`tl.fromTo('#${id} svg', {opacity:0, scale:2.1, rotation:-7},{keyframes:[{opacity:1, scale:0.94, rotation:1, duration:0.21},{scale:1.05, rotation:-0.5, duration:0.076},{scale:1, rotation:0, duration:0.095}], ease:'power2.in'}, ${q(s.t0)});
  tl.to('#${id}', {opacity:0, duration:0.18}, ${q(s.t1 - 0.18)});`);
});

// ---- M5 画面呼吸(与指定 S2 同帧) ----
for (const t of S2.filter(s => s.breath).map(s => s.t0)) {
  gsap.push(`tl.to('#video-wrap', {scale:1.055, duration:0.09, ease:'power2.out', transformOrigin:'50% 50%'}, ${q(t)});
  tl.to('#video-wrap', {scale:1.02, duration:0.11, ease:'power2.out'}, ${q(t + 0.09)});
  tl.to('#video-wrap', {scale:1, duration:0.35, ease:'power2.inOut'}, ${q(t + 2.4)});`);
}

// ---- M3 圈注 ----
for (const c of CIRCLES) {
  const d = (c.r * 2 + 48) * K;
  const html = `<svg viewBox="0 0 100 100" width="${d}" height="${d}" preserveAspectRatio="none" xmlns="http://www.w3.org/2000/svg"><path class="circ" pathLength="100" d="${CIRCLE_PATH}"/></svg>`;
  addEl(c.id, "circle", c.t0, c.t1 - c.t0, c.tr, `left:${c.cx * K - d / 2}px;top:${c.cy * K - d / 2}px;width:${d}px;height:${d}px;`, html);
  gsap.push(`tl.fromTo('#${c.id} .circ', {strokeDasharray:100, strokeDashoffset:100}, {strokeDashoffset:0, duration:0.6, ease:'power1.out'}, ${q(c.t0 + 0.1)});
  tl.to('#${c.id}', {opacity:0, duration:0.24}, ${q(c.t1 - 0.24)});`);
}

// ---- S4 角标 ----
if (BADGE && STEPS.length) {
  addEl("badge", "badge-host", BADGE.t0, BADGE.t1 - BADGE.t0, 7, `left:${px(72)};top:${px(262)};`,
    `<div class="badge"><span class="badge-txt" id="badge-txt">${STEPS[0][1]}</span><span class="badge-wipe" id="badge-wipe"></span></div>`);
  gsap.push(`tl.fromTo('#badge .badge', {opacity:0, scale:0.5, rotation:-14}, {keyframes:[{opacity:1,scale:1.1,rotation:3,duration:0.21},{scale:1,rotation:-1.5,duration:0.09}], ease:'back.out(1.4)'}, ${q(BADGE.t0)});`);
  for (let i = 1; i < STEPS.length; i++) {
    const t = STEPS[i][0];
    gsap.push(`tl.fromTo('#badge-wipe', {scaleX:0, transformOrigin:'0% 50%'}, {scaleX:1, duration:0.2, ease:'power3.inOut'}, ${q(t)});
    tl.set('#badge-txt', {innerHTML:${JSON.stringify(STEPS[i][1])}}, ${q(t + 0.2)});
    tl.to('#badge-wipe', {scaleX:0, transformOrigin:'100% 50%', duration:0.25, ease:'power3.inOut'}, ${q(t + 0.24)});`);
  }
  gsap.push(`tl.to('#badge', {opacity:0, duration:0.3}, ${q(BADGE.t1 - 0.3)});`);
}

// ---- REPLAY tag ----
if (REPLAY) {
  addEl("replay", "badge-host", REPLAY.t0, REPLAY.t1 - REPLAY.t0, 7, `left:${px(72)};top:${px(262)};`,
    `<div class="badge replay-badge"><span class="badge-txt">${REPLAY.text}</span></div>`);
  gsap.push(`tl.fromTo('#replay .badge', {opacity:0, scale:0.5, rotation:-14}, {keyframes:[{opacity:1,scale:1.1,rotation:3,duration:0.21},{scale:1,rotation:-1.5,duration:0.09}], ease:'back.out(1.4)'}, ${q(REPLAY.t0)});
  tl.to('#replay', {opacity:0, duration:0.3}, ${q(REPLAY.t1 - 0.3)});`);
}

// ---- S3 术语 chip ----
if (TERM_CHIP) {
  const chipW = 340 * K, chipH = 108 * K;
  addEl("chip-term", "chip", TERM_CHIP.t0, TERM_CHIP.t1 - TERM_CHIP.t0, 6,
    `left:${TERM_CHIP.x * K - chipW / 2}px;top:${TERM_CHIP.y * K - chipH / 2}px;width:${chipW}px;height:${chipH}px;`,
    `<div class="term-chip"><b>${esc(TERM_CHIP.term)}</b><small>${esc(TERM_CHIP.note)}</small></div>`);
  gsap.push(`tl.fromTo('#chip-term .term-chip', {opacity:0, scale:0.5, rotation:-14}, {keyframes:[{opacity:1,scale:1.1,rotation:3,duration:0.21},{scale:1,rotation:-1.5,duration:0.09}], ease:'back.out(1.4)'}, ${q(TERM_CHIP.t0)});
  tl.to('#chip-term', {opacity:0, duration:0.24}, ${q(TERM_CHIP.t1 - 0.24)});`);
}

// ---- 片头卡 ----
if (TITLE_CARD) {
  const T = TITLE_CARD;
  const html = `
  <div class="tc-title mk" id="tc-1">${esc(T.title)}</div>
  <div class="tc-tagrow">
    <span class="tc-tag tag-w" id="tc-2">${esc(T.tag)}</span>
    <span class="tc-chip" id="tc-3">${esc(T.chip)}</span>
  </div>
  <div class="tc-phrase" id="tc-4">
    <svg viewBox="0 0 ${500 * K} ${230 * K}" width="${500 * K}" height="${230 * K}" xmlns="http://www.w3.org/2000/svg">
      <path class="circ tc-circ" pathLength="100" d="${CIRCLE_PATH}" transform="translate(${220 * K},${10 * K}) scale(${3.1 * K},${2.14 * K})"/>
      <text x="${490 * K}" y="${80 * K}" text-anchor="end" class="tcp">${esc(T.phrase[0])}</text>
      <text x="${490 * K}" y="${185 * K}" text-anchor="end" class="tcp">${esc(T.phrase[1])}</text>
    </svg>
  </div>`;
  addEl("titlecard", "titlecard", T.t0, T.t1 - T.t0, 8, `left:0;top:0;width:${px(1080)};height:${px(1920)};`, html);
  gsap.push(`tl.fromTo('#tc-1', {opacity:0, y:${16 * K}, scale:0.94}, {opacity:1, y:0, scale:1, duration:0.38, ease:'back.out(1.4)'}, ${q(T.t0 + 0.1)});
  tl.fromTo('#tc-2', {opacity:0, scale:0.5, rotation:-14}, {keyframes:[{opacity:1,scale:1.1,rotation:3,duration:0.21},{scale:1,rotation:-0.6,duration:0.09}], ease:'back.out(1.4)'}, ${q(T.t0 + 0.55)});
  tl.fromTo('#tc-3', {opacity:0, scale:0.5, rotation:-14}, {keyframes:[{opacity:1,scale:1.1,rotation:3,duration:0.21},{scale:1,rotation:-1.5,duration:0.09}], ease:'back.out(1.4)'}, ${q(T.t0 + 0.8)});
  tl.fromTo('#tc-4', {opacity:0, y:${16 * K}, scale:0.94}, {opacity:1, y:0, scale:1, duration:0.38, ease:'back.out(1.4)'}, ${q(T.t0 + 1.15)});
  tl.fromTo('#tc-4 .tc-circ', {strokeDasharray:100, strokeDashoffset:100}, {strokeDashoffset:0, duration:0.6, ease:'power1.out'}, ${q(T.t0 + 1.55)});
  tl.to('#titlecard', {opacity:0, duration:${T.fade}}, ${q(T.t1 - T.fade)});`);
}

// ---- 输出 ----
const elsHtml = els.map((e) => `
    <div id="${e.id}" class="${e.cls} clip" data-start="${e.start.toFixed(4)}" data-duration="${e.dur.toFixed(4)}" data-track-index="${e.track}" style="position:absolute;${e.style}">${e.html}</div>`).join("");

const html = `<!doctype html>
<html lang="zh-CN">
<head>
<meta charset="utf-8" />
<style>
@font-face { font-family:"Noto Sans SC"; src:url("fonts/NotoSansSC-VF.ttf") format("truetype-variations"); font-weight:100 900; font-display:block; }
@font-face { font-family:"Inter"; src:url("fonts/Inter-700-latin.woff2") format("woff2"); font-weight:700; font-display:block; }
:root { --ink:#17171c; --accent:#f04438; --accent-dk:#c02a24; --teal:#93d2c6; }
* { box-sizing:border-box; }
html, body { margin:0; padding:0; width:100%; height:100%; overflow:hidden; background:#000;
  font-family:"Noto Sans SC","Inter",ui-sans-serif,system-ui,sans-serif; }
#stage { position:relative; width:100%; height:100%; overflow:hidden; }
#video-wrap { position:absolute; left:0; top:0; width:${px(1080)}; height:${px(1920)}; overflow:hidden; }
#video-wrap video { width:100%; height:100%; object-fit:cover; }
.cap, .s2, .circle, .chip, .badge-host, .titlecard { pointer-events:none; }
.ct { font-family:"Noto Sans SC"; font-weight:700; font-size:${52 * K}px; fill:#fff;
  stroke:var(--ink); stroke-width:${8 * K}px; paint-order:stroke; stroke-linejoin:round; letter-spacing:${1 * K}px; }
.s2ctx { font-family:"Noto Sans SC"; font-weight:700; font-size:${40 * K}px; fill:#fff;
  stroke:var(--ink); stroke-width:${7 * K}px; paint-order:stroke; stroke-linejoin:round; }
.s2w { font-family:"Noto Sans SC"; font-weight:900; fill:var(--accent);
  stroke:var(--ink); stroke-width:${10 * K}px; paint-order:stroke; stroke-linejoin:round; letter-spacing:${-2 * K}px; }
.circ { fill:none; stroke:var(--accent); stroke-width:6; stroke-linecap:round; }
.badge { position:relative; display:inline-block; background:#fff; color:var(--accent-dk);
  font-family:"Inter","Noto Sans SC",monospace; font-weight:700; font-size:${26 * K}px; letter-spacing:${2.6 * K}px;
  padding:${8 * K}px ${18 * K}px; border-radius:${14 * K}px ${36 * K}px ${14 * K}px ${36 * K}px/${36 * K}px ${14 * K}px ${36 * K}px ${14 * K}px;
  transform:rotate(-0.6deg); box-shadow:${3 * K}px ${4 * K}px 0 rgba(23,23,28,0.18); overflow:hidden; white-space:nowrap; }
.badge .badge-wipe { position:absolute; inset:0; background:var(--ink); transform:scaleX(0); border-radius:inherit; }
.replay-badge { background:var(--ink); color:#fff; }
.term-chip { width:100%; height:100%; background:var(--teal); color:var(--ink);
  border:${3 * K}px solid var(--ink); border-radius:${14 * K}px ${26 * K}px ${14 * K}px ${26 * K}px/${26 * K}px ${14 * K}px ${26 * K}px ${14 * K}px;
  box-shadow:${4 * K}px ${4 * K}px 0 rgba(23,23,28,0.25); display:flex; flex-direction:column; align-items:center; justify-content:center; }
.term-chip b { font-family:"Inter","Noto Sans SC",sans-serif; font-weight:700; font-size:${34 * K}px; letter-spacing:${3 * K}px; line-height:1.1; }
.term-chip small { font-family:"Noto Sans SC"; font-weight:700; font-size:${17 * K}px; color:rgba(23,23,28,0.65); letter-spacing:${2 * K}px; margin-top:${3 * K}px; }
.tc-title { position:absolute; left:${64 * K}px; top:${250 * K}px; font-size:${54 * K}px; font-weight:900; letter-spacing:${-1 * K}px; }
.mk { display:inline-block; background:var(--ink); color:#fff; padding:${10 * K}px ${26 * K}px ${13 * K}px;
  border-radius:${64 * K}px ${14 * K}px ${56 * K}px ${14 * K}px/${14 * K}px ${56 * K}px ${14 * K}px ${64 * K}px; transform:rotate(-1.2deg); }
.tc-tagrow { position:absolute; left:${68 * K}px; top:${358 * K}px; display:flex; gap:${16 * K}px; align-items:center; }
.tag-w { display:inline-block; background:#fff; color:var(--accent-dk); font-weight:900; font-size:${24 * K}px;
  padding:${5 * K}px ${16 * K}px; border-radius:${14 * K}px ${36 * K}px ${14 * K}px ${36 * K}px/${36 * K}px ${14 * K}px ${36 * K}px ${14 * K}px;
  transform:rotate(-0.6deg); box-shadow:${2 * K}px ${3 * K}px 0 rgba(23,23,28,0.18); white-space:nowrap; }
.tc-chip { display:inline-block; background:var(--teal); color:var(--ink); font-weight:900; font-size:${20 * K}px;
  padding:${6 * K}px ${14 * K}px; border:${2.5 * K}px solid var(--ink); border-radius:${14 * K}px ${26 * K}px ${14 * K}px ${26 * K}px/${26 * K}px ${14 * K}px ${26 * K}px ${14 * K}px;
  box-shadow:${3 * K}px ${3 * K}px 0 rgba(23,23,28,0.25); white-space:nowrap; }
.tc-phrase { position:absolute; left:${400 * K}px; top:${1090 * K}px; transform:rotate(-2deg); }
.tcp { font-family:"Noto Sans SC"; font-weight:900; font-size:${46 * K}px; fill:#fff;
  stroke:var(--ink); stroke-width:${8 * K}px; paint-order:stroke; stroke-linejoin:round; letter-spacing:${-1 * K}px; }
</style>
</head>
<body>
<div id="stage" data-composition-id="climb-captions" data-start="0" data-duration="${DURATION}" data-fps="${FPS}" data-width="${W}" data-height="${H}">
  <div id="video-wrap">
    <video id="bg-video" src="${K === 2 ? "input-video-4k.mp4" : "input-video.mp4"}" muted playsinline data-start="0" data-duration="${DURATION}" data-track-index="1"></video>
  </div>
  <!-- 音轨渲染后 ffmpeg 回挂, 勿放 <audio>(大视频源 seek 挂起) -->
${elsHtml}
</div>
<script src="vendor/gsap.min.js"></script>
<script>
(function () {
  var tl = window.gsap.timeline({ paused: true });
  ${gsap.join("\n  ")}
  window.__timelines = window.__timelines || {};
  window.__timelines["climb-captions"] = tl;
})();
</script>
</body>
</html>`;

const outName = K === 2 ? "index-4k.html" : "index.html";
fs.writeFileSync(path.join(__dirname, "public", outName), html, "utf8");
console.log(`wrote public/${outName}  (${W}x${H}, ${els.length} timed elements)`);
