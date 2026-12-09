import { defineConfig, type Plugin } from "vite";
import react from "@vitejs/plugin-react";
import { existsSync, mkdirSync, writeFileSync } from "node:fs";
import { resolve } from "node:path";
import { spawn, type ChildProcess } from "node:child_process";
import { connect } from "node:net";

const AGENT_PORT = 8765;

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

/** Dev only: start the MOC agent server (python -m agent.server, repo .venv) unless one already listens on
 *  AGENT_PORT. TAKWEEN_AGENT=off skips it; TAKWEEN_AGENT=offline starts it without Claude. */
function agentServer(): Plugin {
  let child: ChildProcess | null = null;
  return {
    name: "takween-agent-server",
    apply: "serve",
    configureServer(server) {
      const mode = process.env.TAKWEEN_AGENT ?? "";
      if (mode === "off") return;
      const repo = resolve(__dirname, "../..");
      const py = [".venv/Scripts/python.exe", ".venv/bin/python"].map((p) => resolve(repo, p)).find(existsSync) ?? "python";
      const sock = connect(AGENT_PORT, "127.0.0.1");
      sock.on("connect", () => { sock.destroy(); console.log(`[agent] already running on ${AGENT_PORT}`); });
      sock.on("error", () => {
        const args = ["-m", "agent.server", "--port", String(AGENT_PORT), ...(mode === "offline" ? ["--offline"] : [])];
        child = spawn(py, args, { cwd: repo, stdio: ["ignore", "pipe", "pipe"], env: { ...process.env, PYTHONIOENCODING: "utf-8" } });
        const out = (b: Buffer) => b.toString().split(/\r?\n/).filter(Boolean).forEach((l) => console.log(`[agent] ${l}`));
        child.stdout?.on("data", out);
        child.stderr?.on("data", out);
        child.on("exit", (code) => { if (code) console.log(`[agent] server exited (${code})`); child = null; });
      });
      server.httpServer?.on("close", () => child?.kill());
      process.on("exit", () => child?.kill());
    },
  };
}

/** Same paths as the hosted site (vercel.json): "/" is the landing page, the app is served at /app. */
function sitePaths(): Plugin {
  return {
    name: "castoro-site-paths",
    apply: "serve",
    configureServer(server) {
      server.middlewares.use((req, res, next) => {
        const [path, query] = (req.url ?? "").split("?");
        if (path === "/") { res.statusCode = 307; res.setHeader("Location", "/site/index.html"); res.end(); return; }
        if (path === "/app") req.url = "/" + (query ? `?${query}` : "");
        next();
      });
    },
  };
}

export default defineConfig({
  plugins: [sitePaths(), react(), screenshots(), agentServer()],
  server: {
    port: 5173,
    strictPort: true,
    proxy: { "/api/agent": { target: `http://127.0.0.1:${AGENT_PORT}`, changeOrigin: false } },
  },
  build: { target: "es2022", chunkSizeWarningLimit: 2500 },
});
