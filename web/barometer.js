"use strict";
/* Barometer Protocol — slice C demo.
   Labelled in-browser simulation. Zero external resources.
   One seeded trace per scenario; every policy is scored on that same trace. */

var HOURS = 240;          /* ten simulated days, one step per hour */
var HORIZON = 8;          /* an alarm is useful if storm follows within 8 h */
var TENDENCY_WINDOW = 6;  /* tendency = pressure change over 6 h */
var SEED = 20261213;
var reducedMotion = window.matchMedia("(prefers-reduced-motion: reduce)");

/* ---------- deterministic PRNG (mulberry32) ---------- */
function mulberry32(seed) {
  var a = seed >>> 0;
  return function () {
    a = (a + 0x6d2b79f5) >>> 0;
    var t = a;
    t = Math.imul(t ^ (t >>> 15), t | 1);
    t ^= t + Math.imul(t ^ (t >>> 7), t | 61);
    return ((t ^ (t >>> 14)) >>> 0) / 4294967296;
  };
}
function gauss(rand) { /* Box–Muller, seeded by rand */
  var u = Math.max(rand(), 1e-9), v = rand();
  return Math.sqrt(-2 * Math.log(u)) * Math.cos(2 * Math.PI * v);
}

/* ---------- latent regime scripts ---------- */
/* Regimes: calm / building / storm / clearing. The instrument never sees
   these; they drive true pressure and the storm hours used for scoring. */
function regimeAt(scenario, t) {
  switch (scenario) {
    case "stable":
      return "calm"; /* fair weather throughout; only instrument noise moves */
    case "false_alarm":
      return "calm"; /* pressure dips (below) but no storm ever comes */
    case "slow_build":
      if (t < 50) return "calm";
      if (t < 140) return "building";
      if (t < 176) return "storm";
      if (t < 210) return "clearing";
      return "calm";
    case "noisy":
      if (t < 90) return "calm";
      if (t < 128) return "building";
      if (t < 154) return "storm";
      if (t < 186) return "clearing";
      return "calm";
    case "abrupt_storm":
      if (t < 110) return "calm";
      if (t < 150) return "storm";
      if (t < 182) return "clearing";
      return "calm";
    case "regime_shift":
    default:
      if (t < 70) return "calm";
      if (t < 102) return "building";
      if (t < 142) return "storm";
      if (t < 178) return "clearing";
      return "calm";
  }
}

/* True-pressure target for a regime. Building slides downward over its span;
   clearing climbs back. The false-alarm scenario overrides the target with
   a deep dip that means nothing. */
function pressureTarget(scenario, regime, t) {
  if (scenario === "false_alarm") {
    if (t >= 80 && t < 104) return 1019 - (t - 80) * 1.3;    /* falls toward ~988 */
    if (t >= 104 && t < 128) return 988 + (t - 104) * 1.3;   /* recovers */
    return 1019;
  }
  switch (regime) {
    case "building": {
      var span = scenario === "slow_build" ? 90 : 38;
      var start = scenario === "slow_build" ? 50 : (scenario === "noisy" ? 90 : 70);
      var frac = Math.min(1, Math.max(0, (t - start) / span));
      return 1016 - frac * 18;                                /* 1016 → 998 */
    }
    case "storm": return 986;
    case "clearing": return 1006;
    default: return 1019;
  }
}

/* Build the one seeded trace for a scenario. Policies all read this. */
function buildTrace(scenario) {
  var rand = mulberry32(SEED + scenario.length * 7919 +
    scenario.charCodeAt(0) * 104729);
  var noiseSigma = scenario === "noisy" ? 2.1 : 0.55;
  var rows = [];
  var trueP = 1019, observed = 1019;
  for (var t = 0; t < HOURS; t++) {
    var regime = regimeAt(scenario, t);
    var target = pressureTarget(scenario, regime, t);
    /* True pressure eases toward the regime target. */
    trueP += (target - trueP) * 0.09 + gauss(rand) * 0.35;
    /* Aneroid lag: the needle chases the truth, plus instrument noise. */
    observed += (trueP - observed) * 0.38;
    var reading = observed + gauss(rand) * noiseSigma;
    rows.push({
      t: t, regime: regime, storm: regime === "storm",
      trueP: trueP, pressure: reading
    });
  }
  for (var i = 0; i < HOURS; i++) {
    var back = Math.max(0, i - TENDENCY_WINDOW);
    rows[i].tendency = rows[i].pressure - rows[back].pressure;
  }
  return rows;
}

/* ---------- policies: alarm rules over the same trace ---------- */
var POLICIES = {
  persistence: {
    name: "Persistence",
    alarm: function (row) { return row.storm; }
  },
  absolute: {
    name: "Absolute threshold",
    alarm: function (row) { return row.pressure < 1004; }
  },
  tendency: {
    name: "Tendency",
    alarm: function (row) { return row.tendency < -3.5; }
  },
  combined: {
    name: "Combined",
    alarm: function (row) {
      return (row.pressure < 1012 && row.tendency < -2) || row.pressure < 998;
    }
  },
  oracle: {
    name: "Oracle regime",
    alarm: function (row) { return row.regime === "building" || row.regime === "storm"; }
  }
};
var POLICY_ORDER = ["persistence", "absolute", "tendency", "combined", "oracle"];

/* Score one policy on the trace up to (and including) hour `upto`. */
function score(trace, policyKey, upto) {
  var alarmFn = POLICIES[policyKey].alarm;
  var alarms = 0, falseAlarms = 0, stormHours = 0, warned = 0, missed = 0;
  var firstOnset = -1, firstLead = null;
  var t, k;
  for (t = 0; t < HOURS; t++) {
    if (trace[t].storm && (t === 0 || !trace[t - 1].storm)) { firstOnset = t; break; }
  }
  for (t = 0; t <= upto; t++) {
    if (alarmFn(trace[t])) {
      alarms++;
      var useful = false;
      for (k = t; k <= Math.min(HOURS - 1, t + HORIZON); k++) {
        if (trace[k].storm) { useful = true; break; }
      }
      if (!useful) falseAlarms++;
      if (firstOnset > 0 && t < firstOnset && t >= firstOnset - 24 && firstLead === null) {
        firstLead = firstOnset - t;
      }
    }
    if (trace[t].storm) {
      stormHours++;
      var heard = false;
      for (k = Math.max(0, t - HORIZON); k <= t; k++) {
        if (alarmFn(trace[k])) { heard = true; break; }
      }
      if (heard) warned++; else missed++;
    }
  }
  return {
    alarms: alarms, falseAlarms: falseAlarms, stormHours: stormHours,
    warned: warned, missed: missed, firstLead: firstLead,
    hasStorm: firstOnset >= 0
  };
}

/* ---------- words for the needle ---------- */
function dialWord(p) {
  if (p < 990) return "stormy";
  if (p < 1002) return "rain";
  if (p < 1016) return "change";
  if (p < 1030) return "fair";
  return "very dry";
}
function tendencyWords(d) {
  if (d <= -4) return "falling fast";
  if (d <= -1.5) return "falling";
  if (d < 1.5) return "steady";
  if (d < 4) return "rising";
  return "rising fast";
}
function fmt(n, digits) { return n.toFixed(digits); }
function signed(n) { return (n >= 0 ? "+" : "−") + Math.abs(n).toFixed(1); }

/* ---------- dial construction ---------- */
var DIAL_MIN = 965, DIAL_MAX = 1055;
function angleFor(p) {
  var clamped = Math.min(DIAL_MAX, Math.max(DIAL_MIN, p));
  return -125 + (clamped - DIAL_MIN) / (DIAL_MAX - DIAL_MIN) * 250;
}
function polar(cx, cy, r, angleDeg) {
  var a = (angleDeg - 90) * Math.PI / 180;
  return [cx + r * Math.cos(a), cy + r * Math.sin(a)];
}
function buildDial() {
  var ticks = document.getElementById("dial-ticks");
  var words = document.getElementById("dial-words");
  var NS = document.getElementById("dial").namespaceURI;
  var p, i;
  for (p = 970; p <= 1050; p += 5) {
    var major = p % 10 === 0;
    var a = angleFor(p);
    var inner = polar(180, 168, major ? 118 : 126, a);
    var outer = polar(180, 168, 136, a);
    var line = document.createElementNS(NS, "line");
    line.setAttribute("x1", inner[0]); line.setAttribute("y1", inner[1]);
    line.setAttribute("x2", outer[0]); line.setAttribute("y2", outer[1]);
    line.setAttribute("class", major ? "tick tick-major" : "tick");
    ticks.appendChild(line);
    if (major) {
      var numPos = polar(180, 168, 104, a);
      var num = document.createElementNS(NS, "text");
      num.setAttribute("x", numPos[0]); num.setAttribute("y", numPos[1] + 4);
      num.setAttribute("class", "tick-num");
      num.textContent = String(p);
      ticks.appendChild(num);
    }
  }
  var labels = [
    [982, "STORMY", "dial-word storm"], [997, "RAIN", "dial-word"],
    [1010, "CHANGE", "dial-word"], [1024, "FAIR", "dial-word"],
    [1040, "VERY DRY", "dial-word dry"]
  ];
  for (i = 0; i < labels.length; i++) {
    var pos = polar(180, 168, 80, angleFor(labels[i][0]));
    var text = document.createElementNS(NS, "text");
    text.setAttribute("x", pos[0]); text.setAttribute("y", pos[1] + 5);
    text.setAttribute("class", labels[i][2]);
    text.textContent = labels[i][1];
    words.appendChild(text);
  }
}

/* ---------- trace chart ---------- */
function drawTrace(trace, cursor, policyKey) {
  var canvas = document.getElementById("trace");
  var dpr = window.devicePixelRatio || 1;
  var cssW = canvas.clientWidth || 720, cssH = 300;
  if (canvas.width !== Math.round(cssW * dpr)) {
    canvas.width = Math.round(cssW * dpr);
    canvas.height = Math.round(cssH * dpr);
  }
  var ctx = canvas.getContext("2d");
  ctx.setTransform(dpr, 0, 0, dpr, 0, 0);
  var W = cssW, H = cssH;
  var padL = 44, padR = 12, padT = 22, padB = 26;
  var plotW = W - padL - padR, plotH = H - padT - padB;
  var pMin = 972, pMax = 1036;
  function x(t) { return padL + t / (HOURS - 1) * plotW; }
  function y(p) { return padT + (pMax - p) / (pMax - pMin) * plotH; }

  ctx.clearRect(0, 0, W, H);

  /* true storm bands (teaching overlay — the instrument cannot see them) */
  ctx.fillStyle = "rgba(169, 62, 38, 0.13)";
  var t = 0;
  while (t < HOURS) {
    if (trace[t].storm) {
      var start = t;
      while (t < HOURS && trace[t].storm) t++;
      ctx.fillRect(x(start), padT, Math.max(2, x(t - 1) - x(start)), plotH);
    } else t++;
  }

  /* gridlines + axis labels */
  ctx.font = "11px ui-monospace, Menlo, monospace";
  [980, 1000, 1020].forEach(function (p) {
    ctx.strokeStyle = "#ddd0aa"; ctx.lineWidth = 1;
    ctx.beginPath(); ctx.moveTo(padL, y(p)); ctx.lineTo(W - padR, y(p)); ctx.stroke();
    ctx.fillStyle = "#4c5a52"; ctx.textAlign = "right";
    ctx.fillText(String(p), padL - 6, y(p) + 4);
  });
  ctx.textAlign = "center";
  [0, 60, 120, 180, 239].forEach(function (hour) {
    ctx.fillStyle = "#4c5a52";
    ctx.fillText("h" + hour, x(hour), H - 8);
  });

  /* absolute-threshold line */
  ctx.strokeStyle = "#9a6b24"; ctx.setLineDash([5, 4]); ctx.lineWidth = 1.2;
  ctx.beginPath(); ctx.moveTo(padL, y(1004)); ctx.lineTo(W - padR, y(1004)); ctx.stroke();
  ctx.setLineDash([]);
  ctx.fillStyle = "#6f4c14"; ctx.textAlign = "left";
  ctx.fillText("absolute threshold 1004", padL + 4, y(1004) - 5);

  /* alarm ticks for the selected policy, up to the cursor */
  var alarmFn = POLICIES[policyKey].alarm;
  ctx.strokeStyle = "#a93e26"; ctx.lineWidth = 2;
  for (t = 0; t <= cursor; t++) {
    if (alarmFn(trace[t])) {
      ctx.beginPath(); ctx.moveTo(x(t), padT - 12); ctx.lineTo(x(t), padT - 3); ctx.stroke();
    }
  }

  /* elapsed pressure line */
  ctx.strokeStyle = "#22302a"; ctx.lineWidth = 2; ctx.lineJoin = "round";
  ctx.beginPath();
  for (t = 0; t <= cursor; t++) {
    if (t === 0) ctx.moveTo(x(t), y(trace[t].pressure));
    else ctx.lineTo(x(t), y(trace[t].pressure));
  }
  ctx.stroke();

  /* cursor */
  ctx.strokeStyle = "#2f5d5a"; ctx.lineWidth = 1.4;
  ctx.beginPath(); ctx.moveTo(x(cursor), padT); ctx.lineTo(x(cursor), padT + plotH); ctx.stroke();
  ctx.fillStyle = "#a93e26";
  ctx.beginPath();
  ctx.arc(x(cursor), y(trace[cursor].pressure), 4, 0, 2 * Math.PI);
  ctx.fill();
}

/* ---------- state + rendering ---------- */
var state = {
  scenario: "regime_shift",
  policy: "combined",
  cursor: 0,
  playing: false,
  timer: null,
  trace: null
};

function el(id) { return document.getElementById(id); }

function statusSentence(row, alarming) {
  var s = "Hour " + row.t + " of " + HOURS + ". The glass reads " +
    fmt(row.pressure, 1) + " hPa (" + dialWord(row.pressure) + ") and is " +
    tendencyWords(row.tendency) + " (" + signed(row.tendency) +
    " hPa in six hours). " +
    POLICIES[state.policy].name + (alarming ? " raises the alarm." : " stays silent.") +
    " True regime, hidden from the instrument: " + row.regime +
    (row.storm ? " — it is storming now." : ".");
  return s;
}

function render(announce) {
  var row = state.trace[state.cursor];
  var alarming = POLICIES[state.policy].alarm(row);

  el("needle").style.transform = "rotate(" + angleFor(row.pressure) + "deg)";
  el("pressure-value").textContent = fmt(row.pressure, 1);
  el("pressure-word").textContent = "“" + dialWord(row.pressure) + "”";
  var arrow = el("tendency-arrow");
  var d = row.tendency;
  arrow.textContent = d <= -1.5 ? "↓" : (d >= 1.5 ? "↑" : "→");
  arrow.className = d <= -1.5 ? "falling" : "";
  el("tendency-text").textContent =
    "tendency " + signed(d) + " hPa / 6 h — " + tendencyWords(d);

  var s = score(state.trace, state.policy, state.cursor);
  el("status").textContent = statusSentence(row, alarming);
  el("counters").textContent =
    "So far — alarms raised: " + s.alarms +
    " · false alarms: " + s.falseAlarms +
    " · storm hours: " + s.stormHours +
    " (warned " + s.warned + ", missed " + s.missed + ")" +
    (s.firstLead !== null
      ? " · first warning came " + s.firstLead + " h before the storm"
      : "");
  if (announce) el("live-status").textContent = el("status").textContent +
    " " + el("counters").textContent;

  el("scrub").value = String(state.cursor);
  el("hour-label").textContent = state.cursor + " / " + HOURS;
  drawTrace(state.trace, state.cursor, state.policy);
}

function renderScoreboard() {
  var tbody = el("scoreboard").querySelector("tbody");
  tbody.innerHTML = "";
  var results = {};
  POLICY_ORDER.forEach(function (key) {
    var s = score(state.trace, key, HOURS - 1);
    results[key] = s;
    var tr = document.createElement("tr");
    if (key === state.policy) tr.className = "selected";
    var lead = !s.hasStorm ? "no storm in trace"
      : (s.firstLead === null ? "never warned" : s.firstLead + " h");
    [POLICIES[key].name, s.alarms, s.falseAlarms,
     s.warned + " of " + s.stormHours, s.missed, lead].forEach(function (v) {
      var td = document.createElement("td");
      td.textContent = String(v);
      tr.appendChild(td);
    });
    tbody.appendChild(tr);
  });

  /* Honest verdict for the selected policy, in words. */
  var sel = results[state.policy], pers = results.persistence;
  var v;
  if (!sel.hasStorm) {
    v = "No storm ever arrives in this trace, so every alarm is a false alarm. " +
      POLICIES[state.policy].name + " cried wolf " + sel.falseAlarms +
      " times; persistence, which only speaks once it is already storming, stayed silent. " +
      "That silence is not skill — it is the same rule that gives it no warning when a storm does come.";
  } else if (state.policy === "oracle") {
    v = "The oracle warned " + sel.warned + " of " + sel.stormHours +
      " storm hours with " + sel.falseAlarms + " false alarms — because it peeks at the " +
      "hidden regime. Treat it as the ceiling honest policies are measured against, not a rival.";
  } else {
    v = POLICIES[state.policy].name + " warned " + sel.warned + " of " + sel.stormHours +
      " storm hours, missed " + sel.missed + ", and raised " + sel.falseAlarms +
      " false alarms. Persistence warned " + pers.warned + " of " + pers.stormHours +
      " with " + pers.falseAlarms + " false alarms and no lead time at all. " +
      (sel.firstLead !== null
        ? "Its first warning came " + sel.firstLead + " hours before the storm — that lead is what tendency buys, and the false alarms are its price."
        : "It never warned before the storm arrived; on this trace the glass gave it nothing to read in time.");
  }
  el("verdict").textContent = v;
}

function setPlaying(playing) {
  state.playing = playing;
  var btn = el("play");
  btn.textContent = playing ? "❚❚ Pause" : "▶ Play";
  btn.setAttribute("aria-pressed", playing ? "true" : "false");
  if (state.timer) { clearInterval(state.timer); state.timer = null; }
  if (playing) {
    state.timer = setInterval(function () {
      if (state.cursor >= HOURS - 1) { setPlaying(false); render(true); return; }
      state.cursor++;
      render(false);
      if (state.cursor >= HOURS - 1) { setPlaying(false); render(true); }
    }, reducedMotion.matches ? 400 : 110);
  }
}

function rebuild(announce) {
  state.trace = buildTrace(state.scenario);
  state.cursor = 0;
  setPlaying(false);
  renderScoreboard();
  render(announce);
}

function init() {
  buildDial();
  el("motion-note").textContent = reducedMotion.matches
    ? "Reduced motion is on: playback runs slowly, the needle does not swing, and nothing auto-plays."
    : "Nothing auto-plays; press Play when ready.";

  el("play").addEventListener("click", function () {
    if (!state.playing && state.cursor >= HOURS - 1) state.cursor = 0;
    setPlaying(!state.playing);
    if (!state.playing) render(true);
  });
  el("step").addEventListener("click", function () {
    setPlaying(false);
    state.cursor = Math.min(HOURS - 1, state.cursor + 1);
    render(true);
  });
  el("restart").addEventListener("click", function () {
    setPlaying(false); state.cursor = 0; render(true);
  });
  el("scrub").addEventListener("input", function (e) {
    setPlaying(false);
    state.cursor = Number(e.target.value);
    render(false);
  });
  el("scrub").addEventListener("change", function () { render(true); });
  el("scenario").addEventListener("change", function (e) {
    state.scenario = e.target.value;
    rebuild(true);
  });
  var radios = document.querySelectorAll('input[name="policy"]');
  radios.forEach(function (radio) {
    radio.addEventListener("change", function () {
      state.policy = radio.value;   /* same trace — only the rule changes */
      renderScoreboard();
      render(true);
    });
  });
  window.addEventListener("resize", function () {
    drawTrace(state.trace, state.cursor, state.policy);
  });
  document.addEventListener("keydown", function (e) {
    var tag = (e.target && e.target.tagName) || "";
    if (tag === "SELECT" || tag === "TEXTAREA") return;
    if (e.key === " " && tag !== "BUTTON" && tag !== "INPUT") {
      e.preventDefault();
      if (!state.playing && state.cursor >= HOURS - 1) state.cursor = 0;
      setPlaying(!state.playing);
      if (!state.playing) render(true);
    } else if (e.key === "ArrowRight" && tag !== "INPUT") {
      setPlaying(false);
      state.cursor = Math.min(HOURS - 1, state.cursor + 1);
      render(true);
    } else if (e.key === "ArrowLeft" && tag !== "INPUT") {
      setPlaying(false);
      state.cursor = Math.max(0, state.cursor - 1);
      render(true);
    } else if ((e.key === "r" || e.key === "R") && tag !== "INPUT") {
      setPlaying(false); state.cursor = 0; render(true);
    } else if (e.key >= "1" && e.key <= "5" && tag !== "INPUT") {
      var key = POLICY_ORDER[Number(e.key) - 1];
      state.policy = key;
      document.querySelector('input[name="policy"][value="' + key + '"]').checked = true;
      renderScoreboard();
      render(true);
    }
  });

  rebuild(false);

  /* Loading state: shown in the HTML, lifted once the instrument is live. */
  var hide = function () { el("loading").hidden = true; };
  if (reducedMotion.matches) hide();
  else setTimeout(hide, 350);
}

if (document.readyState === "loading") {
  document.addEventListener("DOMContentLoaded", init);
} else {
  init();
}
