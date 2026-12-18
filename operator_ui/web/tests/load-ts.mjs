import { fileURLToPath } from "node:url";
import { createServer } from "vite";

// Use Vite's TypeScript transform on supported Node versions, including Node 20.
export async function loadTypeScript(path) {
  const vite = await createServer({
    root: fileURLToPath(new URL("..", import.meta.url)),
    server: { middlewareMode: true },
    appType: "custom",
    logLevel: "silent",
  });
  try {
    return await vite.ssrLoadModule(path);
  } finally {
    await vite.close();
  }
}
