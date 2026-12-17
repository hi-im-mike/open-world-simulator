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
    `);
  }

  latest() {
    return this.sql.exec("SELECT body FROM snapshot").toArray()[0]?.body ?? null;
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
