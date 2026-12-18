import { createServer as createHttpServer } from "node:http";
import { once } from "node:events";
import { test } from "node:test";
import assert from "node:assert/strict";
import { createServer as createViteServer } from "vite";

test("development proxy preserves the browser origin for live login and reports an unavailable backend", async () => {
  const backend = createHttpServer((request, response) => {
    response.writeHead(200, { "content-type": "application/json" });
    response.end(JSON.stringify({ host: request.headers.host, origin: request.headers.origin, path: request.url }));
  });
  backend.listen(0, "127.0.0.1");
  await once(backend, "listening");
  const previousTarget = process.env.KUBELLM_UI_API_ORIGIN;
  process.env.KUBELLM_UI_API_ORIGIN = `http://127.0.0.1:${backend.address().port}`;
  let vite;
  try {
    vite = await createViteServer({ logLevel: "silent", server: { host: "127.0.0.1", port: 0 } });
    await vite.listen();
    const origin = `http://127.0.0.1:${vite.httpServer.address().port}`;
    const login = await fetch(`${origin}/api/login`, { method: "POST", headers: { Origin: origin } });
    assert.equal(login.status, 200);
    assert.deepEqual(await login.json(), { host: new URL(origin).host, origin, path: "/api/login" });

    await new Promise((resolve, reject) => backend.close((error) => error ? reject(error) : resolve()));
    const unavailable = await fetch(`${origin}/api/session`);
    assert.equal(unavailable.status, 502);
  } finally {
    if (previousTarget === undefined) delete process.env.KUBELLM_UI_API_ORIGIN;
    else process.env.KUBELLM_UI_API_ORIGIN = previousTarget;
    await vite?.close();
    if (backend.listening) await new Promise((resolve) => backend.close(resolve));
  }
});
