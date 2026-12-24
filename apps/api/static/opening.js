// The loading screen, once per visit. Specks of ink are pulled into a ball, the
// ball bursts into smoke, the smoke twists into the TwistClip mark, and the
// name comes out from behind it. The smoke keeps moving until the app has loaded.
// Then the mark flies to its tile in the top left corner, the bright room closes
// round it, and the name flies into the top bar. A click or a key skips it.
//
// This is a plain script at the top of <body>, not a module, so that it covers the
// page before anything else is painted. app.js calls twistclipOpening.ready().
(() => {
  const SEEN = "twistclip.opened";
  const nothing = { ready: () => Promise.resolve() };
  window.twistclipOpening = nothing;
  if (matchMedia("(prefers-reduced-motion: reduce)").matches || document.hidden) return;
  try {
    if (sessionStorage.getItem(SEEN)) return;
    sessionStorage.setItem(SEEN, "1");
  } catch { return; }

  // Seconds. The smoke holds from BURST until RELEASE, or longer when loading is slow.
  const PULL = 0.3, BALL = 1.0, BURST = 1.4, RELEASE = 2.8, TWIST = 0.85, SIGN = 0.8, NAME = 1.3, LAND = 0.75;
  const GIVE_UP = 12;      // nobody waits longer than this for the app
  const DISC = 0.4;        // radius of the logo's disc, where half the screen is 1
  const MAX_PIXELS = 1.15e6;

  const clamp = (x) => Math.min(1, Math.max(0, x));
  const mix = (a, b, x) => a + (b - a) * x;
  const smooth = (a, b, x) => { const v = clamp((x - a) / (b - a)); return v * v * (3 - 2 * v); };
  const now = () => performance.now() / 1000;

  // ---- the page ------------------------------------------------------------

  const cover = document.createElement("div");
  cover.className = "opening";
  cover.innerHTML = `
    <div class="op-room" aria-hidden="true"><canvas></canvas></div>
    <div class="op-name" aria-hidden="true"><span><b>Twist</b>Clip</span></div>
    <svg class="op-mark" viewBox="0 0 64 64" aria-hidden="true">
      <clipPath id="op-disc"><circle cx="32" cy="32" r="28"/></clipPath>
      <circle cx="32" cy="32" r="28" fill="#0A0A0A"/>
      <g clip-path="url(#op-disc)">
        <path class="op-play" d="M25 23L43 32L25 41Z" fill="#fff" stroke="#fff" stroke-width="3" stroke-linejoin="round"/>
        <path class="op-wave" pathLength="100" d="M2 41C22 58 40 6 62 23" fill="none" stroke="#fff" stroke-width="4"/>
      </g>
    </svg>
    <p role="status"></p>`;
  document.body.prepend(cover);
  const canvas = cover.querySelector("canvas");
  const room = cover.querySelector(".op-room");
  const mark = cover.querySelector(".op-mark");
  const name = cover.querySelector(".op-name");
  const say = cover.querySelector("p");

  const unit = () => Math.min(innerHeight, innerWidth * 1.1); // what "2" is on screen, in CSS pixels
  const markSize = () => (DISC * unit() * 64) / 56;
  const sizeMark = () => cover.style.setProperty("--mark", `${markSize()}px`);
  sizeMark();

  // ---- the ink -------------------------------------------------------------

  const QUAD = `#version 300 es
  void main(){ vec2 p = vec2((gl_VertexID << 1) & 2, gl_VertexID & 2); gl_Position = vec4(p * 2. - 1., 0., 1.); }`;

  // Round cells that repeat, in three sizes: the lumps in the smoke. Made once, on the graphics card.
  const NOISE = `#version 300 es
  precision highp float;
  uniform float uLayer; uniform float uSize; out vec4 o;
  vec3 hash(vec3 p){ p = fract(p * vec3(.1031, .1030, .0973)); p += dot(p, p.yxz + 33.33); return fract((p.xxy + p.yxx) * p.zyx); }
  float cells(vec3 p, float n){
    p *= n; vec3 c = floor(p), f = p - c; float d = 9.;
    for (int x = -1; x <= 1; x++) for (int y = -1; y <= 1; y++) for (int z = -1; z <= 1; z++) {
      vec3 g = vec3(x, y, z); vec3 q = g + hash(mod(c + g, n) + n * 7.) - f; d = min(d, dot(q, q));
    }
    return 1. - sqrt(d);
  }
  float soft(vec3 p, float n){
    p *= n; vec3 c = floor(p), f = p - c; f = f * f * (3. - 2. * f); float v = 0.;
    for (int i = 0; i < 8; i++) { vec3 g = vec3(i & 1, (i >> 1) & 1, (i >> 2) & 1);
      vec3 w = mix(1. - f, f, g); v += w.x * w.y * w.z * hash(mod(c + g, n) + 3.).x; }
    return v;
  }
  void main(){
    vec3 p = vec3(gl_FragCoord.xy, uLayer + .5) / uSize;
    o = clamp(vec4(cells(p, 4.), cells(p, 8.), cells(p, 16.), soft(p, 4.) * .65 + soft(p, 8.) * .35), 0., 1.);
  }`;

  const SMOKE = `#version 300 es
  precision highp float; precision highp sampler3D;
  uniform sampler3D uNoise; uniform vec2 uRes; uniform float uUnit, uTime, uRadius, uBase, uAmp, uHole, uBall, uTwist, uDisc;
  out vec4 o;
  const float EYE = 4.;
  mat2 turn(float a){ float c = cos(a), s = sin(a); return mat2(c, -s, s, c); }
  float swirl(float r){ return 7.5 * uTwist * uTwist * exp(-r * 1.7); }

  // How far inside the smoke p is, and how high it stands on its lump.
  vec3 smoke(vec3 p){
    float r = length(p);
    p.xy = turn(swirl(length(p.xy))) * p.xy;
    vec3 n = p / max(r, 1e-3);
    vec3 s = n * .05 + p / uRadius * .56 + vec3(.13, .37, .61);
    vec3 w = texture(uNoise, s * .8 + vec3(0., -uTime * .012, uTime * .009)).rga - .5;
    s += w * .075;
    vec4 a = texture(uNoise, s);
    vec4 b = texture(uNoise, s * 2.3 + w * .1 + uTime * .006);
    float lump = a.r * .5 + a.g * .27 + b.g * .15 + b.b * .08;
    float out_ = uBase + uAmp * ((lump - .42) * 1.55 + (a.a - .5) * 1.05);
    out_ -= uHole * uRadius * smoothstep(.62, 1., n.z) ;
    return vec3(out_ - r, lump, a.a);
  }

  vec3 room(vec2 uv){
    float d = length((uv - vec2(0., .5)) * vec2(.62, .85));
    vec3 c = mix(vec3(.955, .955, .958), vec3(.715, .715, .735), smoothstep(0., 1.45, d));
    return mix(c, vec3(.835, .835, .84), .55 * smoothstep(.1, -1., uv.y) * smoothstep(1.9, .3, abs(uv.x)));
  }

  void main(){
    vec2 uv = (gl_FragCoord.xy * 2. - uRes) / uUnit;
    vec3 col = room(uv);
    float grain = fract(52.9829189 * fract(dot(gl_FragCoord.xy, vec2(.06711056, .00583715))));
    vec3 ro = vec3(0., 0., EYE), rd = normalize(vec3(uv, -EYE));
    float near = dot(-ro, rd), miss = length(ro + rd * near);
    float stop = 1e3;

    if (uBall > .001) {
      float edge = 2.2 / uUnit, seen = smoothstep(uBall + edge, uBall - edge, miss);
      if (seen > 0.) {
        float t = near - sqrt(max(uBall * uBall - miss * miss, 0.));
        vec3 n = normalize(ro + rd * t);
        float up = max(dot(n, normalize(vec3(-.15, .8, .5))), 0.);
        vec3 ink = vec3(.055, .055, .085) + vec3(.17, .175, .23) * up * up + vec3(.12) * pow(1. - max(n.z, 0.), 3.) * (.5 + .5 * n.y);
        col = mix(col, ink, seen);
        if (seen > .5) stop = t;
      }
    }

    float reach = uBase + uAmp * .72;
    if (uAmp + uTwist > .001 && miss < reach) {
      float halfway = sqrt(reach * reach - miss * miss), t = near - halfway, end = min(near + halfway, stop);
      float least = reach * .024;
      t += least * grain;
      vec3 light = normalize(vec3(-.25, .85, .5)), sum = vec3(0.); float clear = 1.;
      for (int i = 0; i < 72; i++) {
        if (t > end || clear < .015) break;
        vec3 p = ro + rd * t, m = smoke(p);
        if (m.x > 0.) {
          float thick = smoothstep(0., mix(.02, .15, smoothstep(.45, .75, m.z)) * uRadius, m.x) * 34. / uRadius * .75;
          float shade = max(smoke(p + light * .06 * uRadius).x, 0.) * 3.2 + max(smoke(p + light * .17 * uRadius).x, 0.) * 2.4 + max(smoke(p + light * .36 * uRadius).x, 0.) * 1.3;
          float lit = exp(-shade / uRadius * 1.25);
          float crease = smoothstep(.34, .66, m.y);
          float sky = .5 + .5 * p.y / reach;
          vec3 c = vec3(.10, .10, .122) + vec3(.40, .40, .415) * crease * (.2 + .8 * sky) + vec3(.40) * lit * (.3 + .7 * crease);
          float a = 1. - exp(-thick * least);
          sum += clear * a * c; clear *= 1. - a;
          t += least;
        } else t += max(least, -m.x * .45);
      }
      col = sum + col * clear;
    }

    // The twist: ink runs round through the smoke until the disc is solid.
    if (uTwist > 0.) {
      float r = length(uv);
      vec2 q = turn(swirl(r) * 1.5 + uTwist * 2.) * uv;
      vec4 v = texture(uNoise, vec3(q * .62, .3));
      float m = v.r * .55 + v.a * .45 + r * .35;
      float ink = smoothstep(m - .16, m + .1, uTwist * 1.45 - .22);
      float rough = (1. - uTwist) * .22;
      ink *= smoothstep(rough + 3. / uUnit, -rough, r - uDisc - (v.g - .5) * rough * 1.6);
      col = mix(col, vec3(.039), ink);
    }
    o = vec4(col + (grain - .5) / 255., 1.);
  }`;

  const SPECK_V = `#version 300 es
  precision highp float;
  uniform vec2 uRes; uniform float uUnit, uTime, uPull, uDust, uTwist, uMode;
  out float vSoft; out float vA; flat out float vLit;
  const float EYE = 4.;
  vec4 hash(float n){ vec4 p = fract(vec4(n) * vec4(.1031, .1030, .0973, .1099)); p += dot(p, p.wzxy + 33.33); return fract((p.xxyz + p.yzzw) * p.zywx); }
  mat2 turn(float a){ float c = cos(a), s = sin(a); return mat2(c, -s, s, c); }
  void main(){
    vec4 h = hash(float(gl_VertexID) + 1.5), k = hash(float(gl_VertexID) + 611.3);
    vec3 p; float size;
    if (uMode < .5) {
      p = (h.xyz - .5) * vec3(5.4, 3.2, 4.4) + vec3(0., 0., .3);
      p += .05 * sin(uTime * (.6 + k.xyz) + k.yzx * 6.3);
      float late = k.w * .22, e = clamp((uPull - late) / (1. - late), 0., 1.);
      e = e * e * e;
      p.xy = turn(e * (1.2 + k.x)) * p.xy;
      p *= 1. - e;
      size = mix(.006, .036, pow(h.w, 5.));
      vA = 1. - smoothstep(.93, 1., e);
      vLit = 1.;
    } else {
      vec3 d = normalize(h.xyz - .5 + 1e-3);
      float far = mix(.85, 1.75, sqrt(k.x));
      float g = 1. - exp(-uDust * (2.2 + k.y * 1.6));
      p = d * far * g;
      p.y += .04 * uDust * (k.z - .6);
      p.xy = turn(uTwist * uTwist * 3.2) * p.xy * (1. - smoothstep(0., 1., uTwist) * .72);
      size = mix(.0016, .0046, k.w * k.w);
      vA = smoothstep(0., .25, uDust) * .75 * (1. - smoothstep(.45, .95, uTwist));
      vLit = 0.;
    }
    float zoom = EYE / (EYE - p.z), blur = abs(p.z) * (uMode < .5 ? .0085 : .001);
    float px = max((size + blur) * zoom * uUnit, 1.6);
    gl_PointSize = px;
    vSoft = clamp(blur / size, .12, 1.);
    float sharp = size / (size + blur);
    vA *= mix(1., sharp * sharp * 1.5, step(sharp, .8)) ;
    gl_Position = vec4(p.xy * zoom * uUnit / uRes, 0., 1.);
  }`;

  const SPECK_F = `#version 300 es
  precision highp float;
  in float vSoft; in float vA; flat in float vLit; out vec4 o;
  void main(){
    vec2 q = gl_PointCoord * 2. - 1.; float r = length(q);
    float a = vA * (1. - smoothstep(1. - vSoft, 1., r));
    if (a < .004) discard;
    vec3 c = mix(vec3(.24, .24, .27), vec3(.06, .06, .075) + .2 * max(-q.y, 0.) * (1. - r), vLit);
    o = vec4(c * a, a);
  }`;

  // Compiles in the background where the browser can, so the page keeps loading.
  function createInk() {
    const gl = canvas.getContext("webgl2", {
      alpha: false, antialias: false, depth: false, powerPreference: "high-performance", failIfMajorPerformanceCaveat: true,
    });
    if (!gl) return null;
    const later = gl.getExtension("KHR_parallel_shader_compile");
    const make = (v, f) => {
      const p = gl.createProgram();
      for (const [type, text] of [[gl.VERTEX_SHADER, v], [gl.FRAGMENT_SHADER, f]]) {
        const s = gl.createShader(type);
        gl.shaderSource(s, text);
        gl.compileShader(s);
        gl.attachShader(p, s);
      }
      gl.linkProgram(p);
      return p;
    };
    const programs = [make(QUAD, NOISE), make(QUAD, SMOKE), make(SPECK_V, SPECK_F)];
    const [noise, smoke, speck] = programs;
    const names = new Map();
    let set = false;
    let quality = 1;

    function use(p, values) {
      gl.useProgram(p);
      for (const [name, v] of Object.entries(values)) {
        const id = `${programs.indexOf(p)}${name}`;
        if (!names.has(id)) names.set(id, gl.getUniformLocation(p, name));
        if (Array.isArray(v)) gl.uniform2f(names.get(id), v[0], v[1]);
        else gl.uniform1f(names.get(id), v);
      }
    }

    function setUp() {
      const bad = programs.find((p) => !gl.getProgramParameter(p, gl.LINK_STATUS));
      if (bad) throw new Error(gl.getProgramInfoLog(bad) || "The loading screen could not be drawn");
      const size = 96;
      gl.bindVertexArray(gl.createVertexArray());
      gl.bindTexture(gl.TEXTURE_3D, gl.createTexture());
      gl.texStorage3D(gl.TEXTURE_3D, 1, gl.RGBA8, size, size, size);
      for (const side of [gl.TEXTURE_WRAP_S, gl.TEXTURE_WRAP_T, gl.TEXTURE_WRAP_R]) gl.texParameteri(gl.TEXTURE_3D, side, gl.REPEAT);
      gl.texParameteri(gl.TEXTURE_3D, gl.TEXTURE_MIN_FILTER, gl.LINEAR);
      gl.texParameteri(gl.TEXTURE_3D, gl.TEXTURE_MAG_FILTER, gl.LINEAR);
      const texture = gl.getParameter(gl.TEXTURE_BINDING_3D);
      const frame = gl.createFramebuffer();
      gl.bindFramebuffer(gl.FRAMEBUFFER, frame);
      gl.viewport(0, 0, size, size);
      for (let z = 0; z < size; z += 1) {
        gl.framebufferTextureLayer(gl.FRAMEBUFFER, gl.COLOR_ATTACHMENT0, texture, 0, z);
        use(noise, { uLayer: z, uSize: size });
        gl.drawArrays(gl.TRIANGLES, 0, 3);
      }
      gl.bindFramebuffer(gl.FRAMEBUFFER, null);
      gl.deleteFramebuffer(frame);
      gl.blendFunc(gl.ONE, gl.ONE_MINUS_SRC_ALPHA);
      set = true;
    }

    return {
      ready() {
        if (set) return true;
        if (later && !programs.every((p) => gl.getProgramParameter(p, later.COMPLETION_STATUS_KHR))) return false;
        setUp();
        return true;
      },
      lower() { quality = Math.max(0.35, quality * 0.7); return quality; },
      draw(t, twist) {
        const scale = Math.min(devicePixelRatio || 1, Math.sqrt(MAX_PIXELS / (innerWidth * innerHeight))) * quality;
        const w = Math.max(1, Math.round(innerWidth * scale));
        const h = Math.max(1, Math.round(innerHeight * scale));
        if (canvas.width !== w || canvas.height !== h) { canvas.width = w; canvas.height = h; }
        gl.viewport(0, 0, w, h);
        const since = Math.max(0, t - BURST);
        const grow = since ? 1 - Math.pow(2, -4.6 * since) : 0;
        const drift = 1 - Math.exp(-since * 0.35);
        const close = smooth(0, 1, twist);
        const all = { uRes: [w, h], uUnit: unit() * scale, uTime: t, uTwist: twist };
        gl.disable(gl.BLEND);
        use(smoke, {
          ...all,
          uRadius: mix(0.14, 0.68, grow) * (1 + 0.07 * drift),
          uBase: mix(mix(0.04, 0.44, grow) * (1 + 0.06 * drift), DISC * 0.97, close),
          uAmp: since ? mix(0.12, 0.55, grow) * (1 - close) : 0,
          uHole: mix(1.3, 0.3, smooth(0.05, 0.9, since)) * (1 - close),
          uBall: t < BALL ? 0 : mix(0.075 * smooth(BALL, BALL + 0.16, t), 0.17, smooth(BALL + 0.1, BURST + 0.25, t)) * (1 - close),
          uDisc: DISC * 0.99,
        });
        gl.drawArrays(gl.TRIANGLES, 0, 3);
        gl.enable(gl.BLEND);
        if (t < BALL + 0.2) {
          use(speck, { ...all, uPull: clamp((t - PULL) / (BALL + 0.12 - PULL)), uDust: 0, uMode: 0 });
          gl.drawArrays(gl.POINTS, 0, 190);
        }
        if (since) {
          use(speck, { ...all, uPull: 0, uDust: since, uMode: 1 });
          gl.drawArrays(gl.POINTS, 0, 760);
        }
      },
      // Only the empty room, so that no ink stays behind when the mark moves.
      clear() {
        gl.disable(gl.BLEND);
        use(smoke, { uAmp: 0, uBall: 0, uTwist: 0 });
        gl.drawArrays(gl.TRIANGLES, 0, 3);
      },
      free() { gl.getExtension("WEBGL_lose_context")?.loseContext(); },
    };
  }

  // ---- the sequence --------------------------------------------------------

  let ink = null;
  try { ink = createInk(); } catch { ink = null; }
  const opened = now();
  let from = ink ? null : opened;  // when the first speck was drawn
  let loaded = false;
  let twistAt = null;              // when the smoke starts to twist
  let signed = false;
  let over = false;
  let slide = null;                // the mark making room for the name
  let last = 0;
  let slow = 0;
  let finished;
  const done = new Promise((resolve) => { finished = resolve; });

  function plain() {               // no graphics card: the mark on its own
    ink = null;
    canvas.remove(); // the room behind it has the same light
    if (from === null) from = now();
  }

  function sign() {
    if (signed) return;
    signed = true;
    say.textContent = "";
    cover.classList.add("signed");
    setTimeout(showName, SIGN * 1000);
  }

  function frame() {
    if (over) return;
    const at = now();
    if (at - opened > GIVE_UP) loaded = true;
    if (!ink) {
      if (loaded || at - from > 0.5) sign();
      if (!signed) requestAnimationFrame(frame);
      return;
    }
    try {
      if (from === null) {
        if (ink.ready()) from = at;
        else if (at - opened > 2) plain();
        requestAnimationFrame(frame);
        return;
      }
      const t = at - from;
      if (twistAt === null && loaded && t >= RELEASE) twistAt = t;
      if (twistAt === null && t > RELEASE + 1.2 && !say.textContent) say.textContent = "Loading your projects";
      const twist = twistAt === null ? 0 : clamp((t - twistAt) / TWIST);
      ink.draw(t, twist);
      cover.classList.add("inked");
      // Too slow for this computer: draw fewer pixels, and in the end none.
      const took = at - last;
      last = at;
      slow = took > 0.045 && took < 1 ? slow + 1 : Math.max(0, slow - 1);
      if (slow > 5) {
        slow = 0;
        if (ink.lower() <= 0.35 && took > 0.12) plain();
      }
      if (twist >= 1) sign();
    } catch { plain(); }
    if (!signed) requestAnimationFrame(frame);
  }

  // The mark makes room, and the name slides out from behind it.
  function showName() {
    if (over) return;
    if (from !== null) ink?.clear();
    canvas.animate({ opacity: [1, 0] }, { duration: 900, fill: "forwards" }); // gone before the mark flies
    const word = name.firstElementChild;
    name.style.fontSize = "100px";
    const wide = word.offsetWidth / 100;          // all of these in ems
    const disc = 1.16, gap = 0.27, all = disc + gap + wide;
    const em = Math.min(unit() * 0.16, (innerWidth * 0.84) / all);
    const x = ((disc - all) / 2) * em;
    name.style.fontSize = `${em}px`;
    name.style.left = `${innerWidth / 2 + x}px`;  // the middle of the disc, so the letters pass behind it
    name.style.paddingLeft = `${disc / 2 + gap}em`;
    name.classList.add("on");
    slide = mark.animate({ transform: ["none", `translate(${x}px, 0px) scale(${(disc * em * 64) / 56 / markSize()})`] },
      { duration: 620, easing: "cubic-bezier(.65,0,.15,1)", fill: "forwards" });
    word.animate({ transform: [`translateX(${-(gap + wide)}em)`, "none"] },
      { duration: 720, delay: 230, easing: "cubic-bezier(.2,.75,.2,1)", fill: "both" });
    setTimeout(land, NAME * 1000);
  }

  const middle = (box) => [box.left + box.width / 2, box.top + box.height / 2];
  const ease = (x) => 1 - (1 - x ** 1.6) ** 4;  // off at once, then a long soft stop
  const zoom = (a, b, x) => a * (b / a) ** x;   // shrinks at a speed that looks even
  // From a to b on a curve that climbs first and then turns to the left.
  const arc = (a, b, x) => {
    const via = [mix(a[0], b[0], 0.18), mix(a[1], b[1], 0.92)];
    return [0, 1].map((i) => (1 - x) ** 2 * a[i] + 2 * x * (1 - x) * via[i] + x * x * b[i]);
  };

  // Two copies fly as one: a white one behind the room, and a black one inside it that the
  // room's edge cuts off. So the name turns white exactly where the edge passes.
  function flyName(title) {
    if (!name.classList.contains("on")) return null;
    const word = name.firstElementChild;
    const start = word.firstElementChild.getBoundingClientRect();
    const box = title?.querySelector("b")?.getBoundingClientRect();
    const seen = box?.width > 0;
    const flyer = document.createElement("div");
    flyer.className = "op-name op-flyer on";
    flyer.setAttribute("aria-hidden", "true");
    flyer.append(word.cloneNode(true));
    flyer.style.fontSize = name.style.fontSize;
    const black = flyer.cloneNode(true);
    black.classList.add("black");
    document.body.append(flyer);
    cover.append(black);
    name.classList.remove("on");
    const own = flyer.querySelector("b").getBoundingClientRect(); // where the letters sit inside the flyer
    const letters = (el) => parseFloat(getComputedStyle(el).fontSize);
    const small = seen ? letters(title) / letters(flyer) : 0.5;
    if (seen) {
      title.style.animation = "none"; // its own entrance would show it too early
      title.style.opacity = "0";
    }
    return {
      move(x, tile) {
        const e = ease(clamp((x - 0.05) / 0.9));
        const size = zoom(1, small, e);
        const [left, y] = arc([start.left, middle(start)[1]], seen ? [box.left, middle(box)[1]] : tile, e);
        flyer.style.transform = black.style.transform = `translate(${left - own.left * size}px, ${y - middle(own)[1] * size}px) scale(${size})`;
        const swap = seen ? smooth(0.76, 0.9, x) : smooth(0.1, 0.4, x);
        flyer.style.opacity = black.style.opacity = 1 - swap;
        if (seen) title.style.opacity = swap;
      },
      end() { flyer.remove(); if (seen) title.style.opacity = ""; },
    };
  }

  // The mark flies to its place in the app, and the room closes round it until it is the white tile.
  function land() {
    if (over) return;
    over = true;
    const home = document.querySelector(".rail-logo");
    const tile = home?.getBoundingClientRect();
    const veil = document.createElement("div"); // dark while they fly, then the app comes up
    veil.className = "op-veil";
    let flown = null;
    let ended = false;
    const end = () => {
      if (ended) return;
      ended = true;
      flown?.end();
      home?.classList.remove("arriving");
      home?.classList.add("arrived");
      setTimeout(() => home?.classList.remove("arrived"), 1000);
      veil.remove();
      cover.remove();
      ink?.free();
      removeEventListener("keydown", skip);
      removeEventListener("resize", sizeMark);
      finished();
    };
    cover.classList.add("landing");
    if (from !== null) ink?.clear();
    if (!tile?.width) {
      cover.animate({ opacity: [1, 0] }, { duration: 300, fill: "forwards" });
      setTimeout(end, 300);
      return;
    }
    const inner = home.querySelector("svg").getBoundingClientRect();
    const corner = parseFloat(getComputedStyle(home).borderTopLeftRadius) || 0;
    const box = mark.getBoundingClientRect();
    const a = middle(box);
    const b = middle(tile);
    const half = tile.width / 2;
    const whole = Math.hypot(Math.max(a[0], innerWidth - a[0]), Math.max(a[1], innerHeight - a[1]));
    slide?.cancel();
    home.classList.add("arriving");
    canvas.style.display = "none"; // the room behind it has the same light, and a canvas ignores the round edge
    document.body.append(veil);
    flown = flyName(document.querySelector(".topbar .wordmark"));
    const began = now();

    const step = () => {
      if (ended) return;
      const x = clamp((now() - began) / LAND);
      const e = ease(x);
      const [cx, cy] = arc(a, b, e);
      const size = zoom(box.width, inner.width, e) / markSize();
      mark.style.transform = `translate(${cx - innerWidth / 2}px, ${cy - innerHeight / 2}px) scale(${size})`;
      // A circle at first, and at the very end the tile's own rounded square.
      const open = zoom(whole, half, ease(clamp(x / 0.94)));
      const square = smooth(0.72, 0.95, x);
      cover.style.clipPath = square === 0
        ? `circle(${open}px at ${cx}px ${cy}px)`
        : `inset(${cy - open}px ${innerWidth - cx - open}px ${innerHeight - cy - open}px ${cx - open}px round ${open * mix(1, corner / half, square)}px)`;
      veil.style.opacity = 1 - smooth(0.4, 0.84, x);
      room.style.opacity = 1 - smooth(0.08, 0.36, x);
      flown?.move(x, b);
      if (x < 1) requestAnimationFrame(step);
      else end();
    };
    step();
    setTimeout(end, LAND * 1000 + 400); // a page in the background draws no frames
  }

  function skip(e) {
    if (e.type === "keydown" && (e.ctrlKey || e.metaKey || e.altKey)) return;
    signed = true;
    say.textContent = "";
    cover.classList.add("signed", "now");
    land();
  }

  cover.addEventListener("pointerdown", skip);
  addEventListener("keydown", skip);
  addEventListener("resize", sizeMark);
  requestAnimationFrame(frame);

  window.twistclipOpening = { ready() { loaded = true; return done; } };
})();
