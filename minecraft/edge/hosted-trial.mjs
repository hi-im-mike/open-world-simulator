// Maven integration fixture. Only ephemeral test material, a loopback TLS listener
// and the dry-run Worker bundle. All model egress is intercepted by Miniflare.
import { execFileSync } from "node:child_process";
import { createServer } from "node:https";
import { readFileSync } from "node:fs";
import { Miniflare, Response } from "miniflare";

const bundle = readFileSync("../target/hosted/worker.js", "utf8");
const fixture = JSON.parse(execFileSync("python3", ["-B", "-c", `
from world_adapter.test_pilot import PilotTest, pilot, json, os
test = PilotTest()
test.setUp()
test.config.update(token=os.environ["TEST_TOKEN"], world="minecraft:" + os.environ["TEST_WORLD"])
print(json.dumps({"CROSSING_HOSTED":json.dumps(test.config),
                  **pilot.prepay(test.store, test.config, 795, 5, test.end)}))
`], { cwd: "../.." }));
const name = "trial";
let calls = 0;
const mf = new Miniflare({
  cf: false, enableDevRegistry: false, telemetry: { enabled: false },
  workers: [{
    config: {
      name, compatibilityDate: "2026-12-17",
      manifest: { mainModule: "worker.js", modules: { "worker.js": { type: "esm", contents: bundle } } },
      exports: { Crossing: { type: "durable-object", storage: "sqlite" } },
      env: {
        CROSSING: { type: "durable-object", worker: name, exportName: "Crossing" },
        CROSSING_SYNC_SECRET: { type: "text", value: crypto.randomUUID() },
        CROSSING_HOSTED: { type: "text", value: fixture.CROSSING_HOSTED },
        CROSSING_MODEL: { type: "text", value: fixture.CROSSING_MODEL },
      },
    },
    dev: { outboundService: { type: "fetcher", async handler(request) {
      const body = await request.json();
      const view = JSON.parse(body.messages[1].content);
      const task = process.env.TEST_TASK;
      const patron = { INSPECT: "Fortuna", STOCK: "Aurum" }[task];
      if (request.url !== "https://fixture.openai.azure.com/openai/v1/chat/completions"
          || !patron || !view.task.includes(task) || view.inspiration.from !== patron
          || !view.labels[1].includes("Scout")) return new Response(null, { status: 400 });
      calls++;
      return Response.json({ model: "gpt-5.4-nano", choices: [
        { finish_reason: "stop", message: { content: '{"choice":1}' } },
      ] });
    } } },
  }],
});
await mf.ready;
const pem = execFileSync("openssl", ["req", "-x509", "-newkey", "rsa:2048", "-nodes",
  "-subj", "/CN=localhost", "-addext", "subjectAltName=IP:127.0.0.1", "-days", "1",
  "-keyout", "-", "-out", "-"], { encoding: "utf8", stdio: ["ignore", "pipe", "ignore"] });
const cert = pem.match(/-----BEGIN CERTIFICATE-----[^-]+-----END CERTIFICATE-----/)[0];
const server = createServer({ key: pem, cert }, async (req, res) => {
  const chunks = [];
  for await (const chunk of req) chunks.push(chunk);
  const response = await mf.dispatchFetch("https://crossing-sync.mikegulik.com" + req.url, {
    method: req.method, headers: { authorization: req.headers.authorization, "content-type": req.headers["content-type"] },
    body: Buffer.concat(chunks),
  });
  console.error(`Local TLS trial: HTTP ${response.status}, ${calls} simulated model call(s)`);
  res.writeHead(response.status, { "Transfer-Encoding": "chunked" });
  res.end(await response.text());
  server.close(async () => {
    await mf.dispose();
    process.exitCode = calls === 1 ? 0 : 1;
  });
});
server.listen(0, "127.0.0.1", () => {
  console.log(server.address().port + " " + Buffer.from(cert).toString("base64"));
});
setTimeout(() => process.exit(1), 20_000).unref();
