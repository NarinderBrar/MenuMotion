// One way to call the local API from every Studio page. Reuses the workspace
// helper so writes always carry the local-request header and an idempotency key.
export { ApiError, request } from "../workspace/logic.ts";
