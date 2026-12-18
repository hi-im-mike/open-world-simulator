// Portable, DOM-free controller: fetch exactly one chosen frame, never prefetch.
export function player(read, draw, onError) {
  let generation = 0, timer, turn = 0, total = 0, playing = false, speed = 1;
  let request;

  async function seek(n, autoplay = false) {
    clearTimeout(timer);
    request?.abort();
    request = new AbortController();
    const id = ++generation;
    try {
      const frame = await read(n, request.signal);
      if (id !== generation) return;
      if (frame.turn !== n || !Number.isInteger(frame.total) || n < 0 || n > frame.total)
        throw new Error("Invalid replay position");
      turn = n;
      total = frame.total;
      playing = autoplay && turn < total;
      draw(frame, playing, speed);
      if (playing) timer = setTimeout(() => seek(turn + 1, true), 2200 / speed);
    } catch (error) {
      if (id === generation) {
        playing = false;
        onError(error);
      }
    }
  }
  function pause() {
    ++generation;
    clearTimeout(timer);
    request?.abort();
    playing = false;
  }
  return {
    seek, pause,
    step: delta => seek(Math.max(0, Math.min(turn + delta, total))),
    toggle: () => seek(!playing && turn === total ? 0 : turn, !playing),
    faster() {
      speed = speed === 4 ? 1 : speed * 2;
      return seek(turn, playing);
    }
  };
}
