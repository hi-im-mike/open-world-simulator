import { DurableObject } from "cloudflare:workers";

const COMMAND_TTL = 120_000;
const MAX_PENDING = 4;
const MIN_SYNC_INTERVAL = 1_000;

// One private instance per world. Only the Worker has a binding to it.
export class Crossing extends DurableObject {
  constructor(ctx, env) {
    super(ctx, env);
    this.sql = ctx.storage.sql;
    this.sql.exec(`
      CREATE TABLE IF NOT EXISTS snapshot (
        id INTEGER PRIMARY KEY CHECK (id = 1), received INTEGER NOT NULL, body TEXT NOT NULL
      );
      CREATE TABLE IF NOT EXISTS pending (
        id INTEGER PRIMARY KEY, action TEXT NOT NULL, expires INTEGER NOT NULL
      );
      CREATE TABLE IF NOT EXISTS pilot (
        id INTEGER PRIMARY KEY CHECK (id = 1), grant_id TEXT NOT NULL,
        used INTEGER NOT NULL, next_at INTEGER NOT NULL, version INTEGER NOT NULL
      );
    `);
  }

  latest() {
    return this.sql.exec("SELECT body FROM snapshot").toArray()[0]?.body ?? null;
  }

  // One non-renewing allowance across restarts, redeploys and concurrent requests.
  // Spend a slot before inference, even if the provider or client later times out.
  reserve(grant, calls, end, version) {
    return this.ctx.storage.transactionSync(() => {
      const now = Date.now();
      const [row] = this.sql.exec("SELECT * FROM pilot").toArray();
      if (row && (row.grant_id !== grant || version <= row.version || now < row.next_at)) return false;
      const used = row?.used ?? 0;
      if (used >= calls || now >= end) return false;
      const interval = Math.max(30_000, Math.floor((end - now) / (calls - used)));
      this.sql.exec("INSERT OR REPLACE INTO pilot VALUES (1, ?, ?, ?, ?)",
        grant, used + 1, now + interval, version);
      return true;
    });
  }

  enqueue(action) {
    const now = Date.now();
    return this.ctx.storage.transactionSync(() => {
      this.sql.exec("DELETE FROM pending WHERE expires <= ?", now);
      if (this.sql.exec("SELECT count(*) AS n FROM pending").one().n >= MAX_PENDING) return false;
      this.sql.exec("INSERT INTO pending (action, expires) VALUES (?, ?)", action, now + COMMAND_TTL);
      return true;
    });
  }

  sync(body) {
    const now = Date.now();
    return this.ctx.storage.transactionSync(() => {
      const previous = this.sql.exec("SELECT received FROM snapshot").toArray()[0];
      if (previous && now - previous.received < MIN_SYNC_INTERVAL) return { throttled: true };
      this.sql.exec("INSERT OR REPLACE INTO snapshot VALUES (1, ?, ?)", now, body);
      this.sql.exec("DELETE FROM pending WHERE expires <= ?", now);
      // At most once: the plugin does not send acknowledgements.
      const [command] = this.sql.exec(`
        DELETE FROM pending WHERE id = (SELECT min(id) FROM pending) RETURNING action
      `).toArray();
      return { action: command?.action ?? null };
    });
  }
}
