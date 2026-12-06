# -*- coding: utf-8 -*-
"""
Game Vision — Flask blueprint, mounted the same way orchestra_bridge.py
mounts Mission Control: one small standalone file, one mount call from
app.py, nothing in app.py itself edited beyond that single line.

Route: GET /vision       -> single self-contained HTML page, four webcam
                             experiences sharing one camera/tracking layer.
Route: POST /vision/api/jam -> the one small server piece: hands a
                             recorded note pattern to the app's own LLM
                             router and asks for a complementary phrase.
                             No session, no chat history, no persona —
                             a single stateless completion call, so it
                             can never pollute the user's chat sidebar.

Modes:
  - Hand Defender: arcade shooter. Left-of-screen hand aims/moves,
    right-of-screen hand pinches to fire, fist shields. Power-ups drop;
    best score remembered locally (localStorage) per browser.
  - Air Synth: hands become an instrument — palm position over a zone
    plus a pinch plays a note/chord/drum hit. Six instruments. A looper
    records a phrase and layers it under live play (Tone.Transport +
    Tone.Part), with reverb/delay wet amount tied to the distance
    between your two hands. "AI Jam" sends the last recorded layer's
    note pattern to /vision/api/jam and layers back a suggested
    complementary phrase.
  - Air Paint: pinch to draw, palm over the top color strip to pick a
    color, fist to clear.
  - Body Dodge: full-body mode (MediaPipe PoseLandmarker) — your torso
    center dodges hazards and collects pickups.

No shared state with the chat app or Mission Control beyond the LLM
router passed in at mount time — this stays isolated so it can't break
either of them.
"""
import json
import re

from flask import Blueprint, Response, request, jsonify

bp = Blueprint("game_vision", __name__)

PAGE = r"""<!doctype html>
<html lang="en">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>Game Vision — AI Orchestra</title>
<style>
  :root{
    --bg:#05060c; --panel:#0c0f1c; --line:rgba(140,150,255,.22);
    --accent:#7b8cff; --accent2:#4fc3f7; --text:#eef1f7; --muted:#7d87ad;
  }
  *{box-sizing:border-box}
  html,body{margin:0;height:100%;background:var(--bg);color:var(--text);
    font-family:-apple-system,BlinkMacSystemFont,"Segoe UI",Roboto,sans-serif;overflow:hidden}
  #stage{position:fixed;inset:0;display:flex;align-items:center;justify-content:center}
  #wrap{position:relative;width:min(96vw,1180px);aspect-ratio:16/9;border-radius:16px;
    overflow:hidden;background:#000;box-shadow:0 20px 60px -20px rgba(0,0,0,.8);
    border:1px solid var(--line)}
  video{position:absolute;inset:0;width:100%;height:100%;object-fit:cover;
    transform:scaleX(-1);opacity:.55}
  canvas{position:absolute;inset:0;width:100%;height:100%}
  #back{position:absolute;top:14px;right:14px;z-index:20;pointer-events:auto;
    background:rgba(120,130,255,.12);border:1px solid var(--line);color:var(--text);
    border-radius:9px;padding:7px 12px;font-size:12.5px;text-decoration:none;
    display:flex;align-items:center;gap:6px}
  #back:hover{background:rgba(120,130,255,.22)}
  #menuBtn2{position:absolute;top:14px;left:14px;z-index:20;pointer-events:auto;
    background:rgba(120,130,255,.12);border:1px solid var(--line);color:var(--text);
    border-radius:9px;padding:7px 12px;font-size:12.5px;cursor:pointer;display:none}
  #menuBtn2:hover{background:rgba(120,130,255,.22)}

  /* ── mode select ── */
  #modeSelect{position:absolute;inset:0;z-index:15;display:flex;flex-direction:column;
    align-items:center;justify-content:center;gap:20px;padding:24px;text-align:center;
    background:radial-gradient(circle at 50% 38%,rgba(20,24,44,.96),rgba(5,6,12,.99));
    overflow-y:auto}
  #modeSelect h1{margin:0;font-size:26px;font-weight:800}
  #modeSelect h1 span{color:var(--accent2)}
  #modeSelect p.sub{margin:0;color:var(--muted);font-size:13.5px;max-width:480px;line-height:1.6}
  .cards{display:flex;gap:16px;flex-wrap:wrap;justify-content:center;margin-top:4px;max-width:980px}
  .card{width:210px;border:1px solid var(--line);border-radius:16px;padding:18px 16px;
    background:linear-gradient(160deg,rgba(86,134,245,.10),rgba(123,91,240,.06));
    cursor:pointer;transition:all .2s;text-align:left;position:relative}
  .card:hover{border-color:rgba(140,150,255,.6);transform:translateY(-2px);
    background:linear-gradient(160deg,rgba(86,134,245,.18),rgba(123,91,240,.12))}
  .card .ic{font-size:28px;margin-bottom:8px;display:block}
  .card b{font-size:14.5px;display:block;margin-bottom:5px}
  .card span{font-size:12px;color:var(--muted);line-height:1.5;display:block}
  .card .best{position:absolute;top:12px;right:12px;font-size:10.5px;color:var(--accent2);
    background:rgba(79,195,247,.12);border-radius:6px;padding:2px 6px}
  #loadState{font-size:13px;color:var(--muted);min-height:18px}
  #err{color:#ff8d8d;font-size:12.5px;max-width:420px;display:none}

  /* ── shared HUD ── */
  #status{position:absolute;bottom:14px;left:50%;transform:translateX(-50%);
    background:rgba(10,12,22,.72);border:1px solid var(--line);border-radius:999px;
    padding:8px 18px;font-size:13px;color:var(--muted);backdrop-filter:blur(6px);
    z-index:5;display:none;align-items:center;gap:8px;white-space:nowrap}
  #status .dot{width:7px;height:7px;border-radius:50%;background:#ff5d7a;flex:none}
  #status.ok .dot{background:#3fe0b0}

  /* ── Hand Defender HUD ── */
  #hdHud{position:absolute;top:14px;left:64px;right:64px;display:none;
    justify-content:space-between;align-items:flex-start;pointer-events:none;
    font-size:13px;color:var(--muted);z-index:5}
  #hdHud .brand{color:var(--text);font-weight:700;font-size:14px;letter-spacing:.02em}
  #hdHud .brand span{color:var(--accent2)}
  #score{font-size:22px;font-weight:800;color:var(--text)}
  #hdBest{font-size:11.5px;color:var(--muted)}
  #lives{margin-top:4px}
  #lives .heart{color:#ff5d7a;font-size:15px;margin-right:2px}
  #gameover{position:absolute;inset:0;display:none;flex-direction:column;align-items:center;
    justify-content:center;gap:10px;z-index:9;
    background:radial-gradient(circle at 50% 40%,rgba(30,10,20,.92),rgba(5,6,12,.97))}
  #gameover h2{margin:0;font-size:24px}
  #gameover .final{font-size:36px;font-weight:800;color:var(--accent2)}
  #gameover .bestline{font-size:12.5px;color:var(--muted)}
  #restartBtn{margin-top:8px;height:40px;padding:0 22px;border-radius:11px;border:1px solid var(--line);
    background:rgba(120,130,255,.14);color:var(--text);font-size:13.5px;font-weight:600;cursor:pointer}

  /* ── Air Synth HUD ── */
  #synthHud{position:absolute;top:14px;left:64px;right:64px;display:none;
    flex-direction:column;align-items:center;gap:8px;z-index:5}
  #instTabs{display:flex;gap:6px;background:rgba(10,12,22,.72);border:1px solid var(--line);
    border-radius:12px;padding:5px;backdrop-filter:blur(6px);pointer-events:auto}
  #instTabs button{border:none;background:transparent;color:var(--muted);font-size:12px;
    font-weight:600;padding:7px 12px;border-radius:8px;cursor:pointer;transition:all .15s}
  #instTabs button.on{background:linear-gradient(135deg,#5686f5,#7b5bf0);color:#fff}
  #instTabs button:hover:not(.on){color:var(--text)}
  #loopRow{display:flex;gap:6px;align-items:center;pointer-events:auto}
  #loopRow button{border:1px solid var(--line);background:rgba(10,12,22,.72);color:var(--text);
    font-size:11.5px;font-weight:600;padding:6px 11px;border-radius:9px;cursor:pointer;
    display:flex;align-items:center;gap:5px;backdrop-filter:blur(6px)}
  #loopRow button:hover{background:rgba(120,130,255,.2)}
  #recBtn.rec{background:rgba(255,70,70,.28);border-color:rgba(255,90,90,.5);color:#ffb0b0}
  #recBtn .dotrec{width:7px;height:7px;border-radius:50%;background:#ff5d7a}
  #jamBtn:disabled{opacity:.4;cursor:default}
  #layerCount{font-size:11px;color:var(--muted)}

  /* ── Air Paint HUD ── */
  #paintHud{position:absolute;top:14px;left:64px;right:64px;display:none;
    justify-content:center;z-index:5}
  #paintHint{font-size:12px;color:var(--muted);background:rgba(10,12,22,.72);
    border:1px solid var(--line);border-radius:999px;padding:6px 14px;backdrop-filter:blur(6px)}
</style>
</head>
<body>
<a id="back" href="/">&#8592; Back to AI Orchestra</a>
<button id="menuBtn2">&#9776; Menu</button>
<div id="stage">
  <div id="wrap">
    <video id="video" playsinline autoplay muted></video>
    <canvas id="canvas"></canvas>

    <div id="hdHud">
      <div>
        <div class="brand">HAND <span>DEFENDER</span></div>
        <div id="lives"></div>
      </div>
      <div style="text-align:right">
        <div id="score">0</div>
        <div id="hdBest">best: 0</div>
      </div>
    </div>

    <div id="synthHud">
      <div id="instTabs">
        <button data-i="chords" class="on">Chords</button>
        <button data-i="strings">Strings</button>
        <button data-i="lead">Lead</button>
        <button data-i="bass">Bass</button>
        <button data-i="pluck">Pluck</button>
        <button data-i="drums">Drums</button>
      </div>
      <div id="loopRow">
        <button id="recBtn"><span class="dotrec"></span>Record loop</button>
        <button id="clearLoopsBtn">Clear loops</button>
        <button id="jamBtn" disabled>&#10024; AI Jam</button>
        <span id="layerCount"></span>
      </div>
    </div>

    <div id="paintHud">
      <span id="paintHint">Pinch in the top strip to pick a color · pinch below to draw · fist to clear</span>
    </div>

    <div id="status"><span class="dot"></span><span id="statusText">Starting camera…</span></div>

    <div id="modeSelect">
      <h1>GAME <span>VISION</span></h1>
      <p class="sub">Your webcam becomes the controller. Hand/pose tracking runs entirely in
        your browser (MediaPipe) — nothing is uploaded anywhere. Pick an experience:</p>
      <div class="cards">
        <div class="card" id="cardDefender">
          <span class="best" id="bestDefender" style="display:none"></span>
          <span class="ic">&#128225;</span>
          <b>Hand Defender</b>
          <span>Left hand aims, right hand fires, fist shields. Power-ups drop mid-run.</span>
        </div>
        <div class="card" id="cardSynth">
          <span class="ic">&#127925;</span>
          <b>Air Synth</b>
          <span>Play notes/chords/drums in the air. Record a loop, layer it, AI-jam on top.</span>
        </div>
        <div class="card" id="cardPaint">
          <span class="ic">&#127912;</span>
          <b>Air Paint</b>
          <span>Pinch to draw in the air. Pick colors from the top strip, fist to clear.</span>
        </div>
        <div class="card" id="cardPose">
          <span class="best" id="bestPose" style="display:none"></span>
          <span class="ic">&#128694;</span>
          <b>Body Dodge</b>
          <span>Full-body mode — your torso dodges hazards and grabs pickups.</span>
        </div>
      </div>
      <div id="loadState"></div>
      <div id="err"></div>
    </div>

    <div id="gameover">
      <h2>Run ended</h2>
      <div class="final" id="finalScore">0</div>
      <div style="color:var(--muted);font-size:13px">final score</div>
      <div class="bestline" id="bestLine"></div>
      <button id="restartBtn">Play again</button>
    </div>
  </div>
</div>

<script src="https://unpkg.com/tone@14.8.49/build/Tone.js"></script>
<script type="module">
import { HandLandmarker, PoseLandmarker, FilesetResolver } from "https://cdn.jsdelivr.net/npm/@mediapipe/tasks-vision@0.10.14/vision_bundle.mjs";

const video = document.getElementById('video');
const canvas = document.getElementById('canvas');
const ctx = canvas.getContext('2d');
const modeSelect = document.getElementById('modeSelect');
const gameoverEl = document.getElementById('gameover');
const statusEl = document.getElementById('status');
const statusText = document.getElementById('statusText');
const errEl = document.getElementById('err');
const loadState = document.getElementById('loadState');
const restartBtn = document.getElementById('restartBtn');
const scoreEl = document.getElementById('score');
const livesEl = document.getElementById('lives');
const finalScoreEl = document.getElementById('finalScore');
const bestLineEl = document.getElementById('bestLine');
const hdBestEl = document.getElementById('hdBest');
const wrap = document.getElementById('wrap');
const hdHud = document.getElementById('hdHud');
const synthHud = document.getElementById('synthHud');
const paintHud = document.getElementById('paintHud');
const menuBtn2 = document.getElementById('menuBtn2');
const instTabs = document.getElementById('instTabs');
const recBtn = document.getElementById('recBtn');
const clearLoopsBtn = document.getElementById('clearLoopsBtn');
const jamBtn = document.getElementById('jamBtn');
const layerCountEl = document.getElementById('layerCount');

let handLandmarker = null;
let poseLandmarker = null;
let cameraReady = false;
let running = false;
let mode = null; // 'defender' | 'synth' | 'paint' | 'pose'

/* ── local high scores ── */
const LS_KEY_DEFENDER = 'gv_best_defender';
const LS_KEY_POSE = 'gv_best_pose';
function getBest(key) { return parseInt(localStorage.getItem(key) || '0', 10) || 0; }
function setBest(key, v) { localStorage.setItem(key, String(v)); }
function paintBestBadges() {
  const bd = getBest(LS_KEY_DEFENDER), bp = getBest(LS_KEY_POSE);
  const bdEl = document.getElementById('bestDefender'), bpEl = document.getElementById('bestPose');
  if (bd > 0) { bdEl.style.display = 'block'; bdEl.textContent = 'best ' + bd; }
  if (bp > 0) { bpEl.style.display = 'block'; bpEl.textContent = 'best ' + bp; }
}
paintBestBadges();

/* paint layer is declared up here, before resize()/its first call below
   reference it — a `let` further down the file is in the temporal dead
   zone until its own line runs, and resize() runs once immediately at
   module load, so the old placement threw ReferenceError on every page
   load and halted the whole module before any button listener attached. */
let paintCanvas = document.createElement('canvas');
let paintCtx = paintCanvas.getContext('2d');

/* ── sizing: canvas pixel size follows the wrap box, video is mirrored via CSS ── */
function resize() {
  const r = wrap.getBoundingClientRect();
  canvas.width = Math.round(r.width);
  canvas.height = Math.round(r.height);
  if (paintCanvas) { paintCanvas.width = canvas.width; paintCanvas.height = canvas.height; }
}
window.addEventListener('resize', resize);
resize();

/* ══════════════════════════ hand/pose tracking (shared) ══════════════════════════ */
async function setupHandLandmarker() {
  const filesetResolver = await FilesetResolver.forVisionTasks(
    "https://cdn.jsdelivr.net/npm/@mediapipe/tasks-vision@0.10.14/wasm"
  );
  handLandmarker = await HandLandmarker.createFromOptions(filesetResolver, {
    baseOptions: {
      modelAssetPath: "https://storage.googleapis.com/mediapipe-models/hand_landmarker/hand_landmarker/float16/1/hand_landmarker.task",
      delegate: "GPU"
    },
    runningMode: "VIDEO",
    numHands: 2
  });
}
async function setupPoseLandmarker() {
  const filesetResolver = await FilesetResolver.forVisionTasks(
    "https://cdn.jsdelivr.net/npm/@mediapipe/tasks-vision@0.10.14/wasm"
  );
  poseLandmarker = await PoseLandmarker.createFromOptions(filesetResolver, {
    baseOptions: {
      modelAssetPath: "https://storage.googleapis.com/mediapipe-models/pose_landmarker/pose_landmarker_lite/float16/1/pose_landmarker_lite.task",
      delegate: "GPU"
    },
    runningMode: "VIDEO",
    numPoses: 1
  });
}

async function setupCamera() {
  const stream = await navigator.mediaDevices.getUserMedia({
    video: { width: 960, height: 540, facingMode: "user" }, audio: false
  });
  video.srcObject = stream;
  await new Promise(res => { video.onloadedmetadata = () => res(); });
  video.play();
}

/* ── landmark helpers (indices per MediaPipe's 21-point hand model) ── */
const TIP = { thumb: 4, index: 8, middle: 12, ring: 16, pinky: 20 };
const PIP = { index: 6, middle: 10, ring: 14, pinky: 18 };

function dist(a, b) { return Math.hypot(a.x - b.x, a.y - b.y); }

function classifyHand(lm) {
  // A fixed pinch threshold only worked at one specific distance from the
  // camera: lean in and every landmark spreads out in normalized space,
  // so 0.06 became "too tight" and pinch stopped registering; lean back
  // and it became "too loose", firing on its own. Scaling the threshold
  // to the hand's own apparent span (wrist-to-middle-MCP, stable across
  // finger poses) makes both gestures work the same whether the hand
  // fills the frame or sits at arm's length.
  const wrist = lm[0];
  const span = dist(wrist, lm[9]) || 0.12;
  const pinchDist = dist(lm[TIP.thumb], lm[TIP.index]);
  const pinch = pinchDist < span * 0.42;
  let curled = 0;
  for (const f of ['index', 'middle', 'ring', 'pinky']) {
    if (dist(lm[TIP[f]], wrist) < dist(lm[PIP[f]], wrist)) curled++;
  }
  const fist = curled >= 3 && !pinch;
  const mcp = [0, 5, 9, 13, 17].map(i => lm[i]);
  const cx = mcp.reduce((s, p) => s + p.x, 0) / mcp.length;
  const cy = mcp.reduce((s, p) => s + p.y, 0) / mcp.length;
  // index fingertip too — Air Paint draws from the tip, not the palm center;
  // pinchDist/span (0=fully pinched) doubles as a 0..1 "pressure" value
  return { pinch, fist, palm: { x: cx, y: cy }, tip: { x: lm[TIP.index].x, y: lm[TIP.index].y },
    pinchAmt: Math.max(0, 1 - pinchDist / (span * 0.42)) };
}

const HAND_CONN = [[0,1],[1,2],[2,3],[3,4],[0,5],[5,6],[6,7],[7,8],[5,9],[9,10],[10,11],[11,12],
  [9,13],[13,14],[14,15],[15,16],[13,17],[17,18],[18,19],[19,20],[0,17]];
const POSE_CONN = [[11,12],[11,13],[13,15],[12,14],[14,16],[11,23],[12,24],[23,24],
  [23,25],[25,27],[24,26],[26,28]];

function drawSkeleton(lm, color) {
  // `lm` arrives ALREADY mirrored (runFrame flips x to 1-x once, so it
  // matches the mirrored <video> and every other game element, all of
  // which are drawn with a plain `x * W`, no canvas transform). This
  // function used to ALSO apply ctx.translate/scale(-1,1) on top of
  // that — mirroring already-mirrored coordinates a second time, which
  // flips them back to raw-camera space. Net effect: the skeleton
  // overlay rendered as a mirror image of itself relative to the ship/
  // zones/cursor it's supposed to be sitting on top of — it would drift
  // to the opposite side of the real hand instead of tracking it. Fixed
  // by drawing directly, the same way everything else on this canvas
  // already does.
  const W = canvas.width, H = canvas.height;
  ctx.save();
  ctx.strokeStyle = color || 'rgba(123,140,255,.55)'; ctx.lineWidth = 2;
  for (const [a, b] of HAND_CONN) {
    ctx.beginPath();
    ctx.moveTo(lm[a].x * W, lm[a].y * H);
    ctx.lineTo(lm[b].x * W, lm[b].y * H);
    ctx.stroke();
  }
  ctx.fillStyle = color ? color.replace(/[\d.]+\)$/, '.9)') : 'rgba(79,195,247,.85)';
  for (const p of lm) { ctx.beginPath(); ctx.arc(p.x * W, p.y * H, 2.6, 0, Math.PI * 2); ctx.fill(); }

  // Fingertips get a bigger glowing dot so the hand reads clearly at a
  // glance; thumb+index are highlighted since a pinch between those two
  // is the gesture every mode actually listens for.
  const TIPS = [4, 8, 12, 16, 20];
  const PINCH_TIPS = [4, 8];
  for (const i of TIPS) {
    const p = lm[i]; if (!p) continue;
    const isPinchTip = PINCH_TIPS.includes(i);
    const cx = p.x * W, cy = p.y * H;
    const r = isPinchTip ? 7 : 5;
    ctx.save();
    ctx.shadowColor = isPinchTip ? 'rgba(255,214,102,.9)' : (color || 'rgba(79,195,247,.85)');
    ctx.shadowBlur = isPinchTip ? 14 : 8;
    ctx.fillStyle = isPinchTip ? 'rgba(255,214,102,.95)' : (color ? color.replace(/[\d.]+\)$/, '.95)') : 'rgba(79,195,247,.95)');
    ctx.beginPath(); ctx.arc(cx, cy, r, 0, Math.PI * 2); ctx.fill();
    ctx.restore();
  }

  // A short connecting line between thumb tip and index tip makes the
  // pinch "pincer" visually obvious even before it fully closes.
  if (lm[4] && lm[8]) {
    ctx.save();
    ctx.strokeStyle = 'rgba(255,214,102,.6)';
    ctx.lineWidth = 1.5;
    ctx.setLineDash([3, 3]);
    ctx.beginPath();
    ctx.moveTo(lm[4].x * W, lm[4].y * H);
    ctx.lineTo(lm[8].x * W, lm[8].y * H);
    ctx.stroke();
    ctx.restore();
  }
  ctx.restore();
}

function drawPoseSkeleton(lm) {
  // same double-mirror fix as drawSkeleton above — lm is pre-mirrored.
  const W = canvas.width, H = canvas.height;
  ctx.save();
  ctx.strokeStyle = 'rgba(123,140,255,.6)'; ctx.lineWidth = 3;
  for (const [a, b] of POSE_CONN) {
    if (!lm[a] || !lm[b]) continue;
    ctx.beginPath(); ctx.moveTo(lm[a].x * W, lm[a].y * H); ctx.lineTo(lm[b].x * W, lm[b].y * H); ctx.stroke();
  }
  ctx.fillStyle = 'rgba(79,195,247,.85)';
  for (const i of [11,12,13,14,15,16,23,24,25,26,27,28]) {
    if (!lm[i]) continue;
    ctx.beginPath(); ctx.arc(lm[i].x * W, lm[i].y * H, 4, 0, Math.PI * 2); ctx.fill();
  }
  ctx.restore();
}

/* ══════════════════════════ HAND DEFENDER ══════════════════════════ */
const game = {
  score: 0, lives: 3, over: false,
  ship: { x: 0.5, y: 0.5, sx: 0.5, sy: 0.5 },
  bullets: [], enemies: [], particles: [], powerups: [],
  fireCooldown: 0, rapidUntil: 0, spawnTimer: 0, spawnEvery: 70, t: 0, shieldFlash: 0,
  powerupTimer: 0
};
function resetGame() {
  game.score = 0; game.lives = 3; game.over = false;
  game.ship.x = game.ship.sx = 0.5; game.ship.y = game.ship.sy = 0.5;
  game.bullets = []; game.enemies = []; game.particles = []; game.powerups = [];
  game.fireCooldown = 0; game.rapidUntil = 0; game.spawnTimer = 0; game.spawnEvery = 70;
  game.t = 0; game.shieldFlash = 0; game.powerupTimer = 0;
  scoreEl.textContent = '0'; renderLives();
  hdBestEl.textContent = 'best: ' + getBest(LS_KEY_DEFENDER);
}
function renderLives() {
  livesEl.innerHTML = Array.from({length: Math.max(0, game.lives)}).map(() => '<span class="heart">&#10084;</span>').join('');
}
function spawnEnemy() {
  const side = Math.floor(Math.random() * 4);
  let x, y;
  const speed = 0.0016 + Math.random() * 0.0014 + Math.min(game.t / 9000, .002);
  if (side === 0) { x = Math.random(); y = -0.08; }
  else if (side === 1) { x = 1.08; y = Math.random(); }
  else if (side === 2) { x = Math.random(); y = 1.08; }
  else { x = -0.08; y = Math.random(); }
  const ang = Math.atan2(0.5 - y, 0.5 - x) + (Math.random() - 0.5) * 0.5;
  game.enemies.push({ x, y, vx: Math.cos(ang) * speed, vy: Math.sin(ang) * speed,
    r: 0.018 + Math.random() * 0.012, hp: 1, hue: 260 + Math.random() * 100 });
}
function spawnPowerup() {
  const kinds = ['rapid', 'life', 'bonus'];
  const kind = kinds[Math.floor(Math.random() * kinds.length)];
  const ang = Math.random() * Math.PI * 2, r = 0.42;
  game.powerups.push({ x: 0.5 + Math.cos(ang) * r, y: 0.5 + Math.sin(ang) * r, kind, t: 0 });
}
function fire() {
  const a = game.ship;
  let target = null, best = Infinity;
  for (const e of game.enemies) { const d = Math.hypot(e.x - a.x, e.y - a.y); if (d < best) { best = d; target = e; } }
  let ang = -Math.PI / 2;
  if (target) ang = Math.atan2(target.y - a.y, target.x - a.x);
  game.bullets.push({ x: a.x, y: a.y, vx: Math.cos(ang) * 0.02, vy: Math.sin(ang) * 0.02, life: 60 });
}
function moverShooter(hands) {
  // left-of-screen tracked hand steers, right-of-screen tracked hand fires;
  // with only one hand tracked, it does both. Shared by update AND render
  // so the ship's on-screen pinch/fist indicator always reflects the same
  // hand the game logic is actually reading — they used to be picked
  // independently (render just grabbed "first tracked hand"), so with two
  // hands up the ring could visibly light up for the wrong hand.
  const tracked = hands.filter(h => h.tracked);
  let mover = tracked[0], shooter = tracked[0];
  if (tracked.length === 2) {
    tracked.sort((a, b) => a.palm.x - b.palm.x);
    mover = tracked[0]; shooter = tracked[1];
  }
  return { mover, shooter };
}

function updateDefender(hands) {
  const g = game; g.t++;
  const { mover, shooter } = moverShooter(hands);
  if (mover) {
    g.ship.sx += (mover.palm.x - g.ship.sx) * 0.28;
    g.ship.sy += (mover.palm.y - g.ship.sy) * 0.28;
  }
  g.ship.x = g.ship.sx; g.ship.y = g.ship.sy;
  if (g.fireCooldown > 0) g.fireCooldown--;
  const rapid = performance.now() < g.rapidUntil;
  const cd = rapid ? 3 : 9;
  if (shooter && shooter.pinch && g.fireCooldown === 0) { fire(); g.fireCooldown = cd; }
  if (g.shieldFlash > 0) g.shieldFlash--;

  g.spawnTimer++;
  if (g.spawnTimer >= g.spawnEvery) { g.spawnTimer = 0; spawnEnemy(); g.spawnEvery = Math.max(26, g.spawnEvery - 0.4); }
  g.powerupTimer++;
  if (g.powerupTimer >= 420) { g.powerupTimer = 0; if (game.powerups.length < 2) spawnPowerup(); }

  for (const b of g.bullets) { b.x += b.vx; b.y += b.vy; b.life--; }
  g.bullets = g.bullets.filter(b => b.life > 0 && b.x > -0.1 && b.x < 1.1 && b.y > -0.1 && b.y < 1.1);
  for (const e of g.enemies) { e.x += e.vx; e.y += e.vy; }
  for (const p of g.powerups) { p.t++; const ang = Math.atan2(0.5 - p.y, 0.5 - p.x); p.x += Math.cos(ang) * 0.0006; p.y += Math.sin(ang) * 0.0006; }

  for (const e of g.enemies) {
    for (const b of g.bullets) {
      if (b.life <= 0) continue;
      if (Math.hypot(e.x - b.x, e.y - b.y) < e.r + 0.012) {
        e.hp -= 1; b.life = 0;
        for (let i = 0; i < 8; i++) {
          const a = Math.random() * Math.PI * 2, sp = 0.006 + Math.random() * 0.01;
          g.particles.push({ x: e.x, y: e.y, vx: Math.cos(a) * sp, vy: Math.sin(a) * sp, life: 22, hue: e.hue });
        }
      }
    }
  }
  const dead = g.enemies.filter(e => e.hp <= 0);
  if (dead.length) { g.score += dead.length * 10; scoreEl.textContent = String(g.score); }
  g.enemies = g.enemies.filter(e => e.hp > 0);

  for (const e of g.enemies) {
    if (Math.hypot(e.x - g.ship.x, e.y - g.ship.y) < e.r + 0.045) {
      e.hp = 0;
      if (shooter && shooter.fist || mover && mover.fist) { g.shieldFlash = 14; g.score += 5; scoreEl.textContent = String(g.score); }
      else {
        g.lives--; renderLives();
        for (let i = 0; i < 14; i++) {
          const a = Math.random() * Math.PI * 2, sp = 0.007 + Math.random() * 0.014;
          g.particles.push({ x: g.ship.x, y: g.ship.y, vx: Math.cos(a) * sp, vy: Math.sin(a) * sp, life: 30, hue: 355 });
        }
        if (g.lives <= 0) endGame();
      }
    }
  }
  g.enemies = g.enemies.filter(e => e.hp > 0);

  for (const p of g.powerups) {
    if (Math.hypot(p.x - g.ship.x, p.y - g.ship.y) < 0.05) {
      p.grabbed = true;
      if (p.kind === 'rapid') g.rapidUntil = performance.now() + 5000;
      else if (p.kind === 'life') g.lives = Math.min(5, g.lives + 1);
      else g.score += 25;
      scoreEl.textContent = String(g.score); renderLives();
    }
  }
  g.powerups = g.powerups.filter(p => !p.grabbed && p.t < 900);

  for (const p of g.particles) { p.x += p.vx; p.y += p.vy; p.vx *= .94; p.vy *= .94; p.life--; }
  g.particles = g.particles.filter(p => p.life > 0);
}
function endGame() {
  game.over = true;
  finalScoreEl.textContent = String(game.score);
  const best = getBest(LS_KEY_DEFENDER);
  if (game.score > best) { setBest(LS_KEY_DEFENDER, game.score); bestLineEl.textContent = 'new best!'; }
  else bestLineEl.textContent = 'best: ' + best;
  gameoverEl.style.display = 'flex';
}
const PU_GLYPH = { rapid: '&#9889;', life: '&#10084;', bonus: '&#11088;' };
const PU_COLOR = { rapid: '255,220,90', life: '255,110,140', bonus: '140,255,190' };
function renderDefender(hands) {
  const W = canvas.width, H = canvas.height;
  ctx.strokeStyle = 'rgba(120,130,255,.06)'; ctx.lineWidth = 1;
  for (let x = 0; x < W; x += 40) { ctx.beginPath(); ctx.moveTo(x, 0); ctx.lineTo(x, H); ctx.stroke(); }
  for (let y = 0; y < H; y += 40) { ctx.beginPath(); ctx.moveTo(0, y); ctx.lineTo(W, y); ctx.stroke(); }
  for (const h of hands) if (h.landmarks) drawSkeleton(h.landmarks);
  const g = game;
  for (const e of g.enemies) {
    const x = e.x * W, y = e.y * H, r = e.r * W;
    const grad = ctx.createRadialGradient(x, y, 0, x, y, r * 2.2);
    grad.addColorStop(0, `hsla(${e.hue},90%,65%,.9)`); grad.addColorStop(1, `hsla(${e.hue},90%,55%,0)`);
    ctx.fillStyle = grad; ctx.beginPath(); ctx.arc(x, y, r * 2.2, 0, Math.PI * 2); ctx.fill();
    ctx.fillStyle = `hsl(${e.hue},85%,68%)`; ctx.beginPath(); ctx.arc(x, y, r, 0, Math.PI * 2); ctx.fill();
  }
  for (const p of g.powerups) {
    const x = p.x * W, y = p.y * H, pulse = 1 + 0.15 * Math.sin(p.t * 0.15);
    ctx.fillStyle = `rgba(${PU_COLOR[p.kind]},.85)`;
    ctx.beginPath(); ctx.arc(x, y, 14 * pulse, 0, Math.PI * 2); ctx.fill();
  }
  ctx.fillStyle = '#ffe08a';
  for (const b of g.bullets) { ctx.beginPath(); ctx.arc(b.x * W, b.y * H, 3.4, 0, Math.PI * 2); ctx.fill(); }
  for (const p of g.particles) {
    ctx.globalAlpha = Math.max(0, p.life / 30);
    ctx.fillStyle = `hsl(${p.hue},90%,65%)`;
    ctx.beginPath(); ctx.arc(p.x * W, p.y * H, 2.6, 0, Math.PI * 2); ctx.fill();
  }
  ctx.globalAlpha = 1;
  const sx = g.ship.x * W, sy = g.ship.y * H;
  const { mover: rMover, shooter: rShooter } = moverShooter(hands);
  const primary = {
    tracked: !!(rMover || rShooter),
    pinch: !!(rShooter && rShooter.pinch),
    fist: !!((rShooter && rShooter.fist) || (rMover && rMover.fist))
  };
  if (g.shieldFlash > 0) {
    ctx.strokeStyle = 'rgba(79,195,247,.9)'; ctx.lineWidth = 4;
    ctx.beginPath(); ctx.arc(sx, sy, 44, 0, Math.PI * 2); ctx.stroke();
  }
  if (performance.now() < g.rapidUntil) {
    ctx.strokeStyle = 'rgba(255,220,90,.8)'; ctx.lineWidth = 2;
    ctx.beginPath(); ctx.arc(sx, sy, 38, 0, Math.PI * 2); ctx.stroke();
  }
  const shipGrad = ctx.createRadialGradient(sx, sy, 0, sx, sy, 30);
  shipGrad.addColorStop(0, primary.pinch ? 'rgba(255,220,140,.9)' : 'rgba(123,140,255,.55)');
  shipGrad.addColorStop(1, 'rgba(123,140,255,0)');
  ctx.fillStyle = shipGrad; ctx.beginPath(); ctx.arc(sx, sy, 30, 0, Math.PI * 2); ctx.fill();
  ctx.strokeStyle = primary.fist ? 'rgba(79,195,247,.9)' : 'rgba(238,241,247,.85)';
  ctx.lineWidth = 2.4; ctx.beginPath(); ctx.arc(sx, sy, 12, 0, Math.PI * 2); ctx.stroke();
  if (!hands.some(h => h.tracked)) {
    ctx.fillStyle = 'rgba(238,241,247,.55)'; ctx.font = '13px -apple-system,sans-serif'; ctx.textAlign = 'center';
    ctx.fillText('show your hand(s) to the camera', W / 2, H - 26);
  }
}

/* ══════════════════════════ AIR SYNTH ══════════════════════════ */
let toneReady = false;
let voices = null;
let fxBus = null; // { reverb, delay }
const SCALES = {
  chords: [
    { name: 'C',  notes: ['C3','E3','G3'] }, { name: 'Am', notes: ['A2','C3','E3'] },
    { name: 'F',  notes: ['F2','A2','C3'] }, { name: 'G',  notes: ['G2','B2','D3'] },
    { name: 'Dm', notes: ['D3','F3','A3'] }, { name: 'Em', notes: ['E2','G2','B2'] }
  ],
  strings: ['C3','D3','E3','G3','A3','C4','D4','E4'],
  lead:    ['C4','D4','E4','G4','A4','C5','D5','E5'],
  bass:    ['C2','D2','E2','G2','A2'],
  pluck:   ['C3','D3','E3','G3','A3','C4','D4','E4'],
  drums:   [
    { name: 'Kick',  hit: (t) => voices.kick.triggerAttackRelease('C1', '8n', t) },
    { name: 'Snare', hit: (t) => voices.snare.triggerAttackRelease('8n', t) },
    { name: 'HiHat', hit: (t) => voices.hihat.triggerAttackRelease('16n', t) },
    { name: 'Clap',  hit: (t) => voices.clap.triggerAttackRelease('16n', t) },
    { name: 'Tom',   hit: (t) => voices.tom.triggerAttackRelease('E2', '8n', t) },
    { name: 'Crash', hit: (t) => voices.crash.triggerAttackRelease('4n', t) }
  ]
};
function buildVoices() {
  if (voices) return;
  fxBus = {
    reverb: new Tone.Reverb({ decay: 2.2, wet: 0.15 }).toDestination(),
    delay: new Tone.FeedbackDelay({ delayTime: '8n', feedback: 0.25, wet: 0 }).toDestination()
  };
  fxBus.reverb.connect(fxBus.delay);
  const bus = fxBus.reverb;
  voices = {
    chords:  new Tone.PolySynth(Tone.Synth, { oscillator: { type: 'triangle' },
      envelope: { attack: 0.02, decay: 0.25, sustain: .55, release: 1.0 } }).connect(bus),
    strings: new Tone.PolySynth(Tone.Synth, { oscillator: { type: 'sawtooth' },
      envelope: { attack: 0.35, decay: 0.3, sustain: .7, release: 1.4 } }).connect(bus),
    lead:    new Tone.PolySynth(Tone.Synth, { oscillator: { type: 'square' },
      envelope: { attack: 0.01, decay: 0.12, sustain: .25, release: .25 } }).connect(bus),
    bass:    new Tone.PolySynth(Tone.Synth, { oscillator: { type: 'sine' },
      envelope: { attack: 0.01, decay: 0.2, sustain: .4, release: .4 } }).connect(bus),
    pluckPool: [0,1,2,3].map(() => new Tone.PluckSynth({ attackNoise: 1, dampening: 3500, resonance: .85 }).connect(bus)),
    kick:  new Tone.MembraneSynth({ pitchDecay: 0.04, octaves: 5, envelope: { attack: 0.001, decay: 0.35, sustain: 0 } }).connect(bus),
    snare: new Tone.NoiseSynth({ noise: { type: 'white' }, envelope: { attack: 0.001, decay: 0.18, sustain: 0 } }).connect(bus),
    hihat: new Tone.MetalSynth({ frequency: 250, envelope: { attack: 0.001, decay: 0.06, release: 0.01 }, harmonicity: 5.1, modulationIndex: 32, resonance: 4000, octaves: 1.5 }).connect(bus),
    clap:  new Tone.NoiseSynth({ noise: { type: 'pink' }, envelope: { attack: 0.001, decay: 0.12, sustain: 0 } }).connect(bus),
    tom:   new Tone.MembraneSynth({ pitchDecay: 0.08, octaves: 3, envelope: { attack: 0.001, decay: 0.3, sustain: 0 } }).connect(bus),
    crash: new Tone.MetalSynth({ frequency: 300, envelope: { attack: 0.001, decay: 0.9, release: 0.3 }, harmonicity: 4.5, modulationIndex: 20, resonance: 3000, octaves: 2 }).connect(bus)
  };
  voices.pluckIdx = 0;
}
let currentInst = 'chords';
const synthState = { hands: [ { wasPinching:false, zone:-1 }, { wasPinching:false, zone:-1 } ], flashes: [] };

function zoneCount() { return SCALES[currentInst].length; }
function zoneFor(x) { return Math.max(0, Math.min(zoneCount() - 1, Math.floor(x * zoneCount()))); }

function playZoneOf(inst, i, time) {
  const scale = SCALES[inst];
  if (inst === 'chords') voices.chords.triggerAttackRelease(scale[i].notes, '1n', time);
  else if (inst === 'drums') scale[i].hit(time);
  else if (inst === 'pluck') {
    const v = voices.pluckPool[voices.pluckIdx]; voices.pluckIdx = (voices.pluckIdx + 1) % voices.pluckPool.length;
    v.triggerAttackRelease(scale[i], '2n', time);
  } else {
    const dur = inst === 'strings' ? '1n' : inst === 'bass' ? '4n' : '8n';
    voices[inst].triggerAttackRelease(scale[i], dur, time);
  }
}

/* ── looper: each recorded pass becomes a Tone.Part, looped forever ── */
const LOOP_SEC = 4;
let recording = false, recordStart = 0, recordEvents = [];
const loopLayers = []; // { part, inst, events: [[tOffset, zoneIndex], ...] }

function updateLayerCount() {
  layerCountEl.textContent = loopLayers.length ? loopLayers.length + ' loop' + (loopLayers.length > 1 ? 's' : '') : '';
  jamBtn.disabled = loopLayers.length === 0;
}
function startRecording() {
  recording = true; recordStart = performance.now(); recordEvents = [];
  recBtn.classList.add('rec');
  recBtn.lastChild.textContent = 'Stop (auto in 4s)';
  if (Tone.Transport.state !== 'started') Tone.Transport.start();
  setTimeout(() => { if (recording) stopRecording(); }, LOOP_SEC * 1000);
}
function stopRecording() {
  recording = false;
  recBtn.classList.remove('rec'); recBtn.lastChild.textContent = 'Record loop';
  if (!recordEvents.length) return;
  addLoopLayer(currentInst, recordEvents);
}
function addLoopLayer(inst, events) {
  const part = new Tone.Part((time, ev) => { playZoneOf(inst, ev.zone, time); }, events.map(([t, z]) => [t, { zone: z }]));
  part.loop = true; part.loopEnd = LOOP_SEC;
  part.start(0);
  loopLayers.push({ part, inst, events });
  updateLayerCount();
}
function clearLoops() {
  for (const l of loopLayers) { l.part.stop(); l.part.dispose(); }
  loopLayers.length = 0;
  Tone.Transport.stop(); Tone.Transport.position = 0;
  updateLayerCount();
}
async function requestAiJam() {
  if (!loopLayers.length) return;
  const src = loopLayers[loopLayers.length - 1];
  jamBtn.disabled = true; jamBtn.textContent = '…thinking';
  try {
    const res = await fetch('/vision/api/jam', {
      method: 'POST', headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ instrument: src.inst, zone_count: SCALES[src.inst].length,
        events: src.events.map(([t, z]) => z) })
    });
    const data = await res.json();
    if (data.ok && Array.isArray(data.notes) && data.notes.length) {
      const jamInst = src.inst === 'chords' ? 'lead' : (src.inst === 'lead' ? 'pluck' : 'lead');
      const n = data.notes.length;
      const events = data.notes.map((zoneIdx, i) => {
        const z = Math.max(0, Math.min(SCALES[jamInst].length - 1, zoneIdx | 0));
        return [ (i / n) * LOOP_SEC, z ];
      });
      addLoopLayer(jamInst, events);
    } else {
      statusText.textContent = 'AI jam: ' + (data.error || 'no suggestion');
    }
  } catch (e) {
    statusText.textContent = 'AI jam failed: ' + (e && e.message ? e.message : e);
  } finally {
    jamBtn.disabled = loopLayers.length === 0; jamBtn.textContent = '✨ AI Jam';
  }
}
recBtn.innerHTML = '<span class="dotrec"></span>Record loop';
recBtn.addEventListener('click', () => { if (recording) stopRecording(); else startRecording(); });
clearLoopsBtn.addEventListener('click', clearLoops);
jamBtn.addEventListener('click', requestAiJam);

function playZone(i, hue) {
  const t = Tone.now();
  playZoneOf(currentInst, i, t);
  if (recording) {
    const tOffset = ((performance.now() - recordStart) / 1000) % LOOP_SEC;
    recordEvents.push([tOffset, i]);
  }
  synthState.flashes.push({ zone: i, life: 18, hue: hue || 200 });
}

function updateSynth(hands) {
  const tracked = hands.filter(h => h.tracked);
  if (tracked.length === 2 && fxBus) {
    const d = Math.min(1, dist(tracked[0].palm, tracked[1].palm) / 0.7);
    fxBus.reverb.wet.rampTo(0.1 + d * 0.5, 0.1);
    fxBus.delay.wet.rampTo(d * 0.35, 0.1);
  }
  hands.forEach((h, idx) => {
    const s = synthState.hands[idx];
    if (!h.tracked) { s.wasPinching = false; s.zone = -1; return; }
    s.zone = zoneFor(h.palm.x);
    if (h.pinch && !s.wasPinching) playZone(s.zone, idx === 0 ? 200 : 320);
    s.wasPinching = h.pinch;
  });
  for (const f of synthState.flashes) f.life--;
  synthState.flashes = synthState.flashes.filter(f => f.life > 0);
}

function renderSynth(hands) {
  const W = canvas.width, H = canvas.height;
  const n = zoneCount();
  const items = SCALES[currentInst];
  for (let i = 0; i < n; i++) {
    const x0 = (i / n) * W, x1 = ((i + 1) / n) * W;
    const flash = synthState.flashes.find(f => f.zone === i);
    if (flash) {
      ctx.fillStyle = `hsla(${flash.hue},90%,60%,${flash.life / 18 * 0.35})`;
      ctx.fillRect(x0, 0, x1 - x0, H);
    }
    ctx.strokeStyle = 'rgba(120,130,255,.14)'; ctx.lineWidth = 1;
    ctx.beginPath(); ctx.moveTo(x1, 0); ctx.lineTo(x1, H); ctx.stroke();
    ctx.fillStyle = 'rgba(200,206,235,.55)';
    ctx.font = '12px -apple-system,sans-serif'; ctx.textAlign = 'center';
    const label = (currentInst === 'chords' || currentInst === 'drums') ? items[i].name : items[i];
    ctx.fillText(label, (x0 + x1) / 2, H - 14);
  }
  if (recording) {
    const frac = Math.min(1, (performance.now() - recordStart) / (LOOP_SEC * 1000));
    ctx.fillStyle = 'rgba(255,90,90,.85)';
    ctx.fillRect(0, 0, W * frac, 4);
  }
  for (const h of hands) if (h.landmarks) drawSkeleton(h.landmarks, 'rgba(79,195,247,.55)');
  hands.forEach((h, idx) => {
    if (!h.tracked) return;
    const x = h.palm.x * W, y = h.palm.y * H;
    ctx.fillStyle = h.pinch ? 'rgba(255,220,140,.85)' : (idx === 0 ? 'rgba(123,140,255,.7)' : 'rgba(255,140,220,.7)');
    ctx.beginPath(); ctx.arc(x, y, h.pinch ? 16 : 12, 0, Math.PI * 2); ctx.fill();
  });
  if (!hands.some(h => h.tracked)) {
    ctx.fillStyle = 'rgba(238,241,247,.55)'; ctx.font = '13px -apple-system,sans-serif'; ctx.textAlign = 'center';
    ctx.fillText('show your hand(s) to the camera — pinch over a zone to play', W / 2, H - 34);
  }
}

instTabs.addEventListener('click', (e) => {
  const b = e.target.closest('button[data-i]');
  if (!b) return;
  currentInst = b.dataset.i;
  instTabs.querySelectorAll('button').forEach(x => x.classList.toggle('on', x === b));
});

/* ══════════════════════════ AIR PAINT ══════════════════════════ */
const PAINT_COLORS = ['#ff5d7a', '#ffb347', '#ffe066', '#6fe08a', '#4fc3f7', '#b28dff'];
const paintState = { color: PAINT_COLORS[0], colorIdx: 0, last: [null, null], wasPinching: [false, false] };
function zoneForColor(x) { return Math.max(0, Math.min(PAINT_COLORS.length - 1, Math.floor(x * PAINT_COLORS.length))); }
function updatePaint(hands) {
  const W = canvas.width, H = canvas.height;
  const topStrip = H * 0.14;
  hands.forEach((h, idx) => {
    if (!h.tracked) { paintState.last[idx] = null; paintState.wasPinching[idx] = false; return; }
    if (h.fist) { paintCtx.clearRect(0, 0, paintCanvas.width, paintCanvas.height); paintState.last = [null, null]; return; }
    const tx = h.tip.x * W, ty = h.tip.y * H;
    if (h.pinch) {
      if (ty < topStrip) {
        if (!paintState.wasPinching[idx]) {
          paintState.colorIdx = zoneForColor(h.tip.x); paintState.color = PAINT_COLORS[paintState.colorIdx];
        }
        // dipping into the color strip must not leave a stale last-point
        // behind — otherwise the next stroke below jumps in a straight
        // line from wherever the pinch last drew, clean across the strip
        paintState.last[idx] = null;
      } else {
        paintCtx.strokeStyle = paintState.color;
        paintCtx.lineWidth = 3 + Math.max(0, Math.min(1, h.pinchAmt || 0)) * 10; // pinch harder = thicker stroke
        paintCtx.lineCap = 'round'; paintCtx.lineJoin = 'round';
        const last = paintState.last[idx];
        paintCtx.beginPath();
        if (last) { paintCtx.moveTo(last.x, last.y); paintCtx.lineTo(tx, ty); }
        else { paintCtx.moveTo(tx, ty); paintCtx.lineTo(tx + 0.1, ty + 0.1); }
        paintCtx.stroke();
        paintState.last[idx] = { x: tx, y: ty };
      }
    } else {
      paintState.last[idx] = null;
    }
    paintState.wasPinching[idx] = h.pinch;
  });
}
function renderPaint(hands) {
  const W = canvas.width, H = canvas.height;
  ctx.drawImage(paintCanvas, 0, 0);
  const topStrip = H * 0.14;
  const n = PAINT_COLORS.length;
  for (let i = 0; i < n; i++) {
    ctx.fillStyle = PAINT_COLORS[i];
    ctx.fillRect((i / n) * W, 0, W / n, topStrip);
    if (i === paintState.colorIdx) { ctx.strokeStyle = '#fff'; ctx.lineWidth = 3; ctx.strokeRect((i / n) * W + 2, 2, W / n - 4, topStrip - 4); }
  }
  for (const h of hands) if (h.landmarks) drawSkeleton(h.landmarks, 'rgba(79,195,247,.4)');
  hands.forEach(h => {
    if (!h.tracked) return;
    const x = h.tip.x * W, y = h.tip.y * H;
    ctx.fillStyle = h.fist ? 'rgba(255,90,90,.8)' : (h.pinch ? paintState.color : 'rgba(238,241,247,.6)');
    ctx.beginPath(); ctx.arc(x, y, h.pinch ? 8 : 6, 0, Math.PI * 2); ctx.fill();
  });
  if (!hands.some(h => h.tracked)) {
    ctx.fillStyle = 'rgba(238,241,247,.55)'; ctx.font = '13px -apple-system,sans-serif'; ctx.textAlign = 'center';
    ctx.fillText('show your hand to the camera', W / 2, H - 26);
  }
}

/* ══════════════════════════ BODY DODGE (pose) ══════════════════════════ */
const pgame = {
  score: 0, lives: 3, over: false, t: 0,
  body: { x: 0.5, y: 0.6, sx: 0.5, sy: 0.6 },
  hazards: [], pickups: [], particles: [], spawnTimer: 0, spawnEvery: 55
};
function resetPoseGame() {
  pgame.score = 0; pgame.lives = 3; pgame.over = false; pgame.t = 0;
  pgame.body.x = pgame.body.sx = 0.5; pgame.body.y = pgame.body.sy = 0.6;
  pgame.hazards = []; pgame.pickups = []; pgame.particles = []; pgame.spawnTimer = 0; pgame.spawnEvery = 55;
  scoreEl.textContent = '0'; game.lives = 3; renderLives();
  hdBestEl.textContent = 'best: ' + getBest(LS_KEY_POSE);
}
function spawnPoseEntity() {
  const isHazard = Math.random() < 0.65;
  const speed = 0.0018 + Math.random() * 0.0016 + Math.min(pgame.t / 8000, .0022);
  const x = Math.random(); const y = -0.08;
  (isHazard ? pgame.hazards : pgame.pickups).push({ x, y, vy: speed, r: 0.03 + Math.random() * 0.015, hue: isHazard ? 355 : 150 });
}
function updatePoseGame(torso) {
  pgame.t++;
  if (torso.tracked) {
    pgame.body.sx += (torso.x - pgame.body.sx) * 0.22;
    pgame.body.sy += (torso.y - pgame.body.sy) * 0.22;
  }
  pgame.body.x = pgame.body.sx; pgame.body.y = pgame.body.sy;
  pgame.spawnTimer++;
  if (pgame.spawnTimer >= pgame.spawnEvery) { pgame.spawnTimer = 0; spawnPoseEntity(); pgame.spawnEvery = Math.max(24, pgame.spawnEvery - 0.3); }
  for (const h of pgame.hazards) h.y += h.vy;
  for (const p of pgame.pickups) p.y += p.vy;
  for (const h of pgame.hazards) {
    if (Math.hypot(h.x - pgame.body.x, h.y - pgame.body.y) < h.r + 0.06) {
      h.hit = true; game.lives--; renderLives();
      for (let i = 0; i < 14; i++) {
        const a = Math.random() * Math.PI * 2, sp = 0.007 + Math.random() * 0.014;
        pgame.particles.push({ x: pgame.body.x, y: pgame.body.y, vx: Math.cos(a) * sp, vy: Math.sin(a) * sp, life: 30, hue: 355 });
      }
      if (game.lives <= 0) endPoseGame();
    }
  }
  for (const p of pgame.pickups) {
    if (Math.hypot(p.x - pgame.body.x, p.y - pgame.body.y) < p.r + 0.06) { p.hit = true; pgame.score += 10; scoreEl.textContent = String(pgame.score); }
  }
  pgame.hazards = pgame.hazards.filter(h => !h.hit && h.y < 1.1);
  pgame.pickups = pgame.pickups.filter(p => !p.hit && p.y < 1.1);
  for (const p of pgame.particles) { p.x += p.vx; p.y += p.vy; p.vx *= .94; p.vy *= .94; p.life--; }
  pgame.particles = pgame.particles.filter(p => p.life > 0);
}
function endPoseGame() {
  pgame.over = true;
  finalScoreEl.textContent = String(pgame.score);
  const best = getBest(LS_KEY_POSE);
  if (pgame.score > best) { setBest(LS_KEY_POSE, pgame.score); bestLineEl.textContent = 'new best!'; }
  else bestLineEl.textContent = 'best: ' + best;
  gameoverEl.style.display = 'flex';
}
function renderPoseGame(landmarks) {
  const W = canvas.width, H = canvas.height;
  ctx.strokeStyle = 'rgba(120,130,255,.06)'; ctx.lineWidth = 1;
  for (let x = 0; x < W; x += 40) { ctx.beginPath(); ctx.moveTo(x, 0); ctx.lineTo(x, H); ctx.stroke(); }
  if (landmarks) drawPoseSkeleton(landmarks);
  for (const h of pgame.hazards) {
    const x = h.x * W, y = h.y * H, r = h.r * W;
    const grad = ctx.createRadialGradient(x, y, 0, x, y, r * 2);
    grad.addColorStop(0, `hsla(${h.hue},90%,65%,.9)`); grad.addColorStop(1, `hsla(${h.hue},90%,55%,0)`);
    ctx.fillStyle = grad; ctx.beginPath(); ctx.arc(x, y, r * 2, 0, Math.PI * 2); ctx.fill();
    ctx.fillStyle = `hsl(${h.hue},85%,68%)`; ctx.beginPath(); ctx.arc(x, y, r, 0, Math.PI * 2); ctx.fill();
  }
  for (const p of pgame.pickups) {
    const x = p.x * W, y = p.y * H, r = p.r * W;
    ctx.fillStyle = `hsl(${p.hue},80%,60%)`; ctx.beginPath(); ctx.arc(x, y, r, 0, Math.PI * 2); ctx.fill();
  }
  for (const p of pgame.particles) {
    ctx.globalAlpha = Math.max(0, p.life / 30);
    ctx.fillStyle = `hsl(${p.hue},90%,65%)`;
    ctx.beginPath(); ctx.arc(p.x * W, p.y * H, 2.6, 0, Math.PI * 2); ctx.fill();
  }
  ctx.globalAlpha = 1;
  const bx = pgame.body.x * W, by = pgame.body.y * H;
  const g2 = ctx.createRadialGradient(bx, by, 0, bx, by, 34);
  g2.addColorStop(0, 'rgba(123,140,255,.5)'); g2.addColorStop(1, 'rgba(123,140,255,0)');
  ctx.fillStyle = g2; ctx.beginPath(); ctx.arc(bx, by, 34, 0, Math.PI * 2); ctx.fill();
  if (!landmarks) {
    ctx.fillStyle = 'rgba(238,241,247,.55)'; ctx.font = '13px -apple-system,sans-serif'; ctx.textAlign = 'center';
    ctx.fillText('step back so your whole upper body is in frame', W / 2, H - 26);
  }
}

/* ══════════════════════════ main loop ══════════════════════════ */
let loopErrorCount = 0;
function loop() {
  if (!running) return;
  // A single bad frame (a stray NaN, an out-of-range index, a landmark
  // detector hiccup) must never take the whole game down silently — that
  // is exactly what "everything just freezes, no error, no idea why"
  // looks like to a player. Catch per-frame, log once, keep the rAF
  // chain alive. If a mode is truly broken every single frame this still
  // bails out after a run of failures instead of spamming forever.
  try {
    runFrame();
    loopErrorCount = 0;
  } catch (e) {
    loopErrorCount++;
    if (loopErrorCount <= 3) console.error('Game Vision frame error:', e);
    if (loopErrorCount > 300) { console.error('Game Vision: too many consecutive errors, stopping.'); return; }
  }
  requestAnimationFrame(loop);
}

function runFrame() {
  const now = performance.now();

  if (mode === 'pose') {
    let torso = { tracked: false, x: 0.5, y: 0.6 };
    let lm = null;
    if (poseLandmarker && video.readyState >= 2) {
      const result = poseLandmarker.detectForVideo(video, now);
      if (result.landmarks && result.landmarks.length) {
        const raw = result.landmarks[0];
        lm = raw.map(p => ({ x: 1 - p.x, y: p.y, z: p.z }));
        const ids = [11, 12, 23, 24];
        const pts = ids.map(i => lm[i]).filter(Boolean);
        if (pts.length) {
          torso = { tracked: true, x: pts.reduce((s, p) => s + p.x, 0) / pts.length,
            y: pts.reduce((s, p) => s + p.y, 0) / pts.length };
        }
        statusEl.classList.add('ok'); statusText.textContent = 'Body tracked';
      } else { statusEl.classList.remove('ok'); statusText.textContent = 'No body in frame'; }
    }
    ctx.clearRect(0, 0, canvas.width, canvas.height);
    if (!pgame.over) updatePoseGame(torso);
    renderPoseGame(lm);
    return;
  }

  let hands = [
    { tracked: false, pinch: false, fist: false, palm: { x: 0.5, y: 0.5 }, tip: { x: 0.5, y: 0.5 }, landmarks: null },
    { tracked: false, pinch: false, fist: false, palm: { x: 0.5, y: 0.5 }, tip: { x: 0.5, y: 0.5 }, landmarks: null }
  ];
  if (handLandmarker && video.readyState >= 2) {
    const result = handLandmarker.detectForVideo(video, now);
    if (result.landmarks && result.landmarks.length) {
      result.landmarks.forEach((lm, i) => {
        if (i > 1) return;
        const mirrored = lm.map(p => ({ x: 1 - p.x, y: p.y, z: p.z }));
        const c = classifyHand(mirrored);
        hands[i] = { tracked: true, pinch: c.pinch, fist: c.fist, palm: c.palm, tip: c.tip, landmarks: mirrored };
      });
      statusEl.classList.add('ok');
      statusText.textContent = hands.filter(h => h.tracked).length + ' hand(s) tracked';
    } else { statusEl.classList.remove('ok'); statusText.textContent = 'No hand in frame'; }
  }

  ctx.clearRect(0, 0, canvas.width, canvas.height);
  if (mode === 'defender') { if (!game.over) updateDefender(hands); renderDefender(hands); }
  else if (mode === 'synth') { updateSynth(hands); renderSynth(hands); }
  else if (mode === 'paint') { updatePaint(hands); renderPaint(hands); }
}

/* ══════════════════════════ boot / UI wiring ══════════════════════════ */
async function ensureCameraAndModel(needPose) {
  if (!cameraReady) { await setupCamera(); resize(); cameraReady = true; }
  if (needPose) { if (!poseLandmarker) { loadState.textContent = 'Loading pose-tracking model…'; await setupPoseLandmarker(); } }
  else { if (!handLandmarker) { loadState.textContent = 'Loading hand-tracking model…'; await setupHandLandmarker(); } }
}

function hideAllHud() {
  hdHud.style.display = 'none'; synthHud.style.display = 'none'; paintHud.style.display = 'none';
}

async function chooseMode(which) {
  errEl.style.display = 'none';
  loadState.textContent = 'Starting camera…';
  try {
    await ensureCameraAndModel(which === 'pose');
    if (which === 'synth' && !toneReady) {
      loadState.textContent = 'Starting audio…';
      await Tone.start();
      buildVoices();
      toneReady = true;
    }
    mode = which;
    modeSelect.style.display = 'none';
    statusEl.style.display = 'flex';
    menuBtn2.style.display = 'block';
    hideAllHud();
    if (which === 'defender') { hdHud.style.display = 'flex'; document.querySelector('#hdHud .brand').innerHTML = 'HAND <span>DEFENDER</span>'; resetGame(); }
    else if (which === 'synth') {
      synthHud.style.display = 'flex'; updateLayerCount();
      if (Tone.Transport.state === 'paused' && loopLayers.length) Tone.Transport.start();
    }
    else if (which === 'paint') { paintHud.style.display = 'flex'; paintCtx.clearRect(0,0,paintCanvas.width,paintCanvas.height); }
    else if (which === 'pose') { hdHud.style.display = 'flex'; document.querySelector('#hdHud .brand').innerHTML = 'BODY <span>DODGE</span>'; resetPoseGame(); }
    running = true;
    loop();
  } catch (e) {
    errEl.style.display = 'block';
    errEl.textContent = 'Could not start: ' + (e && e.message ? e.message : e) +
      '. Camera access needs HTTPS and your permission — check the address bar.';
    loadState.textContent = '';
  }
}

document.getElementById('cardDefender').addEventListener('click', () => chooseMode('defender'));
document.getElementById('cardSynth').addEventListener('click', () => chooseMode('synth'));
document.getElementById('cardPaint').addEventListener('click', () => chooseMode('paint'));
document.getElementById('cardPose').addEventListener('click', () => chooseMode('pose'));
restartBtn.addEventListener('click', () => {
  gameoverEl.style.display = 'none';
  if (mode === 'pose') resetPoseGame(); else resetGame();
});
menuBtn2.addEventListener('click', () => {
  // leaving Air Synth used to leave Tone.Transport running — any recorded
  // loops kept looping audibly in the background with no visual trace,
  // which just sounds like a stuck/broken tab. Pause (not stop/dispose)
  // so the loops are exactly where you left them if you come back.
  if (mode === 'synth' && toneReady) { try { Tone.Transport.pause(); } catch (e) {} }
  if (recording) stopRecording();
  running = false; mode = null;
  hideAllHud(); statusEl.style.display = 'none';
  menuBtn2.style.display = 'none'; gameoverEl.style.display = 'none';
  ctx.clearRect(0, 0, canvas.width, canvas.height);
  paintBestBadges();
  modeSelect.style.display = 'flex'; loadState.textContent = '';
});
</script>
</body>
</html>
"""


@bp.route("/vision")
def vision_page():
    return Response(PAGE, mimetype="text/html")


@bp.route("/vision/api/jam", methods=["POST"])
def vision_jam():
    """
    One stateless completion call — no chat session, no persona, no
    history. Given a recorded sequence of zone indices (positions in a
    fixed on-screen scale/chord palette, NOT raw audio), ask the app's
    own fast-routed model for a short complementary sequence using the
    same palette, and return it as plain zone indices. Never touches
    orch.history/orch.ask — this must never create or append to a chat
    session, only borrow the router for one throwaway completion.
    """
    if _router is None:
        return jsonify({"ok": False, "error": "AI routing not available"}), 503
    data = request.get_json(force=True, silent=True) or {}
    instrument = str(data.get("instrument") or "lead")[:20]
    zone_count = int(data.get("zone_count") or 8)
    events = data.get("events") or []
    if not isinstance(events, list) or not events:
        return jsonify({"ok": False, "error": "no events"}), 400
    events = [int(e) for e in events[:64] if isinstance(e, (int, float))]
    zone_count = max(1, min(32, zone_count))

    prompt = (
        f"A player recorded this sequence of zone indices on a {zone_count}-position "
        f"musical palette (instrument: {instrument}), zero-indexed: {events}. "
        "Propose a short complementary 8-step phrase using indices from the SAME "
        f"0..{zone_count - 1} range that would sound good layered alongside it. "
        "Respond with ONLY a JSON array of 8 integers, nothing else — no words, "
        "no markdown, no explanation."
    )
    try:
        resp = _router.complete(
            [{"role": "system", "content": "You are a concise music-theory assistant. "
                                            "You only ever respond with a raw JSON array of integers."},
             {"role": "user", "content": prompt}],
            task="fast",
        )
        text = (resp.text or "").strip()
        m = re.search(r"\[[\s\S]*?\]", text)
        raw = json.loads(m.group(0)) if m else json.loads(text)
        notes = [int(n) for n in raw if isinstance(n, (int, float))]
        notes = [max(0, min(zone_count - 1, n)) for n in notes][:16]
        if not notes:
            return jsonify({"ok": False, "error": "model returned no usable notes"})
        return jsonify({"ok": True, "notes": notes})
    except Exception as e:  # noqa: BLE001
        return jsonify({"ok": False, "error": f"{type(e).__name__}: {e}"}), 502


_router = None


def mount_vision(app, router=None):
    """Call once from app.py, exactly like mount_missions(app, ...).
    `router` is the app's existing orch.router — passed in, never
    constructed here, so this file creates no LLM clients of its own."""
    global _router
    _router = router
    app.register_blueprint(bp)
