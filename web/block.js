// <trec-block>: the interactive 3D block of a TREC transect, as one element that any page can hold.
//   <script type="module" src=".../block.js"></script>  <trec-block></trec-block>
// It reads sites/<id>.json and blocks/<id>.bin, written by scripts/60_web_3d.py, and draws the block with three.js.
// What it shows it takes from the address of the page that holds it: nothing = the list of the transects (?country=,
// ?q= narrow it), ?id=<site id>_<site> = that block, ?id=...&view=notes = its figure, how to read it and the sources.
// Attributes (all optional): base = the folder of sites/, blocks/ and figures/ (default: this file's own folder);
// page = the address its links go to (default: the page it is on); site, view = instead of ?id= and ?view=;
// standalone = the page is the element's own (it then sets the page's title).
// Everything it needs lies beside this file (block.css, vendor/): no import map, no request to another host. Its
// markup and styles live in a shadow tree, so the holder's styles and scripts and its own do not meet.
// The page and its ways of reading a block (the band of elevations, the cut from the front with its profile, the
// chart of ranges) follow Brian Busch's "Scent Strata".
import * as T from "./vendor/three/three.module.js";
import { OrbitControls } from "./vendor/three/OrbitControls.js";

const HOME = new URL(".", import.meta.url);                    // the folder of the element's files
const el = (tag, props = {}, ...kids) => {
  const e = Object.assign(document.createElement(tag), props);
  e.append(...kids);
  return e;
};
const svg = (tag, attrs = {}) => {
  const e = document.createElementNS("http://www.w3.org/2000/svg", tag);
  for (const [k, v] of Object.entries(attrs)) e.setAttribute(k, v);
  return e;
};
const cap = (s) => s.charAt(0).toUpperCase() + s.slice(1);
const fmt = (v, digits = 0) => v.toLocaleString("en-GB", { minimumFractionDigits: digits, maximumFractionDigits: digits });
const metres = (m) => (Math.abs(m) < 0.05 ? "0" : fmt(m, Number.isInteger(m) ? 0 : 1)).replace("-", "−");

const MARKUP = `
  <header>
    <a id="home">←&nbsp; TREC transects in 3D</a>
    <span id="kicker"></span>
    <button type="button" id="info">Field notes</button>
    <a id="every" hidden>All transects</a>
  </header>
  <main>
    <section>
      <div class="title">
        <div>
          <h1 id="name">TREC transect</h1>
          <p id="lede"></p>
        </div>
        <button type="button" id="reset">Reset view</button>
      </div>
      <div class="views" role="group" aria-label="Views and vertical scale">
        <button type="button" id="overview">Overview</button>
        <button type="button" id="overhead">Overhead</button>
        <button type="button" id="edge">Cut face</button>
        <button type="button" id="transect">Land transect</button>
        <label for="scale">Vertical scale</label>
        <select id="scale"></select>
      </div>
      <div id="stage">
        <canvas id="terrain" tabindex="0" aria-label="The block of the transect. Drag or use the arrow keys to turn it. Use plus and minus to zoom. Select a patch to see its class."></canvas>
        <div role="status" id="message">Loading the block…</div>
        <div id="labels" aria-hidden="true"><svg id="marks"></svg></div>
        <span id="pin" hidden></span>
        <div id="north" role="img" aria-label="North"><span>N</span><i></i></div>
        <span class="hint">Drag to turn · Select a patch or the cut face</span>
      </div>
      <div class="mapkey">
        <span id="samplekey"></span>
        <button type="button" id="water" aria-pressed="true">Water</button>
        <button type="button" id="contours" aria-pressed="false">Contours</button>
        <button type="button" id="names" aria-pressed="true">Sample names</button>
      </div>
      <div class="climb">
        <button type="button" id="play">Play climb</button>
        <label for="level" id="band">Elevation</label>
        <button type="button" id="all" aria-pressed="true">All elevations</button>
      </div>
      <input id="level" type="range" aria-label="Centre of the elevation band">
      <div id="mix"></div>
      <div id="sample"></div>
      <div class="cut">
        <label for="depth">Cross section</label>
        <output for="depth" id="distance"></output>
      </div>
      <input id="depth" type="range" min="0" value="0" aria-label="Distance of the cut from the front of the block">
      <div id="reading">Trace the profile to find a point on the cut face.</div>
      <canvas id="profile" role="slider" tabindex="0" aria-label="Position on the exposed face. Use the arrow keys to move and Enter to select the class." aria-valuemin="0"></canvas>
      <div class="ends"><span id="left"></span><span id="span"></span><span id="right"></span></div>
    </section>
    <aside>
      <div class="specimen">
        <span id="plate"></span>
        <div>
          <div id="number"></div>
          <h2 id="classname"></h2>
          <p id="about"></p>
        </div>
      </div>
      <p id="range"></p>
      <button type="button" id="focus">Isolate this class</button>
      <div id="absence"></div>
      <div id="announcement" role="status"></div>
      <h3>Elevation and depth of each class on the block</h3>
      <p class="guide">Each bar spans the middle 80% of the class’s samples. The dot marks their mean.</p>
      <div id="axis"><span>Metres</span><div></div><span id="column">Block</span></div>
      <div id="ladder" role="group" aria-label="Choose a class"></div>
      <p class="guide" id="key"></p>
      <h3>Samples</h3>
      <p class="guide">Select a sample to see where it stands and the class under it.</p>
      <div id="samples" role="group" aria-label="Choose a sample"></div>
    </aside>
  </main>
  <article hidden>
    <div class="kicker" id="over">TREC land-sea transect</div>
    <h1 id="notesname"></h1>
    <p class="lede" id="noteslede"></p>
    <div class="links"><a id="open">Explore the interactive 3D block</a><a id="full" hidden>Open the figure</a></div>
    <details>
      <summary>Map details</summary>
      <dl id="details"></dl>
    </details>
    <figure id="figure" hidden><img id="poster" alt=""><figcaption id="caption"></figcaption></figure>
    <div id="text"></div>
    <h2>Sources</h2>
    <div class="sources" id="sources"></div>
  </article>
  <footer><span id="credit"></span><a id="notes">The figure, how to read it and the sources →</a></footer>
  <dialog>
    <form method="dialog"><button type="submit">Close ×</button></form>
    <h2>Field notes</h2>
    <div id="fieldnotes"></div>
    <a id="notes2">See the figure and the sources →</a>
  </dialog>`;

class TrecBlock extends HTMLElement {
  connectedCallback() {
    if (!this.shadowRoot) start(this);
  }
}
if (!customElements.get("trec-block")) customElements.define("trec-block", TrecBlock);

async function start(host) {
  const root = host.attachShadow({ mode: "open" });
  const $ = (s) => root.querySelector(s);
  const sheet = el("link", { rel: "stylesheet", href: new URL("block.css", HOME).href });
  const page = el("div", { className: "page", hidden: true });
  page.innerHTML = MARKUP;
  root.append(sheet, page);
  await new Promise((done) => { sheet.onload = sheet.onerror = done; });   // the layout is measured: not before its styles
  page.hidden = false;

  // what to show and where things are: the holder's attributes, else the page's address and this file's folder
  const ask = new URLSearchParams(location.search);
  const id = host.getAttribute("site") ?? ask.get("id"), view = host.getAttribute("view") ?? ask.get("view");
  const base = host.hasAttribute("base") ? new URL(host.getAttribute("base").replace(/\/?$/, "/"), document.baseURI) : HOME;
  const here = host.getAttribute("page") || location.pathname;
  const link = (site, of) => here + (site ? `?id=${encodeURIComponent(site)}${of ? "&view=" + of : ""}` : "");
  const titled = (text) => { if (host.hasAttribute("standalone")) document.title = text; };
  const json = async (name) => {
    const r = await fetch(new URL(name, base));
    if (!r.ok) throw new Error(`${name}: ${r.status}`);
    return r.json();
  };
  $("#home").href = $("#every").href = link();
  $("#info").onclick = () => $("dialog").showModal();
  try {
    if (!id) await list();
    else if (view === "notes") notes(await json(`sites/${encodeURIComponent(id)}.json`));
    else {
      const site = await json(`sites/${encodeURIComponent(id)}.json`);
      const response = await fetch(new URL(site.block.file, base));
      if (!response.ok) throw new Error(`${site.block.file}: ${response.status}`);
      const bytes = await new Response(response.body.pipeThrough(new DecompressionStream("gzip"))).arrayBuffer();
      block(site, bytes, { host, root, $, link, titled });
      $("#message").textContent = "";
    }
  } catch (error) {
    console.error(error);
    $("article").hidden = true;
    $("main").hidden = false;
    $("#message").textContent = id ? "Could not load this block." : "Could not load the list of the transects.";
    $("#message").append(" ", el("a", { href: link(), textContent: "All transects →", style: "text-decoration:underline;pointer-events:auto" }));
  }

  // the list of the sites there are: all, or a country's (?country=), narrowed by the words of the filter (?q= fills it)
  async function list() {
    const sites = await json("sites/index.json");
    const country = ask.get("country");
    const mine = country ? sites.filter((s) => s.place === country) : sites;
    const rows = mine.map((s) => el("a", { href: link(s.id) }, el("small", { textContent: s.id.split("_")[0] }),
      el("b", { textContent: s.title }), el("span", { textContent: s.place }),
      el("span", { textContent: (s.stations || []).join(", ") || "no station" }),
      el("span", { textContent: [s.length_km ? `${s.length_km} km` : "", s.terrain || ""].filter(Boolean).join(" · ") })));
    const filter = el("input", { type: "search", placeholder: "Filter by site, country or station", ariaLabel: "Filter the transects", value: ask.get("q") || "" });
    const count = el("p", { className: "guide" });
    const show = () => {
      const words = filter.value.toLowerCase().split(/\s+/).filter(Boolean);
      let n = 0;
      rows.forEach((row) => {
        row.hidden = !words.every((word) => row.textContent.toLowerCase().includes(word));
        n += !row.hidden;
      });
      count.replaceChildren(`${n} of ${mine.length} land-sea transects${country ? " in " + country : ""}. Each opens as a block to turn, cut and read by elevation.`,
        ...(country ? [" ", el("a", { className: "all", href: link(), textContent: `All ${sites.length} transects` })] : []));
    };
    filter.oninput = show;
    show();
    $("main").replaceChildren(el("div", { id: "list" }, el("h1", { textContent: "TREC transects in 3D" + (country ? ": " + country : "") }), count, filter, ...rows));
    $("#info").hidden = $("footer").hidden = true;
    titled("TREC transects in 3D" + (country ? ": " + country : ""));
  }

  // the notes of a site: its figure, how to read it, the sources
  function notes(site) {
    titled(`${site.title}: the figure and its sources · TREC`);
    $("main").hidden = $("#info").hidden = true;
    $("article").hidden = $("#every").hidden = false;
    $("#home").textContent = "←\u00a0 The interactive block";
    $("#kicker").textContent = `${site.title}  /  ${site.place}`;
    $("#over").textContent = site.subtitle;
    $("#notesname").textContent = site.title;
    $("#noteslede").textContent = site.notes.lede;
    for (const a of [$("#home"), $("#open"), $("#notes")]) a.href = link(site.id);
    $("#notes").textContent = "The interactive block →";
    $("#details").replaceChildren(...site.details.flatMap(([k, v]) => [el("dt", { textContent: k }), el("dd", { textContent: v })]));
    if (site.figure) {
      const file = new URL(site.figure.file, base).href;
      Object.assign($("#poster"), { src: file, alt: site.figure.alt, width: site.figure.width, height: site.figure.height });
      $("#caption").textContent = site.notes.caption;
      $("#figure").hidden = false;
      Object.assign($("#full"), { href: file, hidden: false });
    }
    $("#text").replaceChildren(...site.notes.sections.flatMap((s) => [el("h2", { textContent: s.title }),
      ...s.text.map((p) => Array.isArray(p) ? el("ul", {}, ...p.map((item) => el("li", { textContent: item }))) : el("p", { textContent: p }))]));
    $("#sources").replaceChildren(...site.sources.map((s) => el("p", { textContent: s })));
    $("#credit").textContent = site.credit.join("  /  ");
  }
}

function block(site, bytes, { host, root, $, link, titled }) {
  const css = (name) => getComputedStyle(host).getPropertyValue(name).trim();   // the element's colours are block.css's
  // ------------------------------------------------------------------------- the block's numbers
  const B = site.block, classes = site.classes;
  const w = B.w, h = B.h, tw = B.tw, th = B.th, stride = B.stride, off = stride >> 1;
  const KM = 0.001, BASE = B.exaggeration;                     // the scene is in kilometres, built at the opening scale
  const d = B.cell_m * stride * KM;                            // from one vertex to the next
  const L = (w - 1) * d, D = (h - 1) * d;                      // the mesh along the cut and back from it
  const X = (i) => (i - (w - 1) / 2) * d;
  const Z = (j) => ((h - 1) / 2 - j) * d;                      // row 0 is the front, nearest the viewer
  const Y = (m) => m * KM * BASE;
  const heights = new Int16Array(bytes, 0, w * h);
  const cover = new Uint8Array(bytes, 2 * w * h, tw * th);
  const light = new Uint8Array(bytes, 2 * w * h + tw * th, tw * th);
  const elevation = (i, j) => heights[j * w + i] / 10;
  const kind = (i, j) => cover[(j * stride + off) * tw + i * stride + off];
  const step = B.step_m, reach = B.step_m;                     // the slider's step; a band reaches this far either side of its centre
  const low = Math.floor(B.z_min / step) * step, high = Math.ceil(B.z_max / step) * step;
  const percent = (m) => (m - low) / (high - low) * 100 + "%";
  const whole_ = (m) => step < 2 ? Math.round(m * 10) / 10 : Math.round(m);   // a flat block is read to the decimetre
  const hectares = (B.cell_m * stride) ** 2 / 1e4;
  const colors = classes.map((c) => new T.Color(c.color));
  const canvas = $("#terrain"), chart = $("#profile"), depth = $("#depth"), level = $("#level");
  const reduced = matchMedia("(prefers-reduced-motion: reduce)");
  const landSamples = site.samples.filter((p) => p.kind !== "station");
  const place = (p, m = p.z) => new T.Vector3(X((p.c - off) / stride), Y(m), Z((p.r - off) / stride));
  const rowOf = (p) => (p.r - off) / stride;

  // every class's samples, sorted by height; the counts of each class in each step of height
  const groups = classes.map(() => []);
  const nbins = Math.round((high - low) / step);
  const bins = classes.map(() => new Uint32Array(nbins));
  for (let j = 0; j < h; j++) {
    for (let i = 0; i < w; i++) {
      const k = kind(i, j), m = elevation(i, j);
      groups[k].push(m);
      bins[k][Math.min(nbins - 1, Math.max(0, Math.floor((m - low) / step)))]++;
    }
  }
  const stats = groups.map((g) => {
    if (!g.length) return null;
    const sorted = Float32Array.from(g).sort();
    const q = (p) => sorted[Math.min(sorted.length - 1, Math.floor(sorted.length * p))];
    return { n: sorted.length, lo: q(0.1), hi: q(0.9), mean: sorted.reduce((a, b) => a + b, 0) / sorted.length };
  });
  const order = classes.map((_, i) => i).filter((i) => stats[i]).sort((a, b) => stats[b].mean - stats[a].mean);
  const inBand = (value) => bins.map((b) => {
    const first = Math.round((value - reach - low) / step);
    return (b[first] || 0) + (b[first + 1] || 0);
  });

  // ------------------------------------------------------------------------- the scene
  const renderer = new T.WebGLRenderer({ canvas, alpha: true, antialias: true });
  renderer.setPixelRatio(Math.min(2, devicePixelRatio));
  const scene = new T.Scene();
  const camera = new T.OrthographicCamera(-1, 1, 1, -1, 0.01 * L, 30 * L);
  const orbit = new OrbitControls(camera, canvas);
  orbit.screenSpacePanning = true;
  orbit.maxPolarAngle = 1.51;
  orbit.minZoom = 0.6;
  orbit.maxZoom = 30;
  const middle = () => (Y(B.z_max) + Y(B.base_m)) / 2 * scene.scale.y;

  const data = (array, width, height, format, linear) => {
    const t = new T.DataTexture(array, width, height, format);
    if (linear) t.magFilter = t.minFilter = T.LinearFilter;
    if (format === T.RGBAFormat) t.colorSpace = T.SRGBColorSpace;
    t.needsUpdate = true;
    return t;
  };
  const bytesOf = (hex, alpha = 1) => [1, 3, 5].map((k) => parseInt(hex.slice(k, k + 2), 16)).concat(Math.round(alpha * 255));
  const palette = new Uint8Array(256 * 4);
  classes.forEach((c, i) => palette.set(bytesOf(c.color), 4 * i));
  const sea = new Uint8Array(site.water.colors.flatMap((c, i) => bytesOf(c, site.water.alphas[i])));
  const waterMap = data(sea, site.water.colors.length, 1, T.RGBAFormat, true);
  const uniforms = {
    paletteMap: { value: data(palette, 256, 1, T.RGBAFormat) }, lightMap2: { value: data(light, tw, th, T.RedFormat, true) },
    waterMap: { value: waterMap }, waterMax: { value: site.water.max_depth_m }, contours: { value: false },
    chosen: { value: -1 }, band: { value: -1e6 }, reach: { value: reach }, interval: { value: B.line_m },
    perMetre: { value: 1 / (KM * BASE) }, seaLine: { value: new T.Color(site.colours.waterline) },
    wet: { value: 1 }, sand: { value: new T.Color(site.colours.sand || "#cbbd9c") }
  };

  // the ground: one vertex per mesh sample, the class and the light of every cell from two textures
  const positions = new Float32Array(w * h * 3), uvs = new Float32Array(w * h * 2), index = new Uint32Array((w - 1) * (h - 1) * 6);
  for (let j = 0, k = 0; j < h; j++) {
    for (let i = 0; i < w; i++, k++) {
      positions.set([X(i), Y(heights[k] / 10), Z(j)], 3 * k);
      uvs.set([(i * stride + off + 0.5) / tw, (j * stride + off + 0.5) / th], 2 * k);
    }
  }
  for (let j = 0, q = 0; j < h - 1; j++) {                     // row by row from the front, so a cut is a draw range
    for (let i = 0; i < w - 1; i++, q += 6) {
      const a = j * w + i, b = a + 1, c = a + w, e = c + 1;
      index.set([a, b, e, a, e, c], q);
    }
  }
  const geometry = new T.BufferGeometry();
  geometry.setAttribute("position", new T.BufferAttribute(positions, 3));
  geometry.setAttribute("uv", new T.BufferAttribute(uvs, 2));
  geometry.setIndex(new T.BufferAttribute(index, 1));
  const classMap = data(cover, tw, th, T.RedFormat);
  const material = new T.MeshBasicMaterial({ map: classMap });
  material.onBeforeCompile = (shader) => {
    Object.assign(shader.uniforms, uniforms);
    shader.vertexShader = "uniform float perMetre;\nvarying float metres;\n" + shader.vertexShader.replace("#include <begin_vertex>",
      "#include <begin_vertex>\n metres = position.y * perMetre;");
    shader.fragmentShader = `uniform sampler2D paletteMap, lightMap2;
      uniform float chosen, band, reach, interval, wet; uniform vec3 sand; uniform bool contours; varying float metres;\n` +
      shader.fragmentShader.replace("#include <map_fragment>", `
        float key = floor(texture2D(map, vMapUv).r * 255. + .5);
        vec3 tone = texture2D(paletteMap, vec2((key + .5) / 256., .5)).rgb;
        bool muted = (chosen >= 0. && key != chosen) || (band > -1e5 && (metres < band - reach || metres >= band + reach));
        if (muted) tone = vec3(.68, .645, .55);
        else if (wet > .5 && metres < 0. && chosen < 0. && band < -1e5) tone = mix(sand, tone, .5);
        float lit = texture2D(lightMap2, vMapUv).r * 1.275;
        tone *= vec3(lit, lit, lit < 1. ? sqrt(lit) : lit);
        if (contours) {
          float lvl = metres / interval;
          float wide = max(fwidth(lvl), .0001);
          float away = abs(fract(lvl + .5) - .5) / wide;
          float ink = (1. - smoothstep(.15, 1., away)) * (1. - smoothstep(.35, 1., wide));
          tone = mix(tone, vec3(.025, .042, .03), .76 * ink);
        }
        diffuseColor.rgb = tone;
      `);
  };
  const ground = new T.Mesh(geometry, material);

  // the sides: ground under the surface with a line every `line_m`, water between the sea floor and sea level
  const sides = new T.Mesh(new T.BufferGeometry(), new T.ShaderMaterial({
    uniforms: { band: uniforms.band, interval: uniforms.interval, perMetre: uniforms.perMetre, seaLine: uniforms.seaLine },
    vertexColors: true, side: T.DoubleSide,
    vertexShader: `
      uniform float perMetre; varying vec3 shade; varying float metres;
      void main() {
        shade = color;
        metres = position.y * perMetre;
        gl_Position = projectionMatrix * modelViewMatrix * vec4(position, 1.);
      }`,
    fragmentShader: `
      uniform float band, interval; uniform vec3 seaLine; varying vec3 shade; varying float metres;
      void main() {
        float lvl = metres / interval;
        float wide = max(fwidth(lvl), .0001);
        float line = abs(fract(lvl + .5) - .5) / wide;
        vec3 face = shade * mix(.5, 1., smoothstep(0., 1., line));
        face = mix(face, seaLine, 1. - smoothstep(1., 2.2, abs(lvl) / wide));
        float stripe = 1. - smoothstep(.1, .1 + wide, abs(lvl - band / interval));
        gl_FragColor = vec4(band > -1e5 ? mix(face, vec3(.49, .063, .014), stripe) : face, 1.);
        #include <colorspace_fragment>
      }`
  }));
  const column = new T.Mesh(new T.BufferGeometry(), new T.ShaderMaterial({
    uniforms: { waterMap: uniforms.waterMap, waterMax: uniforms.waterMax, perMetre: uniforms.perMetre }, side: T.DoubleSide,
    vertexShader: `
      uniform float perMetre; varying float metres;
      void main() {
        metres = position.y * perMetre;
        gl_Position = projectionMatrix * modelViewMatrix * vec4(position, 1.);
      }`,
    fragmentShader: `
      uniform sampler2D waterMap; uniform float waterMax; varying float metres;
      void main() {
        vec3 deep = texture2D(waterMap, vec2(clamp(-metres / waterMax, 0., 1.), .5)).rgb;
        gl_FragColor = vec4(mix(deep, vec3(1.), .06), 1.);
        #include <colorspace_fragment>
      }`
  }));
  const lip = new T.Mesh(new T.BufferGeometry(), new T.MeshBasicMaterial({ vertexColors: true, side: T.DoubleSide }));
  // the sea: the ground's own mesh laid flat at sea level, coloured by the depth under it and the clearer the shallower;
  // over a chosen class or band it takes the class's colour
  const surface = new T.Mesh(geometry, new T.ShaderMaterial({
    uniforms: { classMap: { value: classMap }, paletteMap: uniforms.paletteMap, waterMap: uniforms.waterMap, waterMax: uniforms.waterMax,
      chosen: uniforms.chosen, band: uniforms.band, reach: uniforms.reach, perMetre: uniforms.perMetre },
    transparent: true, depthWrite: false,
    vertexShader: `
      uniform float perMetre; varying float metres; varying vec2 at;
      void main() {
        metres = position.y * perMetre;
        at = uv;
        gl_Position = projectionMatrix * modelViewMatrix * vec4(position.x, 0., position.z, 1.);
      }`,
    fragmentShader: `
      uniform sampler2D classMap, paletteMap, waterMap; uniform float waterMax, chosen, band, reach; varying float metres; varying vec2 at;
      void main() {
        if (metres >= 0.) discard;
        vec4 deep = texture2D(waterMap, vec2(clamp(-metres / waterMax, 0., 1.), .5));
        float key = floor(texture2D(classMap, at).r * 255. + .5);
        vec3 kind = texture2D(paletteMap, vec2((key + .5) / 256., .5)).rgb;
        bool any = chosen >= 0. || band > -1e5;
        bool muted = (chosen >= 0. && key != chosen) || (band > -1e5 && (metres < band - reach || metres >= band + reach));
        float veil = .58 + .42 * (1. - (1. - deep.a) * (1. - deep.a));   // the sea reads as sea from its edge on
        vec3 tone = mix(deep.rgb, kind, .1);
        if (muted) { tone = mix(deep.rgb, vec3(.6, .62, .6), .72); veil = max(veil, .8); }
        else if (any) { tone = kind; veil = .88; }
        gl_FragColor = vec4(tone, veil);
        #include <colorspace_fragment>
      }`
  }));
  scene.add(ground, sides, column, lip, surface);

  // ------------------------------------------------------------------------- state
  let selected = order[0], focus = false, probe = w >> 1, inspecting = false, climbing = false, animation, picked = -1;
  const views = root.querySelectorAll(".views button");
  const rows = [], sampleRows = [];
  const cutRow = () => +depth.value;

  // ------------------------------------------------------------------------- the marks and labels over the block
  const marks = $("#marks");
  const drawn = site.samples.map((p, n) => {
    const item = { p, n, parts: [] };
    if (p.kind === "station") {
      item.cast = marks.appendChild(svg("path", { class: "cast", stroke: p.color }));
      item.dots = (p.depths || []).map(() => marks.appendChild(svg("circle", { class: "mark", r: 3.4, fill: p.color })));
      item.mark = marks.appendChild(svg("circle", { class: "mark ring", r: 5.5, stroke: p.color }));
    } else {
      item.mark = marks.appendChild(svg("path", { class: "mark", fill: p.color }));
    }
    if (p.labelled) {
      item.leader = marks.insertBefore(svg("path", { class: "leader", stroke: p.color }), marks.firstChild);
      item.label = $("#labels").appendChild(el("span", { textContent: p.label }));
      item.label.style.color = p.color;
    }
    return item;
  });

  function overlay() {
    const width = canvas.clientWidth, height = canvas.clientHeight;
    const screen = (v) => {
      const q = v.clone();
      q.y *= scene.scale.y;
      q.project(camera);
      return { x: (1 + q.x) * width / 2, y: (1 - q.y) * height / 2, on: Math.abs(q.x) <= 1 && Math.abs(q.y) <= 1 };
    };
    // the pin of the profile's probe
    const pin = screen(new T.Vector3(X(probe), Y(elevation(probe, cutRow())), Z(cutRow())));
    $("#pin").hidden = !inspecting || !pin.on;
    $("#pin").style.left = pin.x + "px";
    $("#pin").style.top = pin.y + "px";
    // the block's corners on the page: its upper outline is where the labels stand
    const corners = [];
    for (const cx of [X(0), X(w - 1)]) for (const cy of [Y(B.base_m), Y(B.z_max)]) for (const cz of [Z(cutRow()), Z(h - 1)]) {
      corners.push(screen(new T.Vector3(cx, cy, cz)));
    }
    const roof = (x) => {
      let top = Infinity;
      for (let a = 0; a < 8; a++) for (let b = a + 1; b < 8; b++) {
        const p = corners[a], q = corners[b];
        if (p.x !== q.x && (x - p.x) * (x - q.x) <= 0) top = Math.min(top, p.y + (q.y - p.y) * (x - p.x) / (q.x - p.x));
      }
      return top;
    };
    const named = [];
    for (const item of drawn) {
      const p = item.p, at = screen(place(p, p.kind === "station" ? 0 : p.z));
      const shown = at.on && rowOf(p) >= cutRow();
      const big = item.n === picked ? 1.5 : 1;
      if (p.kind === "station") {
        const floor = screen(place(p, Math.min(p.z, 0)));
        item.cast.setAttribute("d", shown ? `M${at.x},${at.y} L${floor.x},${floor.y}` : "");
        item.dots.forEach((dot, k) => {
          const q = screen(place(p, -p.depths[k]));
          dot.setAttribute("cx", q.x);
          dot.setAttribute("cy", q.y);
          dot.style.display = shown ? "" : "none";
        });
        item.mark.setAttribute("cx", at.x);
        item.mark.setAttribute("cy", at.y);
        item.mark.setAttribute("r", 5.5 * big);
        item.mark.style.display = shown ? "" : "none";
      } else {
        item.mark.setAttribute("d", shown ? `M${at.x},${at.y} l${-5.5 * big},${-10 * big} l${11 * big},0 z` : "");
      }
      if (item.label) {
        item.label.hidden = true;
        item.leader.setAttribute("d", "");
        if (shown) named.push({ item, at, x: at.x, half: item.label.textContent.length * 3.6 + 9 });
      }
    }
    // labels side by side above the block, pushed apart where they would touch
    named.sort((a, b) => a.x - b.x);
    for (let pass = 0; pass < 40; pass++) {
      for (let k = 1; k < named.length; k++) {
        const a = named[k - 1], b = named[k], over = a.x + a.half + b.half + 6 - b.x;
        if (over > 0) { a.x -= over / 2; b.x += over / 2; }
      }
      for (const n of named) n.x = Math.min(width - n.half - 2, Math.max(n.half + 2, n.x));
    }
    for (const n of named) {
      const top = Math.max(13, Math.min(n.at.y, roof(n.x), roof(n.at.x)) - Math.max(26, height * 0.07));
      if (n.x > width - 80 && top < 64) continue;              // the north arrow's corner
      n.item.label.hidden = false;
      n.item.label.style.left = n.x + "px";
      n.item.label.style.top = top + "px";
      const tip = n.item.p.kind === "station" ? 6 : 10;
      n.item.leader.setAttribute("d", `M${n.x},${top + 9} L${n.at.x},${n.at.y - tip}`);
    }
    const north = new T.Vector3(B.north[0], 0, B.north[1]).transformDirection(camera.matrixWorldInverse);
    $("#north i").style.transform = `rotate(${Math.atan2(north.x, north.y)}rad)`;
  }

  // ------------------------------------------------------------------------- drawing
  function draw() {
    // the whole block fits at the base zoom, from any side
    camera.updateMatrixWorld();
    const m = camera.matrixWorldInverse.elements;
    const tall = L * Math.abs(m[1]) + (Y(B.z_max) - Y(B.base_m)) * scene.scale.y * Math.abs(m[5]) + D * Math.abs(m[9]);
    const wide = Math.max(L, L * Math.abs(m[0]) + D * Math.abs(m[8]));   // a strip keeps its size while it turns; a square block still fits
    const scale = Math.max(1.07 * wide / canvas.clientWidth, (1.05 * tall + 0.03 * L) / canvas.clientHeight);
    camera.left = -canvas.clientWidth * scale / 2;
    camera.right = -camera.left;
    camera.top = canvas.clientHeight * scale / 2;
    camera.bottom = -camera.top;
    camera.updateProjectionMatrix();
    overlay();
    renderer.render(scene, camera);
  }

  function setView(name) {
    const target = new T.Vector3(0, middle(), 0);
    let zoom = 1, from = [canvas.clientWidth < 490 ? -1.04 : -0.5, 0.83, 1.19];
    if (name === "edge") from = [0, 0.085, 1.56];
    if (name === "overhead") from = [0, 1.56, 0.0001];
    if (name === "transect" && landSamples.length) {           // over the land team's positions, close
      const points = landSamples.map((p) => place(p));
      target.set(0, 0, 0);
      for (const v of points) target.addScaledVector(v, 1 / points.length);
      const spread = Math.max(...points.map((v) => v.distanceTo(target)));
      target.y *= scene.scale.y;
      zoom = Math.min(orbit.maxZoom, L / Math.max(0.5, 5 * spread));
      from = [-0.3, 0.62, 1.1];
    }
    orbit.target.copy(target);
    camera.position.set(target.x + from[0] * L, target.y + from[1] * L, target.z + from[2] * L);
    camera.zoom = zoom;
    camera.updateProjectionMatrix();
    orbit.update();
    views.forEach((b) => b.setAttribute("aria-pressed", b.id === name));
    draw();
  }

  // ------------------------------------------------------------------------- the cut and its faces
  function cut() {
    const j = cutRow();
    const through = site.samples.filter((p) => Math.abs(rowOf(p) - j) <= 0.75).map((p) => p.name.split(",")[0]);
    $("#distance").textContent = `${fmt(j * d * 1000)} m into the block` + (through.length ? ` · through ${[...new Set(through)].join(", ")}` : "");
    ground.geometry.setDrawRange(j * (w - 1) * 6, (h - 1 - j) * (w - 1) * 6);
    const bottom = Y(B.base_m), top = Y(B.z_max), front = new T.Color(site.colours.ground), back = front.clone().multiplyScalar(0.72);
    const pale = new T.Color("#ecd9b8");
    const solid = [], shades = [], wet = [], rim = [], tones = [];
    const edge = (i, r, u, v, facing) => {                     // one step of the block's outline, from (i, r) to (u, v)
      const a = Y(elevation(i, r)), b = Y(elevation(u, v));
      const add = (col, row, y) => {
        solid.push(X(col), y, Z(row));
        shades.push(...(facing ? front : back).clone().lerp(pale, 0.55 * (y - bottom) / (top - bottom)).toArray());
      };
      add(i, r, bottom); add(i, r, a); add(u, v, b);
      add(i, r, bottom); add(u, v, b); add(u, v, bottom);
      if (a < 0 || b < 0) {                                    // the water of the cut
        const fa = Math.min(a, 0), fb = Math.min(b, 0);
        wet.push(X(i), fa, Z(r), X(i), 0, Z(r), X(u), 0, Z(v), X(i), fa, Z(r), X(u), 0, Z(v), X(u), fb, Z(v));
      }
    };
    const band = 0.0045 * L;                                   // the class of the cut's surface, as a band along its top
    for (let i = 0; i < w - 1; i++) {
      edge(i, j, i + 1, j, true);
      for (const [col, down] of [[i, 0], [i, band], [i + 1, 0], [i + 1, 0], [i, band], [i + 1, band]]) {
        rim.push(X(col), Y(elevation(col, j)) - down / scene.scale.y, Z(j) + 0.0008 * L);
        tones.push(...colors[kind(i, j)].toArray());
      }
      if (j < h - 1) edge(i, h - 1, i + 1, h - 1, false);
    }
    for (let r = j; r < h - 1; r++) {
      edge(0, r, 0, r + 1, false);
      edge(w - 1, r, w - 1, r + 1, false);
    }
    const fill = (mesh, attributes) => {
      mesh.geometry.dispose();
      mesh.geometry = new T.BufferGeometry();
      for (const [name, array] of Object.entries(attributes)) mesh.geometry.setAttribute(name, new T.Float32BufferAttribute(array, 3));
    };
    fill(sides, { position: solid, color: shades });
    fill(column, { position: wet });
    fill(lip, { position: rim, color: tones });
    profile();
    draw();
  }

  // ------------------------------------------------------------------------- the profile of the exposed face
  const left = 52;
  const under = B.z_min < 0 ? Math.max(B.base_m, 1.35 * B.z_min) : 0;      // the profile's foot: a little ground under the deepest floor
  const share = under < 0 ? Math.min(0.6, Math.max(0.32, -under / (B.z_max - under))) : 0;   // the sea keeps its own scale
  const yOf = (m, height) => {
    const usable = height - 10, land = usable * (1 - share);
    return 4 + (m >= 0 ? land * (1 - m / Math.max(B.z_max, 1)) : land + usable * share * Math.min(1, m / under));
  };
  const nice = (span, count) => [1, 2, 5, 10, 20, 50, 100, 200, 500, 1000].find((s) => span / s <= count) || 2000;
  function profile() {
    const j = cutRow(), width = chart.clientWidth, height = chart.clientHeight;
    chart.width = width * 2;
    chart.height = height * 2;
    const ctx = chart.getContext("2d");
    ctx.scale(2, 2);
    const each = (width - left) / w, zero = yOf(0, height), wet = surface.visible;
    for (let i = 0; i < w; i++) {
      const k = kind(i, j), m = elevation(i, j), top = yOf(m, height), x0 = left + i * each;
      const muted = (focus && k !== selected) || (uniforms.band.value > -1e5 && (m < uniforms.band.value - reach || m >= uniforms.band.value + reach));
      if (m < 0 && wet) {
        ctx.fillStyle = site.water.colors[Math.min(site.water.colors.length - 1, Math.round(-m / site.water.max_depth_m * (site.water.colors.length - 1)))];
        ctx.fillRect(x0, zero, each + 0.4, top - zero);
      }
      ctx.fillStyle = site.colours.ground;
      ctx.fillRect(x0, top, each + 0.4, height - top - 3);
      ctx.fillStyle = muted ? "#dedacb" : classes[k].color;
      ctx.fillRect(x0, top, each + 0.4, 5);
    }
    const m = elevation(probe, j);
    const reading = `${fmt(probe * d, 2)} km · ${m >= 0 ? metres(m) + " m" : metres(-m) + " m deep"} · ${cap(classes[kind(probe, j)].label)}`;
    chart.setAttribute("aria-valuenow", probe);
    chart.setAttribute("aria-valuetext", reading);
    $(".hint").textContent = inspecting ? reading : "Drag to turn · Select a patch or the cut face";
    $("#reading").textContent = inspecting ? reading : "Trace the profile to find a point on the cut face.";
    if (inspecting) {
      const px = left + probe * (width - left) / (w - 1);
      ctx.fillStyle = css("--deep");
      ctx.fillRect(px, 0, 1.5, height);
      ctx.beginPath();
      ctx.arc(px, yOf(m, height), 4, 0, Math.PI * 2);
      ctx.fill();
      ctx.strokeStyle = "white";
      ctx.lineWidth = 2;
      ctx.stroke();
    }
    if (uniforms.band.value > -1e5) {
      ctx.fillStyle = css("--rust");
      ctx.fillRect(left, yOf(uniforms.band.value, height), width, 2);
    }
    ctx.font = `12px ${getComputedStyle(host).fontFamily || "sans-serif"}`;
    const ticks = [0];
    const up = nice(B.z_max, 2.5);
    for (let v = up; v <= B.z_max; v += up) ticks.push(v);
    if (B.z_min < 0) ticks.push(-(Math.floor(-B.z_min / nice(-B.z_min, 1.5)) * nice(-B.z_min, 1.5) || Math.floor(-B.z_min)));
    for (const v of ticks) {
      const y = yOf(v, height);
      ctx.fillStyle = css("--soft");
      ctx.fillText(`${metres(v)} m`, 0, y + 4);
      ctx.fillStyle = css("--ink") + (v === 0 ? "88" : "33");
      ctx.fillRect(left, y, width, 1);
    }
  }

  // ------------------------------------------------------------------------- the classes: the chart and the choice
  const ladderTicks = () => {
    const stepped = nice(high - low, 4), out = [];
    for (let v = Math.ceil(low / stepped) * stepped; v <= high; v += stepped) out.push(v);
    return out;
  };
  function buildLadder() {
    for (const v of ladderTicks()) $("#axis div").append(el("i", { textContent: metres(v), style: `left:${percent(v)}` }));
    for (const i of order) {
      const c = classes[i], s = stats[i];
      const track = el("span", { className: "track" }, el("u", { style: `left:${percent(0)}` }),
        el("i", { style: `left:${percent(s.lo)};width:${(s.hi - s.lo) / (high - low) * 100}%` }), el("b", { style: `left:${percent(s.mean)}` }));
      track.style.setProperty("--swatch", c.color);
      const b = el("button", { type: "button", title: `${cap(c.label)} · ${metres(whole_(s.lo))} to ${metres(whole_(s.hi))} m · mean ${metres(whole_(s.mean))} m`,
        className: c.group }, el("span", { textContent: cap(c.label) }), track, el("small"));
      b.onclick = () => select(i);
      rows[i] = b;
      $("#ladder").append(b);
    }
  }

  function buildSamples() {
    const kinds = [];
    for (const p of site.samples) if (!kinds.some((k) => k.kind === p.kind)) kinds.push(p);
    $("#samplekey").replaceChildren(...kinds.map((p) => el("span", {}, el("i", { className: p.kind,
      style: p.kind === "station" ? `border-color:${p.color}` : `background:${p.color}` }), p.kind === "station" ? "Tara station" : p.label)));
    site.samples.forEach((p, n) => {
      const b = el("button", { type: "button" }, el("i", { className: p.kind, style: p.kind === "station" ? `border-color:${p.color}` : `background:${p.color}` }),
        el("span", { textContent: p.name }), el("small", { textContent: p.text.join(" · ") }));
      b.onclick = () => {
        picked = picked === n ? -1 : n;
        sampleRows.forEach((r, k) => r.setAttribute("aria-pressed", String(k === picked)));
        if (picked >= 0) select(p.class);
        else draw();
      };
      sampleRows.push(b);
      $("#samples").append(b);
    });
  }

  function showBand(value) {
    const active = value > -1e5;
    if (active) level.value = value;
    uniforms.band.value = active ? value : -1e6;
    const counts = active ? inBand(value) : groups.map((g) => g.length);
    const total = counts.reduce((a, b) => a + b, 0);
    const small = total < 30;
    const ranked = counts.map((n, i) => ({ n, i })).filter((r) => r.n).sort((a, b) => b.n - a.n);
    const part = (n) => small ? String(n) : n === 0 ? "0%" : n * 100 < total ? "<1%" : (100 * n / total).toFixed(1) + "%";
    $("#band").textContent = active ? `${metres(value - reach)} to ${metres(value + reach)} m` : "Full block";
    $("#all").setAttribute("aria-pressed", String(!active));
    level.classList.toggle("idle", !active);
    level.setAttribute("aria-valuetext", $("#band").textContent);
    $("#ladder").classList.toggle("band", active);
    $("#ladder").style.setProperty("--low", percent(value - reach));
    $("#ladder").style.setProperty("--wide", 2 * reach / (high - low) * 100 + "%");
    $("#column").textContent = small ? "Count" : active ? "Band" : "Block";
    $("#key").textContent = small ? `Only ${total} samples in this band. The column shows counts.`
      : active ? "The red line marks the band. The last column shows each class’s share of this band on the block."
        : "The last column shows each class’s share of the whole block. Names in italics are seabed habitats. Select a row to see the class.";
    order.forEach((i) => {
      rows[i].lastChild.textContent = part(counts[i]);
      rows[i].setAttribute("aria-label", `${rows[i].title} · ${part(counts[i])}${small ? " samples" : " of the " + (active ? "band" : "block")}`);
    });
    $("#mix").replaceChildren(...ranked.slice(0, 3).map(({ n, i }) => {
      const b = el("button", { type: "button" }, el("i", { style: `background:${classes[i].color}` }), `${cap(classes[i].label)} ${part(n)}${small ? " samples" : ""}`);
      b.onclick = () => select(i);
      return b;
    }));
    $("#sample").textContent = `${fmt(total)} samples · About ${fmt(total * hectares, total * hectares < 100 ? 1 : 0)} ha · `
      + (small ? "Too few samples for shares" : active ? "Full band before cutting" : "Full block before cutting");
    select(focus || !active || !ranked.length ? selected : ranked[0].i);
  }

  function select(i) {
    if (!stats[i]) {                                           // a class too small for the mesh's samples: named, not counted
      $("#announcement").textContent = `${cap(classes[i].label)}: too small a patch for the chart.`;
      $(".hint").textContent = `${cap(classes[i].label)} (too small a patch for the chart)`;
      return;
    }
    selected = i;
    const c = classes[i], s = stats[i], rank = order.filter((k) => classes[k].group === c.group);
    $("#number").textContent = `${c.group === "sea" ? "Seabed habitat" : "Land cover"} ${String(rank.indexOf(i) + 1).padStart(2, "0")} / ${rank.length}`;
    $("#plate").style.background = c.color;
    $("#classname").textContent = cap(c.label);
    $("#about").textContent = c.source ? `${c.source}${c.group === "sea" ? ", the habitat of the sea floor" : ""}` : "";
    const whole = groups.reduce((a, g) => a + g.length, 0);
    $("#range").textContent = `Middle 80% · ${metres(whole_(s.lo))} to ${metres(whole_(s.hi))} m · mean ${metres(whole_(s.mean))} m\n`
      + `${s.n * 100 < whole ? "Under 1" : (100 * s.n / whole).toFixed(1)}% of the block · about ${fmt(s.n * hectares, s.n * hectares < 100 ? 1 : 0)} ha (${fmt(s.n)} samples)`;
    order.forEach((k) => rows[k].setAttribute("aria-pressed", String(k === i)));
    const empty = focus && uniforms.band.value > -1e5 && !inBand(uniforms.band.value)[i];
    $("#focus").textContent = focus ? "Show all classes" : "Isolate this class";
    $("#focus").classList.toggle("active", focus);
    $("#absence").textContent = empty ? "No samples of this class in this band." : "";
    if (!climbing) $("#announcement").textContent = `${cap(c.label)}. ${$("#range").textContent} ${$("#absence").textContent}`;
    uniforms.chosen.value = focus ? i : -1;
    profile();
    draw();
  }

  // ------------------------------------------------------------------------- the climb
  function stop() {
    cancelAnimationFrame(animation);
    if (climbing) $("#announcement").textContent = `${$("#band").textContent} · ${cap(classes[selected].label)}`;
    climbing = false;
    $("#play").textContent = "Play climb";
  }
  function climb() {
    if (climbing) return stop();
    climbing = true;
    $("#play").textContent = "Pause";
    depth.value = 0;
    cut();
    const start = performance.now(), first = +level.min, last = +level.max, count = Math.round((last - first) / step);
    orbit.target.set(0, middle(), 0);
    camera.zoom = 1;
    function tick(now) {
      const t = Math.min(1, (now - start) / 12000);
      const value = first + step * (reduced.matches ? Math.round(count * Math.floor(t * 5) / 5) : Math.round(count * t));
      if (!reduced.matches) {
        const a = -0.9 + 1.3 * t;
        camera.position.set(1.4 * L * Math.sin(a), middle() + (0.62 + 0.14 * t) * L, 1.4 * L * Math.cos(a));
        orbit.update();
      }
      if (value !== uniforms.band.value) showBand(value);
      if (t < 1) animation = requestAnimationFrame(tick);
      else stop();
    }
    tick(start);
  }

  // ------------------------------------------------------------------------- the page's controls
  function resize() {
    renderer.setSize(canvas.clientWidth, canvas.clientHeight, false);
    profile();
    draw();
  }
  function inspect(i) {
    probe = Math.min(w - 1, Math.max(0, i));
    inspecting = true;
    profile();
    overlay();
  }
  function clearProbe() {
    inspecting = false;
    profile();
    overlay();
  }
  const toggle = (button, on) => button.setAttribute("aria-pressed", String(on));
  function setWater(on) {
    column.visible = surface.visible = on;
    uniforms.wet.value = on ? 1 : 0;
    toggle($("#water"), on);
    profile();
    draw();
  }
  function setScale(value) {
    $("#scale").value = String(value);
    scene.scale.y = value / BASE;
    orbit.target.y = middle();
    orbit.update();
    cut();
  }

  function bind() {
    titled(`${site.title} in 3D · TREC`);
    $("#kicker").textContent = `${site.title}  /  ${site.place}`;
    $("#name").textContent = site.title;
    $("#lede").textContent = site.lede;
    $("#credit").textContent = site.credit.join("  /  ");
    for (const a of [$("#notes"), $("#notes2")]) a.href = link(site.id, "notes");
    $("#fieldnotes").replaceChildren(...site.field_notes.map((text) => el("p", { textContent: text })));
    $("#contours").textContent = `${B.line_m} m contours`;
    $("#left").textContent = B.ends[0];
    $("#span").textContent = `${fmt(L, 1)} km`;
    $("#right").textContent = B.ends[1];
    $("#scale").replaceChildren(...B.exaggerations.map((v) => el("option", { value: String(v), textContent: `${v}×` })));
    depth.max = h - 2;
    level.min = low + step;
    level.max = high - step;
    level.step = step;
    chart.setAttribute("aria-valuemax", w - 1);
    buildLadder();
    buildSamples();

    views.forEach((b) => { b.onclick = () => setView(b.id); });
    if (!landSamples.length) $("#transect").hidden = true;
    $("#scale").onchange = () => setScale(+$("#scale").value);
    $("#water").onclick = () => setWater(!surface.visible);
    $("#contours").onclick = () => {
      uniforms.contours.value = !uniforms.contours.value;
      toggle($("#contours"), uniforms.contours.value);
      draw();
    };
    $("#names").onclick = () => toggle($("#names"), !$("#labels").classList.toggle("nonames"));
    $("#focus").onclick = () => { focus = !focus; select(selected); };
    $("#reset").onclick = () => {
      stop();
      depth.value = 0;
      level.value = Math.max(+level.min, Math.min(+level.max, 0));
      uniforms.contours.value = false;
      toggle($("#contours"), false);
      $("#labels").classList.remove("nonames");
      toggle($("#names"), true);
      focus = false;
      inspecting = false;
      picked = -1;
      sampleRows.forEach((r) => r.setAttribute("aria-pressed", "false"));
      selected = order[0];
      scene.scale.y = 1;
      $("#scale").value = String(BASE);
      setWater(true);
      setView("overview");
      cut();
      showBand(-1e6);
    };
    $("#play").onclick = climb;
    $("#all").onclick = () => showBand(-1e6);
    level.oninput = () => showBand(+level.value);
    depth.oninput = cut;
    for (const event of ["pointerdown", "keydown", "wheel"]) {
      document.addEventListener(event, (e) => { if (e.composedPath()[0] !== $("#play")) stop(); }, { capture: true, passive: true });   // (seen from the page a target inside the element is the element)
    }
    const trace = (e) => inspect(Math.round((e.offsetX - left) / (chart.clientWidth - left) * (w - 1)));
    chart.onpointermove = trace;
    chart.onpointerleave = () => { if (root.activeElement !== chart) clearProbe(); };
    chart.onblur = clearProbe;
    chart.onfocus = () => inspect(probe);
    chart.onclick = (e) => { trace(e); select(kind(probe, cutRow())); };
    chart.onkeydown = (e) => {
      const jump = Math.max(1, Math.round(w / 200));
      if (e.key === "ArrowLeft" || e.key === "ArrowDown") inspect(probe - jump);
      else if (e.key === "ArrowRight" || e.key === "ArrowUp") inspect(probe + jump);
      else if (e.key === "Home") inspect(0);
      else if (e.key === "End") inspect(w - 1);
      else if (e.key === "Enter" || e.key === " ") select(kind(probe, cutRow()));
      else return;
      e.preventDefault();
    };
    let down;
    canvas.onpointerdown = (e) => { down = [e.clientX, e.clientY]; };
    canvas.onclick = (e) => {
      if (!down || Math.hypot(e.clientX - down[0], e.clientY - down[1]) > 5) return;
      const ray = new T.Raycaster();
      ray.setFromCamera(new T.Vector2(2 * e.offsetX / canvas.clientWidth - 1, 1 - 2 * e.offsetY / canvas.clientHeight), camera);
      const hit = ray.intersectObjects([ground, sides, column])[0];
      if (!hit) return;
      if (hit.object === ground) {
        inspecting = false;
        select(cover[Math.min(th - 1, Math.floor(hit.uv.y * th)) * tw + Math.min(tw - 1, Math.floor(hit.uv.x * tw))]);
      } else if (Math.abs(hit.point.z - Z(cutRow())) < 0.002 * L) {   // the front face: the profile's point there
        inspect(Math.round(hit.point.x / d + (w - 1) / 2));
        select(kind(probe, cutRow()));
      }
    };
    canvas.onkeydown = (e) => {
      const at = new T.Spherical().setFromVector3(camera.position.clone().sub(orbit.target));
      if (e.key === "ArrowLeft") at.theta -= 0.1;
      else if (e.key === "ArrowRight") at.theta += 0.1;
      else if (e.key === "ArrowUp") at.phi = Math.max(0.01, at.phi - 0.1);
      else if (e.key === "ArrowDown") at.phi = Math.min(orbit.maxPolarAngle, at.phi + 0.1);
      else if (e.key === "+" || e.key === "=") camera.zoom = Math.min(orbit.maxZoom, camera.zoom * 1.2);
      else if (e.key === "-") camera.zoom = Math.max(orbit.minZoom, camera.zoom / 1.2);
      else return;
      e.preventDefault();
      camera.position.setFromSpherical(at).add(orbit.target);
      camera.updateProjectionMatrix();
      orbit.update();
      draw();
    };
    orbit.addEventListener("change", () => {
      views.forEach((b) => b.setAttribute("aria-pressed", "false"));
      draw();
    });
    new ResizeObserver(resize).observe(canvas);
  }

  bind();
  renderer.setSize(canvas.clientWidth, canvas.clientHeight, false);
  $("#reset").click();
  document.fonts.ready.then(() => { profile(); draw(); });   // the profile's figures and the labels in the page's typeface
  host.block = window.trecBlock = { scene, camera, orbit, site, setView, showBand, select, draw };   // for the console
}
