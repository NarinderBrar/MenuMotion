const form = document.getElementById("upload-form");
const title = document.getElementById("project-title");
const files = document.getElementById("files");
const uploadButton = document.getElementById("upload");
const status = document.getElementById("upload-status");
const list = document.getElementById("file-progress");
const newButton = document.getElementById("new-project");
const storageKey = "menumotion-synthetic-upload-v1";
let session;
try {
  session = JSON.parse(sessionStorage.getItem(storageKey) || "null");
} catch {
  sessionStorage.removeItem(storageKey);
}
if (!session || session.version !== 1) {
  session = {
    version: 1,
    key: crypto.randomUUID(),
    project: null,
    entries: {},
  };
}
function save() {
  sessionStorage.setItem(storageKey, JSON.stringify(session));
}
if (session.project) {
  title.value = session.title;
  title.disabled = true;
  status.textContent =
    "Reselect your files to resume this project. Verified files will not be uploaded again.";
  newButton.hidden = false;
}
if (session.preferences) {
  document.getElementById("audience").value = session.preferences.audience;
  document.getElementById("duration").value = String(
    session.preferences.duration_seconds,
  );
  document.getElementById("include-lab").checked =
    session.preferences.include_lab;
  for (const id of ["audience", "duration", "include-lab"])
    document.getElementById(id).disabled = true;
}
let busy = false;
const rows = [];

async function api(path, body, key) {
  const response = await fetch(path, {
    method: "POST",
    headers: {
      "Content-Type": "application/json",
      "X-MenuMotion-Local-Request": "1",
      ...(key ? { "Idempotency-Key": key } : {}),
    },
    body: JSON.stringify(body || {}),
  });
  const result = await response.json();
  if (!response.ok)
    throw new Error(
      typeof result.detail === "string"
        ? result.detail
        : "The request failed. Check the file and try again.",
    );
  return result;
}

function sendFile(url, file, row) {
  return new Promise((resolve, reject) => {
    const request = new XMLHttpRequest();
    row.request = request;
    request.open("PUT", url);
    request.timeout = 10000;
    request.setRequestHeader("Content-Type", "application/octet-stream");
    request.upload.onprogress = (event) => {
      if (event.lengthComputable)
        row.progress.value = Math.round((event.loaded / event.total) * 100);
    };
    request.onload = () =>
      request.status >= 200 && request.status < 300
        ? resolve()
        : reject(
            new Error(
              "File transfer failed. Retry to send the same file again.",
            ),
          );
    request.onerror = request.ontimeout = () =>
      reject(
        new Error("Transfer interrupted. Retry to send the same file again."),
      );
    request.onabort = () =>
      reject(new Error("Transfer paused. Retry to send the same file again."));
    request.send(file);
  });
}

async function run(row) {
  if (row.running || row.done) return;
  row.running = true;
  row.retry.hidden = true;
  row.pause.hidden = true;
  row.message.textContent = "Checking file…";
  try {
    const bytes = await row.file.arrayBuffer();
    const hash = await crypto.subtle.digest("SHA-256", bytes);
    const sha256 =
      "sha256:" +
      Array.from(new Uint8Array(hash), (byte) =>
        byte.toString(16).padStart(2, "0"),
      ).join("");
    const fingerprint = JSON.stringify([row.file.name, row.file.size, sha256]);
    let entry = session.entries[fingerprint];
    if (!entry) {
      entry = { key: crypto.randomUUID(), preferences: row.preferences };
      session.entries[fingerprint] = entry;
      save();
    }
    const ticket = entry.id
      ? await api(`/v1/uploads/${entry.id}/retry`)
      : await api(
          `/v1/projects/${session.project}/uploads`,
          {
            filename: row.file.name,
            sha256,
            size_bytes: row.file.size,
            preferences: entry.preferences,
          },
          entry.key,
        );
    entry.id = ticket.upload.id;
    save();
    if (ticket.upload.status !== "complete") {
      row.message.textContent = "Uploading…";
      row.pause.hidden = false;
      await sendFile(ticket.upload_url, row.file, row);
      row.pause.hidden = true;
      row.message.textContent = "Verifying checksum and size…";
      await api(`/v1/uploads/${entry.id}/complete`);
    }
    row.progress.value = 100;
    row.message.textContent = "Verified and stored privately.";
    row.done = true;
    row.message.after(intakeButton(entry.id, row.message));
  } catch (error) {
    row.message.textContent = error.message || "Could not upload. Try again.";
    row.retry.hidden = false;
  } finally {
    row.running = false;
    row.pause.hidden = true;
    row.request = null;
    const complete = rows.length && rows.every((item) => item.done);
    status.textContent = complete
      ? "All files verified. Use Check inputs to start intake. Put related files in one ZIP."
      : "Retry any interrupted files below.";
  }
}

function addRow(file, preferences) {
  const item = document.createElement("li");
  const name = document.createElement("strong");
  name.textContent = file.name;
  const progress = document.createElement("progress");
  progress.max = 100;
  progress.value = 0;
  progress.setAttribute("aria-label", `${file.name} upload progress`);
  const message = document.createElement("p");
  const retry = document.createElement("button");
  retry.type = "button";
  retry.textContent = `Retry ${file.name}`;
  retry.hidden = true;
  const pause = document.createElement("button");
  pause.type = "button";
  pause.textContent = `Pause ${file.name}`;
  pause.hidden = true;
  const row = {
    file,
    preferences,
    progress,
    message,
    retry,
    pause,
    done: false,
    running: false,
    request: null,
  };
  retry.addEventListener("click", () => void run(row));
  pause.addEventListener("click", () => row.request?.abort());
  item.append(name, progress, message, retry, pause);
  list.append(item);
  rows.push(row);
  return row;
}

form.addEventListener("submit", async (event) => {
  event.preventDefault();
  if (busy || rows.some((row) => row.running)) return;
  const chosen = Array.from(files.files);
  if (
    !chosen.length ||
    chosen.length > 200 ||
    chosen.some(
      (file) =>
        file.size < 1 ||
        file.size > 250 * 1024 * 1024 ||
        (/\.csv$/i.test(file.name) && file.size > 50 * 1024 * 1024),
    )
  ) {
    status.textContent = "Choose 1–200 nonempty files within the size limits.";
    return;
  }
  busy = true;
  uploadButton.disabled = true;
  files.disabled = true;
  status.textContent = "Preparing your synthetic project…";
  try {
    if (!session.project) {
      session.title ||= title.value.trim();
      save();
      const project = await api(
        "/v1/synthetic-projects",
        { title: session.title },
        session.key,
      );
      session.project = project.id;
      save();
      title.disabled = true;
      newButton.hidden = false;
    }
    const preferences = {
      audience: document.getElementById("audience").value,
      duration_seconds: Number(document.getElementById("duration").value),
      include_lab: document.getElementById("include-lab").checked,
    };
    session.preferences ||= preferences;
    save();
    for (const id of ["audience", "duration", "include-lab"])
      document.getElementById(id).disabled = true;
    list.replaceChildren();
    rows.length = 0;
    const pending = chosen.map((file) => addRow(file, session.preferences));
    for (const row of pending) await run(row);
  } catch (error) {
    status.textContent =
      error.message || "Could not create the project. Try again.";
  } finally {
    busy = false;
    files.disabled = false;
    uploadButton.disabled = false;
  }
});
newButton.addEventListener("click", () => {
  if (busy || rows.some((row) => row.running)) return;
  sessionStorage.removeItem(storageKey);
  location.href = "/upload.html";
});

function intakeButton(uploadId, message) {
  const button = document.createElement("button");
  button.type = "button";
  button.textContent = "Check inputs";
  button.addEventListener("click", async () => {
    button.disabled = true;
    try {
      await api(`/v1/projects/${session.project}/intake`, {
        upload_id: uploadId,
      });
      location.href = `/intake.html?project=${session.project}`;
    } catch (error) {
      message.textContent = error.message;
      button.disabled = false;
    }
  });
  return button;
}

async function loadResume() {
  const projectId = new URLSearchParams(location.search).get("project");
  if (!projectId) return;
  uploadButton.disabled = true;
  files.disabled = true;
  busy = true;
  try {
    if (!/^[0-9a-f-]{36}$/i.test(projectId))
      throw new Error("Invalid project link.");
    const responses = await Promise.all([
      fetch(`/v1/projects/${projectId}`, { cache: "no-store" }),
      fetch(`/v1/projects/${projectId}/uploads`, { cache: "no-store" }),
    ]);
    if (responses.some((response) => !response.ok))
      throw new Error("This project is unavailable for uploads.");
    const [project, uploads] = await Promise.all(
      responses.map((response) => response.json()),
    );
    if (!["created", "ingesting", "needs_input"].includes(project.status))
      throw new Error("Resume this project's intake from the dashboard.");
    session = {
      version: 1,
      key: crypto.randomUUID(),
      project: projectId,
      title: project.title,
      entries: {},
    };
    const active = uploads.filter((upload) => upload.status !== "failed");
    session.preferences = active[0]?.preferences;
    for (const upload of active) {
      const fingerprint = JSON.stringify([
        upload.filename,
        upload.declared_size,
        upload.declared_sha256,
      ]);
      session.entries[fingerprint] = {
        id: upload.id,
        preferences: upload.preferences,
      };
      const item = document.createElement("li");
      const name = document.createElement("strong");
      name.textContent = upload.filename;
      const message = document.createElement("p");
      message.textContent =
        upload.status === "complete"
          ? "Verified and stored privately."
          : "Reselect this original file to resume its upload.";
      item.append(name, message);
      if (upload.status === "complete")
        item.append(intakeButton(upload.id, message));
      list.append(item);
    }
    title.value = project.title;
    title.disabled = true;
    if (session.preferences) {
      document.getElementById("audience").value = session.preferences.audience;
      document.getElementById("duration").value = String(
        session.preferences.duration_seconds,
      );
      document.getElementById("include-lab").checked =
        session.preferences.include_lab;
      for (const id of ["audience", "duration", "include-lab"])
        document.getElementById(id).disabled = true;
    }
    save();
    status.textContent = active.length
      ? "Project restored. Check verified inputs or reselect pending files to resume."
      : "Project restored. Choose synthetic files to upload.";
    newButton.hidden = false;
    uploadButton.disabled = false;
    files.disabled = false;
  } catch (error) {
    status.textContent = error.message;
    newButton.hidden = false;
  } finally {
    busy = false;
  }
}
void loadResume();
