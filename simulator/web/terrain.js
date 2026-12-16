// One metre per cell. The atlas owns the world; this module only projects a frame.
import {
  BoxGeometry, BufferGeometry, CanvasTexture, Color, DirectionalLight, Float32BufferAttribute,
  Fog, GLTFLoader, Group, HemisphereLight, InstancedMesh, Mesh, MeshBasicMaterial,
  MeshLambertMaterial, Object3D, OrbitControls, PCFShadowMap, PerspectiveCamera, Raycaster,
  RingGeometry, Scene, Sprite, SpriteMaterial, SRGBColorSpace, Vector2, Vector3, WebGLRenderer,
} from "./vendor/three.js";
import {partsModel} from "./village3d.js";

const BIOMES = {
  meadow: {
    grass: ["#8fc559", "#a5d45e", "#79b850"], soil: "#b77a4e", rock: "#899498",
    leaf: ["#3d9651", "#77b535", "#278355", "#ecaa32"], water: "#28bcd0", trees: .054, relief: 10,
  },
  alpine: {
    grass: ["#66aa85", "#94bf77", "#60a487"], soil: "#9b7860", rock: "#768696",
    leaf: ["#21695b", "#346c63", "#3b947a"], water: "#49bfdf", trees: .058, relief: 21,
  },
  forest: {
    grass: ["#77aa44", "#8dbe59", "#498c55"], soil: "#905d41", rock: "#657b70",
    leaf: ["#146852", "#55a441", "#349574", "#247f48"], water: "#2cb0af", trees: .13, relief: 8,
  },
  desert: {
    grass: ["#f3be77", "#ffdb91", "#e89f60"], soil: "#cd7348", rock: "#b95b3d",
    leaf: ["#417d59", "#75a741", "#3c996f"], water: "#40c5b5", trees: .023, relief: 13,
  },
  islands: {
    grass: ["#7cc95a", "#9edc5e", "#5fc870"], soil: "#c29253", rock: "#69837d",
    leaf: ["#239e69", "#7dc846", "#20a876"], water: "#21d6ca", trees: .054, relief: 8,
  },
  tundra: {
    grass: ["#dceefa", "#f1faff", "#cde6f6"], soil: "#7d7781", rock: "#8c9eb8",
    leaf: ["#3a6973", "#4b827c", "#60819a"], water: "#7fccee", trees: .033, relief: 12,
  },
};
const SKY = "#b1e3fa", SNOW = "#effaff", SEA = -.44, RADIUS = 53;
const clamp = n => Math.max(0, Math.min(1, n));
const smooth = n => n * n * (3 - 2 * n);
const pick = (list, n) => list[Math.floor(n * list.length)];
const shade = (color, light) => new Color(color).multiplyScalar(light);
const inside = (x, z, cx, cz, w, d) => Math.abs(x - cx) <= w && Math.abs(z - cz) <= d;

// Coordinate-addressed randomness keeps mountains, paths and tree lines stable
// when an unrelated object is added or when the recording is scrubbed backwards.
function roll(seed, x, z, salt = 0) {
  let h = seed ^ Math.imul(x, 374761393) ^ Math.imul(z, 668265263) ^ Math.imul(salt, 1274126177);
  h = Math.imul(h ^ (h >>> 13), 1274126177);
  return ((h ^ (h >>> 16)) >>> 0) / 4294967296;
}

function noise(seed, x, z) {
  const i = Math.floor(x), j = Math.floor(z), u = smooth(x - i), v = smooth(z - j);
  const row = k => (1 - u) * roll(seed, i, k) + u * roll(seed, i + 1, k);
  return (1 - v) * row(j) + v * row(j + 1);
}

// One shared box geometry and one draw call per batch, including multicolour details.
function boxes() {
  const parts = [], objectIds = [], transform = new Object3D();
  function box(x, y, z, w, h, d, color, tilt = 0, turn = 0) {
    transform.position.set(x, y, z);
    transform.scale.set(w, h, d);
    transform.rotation.set(0, turn, tilt, "YXZ");
    transform.updateMatrix();
    parts.push([transform.matrix.clone(), new Color(color)]);
  }
  // Raycaster returns the instance index, even when scenery shares the batch.
  function tagged(id, add) {
    const first = parts.length;
    add(box);
    for (let i = first; i < parts.length; i++) objectIds[i] = id;
  }
  function mesh(shadow = true, unlit = false) {
    const material = unlit ? new MeshBasicMaterial() : new MeshLambertMaterial();
    const result = new InstancedMesh(new BoxGeometry(), material, parts.length);
    if (objectIds.length) result.userData.objectIds = objectIds;
    parts.forEach(([matrix, color], i) => {
      result.setMatrixAt(i, matrix);
      result.setColorAt(i, color);
    });
    result.castShadow = shadow;
    result.receiveShadow = !unlit;
    return result;
  }
  return {box, tagged, mesh};
}

function release(root) {
  if (!root) return;
  root.removeFromParent();
  const resources = new Set();
  root.traverse(node => {
    if (node.isInstancedMesh) node.dispose();
    if (node.geometry && !node.isSprite) resources.add(node.geometry);
    for (const material of [node.material].flat()) {
      if (!material) continue;
      resources.add(material);
      for (const value of Object.values(material)) if (value?.isTexture) resources.add(value);
    }
  });
  for (const resource of resources) resource.dispose();
}

// Emit only sky-facing surfaces and exposed terrace walls, not buried cubes.
function terraces(cells, palette) {
  const vertices = [], colors = [], indices = [];
  function quad(a, b, c, d, color, base = color) {
    const i = vertices.length / 3;
    vertices.push(...a, ...b, ...c, ...d);
    for (const v of [color, color, base, base]) colors.push(v.r, v.g, v.b);
    indices.push(i, i + 1, i + 2, i, i + 2, i + 3);
  }
  for (const {x, y, z, color} of cells.values()) {
    const a = x - .5, b = x + .5, c = z - .5, d = z + .5;
    quad([a,y,c], [a,y,d], [b,y,d], [b,y,c], color);
    for (const [dx, dz] of [[1,0], [0,1], [-1,0], [0,-1]]) {
      const bottom = cells.get(`${x + dx},${z + dz}`)?.y ?? -2;
      if (bottom >= y) continue;
      const x1 = x + (dx + dz) / 2, x2 = x + (dx - dz) / 2;
      const z1 = z + (dz - dx) / 2, z2 = z + (dz + dx) / 2;
      function wall(top, foot, paint) {
        quad([x1,top,z1], [x2,top,z2], [x2,foot,z2], [x1,foot,z1], paint, shade(paint, .72));
      }
      const lip = Math.max(bottom, y - .18);
      wall(y, lip, color);
      if (lip > bottom) wall(lip, bottom, new Color(y - bottom > 1.15 ? palette.rock : palette.soil));
    }
  }
  const geometry = new BufferGeometry();
  geometry.setAttribute("position", new Float32BufferAttribute(vertices, 3));
  geometry.setAttribute("color", new Float32BufferAttribute(colors, 3));
  geometry.setIndex(indices);
  geometry.computeVertexNormals();
  const mesh = new Mesh(geometry, new MeshLambertMaterial({vertexColors: true}));
  mesh.receiveShadow = mesh.castShadow = true;
  return mesh;
}

function tree(box, biome, x, y, z, n, snowy) {
  const palette = BIOMES[biome], leaf = pick(palette.leaf, n), bark = "#77472c";
  const h = 2.6 + (n * 17 % 1) * 2.6 + (biome === "forest" ? 1.2 : 0);
  if (biome === "desert") {
    box(x, y + h * .34, z, .5, h * .68, .5, leaf);
    for (const s of [-1, 1]) {
      const mid = y + h * (.27 + s * .08);
      box(x + s * .4, mid, z, .66, .34, .34, leaf);
      box(x + s * .65, mid + .3, z, .34, .92, .34, shade(leaf, 1.2));
    }
    box(x, y + h * .68 + .1, z, .22, .2, .22, "#f96949");
  } else if (biome === "islands") {
    for (let j = 0; j < 4; j++) box(x + j * .14, y + (j + .5) * h / 4, z, .38, h / 4, .38, bark);
    for (let j = 0; j < 6; j++) {
      const angle = j * Math.PI / 3 + n;
      for (let k = 1; k < 4; k++) {
        box(x + .42 + Math.cos(angle) * k * .55, y + h - (k === 3 ? .25 : 0),
          z - Math.sin(angle) * k * .55, .72, .28, .8 - .1 * k, shade(leaf, 1.5 - .18 * k), 0, angle);
      }
    }
  } else {
    box(x, y + h * .32, z, .42, h * .64, .42, bark);
    const pine = snowy || biome === "alpine" || n < .26 || (biome === "forest" && n < .68);
    if (pine) {
      for (let i = 0; i < 4; i++) {
        const size = (.55 - i * .135) * h, base = y + h * (.23 + i * .2);
        box(x, base + h * .105, z, size, h * .21, size, shade(leaf, .7 + i * .23));
        if (snowy) box(x, base + h * .21, z, size + .03, .16, size + .03, SNOW);
      }
    } else {
      const w = h * .62;
      box(x, y + h * .65, z, w, h * .41, w, leaf);
      box(x - w * .06, y + h * .91, z, w * .71, h * .23, w * .67, shade(leaf, 1.28));
      for (const s of [-1, 1]) {
        box(x + w * .48 * s, y + h * (.6 + s * .09), z - w * .23 * s,
          w * .51, w * .54, w * .59, shade(leaf, 1 + s * .19));
      }
    }
  }
}

// Buildings sit behind the usable plots. The south plot opens sideways so its
// roof and steps never cover the building grid or its two rows of lamp sockets.
function cottages(places, settlement, home) {
  if (!home) return settlement ? [
    [-10, -2, settlement.color, 3], [0, -10, "#277988", 4], [10, 1, "#dc7738", 2.6],
  ] : [];
  const roofs = ["#cb4b30", "#32658a", "#238781", "#e29533", "#ad4046"];
  return Object.entries(places).map(([id, {at: [x,z], size: [w,d]}], i) => {
    const back = z - d / 2 - 2.1;
    const side = inside(x, back, 0, 0, 7.9, 6.9);
    return [side ? x + w / 2 + 2.6 : x, side ? z : back, roofs[i % roofs.length],
      id === "inn" ? 3.85 : id === "postbox" ? 2.1 : 2.75, id];
  });
}

function cottage(box, x, z, roof, h, snowy) {
  const beam = "#70402e", plaster = "#ffebbb", trim = "#fff2ce", glass = "#ffcb63";
  const b = (dx, y, dz, w, height, d, paint) => box(x + dx, y, z + dz, w, height, d, paint);
  b(0, .2, 0, 4.2, .4, 3.5, "#85817a");
  b(0, h / 2 + .14, 0, 4, h - .28, 3.2, plaster);
  for (const s of [-1, 1]) {
    for (const t of [-1, 1]) b(1.94 * s, h / 2, 1.58 * t, .21, h, .21, beam);
    // Timber-framed, divided lights on the front and sides.
    b(1.24 * s, 1.35, 1.63, .94, 1.05, .12, beam);
    b(1.24 * s, 1.35, 1.71, .74, .85, .06, glass);
    b(1.24 * s, 1.35, 1.75, .08, .86, .06, beam);
    b(1.24 * s, 1.36, 1.76, .78, .08, .06, beam);
    b(1.24 * s, .81, 1.76, 1.04, .17, .36, "#ae6130");
    b(1.24 * s, .96, 1.84, .92, .16, .25, "#589632");
    b(1.12 * s, 1.09, 1.85, .18, .17, .18, "#ff6247");
    b(2.015 * s, 1.32, 0, .1, 1.09, 1.54, beam);
    for (const t of [-1, 1]) b(2.08 * s, 1.32, .35 * t, .05, .83, .57, glass);
  }
  b(0, .99, 1.65, 1.12, 1.98, .14, beam);
  b(0, .91, 1.75, .83, 1.82, .09, "#a46235");
  b(.27, .9, 1.83, .12, .12, .1, "#ffcb5d");
  b(0, h - .12, 0, 4.18, .23, 3.43, beam);
  // Stepped gable, overhanging eaves and alternating courses of glazed tiles.
  for (let j = 0; j < 5; j++) {
    const y = h + j * .36, dx = 2.08 - j * .46;
    b(0, y + .13, 0, dx * 2 - .25, .4, 3.18, plaster);
    for (const s of [-1, 1]) {
      b(dx * s, y, 0, .57, .39, 4.04, shade(roof, .77 + .07 * j));
      b(dx * s, y - .12, 2.02, .57, .18, .12, trim);
      if (snowy) b(dx * s, y + .23, 0, .57, .12, 4.04, SNOW);
    }
  }
  b(0, h + 1.79, 0, .62, .4, 4.2, snowy ? SNOW : shade(roof, 1.2));
  b(0, h + .59, 1.65, .68, .78, .11, beam);
  b(0, h + .59, 1.72, .45, .54, .06, glass);
  b(1.23, h + 1.1, -.95, .56, 2.24, .61, "#a35439");
  b(1.23, h + 2.22, -.95, .7, .26, .74, "#6b4940");
}

const well = {at: [-7, 8], size: [3, 3]};
const computer = {at: [7, 8], size: [3, 3]};

function townComputer(box) {
  const [x, z] = computer.at;
  for (const dx of [-1.1, 1.1]) box(x + dx, .5, z, .22, 1, 1.35, "#74482e");
  box(x, 1, z, 2.9, .21, 1.7, "#ad7243");
  box(x, 1.35, z, .5, .6, .5, "#445467");
  box(x, 1.99, z, 1.86, 1.21, .46, "#273b49");
  box(x, 2.03, z + .235, 1.61, .91, .04, "#63c5b9");
  for (let i = 0; i < 3; i++) box(x - .23, 2.3 - i * .21, z + .27, .85 - i * .14, .06, .05, "#ecfcda");
  box(x, 1.16, z + .52, 1.6, .13, .48, "#e5d5b8");
  for (const dx of [-1.25, 1.25]) box(x + dx, 2, z - .62, .14, 2.14, .14, "#74482e");
  for (let i = 0; i < 7; i++) box(x - 1.35 + i * .45, 3.08, z, .45, .22, 2.1, i % 2 ? "#fff5cb" : "#269e8b");
}

function wishingWell(box) {
  const [x, z] = well.at;
  const stone = ["#99897a", "#cabca3", "#b4a395"];
  for (let layer = 0; layer < 3; layer++) {
    for (let i = 0; i < 12; i++) {
      const a = (i + (layer % 2) * .5) * Math.PI / 6;
      const radius = layer === 2 ? 1.13 : 1.07;
      box(x + Math.sin(a) * radius, .2 + layer * .4, z + Math.cos(a) * radius,
        .62, .39, layer === 2 ? .54 : .42, stone[(i + layer) % 3], 0, a);
    }
  }
  box(x, .72, z, 1.72, .2, 1.72, "#38bac5");
  for (const side of [-1, 1]) {
    box(x + side * 1.14, 2, z, .22, 2.14, .24, "#804a2e");
    box(x + side * .93, 3.18, z, 2.23, .22, 2.7, "#227568", -side * .38);
  }
  box(x, 3.64, z, .26, .24, 2.8, "#ffcb64");
  box(x, 2.5, z, 3.1, .2, .21, "#aa7845");
  box(x, 2, z, .06, .98, .07, "#fff0b4");
  box(x, 1.43, z, .5, .42, .5, "#d4873c");
  box(x, 1.61, z, .55, .09, .55, "#66402f");
}

function windmill(box, x, y, z) {
  for (let i = 0; i < 5; i++) {
    const w = 3.9 - i * .38;
    box(x, y + i * 1.4 + .7, z, w, 1.4, w, i ? "#fff1cb" : "#988473");
    box(x, y + i * 1.4 + .15, z, w + .12, .24, w + .12, "#824f35");
  }
  for (let i = 0; i < 3; i++) {
    box(x, y + 7.25 + i * .5, z, 3.35 - i, .5, 3.35 - i, "#b94326");
  }
  const sails = boxes();
  for (const s of [-1,1]) {
    sails.box(1.88 * s, 0, 0, 3.76, .15, .18, "#6e4431");
    sails.box(2.46 * s, .4 * s, 0, 2.5, .69, .12, "#fff7da");
    sails.box(0, 1.88 * s, 0, .15, 3.76, .18, "#6e4431");
    sails.box(-.4 * s, 2.46 * s, 0, .69, 2.5, .12, "#fff7da");
  }
  sails.box(0, 0, .14, .6, .6, .4, "#b34d28");
  const rotor = sails.mesh(false);
  rotor.position.set(x, y + 5.96, z + 1.82);
  rotor.rotation.z = .63;
  return rotor;
}

function field(box, x, z, seed) {
  box(x, .06, z, 4.8, .12, 3.8, "#925331");
  for (const s of [-1,1]) {
    for (const i of [-1,0,1]) box(x + s * 2.42, .44, z + i * 1.9, .17, .88, .17, "#95532e");
    box(x + s * 2.42, .59, z, .14, .16, 3.94, "#ca8242");
  }
  for (let i = -4; i <= 4; i++) {
    for (let j = -3; j <= 3; j++) {
      const n = roll(seed, i, j), h = .42 + .55 * n;
      box(x + i * .51, h / 2 + .12, z + j * .52, .38, h, .42, n < .5 ? "#efac2b" : "#ffdb4b");
    }
  }
}

function bridge(box, mid) {
  for (let i = -8; i <= 8; i++) {
    const z = mid + i * .46, y = .08 + (8 - Math.abs(i)) * .055;
    box(0, y, z, 2.65, .19, .45, i % 2 ? "#c67c40" : "#d58e49");
    for (const s of [-1,1]) {
      if (i % 4 === 0) {
        box(1.22 * s, y, z, .24, 2.02, .24, "#6f4028");
        box(1.22 * s, y + 1, z, .31, .13, .31, "#e6aa64");
      }
      box(1.22 * s, y + .78, z, .16, .16, .47, "#a4592b");
    }
  }
}

function skyline(scene, seed, biome, palette) {
  const peaks = boxes(), sky = boxes();
  for (let i = 0; i < 50; i++) {
    const a = i * Math.PI * 2 / 50, n = roll(seed, i, 63);
    const r = 65 + n * 11, h = (biome === "alpine" ? 29 : 18) * (.51 + n * .67);
    for (let j = 0; j < 6; j++) {
      const w = (6 - j) * 3;
      const snow = j >= 4 && (biome === "alpine" || biome === "tundra" || (biome === "meadow" && n > .5));
      peaks.box(r * Math.cos(a), -2 + h * (j + .5) / 6, r * Math.sin(a),
        w, h / 6, w, snow ? SNOW : shade(palette.rock, .75 + j * .12));
    }
    if (i % 3) continue;
    // Beyond the overview camera even at portrait zoom: a nearby cloud
    // otherwise becomes an opaque white wall between the viewer and the dock.
    const x = 82 * Math.cos(a), y = 20 + 2 * n, z = 82 * Math.sin(a);
    sky.box(x, y, z, 7 + n * 6, 1.15, 4, "#edf8ff");
    sky.box(x + 1, y + 1, z, 4 + n * 3, 1.6, 3.6, "#ffffff");
    sky.box(x - 1, y + 1.7, z, 3.6, 1.5, 3, "#ffffff");
  }
  const clouds = sky.mesh(false);
  scene.add(peaks.mesh(false), clouds);
  return clouds;
}

// Saved project coordinates are construction lots, not moorings. Test the
// entire hull against the final terrain (including the bridge and its banks).
export function ferryBerth(cells, river, [width, , depth]) {
  const dx = Math.floor((width + 1) / 2), dz = Math.floor((depth + 1) / 2);
  for (let offset = 5; offset < 22; offset++) {
    for (const x of [-offset, offset]) {
      const mid = Math.round(river(x));
      for (const z of [mid, mid + 1, mid - 1]) {
        let clear = true;
        for (let i = x - dx; i <= x + dx && clear; i++) {
          for (let j = z - dz; j <= z + dz; j++) {
            const cell = cells.get(`${i},${j}`);
            if (!cell?.water || cell.reserved) { clear = false; break; }
          }
        }
        if (clear) return {x, y: cells.get(`${x},${z}`).y - .08, z};
      }
    }
  }
  return null;
}

// The river curves around the village. Distances to reserved lots blend back into
// the noise field instead of flattening the entire valley to the same height.
export function landscape(region, places, regionId) {
  const home = regionId === "home";
  const {biome, seed, settlement} = region, palette = BIOMES[biome];
  const scene = new Group(), cells = new Map(), props = boxes(), details = boxes();
  const houses = cottages(places, settlement, home), plots = Object.values(places);
  const cold = biome === "tundra", dry = biome === "desert", islands = biome === "islands";
  const phase = roll(seed, 8, 9) * Math.PI * 2;
  const river = x => {
    const bend = Math.sin(x * .25 + phase) * 1.1;
    // Leave room to walk in front of the pantry before the first bridge post.
    return home ? Math.max(15 - Math.abs(x) * .42, 13.8 + bend) : 11.4 + bend;
  };
  let mill = null;
  if (home) {
    props.tagged("feature:well", wishingWell);
    props.tagged("feature:computer", townComputer);
    props.tagged("feature:mill", box => { mill = windmill(box, -12, 1.5, -15); });
    mill.userData.objectId = "feature:mill";
    scene.add(mill);
  }
  const clouds = skyline(scene, seed, biome, palette);
  const ridge = (x, z) => .65 * noise(seed, x / 10, z / 10) + .35 * noise(seed, x / 4, z / 4);
  const crops = home && !cold && !dry;
  if (crops) field(props.box, -3.7, -10, seed);
  if (settlement) props.tagged("feature:bridge", box => bridge(box, river(0)));
  for (const [x, z, roof, h, id] of houses) {
    props.tagged(home ? `place:${id}` : `town:${regionId}`,
      box => cottage(box, x, z, roof, h, cold || biome === "alpine"));
  }
  if (settlement) {
    props.box(-6.7, 1.86, -4.8, .12, 3.72, .12, "#85552e");
    props.box(-6.08, 3.18, -4.8, 1.22, .86, .09, settlement.color);
    props.box(-5.52, 3.18, -4.8, .16, .86, .1, "#ffda73");
  }

  for (let z = -RADIUS; z <= RADIUS; z++) {
    for (let x = -RADIUS; x <= RADIUS; x++) {
      const n = ridge(x, z), jitter = roll(seed, x, z);
      const bank = Math.min(river(x) - z, x + (home ? 17 : 14) + Math.sin(z * .3 + phase));
      const channel = Math.abs(bank) - (islands ? 3.1 : 2.15);
      const dx = Math.max(0, Math.abs(x) - (home ? 12 : 7));
      const dz = Math.max(0, z - (home ? 9 : 6), -z - (home ? 11 : 6));
      const distance = Math.min(Math.hypot(dx, dz), Math.max(0, channel));
      const platform = inside(x,z,0,0,5,4);
      const lot = houses.some(([a,b]) => inside(x,z,a,b,3,2.6));
      const plot = plots.some(({at:[a,b],size:[w,d]}) => inside(x,z,a,b,w / 2 + .5,d / 2 + .5));
      const arrival = home
        ? plots.some(({at:[a,b],size:[w,d]}) => inside(x,z,a,b + d / 2 + .87,w / 2 + .5,.74))
        : inside(x,z,0,5.55,4,1);
      const farm = crops && inside(x,z,-3.7,-10,2.85,2.35);
      const tower = home && inside(x,z,-12,-15,2.5,2.5);
      const crossing = settlement && Math.abs(x) <= 1 && Math.abs(z - river(0)) < 4.3;
      const courtyard = home && (inside(x, z, ...well.at, 2, 2.5) || inside(x, z, ...computer.at, 2, 2.5));
      const reserved = platform || lot || plot || farm || tower || crossing || arrival || courtyard;
      const path = settlement && !platform && (
        (Math.abs(Math.abs(x) - 6) < 1.05 && Math.abs(z) <= 5) ||
        (Math.abs(z) === 5 && Math.abs(x) <= 6) ||
        (Math.abs(x) < 1.4 && z > 5 && z < river(0) + 8) ||
        houses.some(([a,b]) => Math.abs(x - a) < 1 && z > b && z < b + 5) ||
        plots.some(({at:[a,b]}) => Math.abs(z - b) < 1 && Math.abs(x) > 5 && Math.abs(x) <= Math.abs(a) && x * a > 0));
      const amount = (n - (islands ? .55 : .21)) * palette.relief;
      let y = Math.round(smooth(clamp(distance / 15)) * amount * 2) / 2;
      if (channel < 0 || n < .21 && distance > 5) y = -1;
      if (reserved || path) y = crossing && channel < 0 ? -1 : 0;
      if (tower) y = 1.5;
      const water = y < SEA, shore = channel < 1 || (islands && y === 0 && distance > 1);
      const snowy = cold || (!dry && y >= (biome === "alpine" ? 5 : 7));
      const tone = noise(seed + 1, x / 5, z / 5) * .8 + .2 * jitter;
      let paint = pick(palette.grass, tone);
      if (water) {
        y = SEA;
        paint = new Color(palette.water).lerp(new Color("#176aa7"), clamp(-channel * .26 + .32 * tone));
      } else if (path || plot) paint = cold ? "#bacadc" : "#ebc27c";
      else if (snowy) paint = SNOW;
      else if (shore && !reserved) paint = "#f7da92";
      else if (platform) paint = palette.grass[0];
      else if (y > 3 && n > .56 && !dry) paint = palette.rock;
      const color = shade(paint, water ? .97 + .06 * jitter : .9 + .2 * jitter);
      cells.set(`${x},${z}`, {x, z, y, color, water, snowy, shore, reserved, path});
    }
  }
  // Keep the near deposits prominent, then find free outcrops for newly seeded ores.
  const seams = [];
  const prefer = home ? [[-5,8], [10,9], [-4,-6], [-8,5]] : [[-4,7], [7,6], [6,-6], [-7,-6]];
  function reserve(cell) {
    if (!cell || cell.water || cell.path || cell.reserved || cell.shore || cell.taken) return;
    seams.push(cell);
    for (let i = -2; i <= 2; i++) for (let j = -2; j <= 2; j++) {
      const nearby = cells.get(`${cell.x + i},${cell.z + j}`);
      if (nearby) nearby.taken = true;
    }
  }
  const count = Object.keys(region.deposits).length;
  for (const [x,z] of prefer) if (seams.length < count) reserve(cells.get(`${x},${z}`));
  for (let r = 7; r < RADIUS && seams.length < count; r++) {
    for (let i = 0; i < 32 && seams.length < count; i++) {
      const a = phase + i * Math.PI / 16;
      reserve(cells.get(`${Math.round(Math.cos(a) * r)},${Math.round(Math.sin(a) * r)}`));
    }
  }

  for (const {x, z, y, water, snowy, shore, reserved, path, taken} of cells.values()) {
    const n = roll(seed, x, z, 1), t = roll(seed, x, z, 2);
    if (water) {
      if (n < .14) details.box(x, y + .018, z + t * .45, .35 + t, .026, .088, "#b4faf8");
      continue;
    }
    if (reserved || taken) continue;
    if (path) {
      if (n < .5) details.box(x + t - .5, .01, z, .32, .025, .22, "#f8db99");
      continue;
    }
    const radius = Math.hypot(x, z);
    const near = radius < 27;
    const open = (Math.abs(x) < 7 && Math.abs(z) < 17) || (z >= 4 && z < 18 && x > -12 && x < 15)
      || plots.some(({at:[a,b],size:[w,d]}) => inside(x,z,a,b,w / 2 + 2,d / 2 + 2.8));
    if (!open && (!shore || islands) && n < palette.trees * (near ? 1.3 : .6)) {
      tree(props.box, biome, x, y, z, t, snowy);
    } else if (near && n < .23 && (!open || n < .08)) {
      const rock = dry || snowy || shore || t < .34;
      const size = .34 + .47 * t;
      details.box(x, y + size * .31, z, size, size * .62, size * .83, rock ? palette.rock : palette.leaf[1]);
      details.box(x + size / 2, y + size * .22, z + .15, .38, size * .44, .41, rock ? "#b0aea1" : palette.leaf[0]);
    } else if (near && !snowy && n > .73) {
      const stem = dry || shore ? "#d3a051" : "#59972e";
      const flower = pick(["#fffcda", "#ffde43", "#ff7550", "#cb8ee5"], t);
      for (let i = 0; i < 3; i++) {
        const h = .14 + t * .22 + i * .048;
        details.box(x + i * .16, y + h / 2, z + i % 2 * .2, .095, h, .095, stem, (i - 1) * .18);
        if (n > .88) details.box(x + i * .16, y + h, z + i % 2 * .2, .16, .13, .16, flower);
      }
    }
  }
  for (const x of [-1,1]) for (const z of [-1,1]) {
    details.box(4.24 * x, .015, 3.46 * z, .52, .03, .08, "#fff0a8");
    details.box(4.46 * x, .015, 3.2 * z, .08, .03, .47, "#fff0a8");
  }
  const sea = boxes();
  sea.box(0, -2.5, 0, 240, 1, 240, palette.water);
  scene.add(terraces(cells, palette), sea.mesh(false), props.mesh(), details.mesh(false));
  return {scene, mill, clouds, seams, houses, berth: ferryBerth(cells, river, [3.2, 0, 1.2])};
}

function constructions(region, materials, seams) {
  const batch = boxes(), {box} = batch;
  for (const [cell, stack] of Object.entries(region.blocks)) {
    const [x,z] = cell.split(",").map(Number);
    batch.tagged(`block:${cell}`, box => {
      stack.forEach((color, i) => box(x, i + .5, z, .992, 1, .992, color));
    });
  }
  Object.entries(region.deposits).forEach(([id, {stock, capacity}], i) => {
    if (!seams[i]) return;
    const {x, y, z} = seams[i], {colors} = materials[id];
    const fraction = clamp(stock / capacity);
    if (id === "pine") {
      // Visible log ends make the remaining wood easy to count.
      box(x, y + .12, z, 1.5, .24, .94, "#74462b");
      for (let j = 0; j < Math.ceil(fraction * 6); j++) {
        const a = x + (j % 3 - 1) * .45, h = y + .46 + Math.floor(j / 3) * .41;
        box(a, h, z, .4, .4, 1.6, colors[0]);
        box(a, h, z + .81, .32, .32, .05, colors[1]);
      }
      return;
    }
    box(x, y + .12, z, 1.66, .24, 1.37, "#707077");
    box(x - .59, y + .26, z + .41, .78, .38, .7, "#959a95");
    for (let j = 0; j < Math.ceil(fraction * 7); j++) {
      const angle = j * 2.4, r = j ? .59 : 0, w = j ? .36 : .6;
      const h = (.54 + fraction) * (j ? .55 + .4 * (j % 3) / 2 : 1.32);
      const a = x + Math.cos(angle) * r, b = z - Math.sin(angle) * r;
      const color = colors[j % colors.length];
      box(a, y + h / 2, b, w, h, w, color, j ? -.28 : 0, angle);
      if (!j) box(a, y + h + .12, b, .38, .24, .38, shade(color, 1.55));
    }
  });
  return batch.mesh();
}

function nameplate(text, color) {
  const canvas = document.createElement("canvas"), ctx = canvas.getContext("2d");
  const font = "bold 34px system-ui, sans-serif";
  ctx.font = font;
  canvas.width = Math.ceil(ctx.measureText(text).width) + 90;
  canvas.height = 88;
  const w = canvas.width;
  ctx.beginPath();
  ctx.roundRect(2, 2, w - 4, 68, 32);
  ctx.fillStyle = "#122931ec";
  ctx.fill();
  ctx.lineWidth = 3;
  ctx.strokeStyle = "#ffffffe3";
  ctx.stroke();
  ctx.beginPath();
  ctx.moveTo(w / 2 - 12, 69);
  ctx.lineTo(w / 2, 85);
  ctx.lineTo(w / 2 + 12, 69);
  ctx.fillStyle = "#ffffffdf";
  ctx.fill();
  ctx.beginPath();
  ctx.arc(34, 36, 13, 0, 2 * Math.PI);
  ctx.fillStyle = color;
  ctx.fill();
  ctx.stroke();
  ctx.fillStyle = "#fff";
  ctx.font = font;
  ctx.textBaseline = "middle";
  ctx.fillText(text, 59, 35);
  const map = new CanvasTexture(canvas);
  map.colorSpace = SRGBColorSpace;
  const tag = new Sprite(new SpriteMaterial({map, depthTest: false, depthWrite: false, fog: false, sizeAttenuation: false}));
  tag.center.y = 0;
  tag.renderOrder = 3;
  return tag;
}

function traveler(id, agent) {
  const batch = boxes(), {box} = batch, coat = agent.color || "#c4394c";
  const skin = {okafor: "#99593a", tasha: "#ac674a", mei: "#efb486"}[id] || "#ffc697";
  const boots = "#47313a", hair = id === "juniper" ? "#93452a" : "#392936";
  for (const s of [-1,1]) {
    box(s * .18, .23, 0, .29, .46, .35, "#304358");
    box(s * .18, .11, .045, .31, .22, .46, boots);
    box(s * .45, .76, 0, .22, .51, .37, coat);
    box(s * .45, .49, .03, .2, .18, .32, skin);
    box(s * .18, 1.39, .343, .092, .14, .06, "#201e2d");
  }
  box(0, .73, 0, .72, .68, .5, coat);
  box(0, .94, -.32, .62, .66, .26, "#a65a27");
  box(0, 1.07, 0, .76, .13, .57, "#ffe99d");
  box(.2, .92, .27, .15, .36, .08, "#ffe99d");
  box(0, 1.43, 0, .74, .62, .66, skin);
  box(0, 1.54, -.1, .8, .49, .58, hair);
  box(0, 1.69, .28, .78, .16, .18, hair);
  box(0, 1.83, .05, .98, .16, .94, shade(coat, 1.35));
  box(0, 2, 0, .73, .21, .72, coat);
  box(0, 2.17, 0, .21, .16, .21, "#ffdf87");
  const model = new Group(), body = batch.mesh(false), hands = new Group();
  const tag = nameplate(agent.name, coat);
  // Agents move between shadow-map refreshes. Their soft contact patch moves with them.
  const patch = new Mesh(new RingGeometry(0, .63, 18),
    new MeshBasicMaterial({color: "#39283b", transparent: true, opacity: .28, depthWrite: false}));
  patch.rotation.x = -Math.PI / 2;
  patch.position.y = .035;
  patch.scale.y = .72;
  const ring = new Mesh(new RingGeometry(.64, .78, 32), new MeshBasicMaterial({color: "#ffed79"}));
  ring.rotation.x = -Math.PI / 2;
  ring.position.y = .045;
  tag.position.y = 2.48;
  hands.position.set(0, .65, .66);
  model.add(body, hands, patch, tag, ring);
  model.rotation.y = .35;
  model.userData.id = id;
  return {model, hands, tag, ring, target: new Vector3(), route: []};
}

function positions(frame, regionId, seams) {
  const groups = new Map(), result = new Map();
  const region = frame.atlas.regions[regionId];
  for (const id of frame.order ?? Object.keys(frame.agents)) {
    const person = frame.atlas.people[id];
    if (person.region !== regionId) continue;
    const note = person.known[regionId];
    // Take the footpath nearest the seam during fieldwork. Walk to the
    // building pad after gathering and return to the trailhead to depart.
    let place = regionId === "home" ? frame.places[frame.agents[id].location] : null;
    if (person.visiting === "place:library") place = frame.places.library;
    if (person.visiting === "feature:well") place = well;
    if (person.visiting === "feature:computer") place = computer;
    const pickup = frame.atlas.landmarks?.["place:pantry"];
    if (regionId === "home" && pickup?.agent === id && pickup.turn === frame.turn) place = frame.places.pantry;
    if (!person.completed.includes(regionId) && note?.seams) {
      if (note.finished) place = "work";
      else place = seams[Math.max(0, Object.keys(region.deposits).indexOf(note.selected))];
    }
    if (!groups.has(place)) groups.set(place, []);
    groups.get(place).push(id);
  }
  for (const [place, ids] of groups) {
    if (place === "work" || place?.x != null) {
      const x = place === "work" ? 0 : place.x;
      const z = place === "work" ? -5 : place.z;
      const side = Math.abs(x) > Math.abs(z);
      ids.forEach((id, i) => {
        const shift = (i - (ids.length - 1) / 2) * 1.35;
        const fit = v => Math.max(-4, Math.min(4, v + shift));
        result.set(id, new Vector3(side ? Math.sign(x) * 6 : fit(x), 0, side ? fit(z) : Math.sign(z) * 5));
      });
      continue;
    }
    const [x,z] = place?.at ?? [0, 5.55];
    const front = place ? z + place.size[1] / 2 + .87 : z;
    ids.forEach((id, i) => {
      const offset = (i - (ids.length - 1) / 2) * 1.35;
      result.set(id, new Vector3(x + offset, 0, front));
    });
  }
  return result;
}

// Walk around the lamp sockets, block stacks and houses, even on fast replay.
function route(start, end, houses) {
  const first = new Vector3(Math.round(start.x), 0, Math.round(start.z));
  const home = houses.some(h => h[4] === "library");
  const queue = [first], previous = new Map([[`${first.x},${first.z}`, null]]);
  for (const cell of queue) {
    if (cell.distanceTo(end) < .78) {
      const path = [end];
      for (let p = cell; p !== first; p = previous.get(`${p.x},${p.z}`)) path.push(p);
      return path.reverse();
    }
    for (const [dx,dz] of [[1,0], [-1,0], [0,-1], [0,1]]) {
      const x = cell.x + dx, z = cell.z + dz, key = `${x},${z}`;
      if (previous.has(key) || Math.abs(x) > 14 || Math.abs(z) > 11) continue;
      if (inside(x,z,0,0,5,4) || houses.some(([a,b]) => inside(x,z,a,b,2.5,2)) ||
          (home && (inside(x,z,...well.at,1.4,1.4) || inside(x,z,...computer.at,1.4,1.2)))) continue;
      previous.set(key, cell);
      queue.push(new Vector3(x, 0, z));
    }
  }
  return [];
}

function craftedObjects(scene, dirty) {
  const objects = new Map(), loader = new GLTFLoader();
  function update(frame, regionId, agents, land, animate) {
    const seen = new Set();
    for (const obj of Object.values(frame.objects)) {
      if (obj.removed) continue;
      const carrier = agents.get(obj.carriedBy), place = frame.places[obj.place];
      if (obj.carriedBy ? !carrier : (obj.region ?? "home") !== regionId || (!place && !obj.region)) continue;
      seen.add(obj.id);
      const key = `${obj.revision}:${obj.mesh}:${obj.meshStatus}`;
      let model = objects.get(obj.id);
      if (model?.userData.key !== key) {
        const building = model?.userData.building ?? (!model && animate && obj.created === frame.turn);
        release(model);
        model = new Group();
        model.userData.building = building;
        model.userData.key = key;
        model.userData.objectId = `object:${obj.id}`;
        objects.set(obj.id, model);
        const preview = partsModel(obj.design);
        model.add(preview);
        if (obj.meshStatus === "ready") {
          loader.load(`/meshes/${obj.mesh}.glb`, gltf => {
            if (objects.get(obj.id) !== model) return release(gltf.scene);
            release(preview);
            gltf.scene.traverse(node => {
              if (node.isMesh) node.castShadow = node.receiveShadow = true;
            });
            model.add(gltf.scene);
            dirty();
          }, undefined, () => { /* Keep the local design if the compiled mesh isn't available. */ });
        }
        dirty();
      }
      const parent = carrier?.hands ?? scene;
      const [dx,dz] = place?.at ?? [0,0];
      const berth = !carrier && obj.function === "ferry" ? land.berth : null;
      const x = carrier ? 0 : berth?.x ?? dx + obj.x, z = carrier ? 0 : berth?.z ?? dz + obj.z;
      const turn = carrier || berth ? 0 : (obj.rotation ?? 0) * Math.PI / 180;
      if (model.parent !== parent || model.position.x !== x || model.position.z !== z || model.rotation.y !== turn ||
          model.userData.berth !== berth) {
        parent.add(model);
        model.scale.setScalar(carrier ? .75 / Math.max(...obj.size, .75) : 1);
        model.userData.berth = berth;
        model.position.set(x, berth?.y ?? 0, z);
        if (model.userData.building) model.scale.y = .02;
        model.rotation.y = turn;
        dirty();
      }
    }
    for (const [id, model] of objects) {
      if (seen.has(id)) continue;
      release(model);
      objects.delete(id);
      dirty();
    }
  }
  function tick(now, dt, moving) {
    for (const model of objects.values()) {
      const {berth, building} = model.userData;
      if (berth) model.position.y = berth.y + (moving ? .035 * Math.sin(now * .002) : 0);
      if (building) {
        model.scale.y = moving ? Math.min(1, model.scale.y + dt * .65) : 1;
        model.userData.building = model.scale.y < 1;
        dirty();
      }
    }
  }
  return {update, tick, models: objects, dispose() {
    for (const model of objects.values()) release(model);
    objects.clear();
  }};
}

function precipitation(seed, snow) {
  const batch = boxes();
  for (let i = 0; i < 850; i++) {
    const x = roll(seed, i, 0) * 42 - 21, z = roll(seed, i, 1) * 42 - 21;
    const y = roll(seed, i, 2) * 15, w = snow ? .082 : .027;
    for (const level of [y, y + 15]) batch.box(x, level, z, w, snow ? w : .43, w, snow ? "#ffffff" : "#abd9ed", .12);
  }
  return batch.mesh(false, true);
}

export function createTerrain(host, {onSelect, onCell, onHoverObject, onSelectObject}) {
  const renderer = new WebGLRenderer({antialias: true});
  const canvas = renderer.domElement, scene = new Scene();
  canvas.style.cssText = "display:block;width:100%;height:100%;cursor:grab";
  canvas.setAttribute("aria-label", "3D landscape. Drag to orbit, right-drag to pan, scroll or pinch to zoom. Select an explorer to follow.");
  host.append(canvas);
  renderer.shadowMap.enabled = true;
  renderer.shadowMap.type = PCFShadowMap;
  renderer.shadowMap.autoUpdate = false;
  scene.background = new Color(SKY);
  scene.fog = new Fog(SKY, 42, 106);
  const sun = new DirectionalLight("#fff2d5", 2.35);
  sun.position.set(-24, 39, 17);
  sun.castShadow = true;
  sun.shadow.mapSize.setScalar(host.clientWidth < 600 ? 1024 : 2048);
  sun.shadow.normalBias = .027;
  sun.shadow.bias = -.00024;
  Object.assign(sun.shadow.camera, {left: -32, right: 32, top: 32, bottom: -32, near: 1, far: 100});
  sun.shadow.camera.updateProjectionMatrix();
  const sky = new HemisphereLight("#fffcff", "#e3d8ed", 1.65);
  scene.add(sun, sky);
  const camera = new PerspectiveCamera(42, 1, .15, 230);
  const controls = new OrbitControls(camera, canvas);
  const reduced = matchMedia("(prefers-reduced-motion: reduce)");
  controls.enableDamping = !reduced.matches;
  controls.dampingFactor = .12;
  controls.minPolarAngle = .15;
  controls.maxPolarAngle = 1.16;
  controls.minDistance = 7;
  controls.maxDistance = 67;
  controls.maxTargetRadius = 31;
  controls.screenSpacePanning = false;

  let dirty = true, visible = true, height = 1, defaultView = true;
  let land, landKey, regionId, builds, buildKey, weather, drops, focus;
  let down, hoverPoint, hovered, hoverPending;
  const agents = new Map();
  function changed() {
    dirty = renderer.shadowMap.needsUpdate = true;
  }
  // The 63 top faces double as picking targets. Selecting a cell previews
  // the intended coordinate; only an accepted server event changes the wall.
  const tiles = new InstancedMesh(new BoxGeometry(.93, .045, .93),
    new MeshBasicMaterial({transparent: true, opacity: .52}), 63);
  tiles.visible = false;
  scene.add(tiles);
  let stacks, selection;
  function selectCell(cell) {
    if (cell) clearHover();
    selection = cell;
    tiles.visible = !!cell;
    dirty = true;
    if (!cell || !stacks) return;
    const transform = new Object3D();
    for (let i = 0; i < 63; i++) {
      const x = i % 9 - 4, z = Math.floor(i / 9) - 3;
      transform.position.set(x, (stacks[`${x},${z}`]?.length ?? 0) + .035, z);
      transform.updateMatrix();
      tiles.setMatrixAt(i, transform.matrix);
      tiles.setColorAt(i, new Color(x === cell.x && z === cell.z ? "#ffbc26" : "#d0fff7"));
    }
    tiles.instanceMatrix.needsUpdate = tiles.instanceColor.needsUpdate = true;
    tiles.computeBoundingSphere();
  }
  const objects = craftedObjects(scene, changed);
  let frameWharf = false;
  function overview() {
    // Leave room above the chronicle for the wharf and around the western
    // postbox for a full name tag, even with the inspector open.
    const distance = Math.max(39, Math.min(62, (frameWharf ? 43 : 39) / camera.aspect));
    if (frameWharf) controls.target.set(-.8, 1.15, 3.5);
    else controls.target.set(0, 1.42, 0);
    camera.position.setFromSphericalCoords(distance, 1.08, .35).add(controls.target);
    controls.update();
    defaultView = true;
  }
  function resize() {
    if (!host.clientWidth || !host.clientHeight) return;
    clearHover();
    height = host.clientHeight;
    renderer.setPixelRatio(Math.min(devicePixelRatio, 1.8));
    renderer.setSize(host.clientWidth, height, false);
    camera.aspect = host.clientWidth / height;
    // Keep the postbox, trailhead and wharf in view on narrow portrait screens.
    camera.fov = Math.max(42, Math.min(68, 2 * Math.atan(.26 / camera.aspect) * 180 / Math.PI));
    camera.updateProjectionMatrix();
    if (defaultView) overview();
    dirty = true;
  }
  const observer = new ResizeObserver(resize);
  observer.observe(host);
  resize();
  const visibility = new IntersectionObserver(entries => {
    visible = entries[0].isIntersecting;
    if (!visible) clearHover();
    dirty = true;
  });
  visibility.observe(host);
  controls.addEventListener("start", () => { defaultView = false; });
  controls.addEventListener("change", () => {
    clearHover();
    dirty = true;
  });

  let lastTurn, strolling = false, moving = false;
  function update(frame, nextRegion, focusAgentId, live) {
    const {atlas} = frame, region = atlas.regions[nextRegion];
    const home = nextRegion === "home", places = home ? frame.places : {};
    const wharf = home && Object.values(frame.objects).some(o =>
      o.region === "home" && o.function === "ferry" && !o.removed && !o.carriedBy);
    const reframe = defaultView && frameWharf !== wharf && regionId === nextRegion;
    frameWharf = wharf;
    if (reframe) overview();
    const advance = lastTurn != null && frame.turn > lastTurn;
    lastTurn = frame.turn;
    moving = !reduced.matches && !frame.paused;
    // Off-duty walks are local scenery only. Never invent a region change,
    // visit, delivery or credit. Replays show just the recorded movements.
    const idle = moving && live && home && frame.settled && Number.isFinite(frame.watchIn);
    const idleChanged = Boolean(idle) !== strolling;
    strolling = Boolean(idle);
    const deposits = Object.keys(region.deposits);
    const key = JSON.stringify([nextRegion, region.seed, region.biome, region.settlement, places, deposits]);
    if (landKey !== key) {
      cancel();
      release(land?.scene);
      land = landscape(region, places, nextRegion);
      scene.add(land.scene);
      landKey = key;
      buildKey = null;
      if (nextRegion !== regionId) {
        objects.dispose();
        for (const entry of agents.values()) release(entry.model);
        agents.clear();
        regionId = nextRegion;
        weather = null;
        overview();
      }
    }
    const constructionKey = JSON.stringify([region.blocks, region.deposits, deposits.map(id => atlas.materials[id].colors)]);
    if (buildKey !== constructionKey) {
      stacks = region.blocks;
      selectCell(selection);
      release(builds);
      builds = constructions(region, atlas.materials, land.seams);
      scene.add(builds);
      buildKey = constructionKey;
      changed();
    }
    if (weather !== atlas.weather) {
      weather = atlas.weather;
      release(drops);
      const rain = weather === "Rain", snow = weather === "Snow", aurora = weather === "Aurora";
      drops = rain || snow ? precipitation(region.seed, snow) : null;
      if (drops) scene.add(drops);
      sun.intensity = rain ? 1.12 : aurora ? 1.32 : 2.35;
      sky.color.set(aurora ? "#86f7ed" : rain ? "#cad9ff" : "#fffcff");
      scene.background.set(aurora ? "#68c7cf" : rain ? "#a3bbcd" : snow ? "#d9ebf9" : SKY);
      scene.fog.color.copy(scene.background);
    }
    const spots = positions(frame, regionId, land.seams);
    for (const [id, target] of spots) {
      let entry = agents.get(id);
      if (!entry) {
        entry = traveler(id, frame.agents[id]);
        if (moving && advance) entry.model.position.set(-6, 0, 5);
        else entry.model.position.copy(target);
        scene.add(entry.model);
        agents.set(id, entry);
      }
      if (idleChanged || !target.equals(entry.target) || !moving) {
        entry.route = moving ? route(entry.model.position, target, land.houses) : [];
        if (!entry.route.length) entry.model.position.copy(target);
        entry.target.copy(target);
      }
      if (strolling && (idleChanged || !entry.walkAt)) {
        const index = frame.order.indexOf(id);
        entry.walkAt = performance.now() + 500 + index * 2400;
        entry.corner = Math.floor(index * promenade.length / frame.order.length);
        entry.stop = null;
      }
      entry.ring.visible = id === focusAgentId;
    }
    for (const [id, entry] of agents) {
      if (spots.has(id)) continue;
      // First detach any carried model: the new frame may have placed it.
      entry.hands.clear();
      release(entry.model);
      agents.delete(id);
    }
    objects.update(frame, regionId, agents, land, moving && advance);
    const followed = agents.get(focusAgentId);
    if (focus && !followed) overview();
    focus = followed;
    if (focus) defaultView = false;
    dirty = true;
  }

  const ray = new Raycaster(), pointer = new Vector2();
  function targetAt({clientX, clientY}) {
    if (!land) return {};
    const rect = canvas.getBoundingClientRect();
    pointer.set((clientX - rect.left) * 2 / rect.width - 1, 1 - (clientY - rect.top) * 2 / rect.height);
    ray.setFromCamera(pointer, camera);
    if (tiles.visible && onCell) {
      return {cell: ray.intersectObject(tiles)[0]?.instanceId};
    }
    const targets = [...agents.values()].map(entry => entry.model);
    let node = ray.intersectObjects(targets).find(hit => hit.object.visible)?.object;
    while (node && !node.userData.id) node = node.parent;
    if (node) return {agent: node.userData.id};
    if (!onHoverObject && !onSelectObject) return {};

    // Only the front surface counts. Terrain and scenery occlude objects;
    // weather and editor overlays don't. A crafted model can swap its entire
    // preview subtree for a GLB, so look up its stable parent.
    const hit = ray.intersectObjects([land.scene, builds, ...objects.models.values()])[0];
    if (!hit) return {};
    node = hit.object;
    const id = node.userData.objectIds?.[hit.instanceId];
    if (id) return {object: id};
    while (node && !node.userData.objectId) node = node.parent;
    return {object: node?.userData.objectId};
  }
  function showHover(object) {
    const previous = hovered;
    const moved = hoverPending;
    hovered = object;
    hoverPending = false;
    if (previous && previous !== object) {
      canvas.style.cursor = "grab";
      onHoverObject(null);
    }
    if (object && (moved || object !== previous)) {
      canvas.style.cursor = "pointer";
      onHoverObject(object, hoverPoint.clientX, hoverPoint.clientY);
    }
  }
  function clearHover() {
    hoverPoint = null;
    showHover(null);
  }
  function press(e) {
    clearHover();
    down = e.isPrimary && e.button === 0 ? e : null;
    canvas.style.cursor = "grabbing";
  }
  function isTap(e) {
    return down && e.pointerId === down.pointerId &&
      Math.hypot(e.clientX - down.clientX, e.clientY - down.clientY) < 6;
  }
  function move(e) {
    if (down || e.buttons) {
      if (!isTap(e)) down = null;
      return;
    }
    if (!onHoverObject || e.pointerType === "touch" || (tiles.visible && onCell)) return;
    hoverPoint = e;
    hoverPending = true;
  }
  function cancel() {
    down = null;
    clearHover();
    canvas.style.cursor = "grab";
  }
  function click(e) {
    const tap = isTap(e);
    cancel();
    if (!tap) return;
    const {cell, agent, object} = targetAt(e);
    if (cell != null) onCell(cell % 9 - 4, Math.floor(cell / 9) - 3);
    else if (agent) onSelect?.(agent);
    else if (object) onSelectObject?.(object);
  }
  canvas.addEventListener("pointerdown", press);
  canvas.addEventListener("pointermove", move);
  canvas.addEventListener("pointerleave", cancel);
  canvas.addEventListener("pointerup", click);
  canvas.addEventListener("pointercancel", cancel);

  // Keep tags readable at every zoom and stagger nearby travelers' labels.
  const projected = new Vector3();
  function labels() {
    const used = [], px = 2 / (height * camera.projectionMatrix.elements[5]);
    camera.updateMatrixWorld();
    for (const {tag, model} of agents.values()) {
      const image = tag.material.map.image, width = image.width / 3;
      tag.scale.set(width * px, image.height / 3 * px, 1);
      projected.copy(model.position).add(tag.position).project(camera);
      const x = projected.x * canvas.clientWidth / 2;
      let y = projected.y * height / 2;
      tag.center.y = 0;
      while (used.some(a => Math.abs(x - a.x) < (width + a.width) / 2 && Math.abs(y - a.y) < 27)) {
        tag.center.y -= 1;
        y += image.height / 3;
      }
      used.push({x,y,width});
    }
  }
  const delta = new Vector3();
  const promenade = [[-6,5], [-6,0], [-6,-5], [0,-5], [6,-5], [6,0], [6,5], [0,5]];
  let previous, lastPaint = 0, raf;
  function draw(now) {
    raf = requestAnimationFrame(draw);
    if (!visible || !land) return;
    const dt = Math.min(.1, (now - (previous ?? now)) / 1000);
    previous = now;
    objects.tick(now, dt, moving && !reduced.matches);
    for (const entry of agents.values()) {
      const {model} = entry;
      if (strolling && !reduced.matches && !entry.route.length && now >= entry.walkAt) {
        for (let i = 0; i < promenade.length; i++) {
          const corner = entry.corner++ % promenade.length;
          if ([...agents.values()].some(other => other.stop === corner)) continue;
          const [x,z] = promenade[corner];
          entry.stop = corner;
          entry.route = route(model.position, new Vector3(x, 0, z), land.houses);
          break;
        }
        entry.walkAt = now + 11000 + (entry.corner % 3) * 1100;
      }
      if (!entry.route.length) continue;
      const next = entry.route[0], step = dt * (strolling ? 2.2 : 5);
      delta.subVectors(next, model.position);
      model.rotation.y = Math.atan2(delta.x, delta.z);
      if (delta.length() <= step) {
        model.position.copy(entry.route.shift());
        if (!entry.route.length) model.rotation.y = .35;
      } else model.position.addScaledVector(delta.normalize(), step);
      dirty = true;
    }
    if (focus) {
      delta.copy(focus.model.position).sub(controls.target);
      delta.y += 1.42;
      if (delta.lengthSq() > .00001) {
        delta.multiplyScalar(reduced.matches ? 1 : 1 - Math.exp(-5 * dt));
        controls.target.add(delta);
        camera.position.add(delta);
        dirty = true;
      }
    }
    controls.update();
    // Coalesce pointer moves. Render first so even newly loaded models have
    // current world matrices when rechecking a stationary pointer.
    const checkHover = hoverPoint && (hoverPending || dirty);
    if (dirty || (!reduced.matches && now - lastPaint >= (drops ? 42 : 84))) paint(now);
    if (checkHover) {
      const {agent, object} = targetAt(hoverPoint);
      showHover(agent ? `agent:${agent}` : object);
    }
  }
  function paint(now) {
    if (!reduced.matches) {
      if (land.mill) land.mill.rotation.z = .63 - now * .00033;
      land.clouds.position.x = 6 * Math.sin(now * .00007);
      if (drops) drops.position.y = -(now * (weather === "Snow" ? .002 : .012) % 15);
    }
    labels();
    renderer.render(scene, camera);
    lastPaint = now;
    dirty = false;
  }
  raf = requestAnimationFrame(draw);
  return {update, selectCell, dispose() {
    cancelAnimationFrame(raf);
    cancel();
    observer.disconnect();
    visibility.disconnect();
    canvas.removeEventListener("pointerdown", press);
    canvas.removeEventListener("pointermove", move);
    canvas.removeEventListener("pointerleave", cancel);
    canvas.removeEventListener("pointerup", click);
    canvas.removeEventListener("pointercancel", cancel);
    controls.dispose();
    objects.dispose();
    release(scene);
    sun.shadow.dispose();
    renderer.dispose();
    canvas.remove();
  }};
}
