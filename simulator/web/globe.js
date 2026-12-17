// A cube-sphere atlas. All positions, including the relief and air routes, are in ocean radii.
import {
  BoxGeometry, BufferGeometry, Color, DirectionalLight, Float32BufferAttribute, Group,
  HemisphereLight, IcosahedronGeometry, InstancedMesh, Line, LineBasicMaterial, Mesh,
  MeshBasicMaterial, MeshLambertMaterial, Object3D, OrbitControls, PerspectiveCamera, PlaneGeometry, Raycaster,
  Scene, Vector2, Vector3, WebGLRenderer,
} from "./vendor/three.js";

const RAD = Math.PI / 180, UP = new Vector3(0, 1, 0);
const BIOMES = {
  // Typical land radius, lowlands, uplands, trees
  meadow:  [0.32, "#aace58", "#68ad54", "#367e49"],
  forest:  [0.33, "#5fb563", "#368965", "#12594c"],
  desert:  [0.30, "#fac86b", "#df874e"],
  alpine:  [0.28, "#82a992", "#788797", "#295c57"],
  islands: [0.18, "#b2db68", "#53b977", "#148361"],
  tundra:  [0.28, "#a4cacc", "#d8edf0"],
};

function randomSource(seed) {
  let state = seed >>> 0;
  return () => ((state = (Math.imul(state, 1664525) + 1013904223) >>> 0) / 4294967296);
}

// Sample in 3D to keep coasts continuous across all six faces, including the poles.
function noise({x, y, z}, scale, phase) {
  return (Math.sin(x * scale + phase) * Math.cos(z * scale - phase)
    + Math.sin((y + z * 0.6) * scale - phase) * Math.cos((x - y * 0.7) * scale + phase)) / 2;
}

function nearest(regions, direction) {
  let best = null, score = -Infinity;
  for (const region of regions) {
    const dot = direction.dot(region.normal);
    if (dot > score) { best = region; score = dot; }
  }
  return best;
}

// Batch trees, wave crests and cloud banks into a handful of draw calls.
function blocks() {
  const matrices = [], colors = [], part = new Object3D();
  return {
    add(normal, radius, width, height, depth, color, offset = 0) {
      part.position.copy(normal).multiplyScalar(radius);
      part.quaternion.setFromUnitVectors(UP, normal);
      part.translateX(offset);
      part.scale.set(width, height, depth);
      part.updateMatrix();
      matrices.push(part.matrix.clone());
      colors.push(new Color(color));
    },
    mesh() {
      const mesh = new InstancedMesh(new BoxGeometry(), new MeshLambertMaterial(), matrices.length);
      matrices.forEach((matrix, i) => {
        mesh.setMatrixAt(i, matrix);
        mesh.setColorAt(i, colors[i]);
      });
      return mesh;
    },
  };
}

function terrain(seed, regions) {
  const random = randomSource(seed), phase = random() * 100;
  const positions = [], colors = [], details = blocks();
  const mist = new Color("#526c9b"), snow = "#e8f8ff";
  function quad(a, b, c, d, color) {
    for (const p of [a, b, c, a, c, d]) {
      positions.push(p.x, p.y, p.z);
      colors.push(color.r, color.g, color.b);
    }
  }
  function tile(a, b, c, d) {
    const n = a.clone().add(b).add(c).add(d).normalize();
    const region = nearest(regions, n), {biome, normal, known} = region;
    const [size, low, high, tree] = BIOMES[biome];
    const distance = n.distanceTo(normal);
    const hills = noise(n, 16, phase + 7);
    const coast = size - distance + 0.29 * noise(n, 8, phase) + 0.13 * noise(n, 28, phase);
    const polar = Math.abs(n.y) + 0.05 * hills > 0.966;
    const land = polar || distance < 0.12 || coast > 0;
    let level = 0, tint;
    if (land) {
      const peak = biome === "alpine" ? 7 : 3;
      level = distance < 0.095 ? 3 : 1 + Math.floor(Math.max(0, coast * 9 + hills * peak));
      level = Math.min(level, 9);
      tint = level === 1 ? "#ffe09a" : level < 4 ? low : high;
      if (polar || level >= 7 || (biome === "alpine" && level >= 5)) tint = snow;
    } else {
      tint = coast > -0.022 ? "#67e1d5" : coast > -0.065 ? "#26bacb"
        : coast > -0.13 ? "#158cb9" : coast > -0.21 ? "#1869a4" : "#184a8b";
    }
    const top = new Color(tint);
    // Uncharted territory retains its silhouette but is veiled in blue dusk.
    if (!known) top.multiplyScalar(0.53).lerp(mist, 0.32);
    top.multiplyScalar(0.89 + random() * 0.19);
    const radius = 1 + level * 0.018;
    if (!land) {
      quad(a, b, c, d, top);
      if (random() < 0.024) details.add(n, 1.002, 0.027, 0.002, 0.005, "#96e0ef");
      return;
    }
    const corners = [a, b, c, d], raised = corners.map(p => p.clone().multiplyScalar(radius));
    quad(...raised, top);
    const cliff = top.clone().multiplyScalar(0.54);
    for (let i = 0; i < 4; i++) {
      const j = (i + 1) % 4;
      quad(corners[i], corners[j], raised[j], raised[i], cliff);
    }
    if (tree && level > 1 && tint !== snow && distance > 0.09 && random() < (biome === "forest" ? 0.38 : 0.12)) {
      const h = 0.025 + random() * 0.035;
      const foliage = new Color(tree).multiplyScalar((0.75 + random() * 0.6) * (known ? 1 : 0.63));
      details.add(n, radius + h * 0.25, 0.008, h * 0.5, 0.008, "#70513e");
      details.add(n, radius + h * 0.59, 0.022, h * 0.5, 0.022, foliage);
      details.add(n, radius + h * 0.9, 0.014, h * 0.36, 0.014, foliage.multiplyScalar(1.35));
    }
  }

  const steps = 48;
  for (const side of [-1, 1]) for (let axis = 0; axis < 3; axis++) {
    let previous;
    for (let j = 0; j <= steps; j++) {
      const row = [];
      for (let i = 0; i <= steps; i++) {
        // Equiangular spacing avoids tiny voxels at cube corners.
        const u = side * Math.tan((i / steps - 0.5) * Math.PI / 2);
        const v = Math.tan((j / steps - 0.5) * Math.PI / 2);
        const xyz = [u, v, side];
        row.push(new Vector3(xyz[axis], xyz[(axis + 1) % 3], xyz[(axis + 2) % 3]).normalize());
        if (i && j) tile(previous[i - 1], previous[i], row[i], row[i - 1]);
      }
      previous = row;
    }
  }
  for (const {normal, settlement, known} of regions) {
    if (!known || !settlement) continue;
    for (const offset of [-0.043, 0, 0.043]) {
      const h = offset ? 0.034 : 0.067;
      details.add(normal, 1.05 + h / 2, 0.031, h, 0.034, "#ffedc0", offset);
      details.add(normal, 1.05 + h, 0.038, 0.014, 0.041, settlement.color, offset);
    }
  }
  const geometry = new BufferGeometry();
  geometry.setAttribute("position", new Float32BufferAttribute(positions, 3));
  geometry.setAttribute("color", new Float32BufferAttribute(colors, 3));
  geometry.computeVertexNormals();
  const world = new Mesh(geometry, new MeshLambertMaterial({vertexColors: true}));
  world.add(details.mesh());
  return world;
}

function clouds() {
  const random = randomSource(371), banks = blocks();
  for (let i = 0; i < 32; i++) {
    const n = new Vector3().setFromSphericalCoords(1, Math.acos(random() * 2 - 1), random() * Math.PI * 2);
    const w = 0.06 + random() * 0.13;
    banks.add(n, 1.15, w, 0.021, 0.048, "#d6ecff");
    banks.add(n, 1.17, w * 0.53, 0.024, 0.04, "#ffffff", w * 0.09);
    banks.add(n, 1.15, w * 0.28, 0.016, 0.035, "#e9f4ff", -w * 0.76);
  }
  return banks.mesh();
}

function stars() {
  const random = randomSource(912), star = new Object3D();
  const sky = new InstancedMesh(new PlaneGeometry(), new MeshBasicMaterial(), 4000);
  for (let i = 0; i < sky.count; i++) {
    star.position.setFromSphericalCoords(30, Math.acos(random() * 2 - 1), random() * Math.PI * 2);
    star.lookAt(0, 0, 0);
    star.scale.setScalar(0.018 + 0.052 * random() ** 4);
    star.updateMatrix();
    sky.setMatrixAt(i, star.matrix);
    sky.setColorAt(i, new Color(random() < 0.12 ? "#ffedcc" : "#b9daff").multiplyScalar(0.2 + random()));
  }
  return sky;
}

function airways(regions, routes) {
  const group = new Group();
  for (const [from, to] of routes) {
    const a = regions.find(r => r.id === from), b = regions.find(r => r.id === to);
    if (!a?.known || !b?.known) continue;
    const axis = new Vector3().crossVectors(a.normal, b.normal).normalize();
    const angle = a.normal.angleTo(b.normal);
    const points = Array.from({length: 49}, (_, i) => {
      const t = i / 48;
      return a.normal.clone().applyAxisAngle(axis, angle * t)
        .multiplyScalar(1.075 + Math.min(0.2, angle * 0.17) * Math.sin(Math.PI * t));
    });
    const line = new Line(new BufferGeometry().setFromPoints(points), new LineBasicMaterial({
      color: "#ffdf8e", transparent: true, opacity: 0.8,
    }));
    const spark = new Mesh(new IcosahedronGeometry(0.012), new MeshBasicMaterial({color: "#fffbd5"}));
    line.add(spark);
    line.userData.points = points;
    group.add(line);
  }
  return group;
}

function release(root) {
  root.removeFromParent();
  root.traverse(node => {
    if (node.isInstancedMesh) node.dispose();
    node.geometry?.dispose();
    node.material?.dispose();
  });
}

export function createGlobe(host, {onRegion}) {
  const renderer = new WebGLRenderer({alpha: true, antialias: true});
  const canvas = renderer.domElement, layer = document.createElement("div");
  const labels = document.createElement("canvas"), ctx = labels.getContext("2d");
  layer.style.cssText = "position:relative;width:100%;height:100%;overflow:hidden;background:#040a18";
  canvas.style.cssText = "display:block;width:100%;height:100%;cursor:grab";
  labels.style.cssText = "position:absolute;inset:0;width:100%;height:100%;pointer-events:none";
  labels.setAttribute("aria-hidden", "true");
  canvas.setAttribute("aria-label", "World atlas. Drag to orbit, scroll or pinch to zoom, select a region to visit.");
  layer.append(canvas, labels);
  host.append(layer);

  const reduced = matchMedia("(prefers-reduced-motion: reduce)");
  const scene = new Scene(), camera = new PerspectiveCamera(36, 1, 0.05, 50);
  const banks = clouds(), sun = new DirectionalLight("#fff3d7", 2.45);
  sun.position.set(-4, 6, 4);
  camera.position.z = 4.3;
  camera.add(sun);
  scene.add(stars(), banks, camera, new HemisphereLight("#e5f5ff", "#b4c7ff", 1.85));
  const controls = new OrbitControls(camera, canvas);
  controls.enablePan = false;
  controls.enableDamping = true;
  controls.dampingFactor = 0.11;
  controls.minDistance = 2;
  controls.maxDistance = 7;
  controls.autoRotateSpeed = 0.32;
  controls.rotateSpeed = 0.58;

  let width, height, lastRadius, glow, world, paths, terrainKey, pathKey;
  let selected, following, target, hovering, down;
  let regions = [], hits = [], active = false, dirty = true, pauseUntil = 0;
  function update(frame, regionId, focusAgentId) {
    const atlas = frame.atlas;
    if (!atlas?.regions || !Object.keys(atlas.regions).length) return;
    // Stocks and local building edits can change every tick without changing the globe.
    const entries = Object.entries(atlas.regions);
    const key = JSON.stringify([atlas.seed, entries.map(([id, r]) =>
      [id, r.lat, r.lon, r.biome, r.name, r.discovered != null, r.settlement])]);
    if (key !== terrainKey) {
      regions = entries.map(([id, r]) => ({
        ...r, id, known: r.discovered != null,
        normal: new Vector3().setFromSphericalCoords(1, (90 - r.lat) * RAD, r.lon * RAD),
      }));
      if (world) release(world);
      world = terrain(atlas.seed, regions);
      scene.add(world);
      terrainKey = key;
      pathKey = null;
    }
    const routes = JSON.stringify(atlas.routes);
    if (routes !== pathKey) {
      if (paths) release(paths);
      paths = airways(regions, atlas.routes);
      scene.add(paths);
      pathKey = routes;
    }
    for (const region of regions) region.people = [];
    for (const [id, person] of Object.entries(atlas.people)) {
      const region = regions.find(r => r.id === person.region);
      const agent = frame.agents[id];
      if (!region || !agent) continue;
      const badge = {name: agent.name, color: agent.color || "#3c778f", focus: id === focusAgentId};
      if (badge.focus) region.people.unshift(badge);
      else region.people.push(badge);
    }
    const next = atlas.people[focusAgentId]?.region ?? regionId ?? "home";
    if (next !== selected || focusAgentId !== following) {
      target = regions.find(r => r.id === next) ?? regions[0];
      if (selected == null || reduced.matches) {
        const distance = controls.getDistance();
        camera.position.copy(target.normal).multiplyScalar(distance);
        target = null;
      }
      selected = next;
      following = focusAgentId;
      pauseUntil = performance.now() + 2200;
    }
    dirty = true;
  }

  function resize() {
    width = layer.clientWidth;
    height = layer.clientHeight;
    if (!width || !height) return;
    const dpr = Math.min(devicePixelRatio, 2);
    renderer.setPixelRatio(dpr);
    renderer.setSize(width, height, false);
    labels.width = width * dpr;
    labels.height = height * dpr;
    glow = null;
    ctx.setTransform(dpr, 0, 0, dpr, 0, 0);
    camera.aspect = width / height;
    camera.fov = 2 * Math.atan(0.302 / Math.min(1, camera.aspect)) / RAD;
    camera.updateProjectionMatrix();
    dirty = true;
  }
  const observer = new ResizeObserver(resize);
  observer.observe(layer);
  resize();

  function circle(x, y, r, fill, stroke) {
    ctx.beginPath();
    ctx.arc(x, y, r, 0, Math.PI * 2);
    ctx.fillStyle = fill;
    ctx.fill();
    if (stroke) {
      ctx.strokeStyle = stroke;
      ctx.lineWidth = 1.5;
      ctx.stroke();
    }
  }

  // The atmosphere follows the projected ocean limb, which changes only when zooming or resizing.
  function drawMap(time) {
    ctx.clearRect(0, 0, width, height);
    const distance = controls.getDistance();
    const radius = height / (2 * Math.tan(camera.fov * RAD / 2) * Math.sqrt(distance ** 2 - 1));
    if (!glow || Math.abs(radius - lastRadius) > 0.1) {
      lastRadius = radius;
      canvas.style.background = `radial-gradient(circle ${radius}px, #459edb 98%, #23679c 104%, #10264a 119%, #070f23 155%, #040a18 220%)`;
      glow = ctx.createRadialGradient(width / 2, height / 2, radius * 0.76, width / 2, height / 2, radius * 1.09);
      glow.addColorStop(0, "#8eeaff00");
      glow.addColorStop(0.72, "#8eeaff50");
      glow.addColorStop(1, "#8eeaff00");
    }
    ctx.fillStyle = glow;
    ctx.fillRect(0, 0, width, height);
    hits = [];
    ctx.textAlign = "center";
    ctx.textBaseline = "middle";
    const point = new Vector3();
    const priority = r => r.id === hovering ? 3 : r.id === selected ? 2 : r.people.length ? 1 : 0;
    const visible = regions.filter(r => r.normal.dot(camera.position) >= 1.12);
    // Reserve room for the selected region and people first when labels crowd together near a pole.
    visible.sort((a, b) => priority(b) - priority(a));
    for (const region of visible) {
      const {id, normal, known, people, settlement} = region;
      point.copy(normal).multiplyScalar(1.065).project(camera);
      const x = (point.x + 1) * width / 2, y = (1 - point.y) * height / 2;
      if (x < 0 || x > width || y < 0 || y > height) continue;
      if (hits.some(h => Math.abs(h.x - x) < h.w / 2 + 8 && Math.abs(h.y - y) < h.h / 2 + 8)) continue;
      const highlight = id === selected || id === hovering;
      const accent = highlight ? "#ffda79" : known ? "#86ffdc" : "#bdcce2";
      const ink = "#08172d";
      if (highlight) circle(x, y, 13 + Math.sin(time * 3) * 2, "#ffd55e44", accent);
      circle(x, y, highlight ? 8 : 7, ink, accent);
      if (known) circle(x, y, 4, settlement?.color ?? accent);
      else {
        ctx.font = "bold 10px system-ui";
        ctx.fillStyle = accent;
        ctx.fillText("?", x, y);
      }
      hits.push({id, x, y, w: 32, h: 36});
      if (!highlight && (!known || (width < 500 && !people.length))) continue;
      const name = settlement?.name ?? region.name;
      ctx.font = "600 12px system-ui";
      const w = Math.min(width - 8, 174, ctx.measureText(name).width + 22);
      const cx = Math.max(w / 2 + 4, Math.min(width - w / 2 - 4, x));
      const cy = y < 50 ? y + 31 : y - 31;
      if (hits.some(h => h.id !== id && Math.abs(h.x - cx) < (h.w + w) / 2 + 3 && Math.abs(h.y - cy) < h.h / 2 + 15)) continue;
      ctx.beginPath();
      ctx.roundRect(cx - w / 2, cy - 13, w, 26, 8);
      ctx.fillStyle = "#051428ec";
      ctx.fill();
      ctx.strokeStyle = highlight ? accent : "#b9e7ff66";
      ctx.stroke();
      ctx.fillStyle = highlight ? accent : "#f5fbff";
      ctx.fillText(name, cx, cy, w - 14);
      hits.push({id, x: cx, y: cy, w, h: 28});
      if (!known) continue;
      const count = Math.min(people.length, 5);
      for (let i = 0; i < count; i++) {
        const person = people[i], bx = x + (i - (count - 1) / 2) * 17, by = y + (cy < y ? 25 : -25);
        const text = i === 4 && people.length > 5 ? `+${people.length - 4}` : person.name[0];
        circle(bx, by, 10, person.color, person.focus ? "#ffda79" : ink);
        ctx.font = "bold 10px system-ui";
        ctx.fillStyle = "#fff";
        ctx.fillText(text, bx, by, 16);
        hits.push({id, x: bx, y: by, w: 20, h: 20});
      }
    }
  }

  function pick(e, surface) {
    const rect = canvas.getBoundingClientRect();
    const x = e.clientX - rect.left, y = e.clientY - rect.top;
    const hit = hits.findLast(h => Math.abs(x - h.x) <= h.w / 2 && Math.abs(y - h.y) <= h.h / 2);
    if (hit || !surface || !world) return hit?.id;
    const ray = new Raycaster();
    ray.setFromCamera(new Vector2(x * 2 / rect.width - 1, 1 - y * 2 / rect.height), camera);
    const [land] = ray.intersectObject(world, false);
    if (land) return nearest(regions, land.point)?.id;
  }
  const events = new AbortController(), options = {signal: events.signal};
  controls.addEventListener("start", () => { target = null; active = true; });
  controls.addEventListener("end", () => { active = false; pauseUntil = performance.now() + 7000; });
  controls.addEventListener("change", () => { dirty = true; });
  canvas.addEventListener("pointerdown", e => {
    down = e.isPrimary && e.button === 0 ? e : null;
    hovering = null;
    canvas.style.cursor = "grabbing";
  }, options);
  canvas.addEventListener("pointermove", e => {
    if (down && Math.hypot(e.clientX - down.clientX, e.clientY - down.clientY) > 6) down = null;
    if (active) return;
    hovering = pick(e, false);
    canvas.style.cursor = hovering ? "pointer" : "grab";
    dirty = true;
  }, options);
  canvas.addEventListener("pointerleave", () => { hovering = null; dirty = true; }, options);
  canvas.addEventListener("pointercancel", () => { down = null; }, options);
  canvas.addEventListener("pointerup", e => {
    canvas.style.cursor = "grab";
    const id = down && down.pointerId === e.pointerId && pick(e, true);
    down = null;
    if (id) onRegion(id);
  }, options);

  let previous, elapsed = 0, animation;
  function render(now) {
    animation = requestAnimationFrame(render);
    if (!width || !height || !world) return;
    // The first RAF timestamp can predate construction. Start at zero so
    // each moving route marker has a valid, non-negative segment index.
    const dt = Math.min((now - (previous ?? now)) / 1000, 0.1);
    previous = now;
    if (target) {
      const yaw = controls.getAzimuthalAngle(), pitch = controls.getPolarAngle();
      const delta = target.lon * RAD - yaw;
      const dx = Math.atan2(Math.sin(delta), Math.cos(delta)), dy = (90 - target.lat) * RAD - pitch;
      const step = 1 - Math.exp(-dt * 6);
      camera.position.setFromSphericalCoords(controls.getDistance(), pitch + step * dy, yaw + step * dx);
      if (Math.hypot(dx, dy) < 0.001) target = null;
    }
    controls.autoRotate = !reduced.matches && !following && !hovering && !active && !target && now > pauseUntil;
    controls.update(dt);
    if (!dirty && reduced.matches) return;
    if (!reduced.matches) elapsed += dt;
    banks.rotation.y = elapsed * 0.013;
    paths.children.forEach((line, i) => {
      const {points} = line.userData;
      const t = ((elapsed * 0.22 + i * 0.37) % 1) * (points.length - 1), start = Math.floor(t);
      line.children[0].position.lerpVectors(points[start], points[start + 1], t - start);
    });
    renderer.render(scene, camera);
    drawMap(elapsed);
    dirty = false;
  }
  animation = requestAnimationFrame(render);
  return {
    update,
    dispose() {
      cancelAnimationFrame(animation);
      observer.disconnect();
      events.abort();
      controls.dispose();
      release(scene);
      renderer.dispose();
      renderer.forceContextLoss();
      layer.remove();
    },
  };
}
