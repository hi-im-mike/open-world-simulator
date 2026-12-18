import { decisionLabel, supplies } from "./explorers.js";

// Use the Three.js instance bundled with BlueMap 5.16. The terrain, figures
// and hit tests all share its camera, depth buffer and world coordinates.
function figure(Three, id, { skin, shirt, hair, color }) {
  const cube = new Three.BoxGeometry();
  const { position, normal } = cube.attributes;
  const points = [], colors = [], indices = [];
  // One indexed mesh per explorer, in sixteenths of a block. Bake the light
  // into the faces: BlueMap's marker scene has no lights of its own.
  function box(hex, x, y, z, w, h, d) {
    const base = points.length / 3;
    const tint = new Three.Color(hex);
    for (let i = 0; i < position.count; i++) {
      points.push((x + w * position.getX(i)) / 16, (y + h * position.getY(i)) / 16,
        (z + d * position.getZ(i)) / 16);
      const light = .8 + .2 * normal.getY(i) + .12 * normal.getZ(i) - .13 * normal.getX(i);
      colors.push(tint.r * light, tint.g * light, tint.b * light);
    }
    for (const index of cube.index.array) indices.push(base + index);
  }

  const leather = "#6f402b", boots = "#402d31", gold = "#ffcc62", ink = "#302238";
  const accent = id === "okafor" || id === "juniper" ? gold : "#fff2d8";
  for (const side of [-1, 1]) {
    box(boots, side * 2.2, 2, side * .5, 4, 4, 5);
    box(leather, side * 2.2, 4, side * .5, 4.1, 1, 5.1);
    box("#36455a", side * 2.2, 7.5, side * .5, 3.8, 6, 4);
    box(skin, side * 6, 13, 0, 3.6, 5, 4);
    box(shirt, side * 6, 18, 0, 4, 6.2, 4.5);
    box(color, side * 6, 15, 0, 4, 1.5, 4.6);
  }
  box(shirt, 0, 16, 0, 8, 12, 5);
  box(leather, 0, 12, 0, 8.2, 1.8, 5.2);
  box(gold, 0, 12, 2.8, 2, 1.7, .5);
  box("#9c6340", 0, 17, -4, 7, 9, 3);
  box(leather, 0, 19, -4.2, 7.3, 3, 3.4);
  box(accent, 0, 21, 0, 8.5, 2, 5.6);
  box(accent, -1.5, 18.7, 2.8, 2, 3.5, .7);
  box(skin, 0, 26.5, 0, 10, 9, 9);
  box(hair, 0, 31, 0, 11, 3.5, 10);
  box(hair, 0, 27, -4, 10.5, id === "juniper" ? 13 : 6, 2.5);
  box(hair, -3, 29, 4.7, 3, 2, 1);
  for (const side of [-1, 1]) {
    box(hair, side * 4.8, 28.5, 0, 1.4, 4, 9.4);
    box("#fff9e8", side * 2.5, 26.5, 4.6, 2, 2, .4);
    box(ink, side * 2, 26.5, 4.9, 1.1, 2, .3);
    box(skin, side * 5, 25, 0, 1.6, 2.4, 2);
  }
  box("#823f39", 0, 23.8, 4.6, 2.2, .7, .5);

  if (id === "juniper") {
    box("#da7c3d", 2.8, 30, 4.8, 3, 1.6, .7);
    box(hair, -4, 23, 3.9, 2, 7, 2);
    box(gold, -4, 20, 4, 2.2, 1, 2.2);
    box("#ffe2a1", 6, 12, 3.2, 6, 5, 1);
    box("#4a977f", 6, 12, 3.8, 3, 2, .4);
  } else if (id === "mei") {
    box(hair, 2.5, 33, -2, 5, 5, 5);
    box("#ee6862", 2.5, 32.6, -2, 5.4, 1, 5.4);
    box("#ee6862", -4, 29.5, 4.9, 2.3, 2.3, 1);
    box(gold, -4, 29.5, 5.5, .9, .9, .5);
  } else if (id === "okafor") {
    box(hair, 0, 24.5, 4.9, 4, 1.25, 1);
    box(hair, 0, 22.6, 4.7, 5.6, 1, 1);
    box("#664335", 0, 31, 0, 11.2, 2, 10.4);
    for (const side of [-1, 1]) {
      box(gold, side * 2.6, 31, 5.4, 4, 3.6, 1);
      box("#355769", side * 2.6, 31, 6, 2.5, 2.2, .5);
      box("#a3e2ec", side * 2.6 - .55, 31.5, 6.3, 1, 1, .3);
    }
  } else if (id === "tasha") {
    box(hair, 0, 32.3, -.6, 9, 3, 8);
    box(color, 0, 29.8, 0, 11.3, 1.4, 10.4);
    for (const side of [-1, 1]) box(hair, side * 5, 30, -1, 3, 5, 6);
    box("#ffcd6e", 4, 29.8, 5.3, 2, 1.5, 1);
  } else {
    box(shirt, 0, 32.3, 0, 11.4, 3, 10.2);
    box(color, 0, 30.8, 0, 12, 1.7, 11);
    box(gold, 2, 34.6, 0, 3, 2, 3);
    box(gold, 0, 19, 3, 2, 2, 1);
  }
  cube.dispose();
  const geometry = new Three.BufferGeometry();
  geometry.setAttribute("position", new Three.Float32BufferAttribute(points, 3));
  geometry.setAttribute("color", new Three.Float32BufferAttribute(colors, 3));
  geometry.setIndex(indices);
  // These are map markers. Draw after the terrain and start with fresh depth
  // so a canopy or tent cannot hide them, but each figure still shades correctly.
  const model = new Three.Mesh(geometry, new Three.MeshBasicMaterial({ vertexColors: true, transparent: true }));
  model.renderOrder = 100;
  model.onBeforeRender = renderer => {
    // The preceding transparent leaf/shadow pass may have disabled depth writes.
    renderer.state.buffers.depth.setMask(true);
    renderer.clearDepth();
  };
  return model;
}

export function avatars(frame, crew, select) {
  const { BlueMap, bluemap } = frame.contentWindow;
  const viewer = bluemap.mapViewer;
  const { Three } = BlueMap;
  const markers = new Map();
  for (const [id, person] of crew) {
    const marker = new BlueMap.ObjectMarker(id);
    const model = figure(Three, id, person);
    model.name = id;
    const shadow = new Three.Mesh(new Three.CircleGeometry(.51, 20),
      new Three.MeshBasicMaterial({ color: "#172422", opacity: .36, transparent: true, depthWrite: false }));
    shadow.rotation.x = -Math.PI / 2;
    shadow.position.y = .025;
    const ring = new Three.Mesh(new Three.RingGeometry(.54, .61, 32),
      new Three.MeshBasicMaterial({ color: "#ffdb79" }));
    ring.rotation.x = -Math.PI / 2;
    ring.position.y = .03;
    const label = new BlueMap.HtmlMarker(`name-${id}`);
    label.position.y = 2.25;
    const button = frame.contentDocument.createElement("button");
    button.textContent = person.name;
    button.setAttribute("aria-label", `Open ${person.name}’s journal`);
    button.addEventListener("click", e => { e.stopPropagation(); select(id); });
    Object.assign(button.style, {
      pointerEvents: "auto", cursor: "pointer", background: person.color, color: "white",
      border: "1.5px solid white", borderRadius: "12px", padding: "3px 8px",
      font: "bold 12px system-ui", whiteSpace: "nowrap", transform: "translate(-50%,calc(-100% - 7px))",
      boxShadow: "0 2px 5px #102e2680",
    });
    label.element.append(button);
    marker.add(model, shadow, ring, label);
    viewer.markers.add(marker);
    markers.set(id, { marker, model, button, ring });
  }

  // Keep labels clear of faces in a crowd, without moving anyone's feet.
  let scheduled = false;
  function arrange() {
    if (scheduled) return;
    scheduled = true;
    frame.contentWindow.requestAnimationFrame(() => {
      scheduled = false;
      const visible = [...markers.values()].filter(m => m.button.isConnected);
      for (const { button } of visible) button.style.translate = "";
      const width = frame.clientWidth, height = frame.clientHeight;
      const labels = visible.map(({ marker, button }) => {
        const box = button.getBoundingClientRect();
        const foot = marker.position.clone().project(viewer.camera);
        const x = (1 + foot.x) * width / 2, bottom = (1 - foot.y) * height / 2;
        const top = box.bottom + 7;
        const half = Math.max(8, (bottom - top) / 4);
        return { button, box, body: { left: x - half, right: x + half, top, bottom } };
      });
      const placed = labels.map(l => l.body);
      for (const { button, box } of labels) {
        if (box.right < 0 || box.left > width || box.bottom < 0 || box.top > height) continue;
        const offsets = [0, -1, 1].map(side => side * (box.width / 2 + 20));
        const rows = [0, -1, 1, -2, -3, -4];
        outer: for (const row of rows) for (const dx of offsets) {
          const dy = row * (box.height + 4);
          const left = box.left + dx, right = box.right + dx, top = box.top + dy, bottom = box.bottom + dy;
          if (left < 3 || right > width - 3 || top < 3 || bottom > height - 3 ||
              placed.some(r => left < r.right + 3 && right > r.left - 3 && top < r.bottom + 3 && bottom > r.top - 3))
            continue;
          button.style.translate = `${dx}px ${dy}px`;
          placed.push({ left, right, top, bottom });
          break outer;
        }
      }
    });
  }
  viewer.events.addEventListener("bluemapCameraMoved", arrange);
  // Pick the same figures that are drawn above the terrain, even under leaves.
  const ray = new Three.Raycaster();
  const figures = [...markers.values()].map(m => m.model);
  let pointer;
  const doc = frame.contentDocument;
  doc.addEventListener("pointerdown", event => {
    pointer = event.isPrimary && event.button === 0 ? event : null;
  }, true);
  doc.addEventListener("pointerup", event => {
    if (event.pointerId !== pointer?.pointerId ||
        Math.hypot(pointer.clientX - event.clientX, pointer.clientY - event.clientY) > 5) return;
    pointer = null;
    if (event.target.closest("button")) return;
    ray.setFromCamera(new Three.Vector2(2 * event.clientX / frame.clientWidth - 1,
      1 - 2 * event.clientY / frame.clientHeight), viewer.camera);
    const hit = ray.intersectObjects(figures, false)[0];
    if (!hit) return;
    select(hit.object.name);
  }, true);
  return (actors, selected) => {
    const centerX = actors.reduce((sum, a) => sum + a.x, 0) / actors.length;
    const centerZ = actors.reduce((sum, a) => sum + a.z, 0) / actors.length;
    const portrait = frame.clientWidth < frame.clientHeight;
    for (const a of actors) {
      const { marker, model, button, ring } = markers.get(a.id);
      marker.position.set(a.x, a.y, a.z);
      const offset = portrait ? centerZ - a.z : centerX - a.x;
      model.rotation.y = (portrait ? -Math.PI / 2 : 0) + Math.sign(offset) * .28;
      ring.visible = selected === a.id;
      button.style.outline = ring.visible ? "3px solid #ffdb79" : "";
      button.title = `${crew.get(a.id).name} · ${a.action} · ${a.result}\n${supplies(a)}\n` +
        `${a.source} · ${decisionLabel(a)}`;
    }
    viewer.redraw();
    arrange();
  };
}
