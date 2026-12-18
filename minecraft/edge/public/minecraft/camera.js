// BlueMap's perspective FOV is 75°. Keep a margin for bodies and labels.
const slope = Math.tan(75 * Math.PI / 360) * .8;

export function framing(actors, aspect) {
  const midpoint = axis => {
    const values = actors.map(a => a[axis]);
    return (Math.min(...values) + Math.max(...values)) / 2;
  };
  const x = midpoint("x"), y = midpoint("y") + 1, z = midpoint("z");
  const portrait = aspect < 1;
  const rotation = portrait ? Math.PI / 2 : 0;
  // BlueMap clamps its orbit radius to at least five blocks.
  if (actors.length === 1) return { x, y, z, distance: 5, angle: 1.13, rotation };
  // At this tilt a higher explorer is both closer and higher in the frame.
  // Solve both perspective bounds for each pair of feet and name tag.
  const angle = portrait ? .54 : .67;
  const sin = Math.sin(angle), cos = Math.cos(angle);
  let distance = 12;
  for (const actor of actors) {
    const across = portrait ? actor.z - z : actor.x - x;
    const forward = portrait ? actor.x - x : z - actor.z;
    for (const height of [actor.y - y, actor.y + 2.25 - y]) {
      const up = forward * cos + height * sin;
      const depth = Math.max((Math.abs(across) + 2) / aspect, Math.abs(up) + 2) / slope;
      distance = Math.max(distance, depth - forward * sin + height * cos);
    }
  }
  return { x, y, z, distance, angle, rotation };
}

// Panning parks the camera. While following one explorer, keep the user's
// zoom and orbit as the explorer moves. A fresh selection resets the view.
export function follow(actors, aspect, controls, last) {
  const view = framing(actors, aspect);
  if (!last) return view;
  if (controls.position.x !== last.x || controls.position.z !== last.z) return null;
  for (const key of ["distance", "rotation", "angle"]) {
    if (actors.length === 1) view[key] = controls[key];
    else if (controls[key] !== last[key]) return null;
  }
  return Object.keys(view).every(key => view[key] === last[key]) ? null : view;
}

export function aim(bluemap, view) {
  const { x, y, z, distance, angle, rotation } = view;
  const viewer = bluemap.mapViewer;
  const controls = viewer.controlsManager;
  // BlueMap 5.16 resets the target height every frame. Use the actual
  // tracked elevation even in caves and above its terrain raycast.
  bluemap.mapControls.mapHeight.getSuggestedHeight = () => y;
  if (distance > bluemap.mapControls.maxDistance) bluemap.mapControls.maxDistance = distance;
  controls.position.set(x, y, z);
  Object.assign(controls, { distance, angle, rotation });
  viewer.loadMapArea(x, z);
}
