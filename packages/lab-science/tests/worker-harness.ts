import { parentPort } from "node:worker_threads";

// Execute the real worker entry in an isolated thread, bridging only the browser
// message interface. The model/handler are not duplicated by the harness.
const port = parentPort!;
const scope = globalThis as unknown as {
  onmessage: (event: { data: unknown }) => void;
  postMessage: (reply: unknown) => void;
};
scope.postMessage = (reply) => port.postMessage(reply);
await import("../../../apps/studio/lab/science-worker.ts");
port.on("message", (data: unknown) => scope.onmessage({ data }));
