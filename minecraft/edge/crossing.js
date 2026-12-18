import { DurableObject } from "cloudflare:workers";

const REFRESH_INTERVAL = 60_000;
const MIN_SYNC_INTERVAL = 1_000;

// One private instance. Use fresh keys, never the pilot's snapshot or command queue.
export class Crossing extends DurableObject {
  latest() {
    const { kv } = this.ctx.storage;
    const feed = kv.get("markers")?.feed;
    const journal = kv.get("controls")?.journal;
    return feed && journal?.length ? { ...feed, journal } : feed ?? null;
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
    kv.put("controls", { desired, refresh, next: now + REFRESH_INTERVAL, journal: cached?.journal });
    return { desired, refresh };
  }

  remember({ paused, modelOff }, refresh, journal) {
    const { kv } = this.ctx.storage;
    const cached = kv.get("controls");
    // A delayed status read must never undo a newer owner command.
    if (refresh && cached?.refresh !== refresh) return cached?.desired;
    const desired = { paused, modelOff };
    kv.put("controls", { desired, next: Date.now() + REFRESH_INTERVAL, journal: journal ?? cached?.journal });
    return desired;
  }
}
