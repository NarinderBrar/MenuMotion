import { runRequest } from "../../../packages/lab-science/src/protocol.ts";

// Dedicated built module worker; no Blob, dynamic code, fetch or UI integration.
const scope = globalThis as unknown as {
  onmessage: (event: MessageEvent<unknown>) => void;
  postMessage: (reply: unknown) => void;
};
scope.onmessage = ({ data }) => scope.postMessage(runRequest(data));
