import { ApiError } from "../api.ts";

// The shared request helper generates a fresh key. These two creation calls
// need the saved key so a lost response can be retried even after a reload.
export async function createWithKey<T>(
  url: string,
  body: unknown,
  key: string,
): Promise<T> {
  const response = await fetch(url, {
    method: "POST",
    cache: "no-store",
    headers: {
      "Content-Type": "application/json",
      "X-MenuMotion-Local-Request": "1",
      "Idempotency-Key": key,
    },
    body: JSON.stringify(body),
  });
  const payload = await response.json();
  if (!response.ok)
    throw new ApiError(response.status, payload.detail ?? payload);
  return payload as T;
}
