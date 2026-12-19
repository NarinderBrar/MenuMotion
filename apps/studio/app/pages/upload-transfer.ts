import { messages, progressPercent } from "./upload-logic.ts";

export async function hashFile(file: Blob): Promise<string> {
  const hash = await crypto.subtle.digest("SHA-256", await file.arrayBuffer());
  return (
    "sha256:" +
    Array.from(new Uint8Array(hash), (byte) =>
      byte.toString(16).padStart(2, "0"),
    ).join("")
  );
}

export function transferFile(
  url: string,
  file: Blob,
  onProgress: (percent: number) => void,
) {
  const xhr = new XMLHttpRequest();
  const done = new Promise<void>((resolve, reject) => {
    xhr.open("PUT", url);
    xhr.timeout = 10000;
    xhr.setRequestHeader("Content-Type", "application/octet-stream");
    xhr.upload.onprogress = (event) => {
      if (event.lengthComputable)
        onProgress(progressPercent(event.loaded, event.total));
    };
    xhr.onload = () =>
      xhr.status >= 200 && xhr.status < 300
        ? resolve()
        : reject(new Error(messages.transferFailed));
    xhr.onerror = xhr.ontimeout = () =>
      reject(new Error(messages.transferInterrupted));
    xhr.onabort = () => reject(new Error(messages.transferPaused));
    xhr.send(file);
  });
  return { done, abort: () => xhr.abort() };
}
