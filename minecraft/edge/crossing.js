import { DurableObject } from "cloudflare:workers";

const REFRESH_INTERVAL = 60_000;
const MIN_SYNC_INTERVAL = 1_000;

// One private instance. Use fresh keys, never the pilot's snapshot or command queue.
export class Crossing extends DurableObject {
  latest() {
    return this.ctx.storage.kv.get("markers")?.feed ?? null;
  }

  sync(feed) {
    const now = Date.now();
    const { kv } = this.ctx.storage;
    const previous = kv.get("markers");
    if (previous && now - previous.received < MIN_SYNC_INTERVAL) return { error: 429 };
    if (feed.time > now + 60_000) return { error: 400 };
    if (previous && feed.time < previous.feed.time) return { error: 409 };
    kv.put("markers", { received: now, feed });

    // Reserve one refresh, even when Atlas is unavailable. The plugin reports
    // observed flags, but only the Python writer can change the desired flags.
    const cached = kv.get("controls");
    if (cached && now < cached.next) return { desired: cached.desired };
    const refresh = crypto.randomUUID();
    const desired = cached?.desired;
    kv.put("controls", { desired, refresh, next: now + REFRESH_INTERVAL });
    return { desired, refresh };
  }

  remember({ paused, modelOff }, refresh) {
    const { kv } = this.ctx.storage;
    // A delayed status read must never undo a newer owner command.
    if (refresh && kv.get("controls")?.refresh !== refresh) return kv.get("controls")?.desired;
    const desired = { paused, modelOff };
    kv.put("controls", { desired, next: Date.now() + REFRESH_INTERVAL });
    return desired;
  }
}
