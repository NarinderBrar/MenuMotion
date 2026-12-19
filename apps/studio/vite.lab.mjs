import { defineConfig } from "vite";
import react from "@vitejs/plugin-react";
import tailwindcss from "@tailwindcss/vite";
import { fileURLToPath } from "node:url";
const local = (path) => fileURLToPath(new URL(path, import.meta.url));
export default defineConfig({
  root: local("./lab"),
  base: "/",
  publicDir: false,
  plugins: [react(), tailwindcss()],
  build: {
    outDir: local("./dist/lab"),
    emptyOutDir: true,
    modulePreload: false,
    rollupOptions: {
      input: {
        lab: local("./lab/index.html"),
        generated: local("./lab/generated.html"),
        worker: local("./lab/worker.ts"),
        science: local("./lab/science-worker.ts"),
        reviewed: local("./lab/reviewed-worker.ts"),
      },
      output: {
        entryFileNames: (chunk) =>
          chunk.name === "reviewed"
            ? "reviewed-worker.js"
            : chunk.name === "worker"
              ? "worker.js"
              : chunk.name === "science"
                ? "science-worker.js"
                : "assets/[name]-[hash].js",
      },
    },
  },
});
