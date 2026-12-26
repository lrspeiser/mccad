"use strict";
const $ = (id) => document.getElementById(id);
const esc = (s) =>
  String(s ?? "").replace(
    /[&<>"']/g,
    (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" })[c],
  );
const num = (v, n = 2) => Number(v).toFixed(n);
const call = (name, args = {}) => window.webkit.messageHandlers.goals.postMessage({ name, args });
const startPlan = () => ({
  mission: "Check this STEP for unintended openings.",
  objectives: [
    { outcome: "Preserve intended features", test: "", required: true },
    { outcome: "", test: "", required: false },
  ],
  choice: "",
});
let references = [];
let plan = startPlan(),
  file = "",
  s = {},
  picture = "",
  feature = "",
  chosen = [],
  draw = false,
  strokes = [],
  line = null,
  comment = "",
  clarification = "";
function fail(err) {
  $("error").textContent = err.message || String(err);
  $("error").hidden = false;
  $("error").scrollIntoView({ block: "nearest" });
}
function showStatus(message) {
  $("status").textContent = message;
}
async function action(text, fn) {
  if (document.body.dataset.busy === "true") return;
  const t = performance.now();
  document.body.dataset.busy = "true";
  $("main").inert = true;
  $("error").hidden = true;
  const strip = document.createElement("div");
  strip.className = "busy";
  document.querySelector("header").append(strip);
  $("files").disabled = true;
  showStatus(text);
  const tick = setInterval(
    () => showStatus(text + "  ·  " + num((performance.now() - t) / 1000, 1) + " s"),
    150,
  );
  try {
    await fn();
    showStatus(
      (s.approved ? "Approved copy saved" : "Outpace MCP") +
        "   ·   Last action " +
        num((performance.now() - t) / 1000, 1) +
        " s",
    );
  } catch (e) {
    fail(e);
    showStatus("Review paused   ·   Your source is unchanged");
  } finally {
    clearInterval(tick);
    document.body.dataset.busy = "false";
    $("main").inert = false;
    $("files").disabled = false;
    strip.remove();
  }
}
function stage(n, body) {
  $("track").innerHTML = ["Setup", "Openings", "Repairs", "Decision"]
    .map(
      (v, i) =>
        '<span class="' +
        (i === n ? "now" : "") +
        '">' +
        (i < n ? "✓ " : "0" + (i + 1) + "  ") +
        v +
        "</span>",
    )
    .join("<i></i>");
  $("main").dataset.stage = ["goals", "review", "options", "decision"][n];
  $("main").innerHTML = body;
  $("error").hidden = true;
  window.scrollTo(0, 0);
}
function bind(id, fn) {
  if ($(id)) $(id).onclick = fn;
}
function title(kicker, name, detail, actions = "") {
  return (
    '<div class="bar"><div><div class="kicker">' +
    esc(kicker) +
    "</div><h1>" +
    esc(name) +
    "</h1><p>" +
    esc(detail) +
    "</p></div>" +
    actions +
    "</div>"
  );
}
function asset() {
  return '<div class="art grid panel"><svg viewBox="0 0 360 170" fill="none" stroke="#63d9c6" stroke-width="1.4" stroke-linejoin="round"><g transform="translate(180 75) skewY(-13)"><path fill="#10403d" d="M-103-26 L32-30 107 11 107 40 -29 45 -103 4 Z"/><path fill="#1c615a" d="M-103-26 32-30 107 11 -29 16Z"/><path d="M-29 16V45M-103-10 -29 32 107 27" stroke-dasharray="4 5" opacity=".65"/><g transform="translate(6 -8)"><path d="M-38 0v-34h76V0C38 27-38 27-38 0Z" fill="#14514e"/><ellipse cy="-34" rx="38" ry="19" fill="#226961"/><ellipse cy="-34" rx="20" ry="10" fill="#0a2626"/></g><ellipse cx="-71" cy="-19" rx="10" ry="5" fill="#081b1d"/><ellipse cx="72" cy="3" rx="10" ry="5" fill="#081b1d"/><path d="M-104 15v31m75 10v31m-75-51 75 41M-27 67 107 62m0-12v22" stroke="#46938d"/></g></svg></div>';
}
function checkLength(text, max, field) {
  if (Array.from(text).length > max)
    throw new Error(field + " can contain up to " + max + " characters. Shorten it to continue.");
}
function inspectionSetup(expanded = $("criteria")?.open ?? false) {
  const rows = plan.objectives
    .map(
      (o, i) =>
        '<div class="rank"><div class="num">' +
        (i + 1) +
        '</div><div><textarea rows="2" id="goal' +
        i +
        '" aria-label="Priority ' +
        (i + 1) +
        '" placeholder="' +
        (i ? "A second outcome to balance" : "What must the design do?") +
        '">' +
        esc(o.outcome) +
        '</textarea><textarea rows="2" class="test" id="test' +
        i +
        '" aria-label="Acceptance test ' +
        (i + 1) +
        '" placeholder="How will we test it?">' +
        esc(o.test) +
        '</textarea></div><div><div class="row"><button title="Move up" id="up' +
        i +
        '" ' +
        (i ? "" : "disabled") +
        '>↑</button><button title="Move down" id="down' +
        i +
        '" ' +
        (i < plan.objectives.length - 1 ? "" : "disabled") +
        '>↓</button><button title="Remove objective" id="remove' +
        i +
        '" ' +
        (plan.objectives.length === 1 ? "disabled" : "") +
        '>×</button></div><label><input type="checkbox" id="req' +
        i +
        '" ' +
        (o.required ? "checked" : "") +
        "> Required</label></div></div>",
    )
    .join("");
  stage(
    0,
    title(
      "STEP inspection",
      "Check for unintended openings",
      "Choose a single STEP solid. Outpace checks for holes that open into a larger bore and keeps your original file unchanged.",
    ) +
      '<div class="split inspection"><div class="source panel pad">' +
      asset() +
      '<div class="row"><button id="choose">' +
      esc(file || "Choose a STEP file…") +
      '</button></div><div class="end"><button id="inspect" class="primary" ' +
      (file ? "" : "disabled") +
      '>Inspect STEP →</button></div></div>' +
      '<div class="panel pad"><h2>What to check</h2><p class="inspection-summary">' +
      esc(plan.mission) +
      '</p><details id="criteria"' + (expanded ? " open" : "") + '>' +
      '<summary id="customize">Customize inspection checks</summary>' +
      '<div class="mission"><h3>Inspection goal</h3><textarea rows="2" id="mission" placeholder="Which features should the repair preserve?">' +
      esc(plan.mission) +
      '</textarea></div><div class="row priority"><h3>Ranked objectives</h3><span class="grow"></span><button id="add" class="quiet" ' +
      (plan.objectives.length >= 10 ? "disabled" : "") +
      ">＋ Add objective</button></div>" +
      rows +
      '<div class="row priority"><button id="attach" class="quiet">＋ Add project reference</button><span class="sub" id="references">' +
      esc(references.join(" · ") || "Optional · manual, sketch or photo") +
      '</span></div><p class="sub">Changing these checks leaves your project goals unchanged.</p></details></div></div>',
  );
  $("mission").oninput = (e) => {
    plan.mission = e.target.value;
    document.querySelector(".inspection-summary").textContent = plan.mission;
  };
  plan.objectives.forEach((o, i) => {
    $("goal" + i).oninput = (e) => (o.outcome = e.target.value);
    $("test" + i).oninput = (e) => (o.test = e.target.value);
    $("req" + i).onchange = (e) => (o.required = e.target.checked);
    for (const delta of [-1, 1])
      bind((delta < 0 ? "up" : "down") + i, () => {
        plan.objectives.splice(i + delta, 0, ...plan.objectives.splice(i, 1));
        inspectionSetup();
      });
    bind("remove" + i, () => {
      plan.objectives.splice(i, 1);
      inspectionSetup();
    });
  });
  bind("add", () => {
    plan.objectives.push({ outcome: "", test: "", required: false });
    inspectionSetup();
    $("goal" + (plan.objectives.length - 1)).focus();
  });
  bind("choose", async () => {
    try {
      const v = await call("choose");
      if (v.file) {
        file = v.file;
        inspectionSetup();
      }
    } catch (e) {
      fail(e);
    }
  });
  const prepare = () => {
    checkLength(plan.mission, 600, "Use & environment");
    plan.objectives.forEach((o, i) => {
      checkLength(o.outcome, 220, "Priority " + (i + 1));
      checkLength(o.test, 220, "Acceptance test " + (i + 1));
      if (!o.outcome.trim() && o.test.trim())
        throw new Error("Add an outcome for priority " + (i + 1) + " to keep its test.");
    });
    const g = { ...plan, objectives: plan.objectives.filter((o) => o.outcome.trim()) };
    if (!g.mission.trim() || !g.objectives.length)
      throw new Error("Enter the inspection goal and at least one check.");
    return g;
  };
  bind("attach", () => action("Adding reference", async () => {
    const reply = await call("attach");
    if (reply.filename) {
      if (!references.includes(reply.filename)) references.push(reply.filename);
      $("references").textContent = references.join(" · ");
    }
  }));
  bind("inspect", () =>
    action("Measuring round holes and checking centerline sections", async () => {
      let g;
      try {
        g = prepare();
      } catch (error) {
        $("criteria").open = true;
        throw error;
      }
      s = await call("review_step", { goals: g });
      picture = s.image;
      plan = g;
      feature = Object.keys(s.views).sort()[0] || "";
      chosen = [];
      clearDraft();
      review();
    }),
  );
}
function clearDraft() {
  strokes = [];
  line = null;
  draw = false;
  comment = "";
  clarification = "";
}
function active() {
  return s.issues.find((f) => f.id === feature);
}
function measurement() {
  return s.measurements?.find((f) => f.id === feature);
}
function part(markers) {
  const pins = markers
    ? Object.entries(s.positions)
        .filter(([id]) => s.views[id])
        .map(
          ([id, pos]) =>
            '<button class="marker ' +
            (id === feature ? "active" : "") +
            '" data-hole="' +
            esc(id) +
            '" style="left:' +
            pos[0] * 100 +
            "%;top:" +
            pos[1] * 100 +
            '%"><span>' +
            esc(id) +
            "</span></button>",
        )
        .join("")
    : "";
  return (
    '<div class="model grid"><div><img alt="Projected view from the original STEP" src="data:image/png;base64,' +
    picture +
    '">' +
    pins +
    "</div></div>"
  );
}

let mmPerUnit = window.outpaceUnits === "imperial" ? 25.4 : 1;
let lengthSuffix = mmPerUnit === 1 ? " mm" : " in";
const lengthNumber = (value, digits = 2) => num(value / mmPerUnit, mmPerUnit === 1 ? digits : digits + 2);
window.setOutpaceUnits = (units) => {
  const wall = $("wall");
  const edited = wall && wall.value !== wall.defaultValue;
  const mm = edited && wall.value !== "" ? Number(wall.value) * mmPerUnit : null;
  mmPerUnit = units === "imperial" ? 25.4 : 1;
  lengthSuffix = mmPerUnit === 1 ? " mm" : " in";
  if ($("cutB")) {
    options();
    if (edited) $("wall").value = mm === null ? "" : String(mm / mmPerUnit);
  } else if ($("result")) decision();
  else if ($("cut")) review();
};
function paint(id, b, ink = false) {
  const el = $(id),
    v = b ? s.alternative[feature] : s.views[feature];
  if (!el || !v) return;
  const w = 1200,
    h = 558;
  el.width = w;
  el.height = h;
  const ctx = el.getContext("2d"),
    scale = Math.min((w * 0.86) / v.width, (h * 0.94) / v.height),
    x = (w - v.width * scale) / 2,
    y = (h - v.height * scale) / 2;
  ctx.fillStyle = "#091719";
  ctx.fillRect(0, 0, w, h);
  ctx.fillStyle = "#1b3035";
  for (let i = 0; i < w; i += 32) for (let j = 0; j < h; j += 32) ctx.fillRect(i, j, 2, 2);
  ctx.save();
  ctx.translate(x, y);
  ctx.scale(scale, scale);
  const cut = new Path2D(v.path);
  const fill = ctx.createLinearGradient(0, 0, 0, v.height);
  fill.addColorStop(0, b ? "#6adaca" : "#90aab1");
  fill.addColorStop(1, b ? "#207b72" : "#44616a");
  ctx.fillStyle = fill;
  ctx.fill(cut);
  ctx.strokeStyle = b ? "#4aab9e" : "#67858c";
  ctx.lineWidth = 0.85 / scale;
  ctx.stroke(cut);
  ctx.clip(cut);
  ctx.strokeStyle = "#04253042";
  ctx.lineWidth = 2 / scale;
  for (let i = -h; i < w; i += 23) {
    ctx.beginPath();
    ctx.moveTo(i / scale, v.height);
    ctx.lineTo(i / scale + v.height, 0);
    ctx.stroke();
  }
  ctx.restore();
  const end = y + scale * v.limit,
    top = y + scale * v.entry,
    thickness = b ? measurement().center_material_mm : 0;
  ctx.strokeStyle = b ? "#d1fff6" : "#ffac68";
  ctx.lineWidth = 4;
  ctx.setLineDash([13, 11]);
  ctx.beginPath();
  ctx.moveTo(w / 2, top - 12);
  ctx.lineTo(w / 2, end + (b ? -scale * thickness : 47));
  ctx.stroke();
  ctx.setLineDash([]);
  ctx.fillStyle = b ? "#90ffe6" : "#ffb16d";
  if (b) {
    ctx.fillRect(w / 2 - 5, end - scale * thickness, 10, scale * thickness);
  } else {
    ctx.beginPath();
    ctx.moveTo(w / 2 - 15, end + 28);
    ctx.lineTo(w / 2, end + 52);
    ctx.lineTo(w / 2 + 15, end + 28);
    ctx.stroke();
  }
  ctx.textAlign = "center";
  ctx.font = "600 27px -apple-system, sans-serif";
  ctx.fillStyle = "#c0d2d3";
  ctx.fillText("Ø" + lengthNumber(active().diameter_mm) + lengthSuffix, w / 2, top - 29);
  ctx.font = "500 26px -apple-system, sans-serif";
  ctx.fillStyle = "#9cb8bc";
  ctx.fillText("Ø" + lengthNumber(active().bore_mm) + lengthSuffix + " bore", w / 2, Math.min(h - 16, end + 91));
  if (ink)
    for (const path of [...strokes, ...(line ? [line] : [])]) {
      ctx.beginPath();
      path.forEach(([u, v], i) => (i ? ctx.lineTo(u * w, v * h) : ctx.moveTo(u * w, v * h)));
      ctx.lineWidth = 15;
      ctx.lineJoin = "round";
      ctx.lineCap = "round";
      ctx.strokeStyle = "#3c1713aa";
      ctx.stroke();
      ctx.lineWidth = 9;
      ctx.strokeStyle = "#ff6653";
      ctx.stroke();
    }
}
function review() {
  const keys = Object.keys(s.views).sort(),
    n = s.issues.filter((f) => f.kind === "open_into_bore").length;
  const rows = s.issues
    .map(
      (f) =>
        '<div class="feature ' +
        (feature === f.id ? "active" : "") +
        '"><label><input id="pick' +
        esc(f.id) +
        '" type="checkbox" ' +
        (s.views[f.id] && !s.partial ? "" : "disabled") +
        " " +
        (chosen.includes(f.id) ? "checked" : "") +
        "><b>" +
        esc(f.id) +
        "</b> Ø" +
        lengthNumber(f.diameter_mm) +
        lengthSuffix + '</label><span class="sub">' +
        f.entry.map((v) => lengthNumber(v, 1)).join(", ") +
        lengthSuffix + '</span><span class="warn">' +
        (f.kind === "open_into_bore" ? "Open to bore" : lengthNumber(f.center_material_mm) + lengthSuffix + " wall") +
        "</span>" +
        (s.views[f.id] ? '<button data-hole="' + esc(f.id) + '" class="quiet">Section ↗</button>' : "") +
        "</div>",
    )
    .join("");
  stage(
    1,
    title(
      "STEP review   /   " + s.file,
      n ? n + " opening" + (n === 1 ? "" : "s") + " into a larger bore" : "Section review",
      n ? "The highlighted paths may be intentional. Check them against your top priority." : s.scope,
      '<button id="change">Edit inspection checks</button>',
    ) +
      '<div class="split review"><div class="stack panel">' +
      part(true) +
      rows +
      "</div>" +
      '<div class="panel stack"><div class="pad row"><h3>' +
      (feature ? "Section through " + feature : "Sampled features") +
      '</h3><span class="grow"></span><span class="chip ' +
      (n ? "warn" : "") +
      '">' +
      (s.partial ? "Partial screen" : n ? "Open path" : "Review") +
      "</span></div>" +
      (feature
        ? '<canvas class="section" id="cut"></canvas><div class="description"><h2 class="warn">0.00' + lengthSuffix + ' wall</h2><p>The Ø' +
          lengthNumber(active().diameter_mm) +
          lengthSuffix + " opening reaches the Ø" +
          lengthNumber(active().bore_mm) +
          lengthSuffix + " bore after " +
          lengthNumber(active().distance_to_bore_mm) +
          lengthSuffix + ".</p><h3>Should this path stay open?</h3><p>Keep the opening for access or flow. Leave a wall if the bore must stay isolated.</p></div>"
        : '<div class="description">' +
          (s.issues.length
            ? "Check the measured material before revising."
            : "No paths flagged in the sampled sections.") +
          "<p>" +
          esc(s.scope) +
          "</p></div>") +
      "</div></div>" +
      '<div class="end"><div class="grow"><b class="teal">Priority 1</b>　' +
      esc(plan.objectives[0].outcome) +
      "</div>" +
      (keys.length
        ? '<button id="all">' +
          (chosen.length === keys.length ? "Clear selection" : "Select all openings") +
          '</button><button id="compare" class="primary" ' +
          (!chosen.length || s.partial ? "disabled" : "") +
          ">Compare options →</button>"
        : "") +
      "</div>" +
      '<p class="sub">' +
      (s.partial ? "Partial screen. " : "") +
      (n > keys.length ? "Only the first 12 paths can be compared. " : "") +
      "The " + lengthNumber(1) + lengthSuffix + " starting wall is a review setting. Verify the intended function and remaining thread depth.</p>",
  );
  paint("cut", false);
  bind("change", () => inspectionSetup(true));
  document.querySelectorAll("[data-hole]").forEach(
    (e) =>
      (e.onclick = () => {
        feature = e.dataset.hole;
        review();
      }),
  );
  keys.forEach(
    (id) =>
      ($("pick" + id).onchange = (e) => {
        chosen = e.target.checked ? [...chosen, id] : chosen.filter((x) => x !== id);
        feature = id;
        review();
      }),
  );
  bind("all", () => {
    chosen = chosen.length === keys.length ? [] : keys;
    review();
  });
  bind("compare", () => build(s.threshold));
}
async function build(wall) {
  await action("Building option B and reimporting the STEP", async () => {
    if (!Number.isFinite(wall) || wall <= 0) throw new Error("Use a positive wall thickness.");
    s = await call("compare_paths", { selected: chosen, revision: s.revision, wall_mm: wall });
    if (!chosen.includes(feature)) feature = chosen[0];
    clearDraft();
    options();
  });
}
function card(b) {
  const o = b ? "B" : "A",
    m = measurement();
  return (
    '<div class="panel option' +
    o +
    '"><div class="row title"><span class="letter ' +
    (b ? "" : "warm") +
    '">' +
    o +
    "</span><div><h3>" +
    (b ? "Isolate the bore" : "Keep the open path") +
    "</h3><p>" +
    (b ? "Flat-bottom blind hole" : "Original STEP") +
    '</p></div><span class="grow"></span><span class="chip ' +
    (b ? "" : "warn") +
    '">' +
    (b ? "Rechecked" : "Open") +
    "</span></div>" +
    '<canvas id="cut' +
    o +
    '" class="section"></canvas><div class="measure"><div><div class="meta">Center wall</div><strong class="' +
    (b ? "teal" : "warn") +
    '">' +
    (b ? lengthNumber(m.center_material_mm) : "0.00") +
    lengthSuffix + '</strong></div><div><div class="meta">' +
    (b ? "Blind depth" : "Depth to bore") +
    "</div><strong>" +
    lengthNumber(b ? m.depth_mm : active().distance_to_bore_mm) +
    lengthSuffix + "</strong></div></div>" +
    '<div class="feature"><span class="sub">' +
    (b ? "Loses " + lengthNumber(m.center_material_mm) + lengthSuffix + " of depth" : "Preserves through access") +
    '</span><button id="choose' +
    o +
    '" class="' +
    (b ? "primary" : "") +
    '">Choose ' +
    o +
    " →</button></div></div>"
  );
}
function options() {
  const tabs = chosen
    .map(
      (id) =>
        '<button class="' +
        (feature === id ? "selected" : "") +
        '" data-select="' +
        id +
        '">' +
        id +
        "</button>",
    )
    .join("");
  const txt = clarification || s.astra?.reply;
  stage(
    2,
    title(
      "Options   /   " + s.file + "   /   Revision " + s.revision,
      "Compare the two paths",
      plan.objectives[0].outcome,
      '<div class="row compact">Section ' + tabs + '<button id="back">Review holes</button></div>',
    ) +
      '<div class="pair compare">' +
      card(false) +
      card(true) +
      "</div>" +
      (txt
        ? '<div style="margin-top:13px" class="notice"><strong>Astra 6.3</strong>' + esc(txt) + "</div>"
        : "") +
      '<div class="panel feedback"><div class="row"><h3>Revise option B</h3><button id="pen" class="' +
      (draw ? "selected" : "") +
      '">' +
      (draw ? "● Marker on" : "✎ Mark up B") +
      '</button><button id="undo" class="quiet">Undo</button><span class="grow"></span><span class="sub">' +
      chosen.length +
      " selected   ·   " +
      esc(chosen.join(" + ")) +
      "</span></div>" +
      '<div class="row"><textarea rows="2" id="comment" aria-label="Feedback for Astra" placeholder="Circle a feature on B and describe what to change…">' +
      esc(comment) +
      '</textarea><button class="primary" id="send">Send to Astra ↑</button></div></div>' +
      '<div class="end"><span class="sub">Astra receives the marked section, goals and measurements. Only you can approve.</span><div class="row compact"><label>Wall <input type="number" id="wall" step="any" min="0" value="' +
      lengthNumber(measurement().center_material_mm) +
      '">' + lengthSuffix + '</label><button id="local">Rebuild locally</button></div></div>',
  );
  paint("cutA", false);
  paint("cutB", true, true);
  const canvas = $("cutB");
  function refresh() {
    canvas.classList.toggle("draw", draw);
    $("pen").classList.toggle("selected", draw);
    $("pen").textContent = draw ? "● Marker on" : "✎ Mark up B";
    $("undo").disabled = !strokes.length;
    $("send").disabled = !strokes.length || !comment.trim();
    for (const id of ["chooseA", "chooseB", "local", "back"])
      $(id).disabled = !!(strokes.length || comment.trim());
    document.querySelectorAll("[data-select]").forEach((btn) => (btn.disabled = !!strokes.length));
  }
  refresh();
  document.querySelectorAll("[data-select]").forEach(
    (e) =>
      (e.onclick = () => {
        feature = e.dataset.select;
        options();
      }),
  );
  bind("pen", () => {
    draw = !draw;
    refresh();
  });
  function point(e) {
    const r = canvas.getBoundingClientRect(),
      ratio = Math.min(r.width / canvas.width, r.height / canvas.height);
    return [
      (e.clientX - r.left - r.width / 2) / (ratio * canvas.width) + 0.5,
      (e.clientY - r.top - r.height / 2) / (ratio * canvas.height) + 0.5,
    ].map((v) => Math.min(1, Math.max(0, v)));
  }
  canvas.onpointerdown = (e) => {
    if (!draw) return;
    line = [point(e)];
    if (e.isTrusted) canvas.setPointerCapture(e.pointerId);
  };
  canvas.onpointermove = (e) => {
    if (line && line.length < 2500) {
      line.push(point(e));
      paint("cutB", true, true);
    }
  };
  canvas.onpointerup = (e) => {
    if (line) {
      line.push(point(e));
      strokes.push(line);
      line = null;
      paint("cutB", true, true);
      refresh();
    }
  };
  canvas.onpointercancel = () => {
    line = null;
    paint("cutB", true, true);
  };
  bind("undo", () => {
    strokes.pop();
    paint("cutB", true, true);
    refresh();
  });
  $("comment").oninput = (e) => {
    comment = e.target.value;
    refresh();
  };
  bind("send", () =>
    action("Astra is reviewing the markup and checking a revised STEP", async () => {
      checkLength(comment, 1200, "Feedback");
      const req = {
        revision: s.revision,
        comment,
        feature,
        image_png: canvas.toDataURL("image/png").split(",")[1],
      };
      const answer = await call("revise_from_markup", req);
      if (answer.clarification) clarification = answer.clarification;
      else {
        s = answer;
        clearDraft();
      }
      options();
    }),
  );
  bind("local", () => build($("wall").value === $("wall").defaultValue
    ? measurement().center_material_mm : Number($("wall").value) * mmPerUnit));
  bind("back", review);
  bind("chooseA", () => confirmChoice("A"));
  bind("chooseB", () => confirmChoice("B"));
}
function confirmChoice(o) {
  const dialog = $("confirmation"),
    b = o === "B";
  const sha = b ? s.option_sha256 : s.source_sha256;
  dialog.innerHTML =
    '<div class="kicker">User decision   /   Revision ' +
    s.revision +
    "</div><h2>Approve option " +
    o +
    "?</h2><p>" +
    esc(s.file) +
    "  ·  " +
    esc(chosen.join(" + ")) +
    "</p><p>" +
    (b
      ? "Keep " +
        lengthNumber(measurement().center_material_mm) +
        lengthSuffix + " of material at each selected hole. Confirm the shorter " +
        lengthNumber(measurement().depth_mm) +
        lengthSuffix + " depth is acceptable."
      : "Preserve the openings into the main bore.") +
    "</p>" +
    "<p>Priority 1 · " +
    esc(plan.objectives[0].outcome) +
    '</p><p class="mono">STEP  ' +
    sha.slice(0, 16) +
    "…</p>" +
    '<label><input id="accept" type="checkbox">I reviewed the tradeoff and select this design copy. Manufacturing checks remain open.</label>' +
    '<div class="end"><button id="cancel">Cancel</button><button id="approve" class="primary" disabled>Approve ' +
    o +
    " &amp; save STEP</button></div>";
  $("accept").onchange = (e) => ($("approve").disabled = !e.target.checked);
  bind("cancel", () => dialog.close());
  bind("approve", () => {
    if (!$("accept").checked) return;
    dialog.close();
    action("Checking the selected file and saving a separate STEP", async () => {
      s = await call("approve_design", {
        revision: s.revision,
        option: o,
        step_sha256: sha,
        confirmed: true,
      });
      decision();
    });
  });
  dialog.showModal();
}
function decision() {
  const b = s.approved.choice === "B";
  stage(
    3,
    title(
      "Decision   /   " + s.file,
      "Option " + s.approved.choice + " approved",
      s.approved.source_unchanged
        ? "Saved a separate STEP and verified the copy. The original is unchanged."
        : "Saved a separate STEP from the pinned review input.",
    ) +
      '<div class="split success"><div class="panel stack">' +
      part(false) +
      '<div class="feature"><b>Source view</b><span class="sub">External mounting positions preserved</span></div></div>' +
      '<div class="panel stack"><div class="row" style="padding:14px 20px"><h3>Approved section · ' +
      feature +
      '</h3><span class="grow"></span><span class="chip">STEP verified</span></div><canvas class="section" id="result"></canvas><div class="pad">' +
      s.measurements
        .map(
          (m) =>
            '<div class="row"><b>' +
            m.id +
            "</b><span>" +
            (b ? lengthNumber(m.depth_mm) + lengthSuffix + " deep" : "Through") +
            '</span><b class="teal">' +
            (b ? lengthNumber(m.center_material_mm) + lengthSuffix + " wall" : "Open") +
            "</b></div>",
        )
        .join("") +
      '<p class="mono">SHA-256   ' +
      s.approved.sha256.slice(0, 18) +
      '…</p><button class="primary" id="reveal">Show approved STEP in Finder ↗</button></div></div></div>' +
      '<div class="notice" style="margin-top:17px"><strong>Design copy saved</strong> ' +
      (s.feedback ? "Markup, user comment, " : "") +
      "measurements and decision saved together. Check tooling, tolerances and fastener engagement before manufacture.</div>",
  );
  paint("result", b);
  bind("reveal", () => call("reveal").catch(fail));
}
bind("files", () => call("reviews").catch(fail));
call("initial")
  .then((init) => {
    const { references: files, ...saved } = init;
    references = files || [];
    if (saved.mission) plan = saved;
    inspectionSetup();
    document.body.dataset.ready = "yes";
  })
  .catch(fail);
