import http from "node:http";
import { readFile } from "node:fs/promises";
import path from "node:path";
import { fileURLToPath } from "node:url";
import { LAB_ORIGIN, HOST_ORIGIN } from "./protocol.mjs";

const root = path.dirname(fileURLToPath(import.meta.url));
const reports = [];

const mime = {
  ".html": "text/html; charset=utf-8",
  ".js": "text/javascript; charset=utf-8",
  ".mjs": "text/javascript; charset=utf-8",
  ".json": "application/json; charset=utf-8",
  ".css": "text/css; charset=utf-8",
};

function labCsp() {
  return [
    "default-src 'none'",
    "base-uri 'none'",
    "form-action 'none'",
    `frame-ancestors ${HOST_ORIGIN}`,
    "script-src 'self'",
    "worker-src 'self'",
    "style-src 'self'",
    "img-src 'self' data: blob:",
    "connect-src 'self'",
    "font-src 'self'",
  ].join("; ");
}

async function serve(dir, req, res, extraHeaders = {}) {
  const url = new URL(req.url, `http://${req.headers.host}`);
  if (req.method === "OPTIONS") {
    res.writeHead(204, extraHeaders);
    return res.end();
  }
  if (req.method === "POST" && url.pathname === "/report") {
    const chunks = [];
    let size = 0;
    for await (const chunk of req) {
      size += chunk.length;
      if (size > 65536) {
        res.writeHead(413);
        return res.end();
      }
      chunks.push(chunk);
    }
    let body;
    try {
      body = JSON.parse(Buffer.concat(chunks).toString("utf8"));
    } catch {
      res.writeHead(400);
      return res.end("invalid JSON");
    }
    reports.push(body);
    console.log(JSON.stringify(body));
    res.writeHead(204, extraHeaders);
    return res.end();
  }
  if (req.method === "GET" && url.pathname === "/reports") {
    res.writeHead(200, { "content-type": mime[".json"], ...extraHeaders });
    return res.end(JSON.stringify(reports, null, 2));
  }
  const rel = url.pathname === "/" ? "/index.html" : url.pathname;
  const base = path.join(root, dir);
  const file =
    rel === "/protocol.mjs"
      ? path.join(root, "protocol.mjs")
      : path.resolve(base, "." + rel);
  if (rel !== "/protocol.mjs" && !file.startsWith(base + path.sep)) {
    res.writeHead(403);
    return res.end("forbidden");
  }
  try {
    const data = await readFile(file);
    res.writeHead(200, {
      "content-type": mime[path.extname(file)] || "application/octet-stream",
      "cache-control": "no-store",
      ...extraHeaders,
    });
    res.end(data);
  } catch {
    res.writeHead(404);
    res.end("not found");
  }
}

const lab = http.createServer((req, res) =>
  serve("lab", req, res, {
    "content-security-policy": labCsp(),
    "x-content-type-options": "nosniff",
  }),
);
const host = http.createServer((req, res) =>
  serve("host", req, res, {
    "content-security-policy": `default-src 'none'; base-uri 'none'; frame-src ${LAB_ORIGIN}; script-src 'self'; connect-src 'self'; style-src 'self'`,
    "x-content-type-options": "nosniff",
  }),
);

await Promise.all(
  [lab, host].map(
    (server, index) =>
      new Promise((resolve, reject) => {
        server.once("error", reject);
        server.listen(4180 + index, "127.0.0.1", resolve);
      }),
  ),
);
console.error(`Lab ${LAB_ORIGIN}  Host ${HOST_ORIGIN}`);
console.log(
  JSON.stringify({ type: "ready", lab: LAB_ORIGIN, host: HOST_ORIGIN }),
);

if (process.argv.includes("--once")) {
  const want = Number(process.argv[process.argv.indexOf("--once") + 1] || "1");
  const started = Date.now();
  const timer = setInterval(() => {
    if (reports.length >= want || Date.now() - started > 120000) {
      clearInterval(timer);
      console.log("__REPORTS__" + JSON.stringify(reports));
      lab.close();
      host.close();
    }
  }, 250);
}
