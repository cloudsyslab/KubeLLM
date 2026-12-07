import tailwindcss from "@tailwindcss/vite";
import react from "@vitejs/plugin-react";
import { defineConfig, loadEnv } from "vite";
import { selectDataMode } from "./src/api/dataMode.ts";

// FastAPI serves the built app from operator_ui/web/dist. Assets resolve from the
// site root so deep links such as /models/<id> load correctly.
export default defineConfig(({ mode }) => {
  const env = loadEnv(mode, ".", ["VITE_OPERATOR_DATA", "KUBELLM_UI_API_ORIGIN"]);
  // Fail on typos instead of accidentally serving a simulated console.
  selectDataMode(env.VITE_OPERATOR_DATA);
  const apiProxy = {
    "/api": {
      target: env.KUBELLM_UI_API_ORIGIN || "http://127.0.0.1:8787",
      // The backend validates the browser's Origin against its Host for writes.
      changeOrigin: false,
    },
  };
  return {
    plugins: [react(), tailwindcss()],
    base: "/",
    resolve: {
      alias: { "@": decodeURIComponent(new URL("./src", import.meta.url).pathname) },
    },
    server: { proxy: apiProxy },
    preview: { proxy: apiProxy },
    build: {
      outDir: "dist",
      emptyOutDir: true,
      // The fixture snapshot is its own lazily loaded chunk of recorded data.
      chunkSizeWarningLimit: 900,
    },
  };
});
