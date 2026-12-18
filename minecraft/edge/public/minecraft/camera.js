// BlueMap's perspective FOV is 75°. Leave room around the outermost
// explorers for the labels and for foreshortening on the near bank.
export function framing(actors, aspect) {
  const midpoint = axis => {
    const values = actors.map(a => a[axis]);
    return (Math.min(...values) + Math.max(...values)) / 2;
  };
  const x = midpoint("x"), y = midpoint("y") + 1, z = midpoint("z");
  const portrait = aspect < 1;
  const width = Math.max(...actors.map(a => Math.abs(portrait ? a.z - z : a.x - x)));
  const depth = Math.max(...actors.map(a => Math.abs(portrait ? a.x - x : a.z - z)));
  const distance = actors.length === 1 ? 10 : Math.max(15, (width + 5) / (0.7 * aspect), (depth + 5) / 0.65);
  return { x, y, z, distance, angle: portrait ? 0.23 : 0.32, rotation: portrait ? Math.PI / 2 : 0 };
}

export function aim(bluemap, view) {
  const { x, y, z, distance, angle, rotation } = view;
  const viewer = bluemap.mapViewer;
  const controls = viewer.controlsManager;
  // BlueMap 5.16 raycasts from Y=300 only as far as zero. Its height
  // control otherwise overwrites the target every frame on this Y=-61 save.
  bluemap.mapControls.mapHeight.getSuggestedHeight = () => y;
  controls.position.set(x, y, z);
  Object.assign(controls, { distance, angle, rotation });
  viewer.loadMapArea(x, z);
}
