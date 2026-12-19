import { spawn } from "node:child_process";
import { existsSync } from "node:fs";
import path from "node:path";
import { fileURLToPath } from "node:url";

const root = path.dirname(fileURLToPath(import.meta.url));
const repository = path.resolve(root, "../../..");
const linuxLibraries = path.join(
  repository,
  ".cache/s5-linux-libs/usr/lib/x86_64-linux-gnu",
);
const child = spawn(
  "uv",
  [
    "run",
    "--locked",
    "--with",
    "playwright==1.56.0",
    "python",
    path.join(root, "run.py"),
    ...process.argv.slice(2),
  ],
  {
    cwd: repository,
    stdio: "inherit",
    env: {
      ...process.env,
      UV_CACHE_DIR: path.join(repository, ".cache/uv"),
      PLAYWRIGHT_BROWSERS_PATH:
        process.env.PLAYWRIGHT_BROWSERS_PATH ??
        path.join(repository, ".cache/ms-playwright"),
      PYTHONPATH: "",
      PYTHONNOUSERSITE: "1",
      ...(process.platform === "linux" && existsSync(linuxLibraries)
        ? {
            LD_LIBRARY_PATH: [linuxLibraries, process.env.LD_LIBRARY_PATH]
              .filter(Boolean)
              .join(":"),
          }
        : {}),
    },
  },
);
child.on("error", (error) => {
  console.error(error);
  process.exitCode = 1;
});
child.on("exit", (code) => {
  process.exitCode = code ?? 1;
});
