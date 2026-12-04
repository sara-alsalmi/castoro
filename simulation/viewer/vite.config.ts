import { defineConfig, type Plugin } from "vite";
import react from "@vitejs/plugin-react";
import { mkdirSync, writeFileSync } from "node:fs";
import { resolve } from "node:path";

/** Dev only: POST a canvas dataURL to /__shot?name=x -> outputs/viewer/<run>/<x>.png (repo root). */
function screenshots(): Plugin {
  return {
    name: "takween-screenshots",
    apply: "serve",
    configureServer(server) {
      server.middlewares.use("/__shot", (req, res) => {
        const url = new URL(req.url ?? "", "http://x");
        const name = (url.searchParams.get("name") ?? "shot").replace(/[^\w-]/g, "_");
        const run = (url.searchParams.get("run") ?? "dev").replace(/[^\w-]/g, "_");
        const chunks: Buffer[] = [];
        req.on("data", (c: Buffer) => chunks.push(c));
        req.on("end", () => {
          const data = Buffer.concat(chunks).toString().replace(/^data:image\/png;base64,/, "");
          const dir = resolve(__dirname, "../../outputs/viewer", run);
          mkdirSync(dir, { recursive: true });
          const file = resolve(dir, `${name}.png`);
          writeFileSync(file, Buffer.from(data, "base64"));
          res.end(file);
        });
      });
    },
  };
}

export default defineConfig({
  plugins: [react(), screenshots()],
  server: { port: 5173, strictPort: true },
  build: { target: "es2022", chunkSizeWarningLimit: 2500 },
});
