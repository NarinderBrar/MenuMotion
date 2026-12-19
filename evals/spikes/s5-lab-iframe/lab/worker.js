self.onmessage = (event) => {
  const data = event.data;
  if (!data || data.type !== "ping" || typeof data.value !== "number") {
    self.postMessage({ type: "error", reason: "bad schema" });
    return;
  }
  // Pure compute only; no DOM/cookies/network assumptions.
  self.postMessage({ type: "pong", value: data.value + 1 });
};
