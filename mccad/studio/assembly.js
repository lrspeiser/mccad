'use strict';
const $ = (id) => document.getElementById(id),
  esc = (x) =>
    String(x ?? '').replace(
      /[&<>"]/g,
      (c) => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;' })[c],
    );
const axes = { top: [0, 1, 2], front: [0, 2, 1], right: [1, 2, 0] },
  units = ['X', 'Y', 'Z'];
const pending = new Map(),
  zero = [0, 0, 0],
  waits = new Set(['checking', 'exporting', 'reading']);
let seq = 0,
  thread = 'board',
  scene = null,
  view = 'top',
  cam = { x: 0, y: 0, span: 1 },
  pick = null,
  choice = null,
  draft = null,
  down = null,
  locked = false,
  ids = null,
  gl = null,
  program = null,
  buffers = {},
  uni = {};
function hostUpdate(fields) {
  if (window.outpaceHost)
    window.webkit.messageHandlers.studio.postMessage({
      action: 'workspace',
      id: 'workspace',
      thread,
      ...fields,
    });
}
if (window.outpaceHost) {
  document.documentElement.classList.add('hosted');
  // Keep the same controls, handlers and keyboard shortcuts in the selection pane.
  $('actions').prepend($('move'), $('clear'));
}
let deferredRequest;
function openOutpaceAssembly(request) {
  if (locked) {
    deferredRequest = request;
    return;
  }
  if (request.op === 'resume') openBoard('resume', request.id);
  else if (request.op === 'kitbot') openBoard('open');
  else if (request.op === 'sample') openBoard('sample');
  else if (request.op === 'import')
    openBoard('import', null, { source: request.source, title: request.title });
}
function receive(id, res) {
  const done = pending.get(id);
  if (done) {
    pending.delete(id);
    if (res.error) done.reject(Error(res.error));
    else done.resolve(res);
  }
}
function rpc(action, body = {}) {
  return new Promise((resolve, reject) => {
    const id = 'a' + ++seq;
    pending.set(id, { resolve, reject });
    window.webkit.messageHandlers.studio.postMessage({ action, id, thread, ...body });
  });
}
const call = (op, body = {}) =>
  rpc('assembly', { board: { op, revision: scene?.revision || 0, view, ...body } });
let lengthUnit = window.outpaceUnits === 'imperial' ? 'in' : 'mm';
window.setOutpaceUnits = (choice) => {
  lengthUnit = choice === 'imperial' ? 'in' : 'mm';
  if (scene) { overlay(); refresh(); }
};
const fmt = (n) => lengthUnit === 'in' ? (n / 25.4).toFixed(3) : Number(n).toFixed(2),
  waiting = () => waits.has(scene?.job?.status),
  selected = (id, key) => key && (id === key || id.startsWith(key + '.'));
const message = (title, text, cls = '') =>
  '<div class="msg ' + cls + '"><b>' + esc(title) + '</b>' + text + '</div>';
const error = (e) => {
  $('failure').textContent = e?.message || e || '';
};
function shader(type, src) {
  const sh = gl.createShader(type);
  gl.shaderSource(sh, src);
  gl.compileShader(sh);
  if (!gl.getShaderParameter(sh, gl.COMPILE_STATUS)) throw Error(gl.getShaderInfoLog(sh));
  return sh;
}
async function setup() {
  gl = $('cad').getContext('webgl2', {
    alpha: true,
    preserveDrawingBuffer: true,
    antialias: false,
    premultipliedAlpha: false,
  });
  if (!gl) throw Error('WebGL 2 is required to show the assembly.');
  program = gl.createProgram();
  gl.attachShader(
    program,
    shader(
      gl.VERTEX_SHADER,
      '#version 300 es\n' +
        'layout(location=0) in vec3 p;uniform mat4 world;uniform vec3 offset;uniform vec3 anchor;uniform vec3 zoom;uniform mat3 camera;out vec3 v;void main(){vec3 q=(world*vec4(p,1.)).xyz+offset; v=camera*q-anchor;gl_Position=vec4(v.xy*zoom.xy,-v.z*zoom.z,1.);}',
    ),
  );
  gl.attachShader(
    program,
    shader(
      gl.FRAGMENT_SHADER,
      '#version 300 es\n' +
        'precision highp float;in vec3 v;uniform vec3 paint;uniform bool pick;out vec4 f;void main(){if(pick){f=vec4(paint,1.);return;}vec3 n=normalize(cross(dFdx(v),dFdy(v)));if(n.z<0.)n=-n;float a=.54+.43*max(0.,dot(n,normalize(vec3(-.35,.72,.65))));float rim=.18*pow(1.-abs(n.z),3.);float s=.23*pow(max(0.,dot(n,normalize(vec3(-.27,.33,.9)))),22.);f=vec4(paint*a+vec3(rim+s)+clamp(v.z*.00014,-.06,.05),1.);}',
    ),
  );
  gl.linkProgram(program);
  if (!gl.getProgramParameter(program, gl.LINK_STATUS)) throw Error(gl.getProgramInfoLog(program));
  gl.useProgram(program);
  gl.enable(gl.DEPTH_TEST);
  gl.disable(gl.DITHER);
  gl.enableVertexAttribArray(0);
  for (const name of ['world', 'offset', 'anchor', 'zoom', 'camera', 'paint', 'pick'])
    uni[name] = gl.getUniformLocation(program, name);
}
async function hydrate(data) {
  if (!gl) await setup();
  let chunks = [];
  for (let i = 0; i < data.mesh.chunks; i++) {
    $('intro').textContent = 'Loading geometry · ' + (i + 1) + ' / ' + data.mesh.chunks;
    const reply = await call('mesh', { chunk: i });
    chunks.push(Uint8Array.from(atob(reply.data), (c) => c.charCodeAt(0)));
  }
  const stream = new Blob(chunks).stream().pipeThrough(new DecompressionStream('deflate')),
    raw = await new Response(stream).arrayBuffer();
  for (const b of Object.values(buffers)) {
    gl.deleteBuffer(b.v);
    gl.deleteBuffer(b.i);
  }
  buffers = {};
  for (const [key, [start, n, count]] of Object.entries(data.mesh.definitions)) {
    const v = gl.createBuffer(),
      i = gl.createBuffer();
    gl.bindBuffer(gl.ARRAY_BUFFER, v);
    gl.bufferData(gl.ARRAY_BUFFER, new Float32Array(raw, start, n * 3), gl.STATIC_DRAW);
    gl.bindBuffer(gl.ELEMENT_ARRAY_BUFFER, i);
    gl.bufferData(gl.ELEMENT_ARRAY_BUFFER, new Uint32Array(raw, start + 12 * n, count), gl.STATIC_DRAW);
    buffers[key] = { v, i, count };
  }
  const colors = [
    [0.42, 0.72, 0.78],
    [0.7, 0.78, 0.89],
    [0.4, 0.59, 0.75],
    [0.62, 0.77, 0.78],
    [0.33, 0.47, 0.63],
    [0.51, 0.76, 0.86],
    [0.62, 0.66, 0.76],
  ];
  for (const item of data.items) {
    const m = item.matrix;
    item.mat = new Float32Array(m.flatMap((_, j) => m.map((row) => row[j])));
    item.color = colors[(Math.abs(Number(item.ref)) * 17 + 2) % colors.length];
    item.dim = item.color.map((x) => x * 0.53);
  }
}
const dot = (a, b) => a[0] * b[0] + a[1] * b[1] + a[2] * b[2];
const cross = (a, b) => [a[1] * b[2] - a[2] * b[1], a[2] * b[0] - a[0] * b[2], a[0] * b[1] - a[1] * b[0]];
const unit = (a) => a.map((n) => n / Math.hypot(...a));
const blend = (a, b, d) => a.map((n, i) => n * Math.cos(d) + b[i] * Math.sin(d));
const presets = {
  top: [
    [1, 0, 0],
    [0, 1, 0],
  ],
  front: [
    [1, 0, 0],
    [0, 0, 1],
  ],
  right: [
    [0, 1, 0],
    [0, 0, 1],
  ],
  iso: [unit([1, 1, 0]), unit([-1, 1, 2])],
};
let plane = presets.top,
  mode = 'view',
  preset = 'top',
  hover = null,
  page = 0,
  groups = false,
  rotationFrame = null;
let fitted = false,
  bounds,
  center3,
  radius,
  hitKeys = new Set(),
  listItems = [],
  pins = new Map(),
  thumbs = new Map(),
  lastList = '';
const project = (xyz, frame = plane) => frame.map((a) => dot(xyz, a));
const planePacket = () => (view === 'orbit' ? { plane } : {});
const samePlane = (p) =>
  p?.view === view && (view !== 'orbit' || p.plane?.every((a, i) => a.every((v, k) => v === plane[i][k])));
const selectedRows = (key) => scene.items.filter((r) => selected(r.id, key));
const rowsBounds = (rows, includePreview = false) => {
  const lo = [Infinity, Infinity, Infinity],
    hi = lo.map((n) => -n);
  for (const r of rows)
    for (let i = 0; i < 3; i++) {
      const shift = (scene.offsets[r.id] || zero)[i];
      const travel = includePreview && draft && selected(r.id, draft.target) ? draft.delta[i] : 0;
      lo[i] = Math.min(lo[i], r.box[i] + shift + Math.min(travel, 0));
      hi[i] = Math.max(hi[i], r.box[3 + i] + shift + Math.max(travel, 0));
    }
  const mid = lo.map((n, i) => (n + hi[i]) / 2),
    size = lo.map((n, i) => hi[i] - n);
  return { mid, size, extent: (axis) => size.reduce((s, n, i) => s + n * Math.abs(axis[i]), 0) };
};
const screen = ([x, y]) => [500 + (1000 * (x - cam.x)) / cam.span, 500 - (1000 * (y - cam.y)) / cam.span];
function at(e) {
  const b = $('ink').getBoundingClientRect(),
    s = cam.span / Math.min(b.width, b.height);
  return [cam.x + (e.clientX - b.left - b.width / 2) * s, cam.y - (e.clientY - b.top - b.height / 2) * s];
}
function resize() {
  const box = $('stage').getBoundingClientRect();
  if (!box.width || !box.height) return;
  const scale = Math.min(2.4, 2300 / Math.max(box.width, box.height)),
    c = $('cad');
  c.width = Math.round(box.width * scale);
  c.height = Math.round(box.height * scale);
  if (scene && fitted) fit();
  ids = null;
  draw();
}
new ResizeObserver(resize).observe($('stage'));
function fit() {
  fitted = true;
  bounds = rowsBounds(scene.items, true);
  center3 = bounds.mid;
  radius = Math.max(1, Math.hypot(...bounds.size));
  const [x, y] = project(center3),
    w = $('cad').width,
    h = $('cad').height;
  cam = {
    x,
    y,
    span: 1.14 * Math.max(...plane.map((a, i) => (bounds.extent(a) * Math.min(w, h)) / (i ? h : w)), 1),
  };
  ids = null;
}
function orbit(item, e) {
  const [u, v] = item.frame,
    n = cross(u, v);
  const k = 3.5 / Math.min($('ink').clientWidth, $('ink').clientHeight);
  const dx = (e.clientX - item.x) * k,
    dy = (item.y - e.clientY) * k;
  // Rotate in the screen's basis about the world point under the center of the view.
  const horizontal = unit(blend(u, n, dx)),
    normal = cross(horizontal, v);
  plane = [horizontal, unit(blend(v, normal, dy))];
  [cam.x, cam.y] = project(item.pivot);
  view = 'orbit';
  preset = '';
  ids = null;
  if (fitted) {
    const w = $('cad').width,
      h = $('cad').height;
    let span = item.span;
    for (const row of scene.items) {
      const mid = [0, 1, 2].map(
        (i) => (row.box[i] + row.box[i + 3]) / 2 + (scene.offsets[row.id] || zero)[i] - center3[i] +
          (draft && selected(row.id, draft.target) ? draft.delta[i] : 0),
      );
      for (let j = 0; j < 2; j++) {
        const axis = plane[j],
          extent = axis.reduce((s, n, i) => s + Math.abs(n) * (row.box[i + 3] - row.box[i]), 0);
        const need = ((2 * Math.abs(dot(axis, mid)) + extent) * Math.min(w, h)) / (j ? h : w);
        span = Math.max(span, 1.08 * need);
      }
    }
    cam.span = span;
  }
  if (!rotationFrame)
    rotationFrame = requestAnimationFrame(() => {
      rotationFrame = null;
      draw();
    });
}
function camera(frame, origin, span, depth, width, height) {
  const [u, v] = frame,
    n = cross(u, v),
    size = Math.min(width, height);
  gl.uniformMatrix3fv(
    uni.camera,
    false,
    [0, 1, 2].flatMap((i) => [u[i], v[i], n[i]]),
  );
  gl.uniform3fv(uni.anchor, origin);
  gl.uniform3f(uni.zoom, (2 * size) / (width * span), (2 * size) / (height * span), 1 / depth);
}
function renderPart(r, tint, delta = zero) {
  const b = buffers[r.ref],
    offset = scene.offsets[r.id] || zero;
  gl.uniform3fv(uni.paint, tint);
  gl.uniformMatrix4fv(uni.world, false, r.mat);
  gl.uniform3f(uni.offset, ...offset.map((n, j) => n + delta[j]));
  gl.bindBuffer(gl.ARRAY_BUFFER, b.v);
  gl.vertexAttribPointer(0, 3, gl.FLOAT, false, 0, 0);
  gl.bindBuffer(gl.ELEMENT_ARRAY_BUFFER, b.i);
  gl.drawElements(gl.TRIANGLES, b.count, gl.UNSIGNED_INT, 0);
}
const palette = ['#85caff', '#ff94b2', '#78ebc9', '#ccb1ff', '#ffdd77'];
const colorsByNumber = palette.map((hex) => [1, 3, 5].map((i) => parseInt(hex.slice(i, i + 2), 16) / 255));
const gold = [1, 0.69, 0.18],
  mint = [0.31, 1, 0.79],
  amber = [0.87, 0.5, 0.25];
function draw(idMode = false) {
  if (!gl || !scene || !center3) return;
  const w = gl.drawingBufferWidth,
    h = gl.drawingBufferHeight;
  gl.viewport(0, 0, w, h);
  gl.clearColor(0, 0, 0, 0);
  gl.clear(gl.COLOR_BUFFER_BIT | gl.DEPTH_BUFFER_BIT);
  camera(
    plane,
    [cam.x, cam.y, dot(center3, cross(...plane))],
    cam.span,
    radius + (draft?.distance || 0),
    w,
    h,
  );
  gl.uniform1i(uni.pick, idMode ? 1 : 0);
  const target = draft?.target || choice?.id || (!pick && scene.history.at(-1)?.edit.target);
  scene.items.forEach((r, i) => {
    const moved = draft && selected(r.id, draft.target);
    let tint = r.color;
    if (idMode) tint = [((i + 1) & 255) / 255, (((i + 1) >> 8) & 255) / 255, (((i + 1) >> 16) & 255) / 255];
    else if (hover) tint = selected(r.id, hover) ? gold : r.dim;
    else if (selected(r.id, target)) tint = draft || !choice ? mint : gold;
    else if (pick && !draft && !(window.outpaceHost && choice)) {
      const number = listItems.findIndex((c) => selected(r.id, c.id));
      tint = number >= 0 ? colorsByNumber[number] : hitKeys.has(r.id) ? amber : r.dim;
    }
    renderPart(r, tint, moved ? draft.delta : zero);
  });
  if (!idMode) overlay();
}
// Render just the actual occurrence (or group) into a strip on the existing GL context.
// One small readback per page avoids creating another WebGL context per thumbnail.
function renderThumbs(items) {
  const todo = items.filter((c) => !thumbs.has(c.id));
  if (!todo.length) return;
  const w = Math.min(192, Math.floor(gl.drawingBufferWidth / todo.length)),
    h = Math.floor((w * 62) / 74),
    width = w * todo.length;
  gl.clearColor(0, 0, 0, 0);
  gl.clear(gl.COLOR_BUFFER_BIT | gl.DEPTH_BUFFER_BIT);
  gl.uniform1i(uni.pick, 0);
  todo.forEach((c, i) => {
    const rows = selectedRows(c.id),
      box = rowsBounds(rows),
      frame = presets.iso;
    const span = 1.1 * Math.max(0.001, (box.extent(frame[0]) * h) / w, box.extent(frame[1]));
    gl.viewport(i * w, 0, w, h);
    camera(
      frame,
      [...project(box.mid, frame), dot(box.mid, cross(...frame))],
      span,
      Math.max(1, Math.hypot(...box.size)),
      w,
      h,
    );
    for (const row of rows) renderPart(row, [0.71, 0.87, 1]);
  });
  const raw = new Uint8Array(width * h * 4);
  gl.readPixels(0, 0, width, h, gl.RGBA, gl.UNSIGNED_BYTE, raw);
  draw();
  const canvas = document.createElement('canvas');
  canvas.width = w;
  canvas.height = h;
  const ctx = canvas.getContext('2d'),
    data = ctx.createImageData(w, h);
  todo.forEach((c, i) => {
    for (let y = 0; y < h; y++) {
      const start = ((h - 1 - y) * width + w * i) * 4;
      data.data.set(raw.subarray(start, start + w * 4), y * w * 4);
    }
    ctx.putImageData(data, 0, 0);
    thumbs.set(c.id, canvas.toDataURL());
  });
}
function visibleIDs() {
  const w = gl.drawingBufferWidth,
    h = gl.drawingBufferHeight;
  if (!ids) {
    draw(true);
    ids = new Uint8Array(w * h * 4);
    gl.readPixels(0, 0, w, h, gl.RGBA, gl.UNSIGNED_BYTE, ids);
    draw();
  }
  return [w, h];
}
function rasterPoint(point, w, h) {
  const [x, y] = screen(point),
    scale = Math.min(w, h) / 1000;
  return [w / 2 + (x - 500) * scale, h / 2 + (500 - y) * scale];
}
function idAt(i) {
  return ids[i] | (ids[i + 1] << 8) | (ids[i + 2] << 16);
}
function pointHit(point) {
  const [w, h] = visibleIDs(),
    [x, y] = rasterPoint(point, w, h).map(Math.floor);
  if (x < 0 || x >= w || y < 0 || y >= h) return null;
  return scene.items[idAt(4 * (y * w + x)) - 1];
}
function histogram(stroke) {
  const [w, h] = visibleIDs(),
    pts = stroke.map((p) => rasterPoint(p, w, h));
  const total = new Uint32Array(scene.items.length + 1),
    inside = new Uint32Array(total.length);
  const spans = [];
  const sx = new Float64Array(total.length),
    sy = new Float64Array(total.length);
  for (let i = 0; i < ids.length; i += 4) total[idAt(i)]++;
  for (let y = 0; y < h; y++) {
    let xs = [],
      cy = y + 0.5;
    for (let i = 0, k = pts.length - 1; i < pts.length; k = i++) {
      const [a, b] = pts[k],
        [x, t] = pts[i];
      if (b > cy !== t > cy) xs.push(a + ((cy - b) * (x - a)) / (t - b));
    }
    xs.sort((a, b) => a - b);
    for (let k = 1; k < xs.length; k += 2) {
      const begin = Math.max(0, Math.ceil(xs[k - 1] - 0.5)),
        end = Math.min(w, xs[k] - 0.5);
      spans.push([begin, end, y]);
      for (let x = begin; x < end; x++) {
        const id = idAt(4 * (y * w + x));
        inside[id]++;
        sx[id] += x + 0.5;
        sy[id] += cy;
      }
    }
  }
  // Anchor each leader on an actual visible pixel rather than in the hole of a wheel.
  const nearest = new Float64Array(total.length).fill(Infinity),
    pinX = new Float64Array(total.length),
    pinY = new Float64Array(total.length);
  for (const [begin, end, y] of spans) {
    for (let x = begin; x < end; x++) {
      const id = idAt(4 * (y * w + x));
      if (!id) continue;
      const d = (x + 0.5 - sx[id] / inside[id]) ** 2 + (y + 0.5 - sy[id] / inside[id]) ** 2;
      if (d < nearest[id]) {
        nearest[id] = d;
        pinX[id] = x + 0.5;
        pinY[id] = y + 0.5;
      }
    }
  }
  const hits = {},
    scale = cam.span / Math.min(w, h);
  scene.items.forEach((r, i) => {
    const id = i + 1,
      n = inside[id];
    if (n) {
      hits[r.id] = [n, total[id]];
      pins.set(r.id, [cam.x + (pinX[id] - w / 2) * scale, cam.y + (pinY[id] - h / 2) * scale]);
    }
  });
  return hits;
}
function labels() {
  if (
    !pick ||
    draft ||
    down?.type === 'circle' ||
    down?.type === 'arrow' ||
    ((window.outpaceHost || listItems.length === 1) && choice)
  )
    return '';
  const used = [],
    marks = [],
    scale = 1000 / Math.min($('ink').clientWidth, $('ink').clientHeight);
  const r = 11 * scale,
    limit = [($('ink').clientWidth * scale) / 2, ($('ink').clientHeight * scale) / 2];
  const pts = listItems.map((c) => screen((samePlane(pick) && pins.get(c.id)) || project(c.center)));
  const avg = [0, 1].map((j) => pts.reduce((n, p) => n + p[j], 0) / pts.length);
  listItems.forEach((c, i) => {
    const [x, y] = pts[i];
    if (Math.abs(x - 500) > limit[0] || Math.abs(y - 500) > limit[1]) return;
    // Place labels outside the cluster. Reject positions on top of other parts or numbers.
    const angle = Math.atan2(y - avg[1], x - avg[0]);
    let best = Infinity,
      a = x,
      b = y;
    for (let j = 0; j < 48; j++) {
      const theta = angle + ((j % 16) * Math.PI) / 8,
        d = (5.2 + Math.floor(j / 16) * 2.3) * r;
      const tx = x + d * Math.cos(theta),
        ty = y + d * Math.sin(theta);
      if (Math.abs(tx - 500) > limit[0] - r || Math.abs(ty - 500) > limit[1] - r) continue;
      const cost =
        1 -
        Math.cos(theta - angle) +
        d / (12 * r) +
        pts.reduce((score, p) => score + Math.max(0, 4.3 - Math.hypot(tx - p[0], ty - p[1]) / r), 0) +
        used.reduce((score, p) => score + Math.max(0, 3.6 - Math.hypot(tx - p[0], ty - p[1]) / r) * 4, 0);
      if (cost < best) {
        a = tx;
        b = ty;
        best = cost;
      }
    }
    used.push([a, b]);
    const color = hover === c.id || choice?.id === c.id ? '#ffce6f' : palette[i];
    const opacity = hover && hover !== c.id ? 0.2 : 1;
    marks.push(
      '<g opacity="' +
        opacity +
        '"><path d="M' +
        x +
        ' ' +
        y +
        ' L' +
        a +
        ' ' +
        b +
        '" stroke="#081624" stroke-width="' +
        4 * scale +
        '"/><path d="M' +
        x +
        ' ' +
        y +
        ' L' +
        a +
        ' ' +
        b +
        '" stroke="' +
        color +
        '" stroke-width="' +
        1.6 * scale +
        '"/><circle cx="' +
        x +
        '" cy="' +
        y +
        '" r="' +
        3 * scale +
        '" fill="' +
        color +
        '" stroke="#0d1b2d" stroke-width="' +
        scale +
        '"/><g data-pin="' +
        esc(c.id) +
        '" transform="translate(' +
        a +
        ' ' +
        b +
        ')" style="cursor:pointer"><circle r="' +
        r +
        '" fill="' +
        color +
        '" stroke="#091522" stroke-width="' +
        2 * scale +
        '"/><text y="' +
        4 * scale +
        '" font-size="' +
        12 * scale +
        '" font-weight="750" text-anchor="middle" fill="#081624">' +
        (i + 1) +
        '</text></g></g>',
    );
  });
  return marks.join('');
}
function renderChoices() {
  const panel = $('choices');
  panel.hidden = !pick || !!draft;
  if (panel.hidden) {
    listItems = [];
    lastList = '';
    panel.replaceChildren();
    return;
  }
  const key = [pick.token, page, groups, choice?.id, mode].join('-');
  if (lastList === key) {
    for (const btn of panel.querySelectorAll('button')) btn.disabled = locked || btn.dataset.end === 'true';
    return;
  }
  lastList = key;
  hover = null;
  const parts = pick.candidates.filter((c) => c.count === 1),
    assemblies = pick.candidates.filter((c) => c.count > 1);
  const items = groups ? assemblies : parts;
  const pages = Math.ceil(items.length / 5),
    start = page * 5;
  listItems = items.slice(start, start + 5);
  renderThumbs(listItems);
  const title = groups
    ? assemblies.length + (assemblies.length === 1 ? ' assembly' : ' assemblies')
    : pick.kind === 'click'
      ? 'Selected part'
      : parts.length + ' parts in lasso';
  const steps =
    pages > 1
      ? '<div class="pages"><button id="prev" aria-label="Previous five" data-end="' +
        (page === 0) +
        '">‹</button><small>' +
        (start + 1) +
        '–' +
        (start + listItems.length) +
        ' of ' +
        items.length +
        '</small><button id="next" aria-label="Next five" data-end="' +
        (page === pages - 1) +
        '">›</button></div>'
      : '';
  let out = '<div class="listHead"><b>' + title + '</b>' + steps + '</div>';
  if (assemblies.length) {
    out +=
      '<div class="toggle"><button id="groups" aria-pressed="' +
      groups +
      '" class="' +
      (groups ? 'on' : '') +
      '">Assemblies · ' +
      assemblies.length +
      '</button><button id="parts" aria-pressed="' +
      !groups +
      '" class="' +
      (!groups ? 'on' : '') +
      '">Parts · ' +
      parts.length +
      '</button></div>';
  }
  out +=
    '<p>' +
    (choice
      ? mode === 'move'
        ? choice.count > 1
          ? 'Drag to move all ' + choice.count + ' parts together.'
          : 'Drag an arrow to the new center.'
        : choice.count > 1
          ? 'Move affects all ' + choice.count + ' parts · Select Parts to pick one.'
          : 'Choose Move to reposition the highlighted part.'
      : 'Hover to locate · Pick a thumbnail or number') +
    '</p>';
  if (choice && !listItems.includes(choice))
    out += '<div class="picked">Selected · ' + esc(choice.name) + '</div>';
  out += listItems
    .map(
      (c, i) =>
        '<button class="card" data-id="' +
        esc(c.id) +
        '" aria-pressed="' +
        (choice?.id === c.id) +
        '" title="' +
        esc(c.name) +
        '"><img alt="" src="' +
        thumbs.get(c.id) +
        '"><span><b>' +
        esc(c.name) +
        '</b><small><span class="num" style="background:' +
        (choice?.id === c.id ? '#ffce6f' : palette[i]) +
        '">' +
        (i + 1) +
        '</span>' +
        (c.count > 1 ? c.count + ' parts' : 'Instance') +
        ' · ' +
        esc(c.id) +
        '</small></span></button>',
    )
    .join('');
  panel.innerHTML = out;
  const show = (index, group) => {
    if (groups !== group) {
      choice = null;
      if (mode === 'move') mode = 'lasso';
    }
    page = index;
    groups = group;
    hover = null;
    present();
  };
  if (pages > 1) {
    $('prev').onclick = () => show(page - 1, groups);
    $('next').onclick = () => show(page + 1, groups);
  }
  if (assemblies.length) {
    $('parts').onclick = () => show(0, false);
    $('groups').onclick = () => show(0, true);
  }
  for (const btn of panel.querySelectorAll('button')) btn.disabled = locked || btn.dataset.end === 'true';
  for (const btn of panel.querySelectorAll('.card')) {
    const id = btn.dataset.id;
    btn.onmouseenter = btn.onfocus = () => {
      if (!locked && !down) {
        hover = id;
        draw();
      }
    };
    btn.onmouseleave = btn.onblur = () => {
      if (hover === id) {
        hover = null;
        draw();
      }
    };
    btn.onclick = () => choose(id);
  }
  $('detail').scrollTop = 0;
}
// Connections are construction lines between occurrence centers. They follow the
// exact same rigid displacement used by the mesh preview, including group moves.
function connections() {
  if (!scene.wires?.length) return [];
  const centers = new Map();
  for (const r of scene.items) {
    const loc = rowsBounds([r]).mid;
    centers.set(r.id, draft && selected(r.id, draft.target)
      ? loc.map((v, i) => v + draft.delta[i]) : loc);
  }
  return scene.wires.map(w => {
    const a = centers.get(w.source), b = centers.get(w.sink);
    return {...w, a, b, mm: Math.hypot(...a.map((v, i) => v - b[i]))};
  });
}

function overlay() {
  let out = '';
  function line(points, c) {
    const pts = points.map((p) => screen(p).join(',')).join(' ');
    for (const [w, color] of [
      [10, '#0e202d'],
      [5, c],
    ])
      out +=
        '<polyline points="' +
        pts +
        '" fill="none" stroke="' +
        color +
        '" stroke-width="' +
        w +
        '" stroke-linejoin="round" stroke-linecap="round"/>';
  }
  for (const {a, b} of connections()) {
    line([project(a), project(b)], '#4ee5d8');
    for (const p of [a, b]) {
      const [x, y] = screen(project(p));
      out += '<circle cx="' + x + '" cy="' + y + '" r="8" fill="#4ee5d8" stroke="#102c39" stroke-width="3"/>';
    }
  }
  if (down?.type === 'circle' && down.drag) line(down.points, '#ffb561');
  else if (pick && !draft && samePlane(pick) && pick.kind === 'lasso') line(pick.circle, '#ffb561');
  const m = draft || (!choice && !pick && scene.history.at(-1)?.edit);
  const origin = m ? m.from : mode === 'move' ? choice?.center : null;
  if (origin) {
    const [x, y] = screen(project(origin));
    const end = down?.type === 'arrow' ? down.points.at(-1) : m ? project(m.to) : null;
    if (end) {
      const [u, v] = screen(end),
        angle = (Math.atan2(v - y, u - x) * 180) / Math.PI,
        dist = Math.hypot(u - x, v - y);
      const amount = m ? m.distance : Math.hypot(...project(origin).map((n, i) => n - end[i]));
      out +=
        '<g transform="translate(' +
        x +
        ' ' +
        y +
        ') rotate(' +
        angle +
        ')"><path stroke="#071725" stroke-width="12" d="M0 0 H' +
        dist +
        '"/><path stroke="#87ffdb" stroke-width="6" d="M0 0 H' +
        dist +
        '"/><path transform="translate(' +
        dist +
        ' 0)" d="M4 0 L-23 -14 L-18 0 L-23 14 Z" fill="#7bffda" stroke="#102335" stroke-width="3"/></g>';
      const lx = Math.min(921, Math.max(80, (x + u) / 2 + ((x + u) / 2 < 500 ? -100 : 100))),
        ly = Math.min(969, Math.max(30, (v + y) / 2));
      out +=
        '<rect x="' +
        (lx - 73) +
        '" y="' +
        (ly - 22) +
        '" width="146" height="44" fill="#0c3738" rx="10" stroke="#67e7cb" stroke-width="2"/><text x="' +
        lx +
        '" y="' +
        (ly + 7) +
        '" fill="#93fadd" text-anchor="middle" font-size="22" font-weight="700">' +
        fmt(amount) +
        ' ' + lengthUnit + '</text>';
    }
    out += '<circle cx="' + x + '" cy="' + y + '" r="9" fill="#ffb455" stroke="#101d30" stroke-width="4"/>';
  }
  $('ink').innerHTML = out + labels();
  const [u, v, w] = axes[view] || [];
  $('axes').textContent =
    view === 'orbit'
      ? (preset === 'iso' ? 'Isometric' : 'Orbit') + ' · Screen depth fixed'
      : '→ ' + units[u] + '   ↑ ' + units[v] + '    ·    ' + units[w] + ' locked';
  $('scale').textContent =
    fmt((cam.span * $('ink').clientWidth) / Math.min($('ink').clientWidth, $('ink').clientHeight)) +
    ' ' + lengthUnit + ' across';
}
let inspectionKey, placementStudy;
function updateInspector() {
  if (!window.outpaceHost || !scene) return;
  const key = [thread, scene.revision, scene.job?.id, scene.job?.status, draft?.id,
    ...(scene.wires || []).map(w => w.id)].join(':');
  if (inspectionKey === key) return;
  inspectionKey = key;
  const job = scene.job;
  hostUpdate({ inspection: {
    status: job?.status ?? null, failure: job?.error ?? null,
    token: draft?.id ?? null, wires: connections(),
    pairs: job?.checks?.candidate_pairs ?? null,
    existing: job?.checks?.existing_overlaps?.length ?? null,
    moves: scene.history.map(({id, edit}) => ({id, name: edit.name, mm: edit.distance})),
  }});
}

async function placementAction(board, action, target, settings = {}) {
  if (!scene || thread !== board || locked || down) return false;
  if (waiting()) return false;
  if (action === 'explore') {
    if (!choice || draft || target !== choice.id) return false;
    await run(async () => {
      const report = await call('explore', {target, view: settings.view,
        gap_mm: settings.gap, range_mm: settings.range});
      placementStudy = {thread, report};
      hostUpdate({study: report});
    });
    return true;
  }
  if (action === 'candidate') {
    const report = placementStudy?.report;
    if (!choice || !report || placementStudy.thread !== board ||
        report.target !== choice.id || report.revision !== scene.revision) return false;
    const item = report.options.find(o => String(o.id) === target);
    if (!item) return false;
    cameraPreset(report.view);
    const a = project(choice.center), shift = project(item.delta);
    await arrow([a, a.map((v, i) => v + shift[i])]);
    return !!draft;
  }
  if (action === 'sweep') {
    if (!draft || draft.id !== target) return false;
    await run(async () => hostUpdate({sweep: await call('sweep', {token: target})}));
    return true;
  }
  if (action === 'wire' || action === 'unwire') {
    if (draft) return false;
    await run(async () => {
      const result = await call(action, action === 'wire'
        ? {target, sink: settings.sink, label: settings.label} : {token: target});
      Object.assign(scene, result);
      present();
    });
    return true;
  }
  if (action === 'part') {
    if (waiting() || draft) return false;
    const row = scene.items.find(r => r.id === target);
    if (!row) return false;
    resetMark();
    await run(async () => {
      pick = await call('click', {
        hits: { [target]: [1, 1] }, stroke: [project(rowsBounds([row]).mid)], ...planePacket(),
      });
      hitKeys = new Set([target]);
      mode = 'view';
      choice = pick.candidates.find(c => c.id === target);
      groups = false;
      present();
    });
    return !!choice;
  }
  if (!['move', 'lasso', 'apply', 'reveal', 'fit'].includes(action)) return false;
  if (action === 'reveal') {
    const job = scene.history.at(-1)?.id;
    if (!job) return false;
    await rpc('assemblyFile', { job });
  } else {
    if ($(action).disabled || $(action).hidden) return false;
    $(action).click();
  }
  return true;
}

function refresh() {
  updateInspector();
  hostUpdate({
    canvas: {preset: preset || view, plane, center_mm: [cam.x, cam.y], span_mm: cam.span,
      part: choice?.id ?? null, mode, status: scene?.job?.status ?? null,
      preview_delta_mm: draft?.delta ?? null, preview_target: draft?.target ?? null,
      preview_id: draft?.id ?? null},
    preview: !!draft && !waiting(), busy: locked, revision: scene?.revision, sha: scene?.sha,
    count: scene?.items.length, target: choice?.id ?? null, partName: choice?.name ?? null,
  });
  document.documentElement.classList.toggle('inspecting',
    !!(pick || draft || waiting() || scene?.history.length || $('failure').textContent));
  const busy = waiting(),
    job = scene?.job,
    last = scene?.history.at(-1),
    blocked = busy || locked;
  for (const id of ['kit', 'import', 'recent', 'back', 'startKit', 'sample', 'startImport'])
    $(id).disabled = locked;
  for (const btn of document.querySelectorAll('[data-view]')) {
    btn.disabled = !scene || locked;
    btn.classList.toggle('on', btn.dataset.view === preset);
    btn.setAttribute('aria-pressed', btn.dataset.view === preset);
  }
  for (const btn of document.querySelectorAll('[data-mode]')) {
    const m = btn.dataset.mode;
    btn.disabled =
      !scene ||
      locked ||
      (m === 'lasso' && (!!draft || busy)) ||
      (m === 'move' && (!choice || !!draft || busy));
    btn.classList.toggle('on', m === mode);
    btn.setAttribute('aria-pressed', m === mode);
  }
  for (const id of ['fit', 'plus', 'minus']) $(id).disabled = !scene || locked;
  $('clear').disabled = !(pick || draft) || blocked;
  if (window.outpaceHost) {
    $('move').hidden = !choice || !!draft || busy;
    $('clear').hidden = !(pick || draft) || busy;
    $('selectionName').hidden = !choice;
    $('selectionName').textContent = choice ? choice.name + ' · ' + choice.id : '';
  }
  $('apply').hidden = !draft || busy;
  $('apply').disabled = blocked;
  $('again').hidden = !draft || busy || !choice;
  $('again').disabled = blocked;
  $('undo').hidden = (!last && !draft) || busy;
  $('undo').textContent = draft ? 'Undo preview' : 'Undo move';
  $('undo').title = 'Undo the last move (⌘Z or Control-Z)';
  $('undo').disabled = blocked;
  $('cancel').hidden = !busy;
  $('cancel').disabled = locked;
  $('reveal').hidden = !last || busy || !!pick;
  $('ink').style.cursor = mode === 'view' || mode === 'pan' ? 'grab' : 'crosshair';
  $('tag').hidden = $('axes').hidden = !scene;
  $('busy').textContent = locked
    ? 'Outpace MCP · working…'
    : busy
      ? {
          checking: 'Checking for interference…',
          exporting: 'Writing the STEP file…',
          reading: 'Verifying every placement…',
        }[job.status]
      : '';
  if (!scene) {
    $('thread').innerHTML =
      message(
        'View',
        'Drag to orbit. Shift-drag to pan. Scroll to zoom. Click any visible part to highlight it.',
      ) +
      message('Lasso', 'Draw around parts to see them highlighted. Pick one by thumbnail or number.') +
      message('Move', 'Point to the new center. Check the preview before you apply the move.');
    return;
  }
  const n = scene.items.length;
  $('badge').textContent = 'Outpace MCP   /   ' + (preset || 'orbit') + ' view';
  $('title').textContent = scene.title;
  $('subtitle').textContent =
    n + ' instances · ' + Object.keys(scene.mesh.definitions).length + ' unique parts';
  $('tag').textContent = busy
    ? 'Checking placement'
    : draft
      ? 'Move preview'
      : choice
        ? 'Selected · ' + choice.id
        : pick
          ? hitKeys.size + ' highlighted'
          : 'Revision ' + scene.revision;
  if (window.outpaceHost && choice && !draft && !busy) $('tag').hidden = true;
  const hints = {
    view: 'Drag to orbit · Shift-drag to pan · Scroll to zoom · Click a part to select',
    pan: 'Drag to pan · Scroll to zoom · Choose View to orbit',
    lasso: pick
      ? 'Click a part or number, or draw another loop.'
      : 'Draw a loop around visible parts, or click one part.',
    move: 'Drag to the new center · Depth stays fixed in this view · Esc clears',
  };
  $('hint').textContent = busy
    ? 'Checking in the background. You can still orbit and zoom.'
    : draft
      ? 'Preview only · Drag to orbit and inspect the placement.'
      : hints[mode];
  let text = '';
  if (!pick && !busy && !last)
    text =
      message(
        'Explore the assembly',
        'Drag to orbit, scroll to zoom, or use Pan to reposition the view. Click a part to highlight it.',
      ) +
      message(
        'Select with a loop',
        'Choose Lasso and circle visible parts. Hover over their thumbnails to locate each one.',
      ) +
      message('Move a part', 'Choose Move and drag to a new center. Check the preview before applying.');
  if (last && !pick && !busy) {
    const a = last.edit,
      r = last.receipt;
    text += message(
      'Moved · ' + fmt(a.distance) + ' ' + lengthUnit,
      esc(a.name) +
        '<br><small>' +
        a.members.length +
        ' moved · ' +
        (n - a.members.length) +
        ' unchanged</small>',
      'mine',
    );
    text += message(
      'STEP reopened',
      r.placements +
        ' placements checked. ' +
        last.checks.candidate_pairs +
        ' possible contact pairs tested at the destination.' +
        '<br><small>' +
        last.checks.existing_overlaps.length +
        ' existing overlaps · ' +
        r.invalid_retained_source.length +
        ' pre-existing invalid shapes</small>',
      'action',
    );
    text += message(
      'Before building',
      'Verify the new mounting point, fasteners and connections. No motion sweep or mate solution was performed.',
    );
  }
  if (draft) {
    const m = draft;
    text += message(
      'Selected · ' + m.target,
      esc(m.name) + '<br><small>' + m.members.length + ' selected</small>',
      'choice',
    );
    text += message(
      'Move ' + fmt(m.distance) + ' ' + lengthUnit,
      '<div id="delta">' +
        m.delta
          .map(
            (v, i) =>
              '<div><small>' +
              units[i] +
              (i === axes[m.view]?.[2] ? ' · fixed' : '') +
              '</small>' +
              (v > 0 ? '+' : '') +
              fmt(v) +
              '</div>',
          )
          .join('') +
        '</div>' +
        'The arrow tip sets the new center in the view where it was drawn.',
      'action',
    );
    text += message(
      busy ? 'Checking the assembly' : 'Ready to check',
      busy
        ? 'Only a verified revision will replace the active view.'
        : 'Check for new interference before saving. The source STEP stays unchanged.',
    );
  }
  $('thread').innerHTML = text;
  renderChoices();
}
function resetMark() {
  pick = null;
  choice = null;
  draft = null;
  down = null;
  ids = null;
  hover = null;
  page = 0;
  groups = false;
  hitKeys.clear();
  pins.clear();
  thumbs.clear();
  lastList = '';
  error('');
  if (mode === 'move') mode = 'view';
}
function present() {
  refresh();
  draw();
}
function zoom(f, e) {
  fitted = false;
  const pt = e ? at(e) : [cam.x, cam.y],
    ratio = Math.max(0.005, Math.min(cam.span * f, 1e7)) / cam.span;
  cam.x = pt[0] + ratio * (cam.x - pt[0]);
  cam.y = pt[1] + ratio * (cam.y - pt[1]);
  cam.span *= ratio;
  ids = null;
  draw();
}
function cameraPreset(key, autoFit = true) {
  preset = key;
  view = key === 'iso' ? 'orbit' : key;
  plane = presets[key];
  if (autoFit) fit();
  present();
}
function setMode(next) {
  if (!scene || locked || down || $(next).disabled) return;
  mode = next;
  hover = null;
  error('');
  present();
}
async function run(fn) {
  if (locked) return;
  locked = true;
  error('');
  refresh();
  try {
    await fn();
  } catch (e) {
    error(e);
  } finally {
    locked = false;
    refresh();
    if (deferredRequest) {
      const request = deferredRequest;
      deferredRequest = null;
      openOutpaceAssembly(request);
    }
  }
}
async function recent() {
  const { boards, assemblies } = await call('list');
  hostUpdate({ boards, assemblies });
  $('recent').innerHTML =
    '<option value="">Recent assemblies</option>' +
    boards
      .map(
        ([id, name]) =>
          '<option value="' + esc(id) + '">' + esc(name) + ' · ' + esc(id.slice(-5)) + '</option>',
      )
      .join('');
}
async function openBoard(op, id, input) {
  if (locked) return;
  const old = thread;
  clearTimeout(timer);
  await run(async () => {
    thread = id || 'board_' + Date.now() + '_' + Math.random().toString(36).slice(2, 7);
    $('empty').hidden = false;
    $('openButtons').hidden = true;
    $('intro').textContent =
      'Reading the assembly and preparing visible parts. A first import can take a few minutes.';
    try {
      const next =
        op === 'sample'
          ? await call('open', { source: 'sample', title: 'Sample enclosure' })
          : op === 'import'
            ? await call('open', input)
            : await call(op);
      if (next.cancelled) {
        thread = old;
        return;
      }
      await hydrate(next);
      scene = next;
      placementStudy = null;
      inspectionKey = null;
      if (window.outpaceHost) hostUpdate({
        title: scene.title, parts: scene.items.map(({id, name}) => ({id, name})),
      });
      resetMark();
      mode = 'view';
      view = waiting() ? scene.job.edit.view : 'top';
      preset = view === 'orbit' ? '' : view;
      plane = presets[view] || scene.job.edit.plane;
      fit();
      if (waiting()) {
        draft = scene.job.edit;
        schedule();
      }
      draw();
      await recent().catch(error);
    } catch (e) {
      thread = old;
      hostUpdate({ openError: String(e.message || e) });
      throw e;
    } finally {
      if (thread === old && waiting()) schedule();
      $('empty').hidden = !!scene;
      $('openButtons').hidden = false;
      $('intro').textContent = 'Choose KitBot or open a self-contained STEP assembly.';
    }
  });
}
let timer, statusGeneration = 0;
function schedule() {
  clearTimeout(timer);
  const name = thread;
  timer = setTimeout(async () => {
    if (thread !== name) return;
    if (locked) {
      schedule();
      return;
    }
    try {
      const generation = statusGeneration;
      const res = await call('status');
      if (name !== thread || generation !== statusGeneration) return;
      Object.assign(scene, res);
      if (waiting()) {
        refresh();
        schedule();
        return;
      }
      if (scene.job?.error && pick) {
        draft = null;
        mode = 'move';
        ids = null;
        error(scene.job.error);
      } else {
        resetMark();
        if (scene.job?.error) error(scene.job.error);
      }
      if (scene.job?.status === 'ready') fit();
      present();
    } catch (e) {
      error(e);
      schedule();
    }
  }, 550);
}
function choose(id) {
  if (locked || waiting() || !pick || draft) return;
  const candidate = pick.candidates.find((c) => c.id === id);
  if (!candidate) return;
  choice = candidate;
  hover = null;
  error('');
  groups = choice.count > 1;
  const entries = pick.candidates.filter((c) => c.count > 1 === groups);
  page = Math.floor(entries.indexOf(choice) / 5);
  if (mode === 'lasso') mode = 'move';
  present();
}
async function select(points, click) {
  const hit = click ? pointHit(points[0]) : null;
  if (hit) {
    // Match the exact sample used by the ID buffer, even along a silhouette.
    const w = gl.drawingBufferWidth,
      h = gl.drawingBufferHeight,
      scale = cam.span / Math.min(w, h);
    const [x, y] = rasterPoint(points[0], w, h).map(Math.floor);
    points = [[cam.x + (x + 0.5 - w / 2) * scale, cam.y + (y + 0.5 - h / 2) * scale]];
  }
  if (hit && pick && hitKeys.has(hit.id)) {
    const parent = groups && pick.candidates.find((c) => c.count > 1 && selected(hit.id, c.id));
    choose(parent && parent.id !== choice?.id ? parent.id : hit.id);
    return;
  }
  const oldMode = mode;
  resetMark();
  mode = oldMode === 'move' ? 'lasso' : oldMode;
  if (click && !hit) {
    mode = oldMode === 'move' ? 'view' : oldMode;
    present();
    return;
  }
  await run(async () => {
    const hits = click ? { [hit.id]: [1, 1] } : histogram(points);
    pick = await call(click ? 'click' : 'select', { stroke: points, hits, ...planePacket() });
    hitKeys = new Set(pick.candidates.filter((c) => c.count === 1).map((c) => c.id));
    const parents = pick.candidates.filter((c) => c.count > 1);
    const best = pick.candidates[0];
    const nearest = parents.find((c) => selected(best.id, c.id));
    // An unrelated parent grazed by the edge of a clear lasso must not capture the move.
    groups = pick.ambiguous ? parents.length > 0 : !!nearest;
    if (!pick.ambiguous) {
      choice = nearest || best;
      if (mode === 'lasso') mode = 'move';
    }
    draw();
  });
  draw();
}
async function arrow(points) {
  await run(async () => {
    draft = await call('preview', {
      stroke: points,
      target: choice.id,
      token: pick.token,
      reproject: !samePlane(pick),
      ...planePacket(),
    });
    mode = 'view';
    hover = null;
    ids = null;
    if (fitted) fit();
    draw();
  });
}
$('ink').onpointerdown = (e) => {
  if (!scene || locked || ![0, 1].includes(e.button) || down) return;
  if (e.isTrusted) $('ink').setPointerCapture(e.pointerId);
  const type =
    mode === 'pan' || e.shiftKey || e.button === 1
      ? 'pan'
      : mode === 'view'
        ? 'orbit'
        : mode === 'move'
          ? 'arrow'
          : 'circle';
  const [u, v] = plane,
    [cx, cy] = project(center3);
  const pivot = center3.map((n, i) => n + u[i] * (cam.x - cx) + v[i] * (cam.y - cy));
  down = {
    type,
    id: e.pointerId,
    points: [at(e)],
    x: e.clientX,
    y: e.clientY,
    cx: cam.x,
    cy: cam.y,
    span: cam.span,
    frame: plane,
    pivot,
    pin: e.target.closest('[data-pin]')?.dataset.pin,
    drag: false,
  };
  if (type === 'pan' || type === 'orbit') $('ink').style.cursor = 'grabbing';
};
function drag(e, finish = false) {
  if (!down || down.id !== e.pointerId) return;
  if (!down.drag && Math.hypot(e.clientX - down.x, e.clientY - down.y) < 4) return;
  down.drag = true;
  if (down.type === 'orbit') {
    orbit(down, e);
    return;
  }
  if (down.type === 'pan') {
    fitted = false;
    const k = cam.span / Math.min($('ink').clientWidth, $('ink').clientHeight);
    cam.x = down.cx - (e.clientX - down.x) * k;
    cam.y = down.cy + (e.clientY - down.y) * k;
    ids = null;
    draw();
    return;
  }
  if (down.points.length >= 490) down.points = down.points.filter((_, i) => i % 2 === 0);
  down.points.push(at(e));
  if (!finish) overlay();
}
$('ink').onpointermove = (e) => drag(e);
$('ink').onpointerup = async (e) => {
  if (!down || down.id !== e.pointerId) return;
  drag(e, true);
  const item = down;
  down = null;
  if (!item.drag && !draft && !waiting() && e.button === 0 && !e.shiftKey) {
    if (item.pin) {
      choose(item.pin);
      return;
    }
    await select([at(e)], true);
  } else if (item.drag && item.type === 'circle') await select(item.points, false);
  else if (item.drag && item.type === 'arrow') await arrow(item.points);
  present();
};
$('ink').onpointercancel = $('ink').onlostpointercapture = (e) => {
  if (down?.id === e.pointerId) {
    down = null;
    present();
  }
};
$('grid').onwheel = (e) => {
  if (!scene || locked || down || !e.deltaY) return;
  e.preventDefault();
  zoom(Math.exp(Math.max(-0.23, Math.min(0.23, e.deltaY * 0.005))), e);
};
for (const btn of document.querySelectorAll('[data-mode]')) btn.onclick = () => setMode(btn.dataset.mode);
$('plus').onclick = () => zoom(0.8);
$('minus').onclick = () => zoom(1.25);
$('fit').onclick = () => {
  fit();
  present();
};
$('clear').onclick = () => {
  resetMark();
  mode = 'view';
  present();
};
$('again').onclick = () => {
  draft = null;
  mode = 'move';
  ids = null;
  error('');
  present();
};
for (const b of document.querySelectorAll('[data-view]')) b.onclick = () => cameraPreset(b.dataset.view);
document.addEventListener('keydown', (e) => {
  if ((e.ctrlKey !== e.metaKey) && !e.shiftKey && !e.altKey && e.key.toLowerCase() === 'z' &&
      !e.target?.closest?.('input,textarea,select,[contenteditable]')) {
    e.preventDefault();
    if (!e.repeat) undoPlacement(thread);
    return;
  }
  if (!scene || down || locked || e.metaKey || e.altKey || e.ctrlKey || e.target?.tagName === 'SELECT')
    return;
  const key = e.key.toLowerCase(),
    id = { v: 'view', l: 'lasso', m: 'move', f: 'fit', escape: 'clear' }[key];
  if (id) {
    e.preventDefault();
    $(id).click();
  } else if (!draft && pick && /^[1-5]$/.test(key) && listItems[Number(key) - 1])
    choose(listItems[Number(key) - 1].id);
});
$('apply').onclick = () =>
  run(async () => {
    const res = await call('apply', { token: draft.id });
    Object.assign(scene, res);
    schedule();
  });
// The app and standalone canvas use the same revision-pinned MCP operation.
async function undoPlacement(board) {
  if (!scene || board !== thread) return false;
  if (down) {
    down = null;
    present();
    return true;
  }
  if (locked) return false;
  const token = waiting() ? scene.job.id : draft?.id || scene.history.at(-1)?.id;
  if (!token) return false;
  const previewOnly = !!draft && !waiting();
  await run(async () => {
    statusGeneration++;
    clearTimeout(timer);
    try {
      const result = await call('undo', { token });
      Object.assign(scene, result);
      if (previewOnly && choice) {
        draft = null;
        mode = 'move';
        ids = null;
        if (fitted) fit();
      } else {
        resetMark();
        fit();
      }
      present();
    } finally {
      if (waiting()) schedule();
    }
  });
  return true;
}
$('undo').onclick = () => undoPlacement(thread);
$('cancel').onclick = () =>
  run(async () => {
    Object.assign(scene, await call('cancel', { token: scene.job.id }));
    clearTimeout(timer);
    resetMark();
    draw();
  });
$('reveal').onclick = () => rpc('assemblyFile', { job: scene.history.at(-1).id }).catch(error);
$('sample').onclick = () => openBoard('sample');
$('kit').onclick = $('startKit').onclick = () => openBoard('open');
$('import').onclick = $('startImport').onclick = () => openBoard('browse');
$('recent').onchange = (e) => {
  if (e.target.value) openBoard('resume', e.target.value);
};
$('back').onclick = () => {
  location.href = 'studio.html';
};
$('demo').onclick = () => rpc('arrowDemo').catch(error);
refresh();
run(recent).then(() => hostUpdate({ ready: true }));
