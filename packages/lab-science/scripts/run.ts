import { runRequest } from "../src/protocol.ts";

// One JSON request on stdin, one JSON reply on stdout. CPU-pool callers provide
// process limits externally; input and model work are also bounded here.
const MAX_INPUT_BYTES = 16384;
try {
  const chunks: Buffer[] = [];
  let size = 0;
  for await (const chunk of process.stdin) {
    const bytes = Buffer.from(chunk as Uint8Array);
    size += bytes.byteLength;
    if (size > MAX_INPUT_BYTES) throw new RangeError("input too large");
    chunks.push(bytes);
  }
  const reply = runRequest(JSON.parse(Buffer.concat(chunks).toString("utf8")));
  process.stdout.write(JSON.stringify(reply) + "\n");
  if (!reply.ok) process.exitCode = 1;
} catch {
  process.stdout.write(
    JSON.stringify({ id: null, ok: false, error: "invalid_request" }) + "\n",
  );
  process.exitCode = 1;
}
