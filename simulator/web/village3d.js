// Three.js view of a village frame. Draws only what the frame says; no rules live here.
import {
  ACESFilmicToneMapping, Box3, BoxGeometry, CanvasTexture, Color, ConeGeometry, CylinderGeometry,
  DirectionalLight, Fog, GLTFLoader, Group, HemisphereLight, Mesh, MeshStandardMaterial, OrbitControls,
  PCFShadowMap, PerspectiveCamera, PlaneGeometry, Raycaster, RingGeometry, SRGBColorSpace, Scene,
  SphereGeometry, Sprite, SpriteMaterial, TextureLoader, Vector2, Vector3, WebGLRenderer, CapsuleGeometry,
} from "./vendor/three.js";

const PLACE_COLORS = ["#c54b36", "#2f5d8a", "#3f7f6a", "#b9852f", "#6d4c8f", "#8a5a3c"];
const reduced = matchMedia("(prefers-reduced-motion: reduce)");
const SCREEN = 0.00062;  // sprite units per canvas pixel at a fixed on-screen size

function label(text, {size = 44, color = "#153f33", background = "#fffaf0e8", border = "#85613d"} = {}) {
  const canvas = document.createElement("canvas");
  const ctx = canvas.getContext("2d");
  ctx.font = `bold ${size}px Georgia, serif`;
  const width = Math.ceil(ctx.measureText(text).width) + size;
  canvas.width = width;
  canvas.height = Math.ceil(size * 1.6);
  ctx.font = `bold ${size}px Georgia, serif`;
  ctx.fillStyle = background;
  ctx.strokeStyle = border;
  ctx.lineWidth = 4;
  ctx.beginPath();
  ctx.roundRect(2, 2, width - 4, canvas.height - 4, size * 0.35);
  ctx.fill();
  ctx.stroke();
  ctx.fillStyle = color;
  ctx.textBaseline = "middle";
  ctx.fillText(text, size / 2, canvas.height / 2 + 2);
  const texture = new CanvasTexture(canvas);
  texture.colorSpace = SRGBColorSpace;
  // Screen-sized: the same height on screen near or far, so a close-up never fills with a tag.
  const sprite = new Sprite(new SpriteMaterial({map: texture, depthWrite: false, sizeAttenuation: false}));
  sprite.scale.set(width * SCREEN, canvas.height * SCREEN, 1);
  sprite.renderOrder = 2;
  return sprite;
}

// Hide labels right at the camera, where they would sit in front of everything.
const NEAR_LABEL = 2.5;
const spot = new Vector3();
function fadeLabels(scene, camera) {
  scene.traverse(node => {
    if (!node.isSprite) return;
    const wanted = node.userData.wanted ?? true;
    node.visible = wanted && camera.position.distanceTo(node.getWorldPosition(spot)) > NEAR_LABEL;
  });
}

function material(color, extra = {}) {
  return new MeshStandardMaterial({color: new Color(color), roughness: 0.8, ...extra});
}

function shadowed(object) {
  object.traverse(child => {
    if (child.isMesh) { child.castShadow = true; child.receiveShadow = true; }
  });
  return object;
}

// The same parts the mesh engine received, drawn directly: a placeholder or offline stand-in.
export function partsModel(design, ghost = false) {
  const group = new Group();
  for (const part of design.parts) {
    if (part.cut) continue;
    let geometry;
    if (part.shape === "box") geometry = new BoxGeometry(...part.size);
    else if (part.shape === "cylinder") geometry = new CylinderGeometry(part.radius, part.radius, part.height, 20);
    else if (part.shape === "cone") geometry = new CylinderGeometry(part.top, part.radius, part.height, 20);
    else geometry = new SphereGeometry(part.radius, 20, 14);
    const mesh = new Mesh(geometry, material(part.color, ghost ? {transparent: true, opacity: 0.55} : {}));
    mesh.position.set(...part.at);
    mesh.rotation.set(...part.turn.map(d => d * Math.PI / 180));
    group.add(mesh);
  }
  return shadowed(group);
}

function figure(agent, tintFor) {
  const group = new Group();
  const tint = new Color(tintFor(agent));
  const body = new Mesh(new CapsuleGeometry(0.26, 0.55, 6, 14), material(tint));
  body.position.y = 0.55;
  const head = new Mesh(new SphereGeometry(0.2, 18, 14), material("#f0c9a5"));
  head.position.y = 1.18;
  const hat = new Mesh(new ConeGeometry(0.22, 0.34, 16), material(tint.clone().multiplyScalar(0.7)));
  hat.position.y = 1.45;
  group.add(body, head, hat);
  shadowed(group);
  const ring = new Mesh(new RingGeometry(0.38, 0.5, 32), new MeshStandardMaterial({color: "#ffd15a", emissive: "#f0b43a", emissiveIntensity: 0.6}));
  ring.rotation.x = -Math.PI / 2;
  ring.position.y = 0.03;
  ring.visible = false;
  const name = label(agent.name, {size: 36, color: "#fff", background: "#184437ee", border: "#fffdf2"});
  name.position.y = 3.35;
  name.userData.wanted = false;
  group.add(ring, name);
  if (!agent.avatar) {
    const badge = label(agent.name[0], {size: 40, color: "#fff", background: tint.getStyle(), border: "#fffdf2"});
    badge.position.y = 2.2;
    group.add(badge);
  }
  group.userData = {ring, name, hands: new Group()};
  group.userData.hands.position.y = 1.75;
  group.add(group.userData.hands);
  return group;
}

function building(key, place) {
  const group = new Group();
  const [w, d] = place.size;
  let hash = 0;
  for (const c of key) hash = (hash * 31 + c.charCodeAt(0)) >>> 0;
  const color = PLACE_COLORS[hash % PLACE_COLORS.length];
  const pad = new Mesh(new BoxGeometry(w, 0.08, d), material("#d9c7a3"));
  const edge = new Mesh(new BoxGeometry(w + 0.3, 0.05, d + 0.3), material("#a88a5e"));
  edge.position.y = 0.025;
  edge.receiveShadow = true;
  pad.position.y = 0.04;
  pad.receiveShadow = true;
  const house = new Group();
  const width = Math.min(w * 0.75, 4.2), depth = 2.4, height = place.crafting ? 2.2 : 2.6;
  const walls = new Mesh(new BoxGeometry(width, height, depth), material("#fbf3df"));
  walls.position.y = height / 2;
  const roof = new Mesh(new ConeGeometry(Math.hypot(width, depth) / 2 + 0.25, 1.3, 4), material(color));
  roof.rotation.y = Math.PI / 4;
  roof.scale.set(1, 1, depth / width);
  roof.position.y = height + 0.65;
  const door = new Mesh(new BoxGeometry(0.7, 1.3, 0.05), material("#5a3b26"));
  door.position.set(0, 0.65, depth / 2 + 0.02);
  house.add(walls, roof, door);
  if (place.crafting) {
    const anvil = new Mesh(new BoxGeometry(0.6, 0.4, 0.3), material("#4b5258", {metalness: 0.6, roughness: 0.4}));
    anvil.position.set(width / 2 + 0.4, 0.2, depth / 2 - 0.3);
    house.add(anvil);
  }
  house.position.z = -d / 2 - depth / 2 - 0.2;
  shadowed(house);
  const sign = label(place.name, {size: 40});
  sign.position.set(0, height + 1.9, house.position.z);
  group.add(edge, pad, house, sign);
  group.position.set(place.at[0], 0, place.at[1]);
  group.userData.key = key;
  return group;
}

function scenery(scene, places) {
  const ground = new Mesh(new PlaneGeometry(120, 100), material("#e9ede9"));
  ground.rotation.x = -Math.PI / 2;
  ground.receiveShadow = true;
  scene.add(ground);
  const water = material("#9cc7d8", {roughness: 0.25, metalness: 0.1});
  const creek = [[-40, 2], [-20, 0], [-6, 2.5], [6, 0.5], [20, 1.5], [40, -1]];
  for (let i = 0; i < creek.length - 1; i++) {
    const [ax, az] = creek[i], [bx, bz] = creek[i + 1];
    const length = Math.hypot(bx - ax, bz - az);
    const strip = new Mesh(new BoxGeometry(length + 0.6, 0.04, 1.6), water);
    strip.position.set((ax + bx) / 2, 0.02, (az + bz) / 2);
    strip.rotation.y = -Math.atan2(bz - az, bx - ax);
    strip.receiveShadow = true;
    scene.add(strip);
  }
  const path = material("#d8c9a8");
  for (const place of Object.values(places)) {
    const [x, z] = place.at;
    const length = Math.hypot(x, z);
    if (length < 1) continue;
    const strip = new Mesh(new BoxGeometry(length, 0.03, 0.9), path);
    strip.position.set(x / 2, 0.015, z / 2);
    strip.rotation.y = -Math.atan2(z, x);
    strip.receiveShadow = true;
    scene.add(strip);
  }
  const bridge = new Mesh(new BoxGeometry(1.4, 0.18, 2.4), material("#8b5a2b"));
  bridge.position.set(0, 0.09, 1.4);
  scene.add(shadowed(bridge));
  const trunk = material("#6b4b33"), needles = material("#2f6b50");
  let seed = 7;
  const random = () => ((seed = (seed * 16807) % 2147483647) / 2147483647);
  for (let i = 0; i < 46; i++) {
    const x = random() * 76 - 38, z = random() * 56 - 28;
    if (Object.values(places).some(p => Math.abs(x - p.at[0]) < p.size[0] / 2 + 3 && Math.abs(z - p.at[1]) < p.size[1] / 2 + 5)) continue;
    if (Math.abs(z - 1.2) < 2.5) continue;
    const tree = new Group();
    const h = 1.6 + random() * 1.8;
    const stem = new Mesh(new CylinderGeometry(0.12, 0.16, 0.6, 8), trunk);
    stem.position.y = 0.3;
    const crown = new Mesh(new ConeGeometry(0.75 + random() * 0.4, h, 10), needles);
    crown.position.y = 0.6 + h / 2;
    tree.add(stem, crown);
    tree.position.set(x, 0, z);
    scene.add(shadowed(tree));
  }
}

// spots(frame) -> {agent: [x, z]} and tint(agent) -> colour come from the page, shared with the 2D map.
export function createScene(container, {onSelect, spots, tint}) {
  const renderer = new WebGLRenderer({antialias: true, powerPreference: "low-power"});
  renderer.setPixelRatio(Math.min(devicePixelRatio, 2));
  renderer.shadowMap.enabled = true;
  renderer.shadowMap.type = PCFShadowMap;
  renderer.toneMapping = ACESFilmicToneMapping;
  renderer.outputColorSpace = SRGBColorSpace;
  renderer.domElement.className = "village-canvas";
  renderer.domElement.setAttribute("aria-label", "3D village. Drag to orbit, scroll to zoom, select a villager to follow them.");
  container.append(renderer.domElement);

  const scene = new Scene();
  scene.background = new Color("#dfe9ee");
  scene.fog = new Fog("#dfe9ee", 55, 110);
  const camera = new PerspectiveCamera(42, 4 / 3, 0.1, 300);
  camera.position.set(3, 18, 23);
  const controls = new OrbitControls(camera, renderer.domElement);
  controls.target.set(0, 0, 0);
  controls.enableDamping = true;
  controls.maxPolarAngle = 1.32;
  controls.minDistance = 6;
  controls.maxDistance = 75;
  scene.add(new HemisphereLight("#f5f9ff", "#cdbb9c", 1.5));
  const sun = new DirectionalLight("#fff3dc", 2.2);
  sun.position.set(14, 30, 12);
  sun.castShadow = true;
  sun.shadow.mapSize.set(2048, 2048);
  Object.assign(sun.shadow.camera, {left: -34, right: 34, top: 30, bottom: -30, near: 1, far: 90});
  scene.add(sun);

  const agents = new Map(), objects = new Map(), loader = new GLTFLoader(), meshes = new Map();
  const portraits = new TextureLoader();
  let placesDrawn = false, dirty = true, focusId = null, frameRef = null;
  let then = performance.now();

  function glb(digest) {
    if (!meshes.has(digest)) {
      meshes.set(digest, loader.loadAsync(`/meshes/${digest}.glb`).then(g => shadowed(g.scene)).catch(() => null));
    }
    return meshes.get(digest);
  }

  function objectModel(obj) {
    const holder = new Group();
    holder.userData.key = `${obj.id}:${obj.revision}:${obj.meshStatus}:${obj.carriedBy ?? ""}`;
    if (obj.meshStatus === "ready") {
      glb(obj.mesh).then(model => {
        if (!holder.parent) return;
        holder.clear();
        holder.add(model ? model.clone() : partsModel(obj.design));
        dirty = true;
      });
      holder.add(partsModel(obj.design, true));
    } else {
      holder.add(partsModel(obj.design, obj.meshStatus === "pending"));
    }
    if (!obj.carriedBy) {
      const tag = label(obj.name, {size: 28, color: "#493e2d", background: "#fffaf0d0", border: "#c4b08a"});
      tag.position.y = obj.size[1] + 0.45;
      holder.add(tag);
    }
    return holder;
  }

  function update(frame, focus) {
    frameRef = frame;
    if (!placesDrawn) {
      scenery(scene, frame.places);
      for (const [key, place] of Object.entries(frame.places)) scene.add(building(key, place));
      placesDrawn = true;
    }
    focusId = focus;
    const positions = spots(frame);
    for (const [id, agent] of Object.entries(frame.agents)) {
      let entry = agents.get(id);
      if (!entry) {
        const model = figure(agent, tint);
        model.userData.id = id;
        if (agent.avatar) {
          portraits.load(`/${agent.avatar}.webp`, texture => {
            texture.colorSpace = SRGBColorSpace;
            const badge = new Sprite(new SpriteMaterial({map: texture, depthWrite: false, sizeAttenuation: false}));
            const ratio = texture.image.height / texture.image.width;
            badge.scale.set(0.034, 0.034 * ratio, 1);
            badge.position.y = 2.35;
            model.add(badge);
            dirty = true;
          });
        }
        const [x, z] = positions[id];
        model.position.set(x, 0, z);
        scene.add(model);
        entry = {model, target: new Vector3(x, 0, z)};
        agents.set(id, entry);
      }
      entry.target.set(positions[id][0], 0, positions[id][1]);
      if (reduced.matches) entry.model.position.copy(entry.target);
      entry.model.userData.ring.visible = entry.model.userData.name.userData.wanted = id === focus;
    }
    for (const [id, entry] of agents) {
      if (!frame.agents[id]) { scene.remove(entry.model); agents.delete(id); }
    }
    const seen = new Set();
    for (const obj of Object.values(frame.objects)) {
      if (obj.removed) continue;
      seen.add(obj.id);
      const key = `${obj.id}:${obj.revision}:${obj.meshStatus}:${obj.carriedBy ?? ""}`;
      let model = objects.get(obj.id);
      if (!model || model.userData.key !== key) {
        model?.removeFromParent();
        model = objectModel(obj);
        objects.set(obj.id, model);
      }
      if (obj.carriedBy && agents.has(obj.carriedBy)) {
        const hands = agents.get(obj.carriedBy).model.userData.hands;
        const scale = 0.9 / Math.max(...obj.size, 0.9);
        model.scale.setScalar(scale);
        model.position.set(0, 0, 0);
        model.rotation.set(0, 0, 0);
        if (model.parent !== hands) hands.add(model);
      } else if (obj.place) {
        const place = frame.places[obj.place];
        model.scale.setScalar(1);
        model.position.set(place.at[0] + obj.x, 0.06, place.at[1] + obj.z);
        model.rotation.set(0, obj.rotation * Math.PI / 180, 0);
        if (model.parent !== scene) scene.add(model);
      }
    }
    for (const [id, model] of objects) {
      if (!seen.has(id)) { model.removeFromParent(); objects.delete(id); }
    }
    dirty = true;
  }

  function frameObject(id) {
    const model = objects.get(id) ?? agents.get(id)?.model;
    if (!model) return;
    const box = new Box3().setFromObject(model);
    const centre = box.getCenter(new Vector3());
    controls.target.copy(centre);
    camera.position.copy(centre).add(new Vector3(4, 5, 8));
    dirty = true;
  }

  const ray = new Raycaster(), pointer = new Vector2();
  let down = null;
  renderer.domElement.addEventListener("pointerdown", e => { down = [e.clientX, e.clientY]; });
  renderer.domElement.addEventListener("pointerup", e => {
    if (!down || Math.hypot(e.clientX - down[0], e.clientY - down[1]) > 6) return;
    const rect = renderer.domElement.getBoundingClientRect();
    pointer.set((e.clientX - rect.left) / rect.width * 2 - 1, -(e.clientY - rect.top) / rect.height * 2 + 1);
    ray.setFromCamera(pointer, camera);
    const hit = ray.intersectObjects([...agents.values()].map(a => a.model), true)[0];
    let node = hit?.object;
    while (node && !node.userData.id) node = node.parent;
    if (node) onSelect(node.userData.id);
  });

  function resize() {
    const {width, height} = container.getBoundingClientRect();
    if (!width || !height) return;
    renderer.setSize(width, height, false);
    camera.aspect = width / height;
    camera.updateProjectionMatrix();
    dirty = true;
  }
  const observer = new ResizeObserver(resize);
  observer.observe(container);
  resize();

  let running = true;
  function loop() {
    if (!running) return;
    requestAnimationFrame(loop);
    const now = performance.now();
    const dt = Math.min((now - then) / 1000, 0.1);
    then = now;
    let moving = controls.update();
    for (const {model, target} of agents.values()) {
      const gap = model.position.distanceTo(target);
      if (gap > 0.01) {
        if (gap > 0.05) model.lookAt(target.x, 0, target.z);
        model.position.lerp(target, Math.min(1, dt * 2.4));
        moving = true;
      }
    }
    if (moving || dirty) {
      fadeLabels(scene, camera);
      renderer.render(scene, camera);
      dirty = false;
    }
  }
  controls.addEventListener("change", () => { dirty = true; });
  loop();

  return {
    update, frameObject, resize,
    dispose() {
      running = false;
      observer.disconnect();
      controls.dispose();
      renderer.dispose();
      renderer.domElement.remove();
    },
  };
}
