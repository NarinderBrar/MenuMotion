const cards = document.getElementById("project-cards");
const status = document.getElementById("dashboard-status");
const activity = document.getElementById("activity");
const activityStatus = document.getElementById("activity-status");
const activityTitle = document.getElementById("activity-title");
const retry = document.getElementById("retry-live");
const previous = document.getElementById("previous-page");
const next = document.getElementById("next-page");
const pageSize = 20;
let offset = 0;
let selected = new URLSearchParams(location.search).get("project");
if (selected && !/^[0-9a-f-]{36}$/i.test(selected)) selected = null;
let cursor = "0";
let stream;
let eventPoll;
let reconnectTimer;
let generation = 0;
let pageBusy = false;
let eventBusy = false;
let stopped = false;

async function get(path) {
  const response = await fetch(path, { cache: "no-store" });
  if (!response.ok) {
    const error = new Error("The local service could not load this project.");
    error.status = response.status;
    throw error;
  }
  return response.json();
}
function node(tag, text) {
  const element = document.createElement(tag);
  if (text !== undefined) element.textContent = text;
  return element;
}
function words(value) {
  return value.replaceAll("_", " ");
}
function accept(event) {
  if (!/^[1-9][0-9]*$/.test(event.id) || BigInt(event.id) <= BigInt(cursor))
    return;
  const row = node("li");
  row.dataset.eventId = event.id;
  const payload = event.payload;
  const message = event.type.startsWith("job.")
    ? `${words(payload.kind)}: ${words(payload.status)} (attempt ${payload.attempt})`
    : payload.status
      ? `${words(event.type.replaceAll(".", " "))}: ${words(payload.status)}`
      : words(event.type.replaceAll(".", " "));
  row.append(
    node("span", message),
    node("time", new Date(event.created_at).toLocaleString()),
  );
  activity.append(row);
  while (activity.children.length > 50) activity.firstElementChild.remove();
  cursor = event.id;
}
function closeStream() {
  stream?.close();
  stream = null;
  clearTimeout(reconnectTimer);
}
function fallback(token) {
  if (token !== generation || stopped) return;
  closeStream();
  retry.hidden = false;
  activityStatus.textContent =
    "Live updates unavailable. Checking for activity every 3 seconds.";
  void pollActivity(token);
  clearInterval(eventPoll);
  eventPoll = setInterval(() => void pollActivity(token), 3000);
}
async function pollActivity(token) {
  if (eventBusy || token !== generation || !selected || stopped) return;
  eventBusy = true;
  try {
    let page;
    do {
      page = await get(`/v1/projects/${selected}/events?after=${cursor}`);
      if (token !== generation) return;
      for (const event of page.events) accept(event);
    } while (page.has_more && token === generation);
    if (!stream)
      activityStatus.textContent =
        "Activity is up to date. Checking every 3 seconds.";
    void loadCards();
  } catch (error) {
    if (token !== generation) return;
    activityStatus.textContent =
      error.status === 404
        ? "This project is no longer available."
        : "Activity could not be refreshed. Your last view is kept; retrying shortly.";
    if ([404, 409].includes(error.status)) {
      clearInterval(eventPoll);
      retry.hidden = error.status === 404;
    }
  } finally {
    eventBusy = false;
  }
}
function connect(token) {
  closeStream();
  clearInterval(eventPoll);
  if (!selected || stopped || token !== generation) return;
  if (typeof window.EventSource !== "function") {
    fallback(token);
    return;
  }
  retry.hidden = true;
  activityStatus.textContent = "Connecting to live activity…";
  const source = new EventSource(
    `/v1/projects/${selected}/events/stream?after=${cursor}`,
  );
  stream = source;
  let failures = 0;
  source.onopen = () => {
    if (token !== generation || source !== stream) return;
    failures = 0;
    clearTimeout(reconnectTimer);
    activityStatus.textContent = "Live activity connected.";
  };
  source.addEventListener("activity", (message) => {
    if (token !== generation || source !== stream) return;
    accept(JSON.parse(message.data));
    void loadCards();
  });
  source.addEventListener("unavailable", () => {
    if (token !== generation || source !== stream) return;
    closeStream();
    activityStatus.textContent = "This project is no longer available.";
    retry.hidden = true;
    void loadCards();
  });
  source.addEventListener("retry", () => fallback(token));
  source.onerror = () => {
    if (token !== generation || source !== stream) return;
    activityStatus.textContent =
      "Connection interrupted. Reconnecting from the last received event…";
    if (++failures >= 2) fallback(token);
    else {
      clearTimeout(reconnectTimer);
      reconnectTimer = setTimeout(() => fallback(token), 6000);
    }
  };
  reconnectTimer = setTimeout(() => fallback(token), 6000);
}
function selectProject(project) {
  if (selected === project.id && stream) return;
  generation++;
  closeStream();
  clearInterval(eventPoll);
  selected = project.id;
  cursor = "0";
  activity.replaceChildren();
  activityTitle.textContent = `Activity · ${project.title}`;
  history.replaceState(null, "", `/dashboard.html?project=${selected}`);
  connect(generation);
}
async function loadCards() {
  if (pageBusy || stopped) return;
  pageBusy = true;
  const wantedOffset = offset;
  try {
    const page = await get(`/v1/dashboard?limit=${pageSize}&offset=${offset}`);
    if (offset !== wantedOffset) return;
    cards.replaceChildren();
    for (const project of page.projects) {
      const card = node("article");
      card.className = "project-card";
      card.dataset.projectId = project.id;
      card.append(
        node("h2", project.title),
        node("p", `Stage: ${words(project.status)}`),
      );
      card.append(
        node(
          "p",
          `${project.verified_uploads} verified uploads · ${project.pending_uploads} waiting for upload`,
        ),
      );
      if (project.job_kind)
        card.append(
          node(
            "p",
            `${words(project.job_kind)}: ${words(project.job_status)} · attempt ${project.attempt_count} of ${project.max_attempts}`,
          ),
        );
      if (project.intake_status === "frozen")
        card.append(
          node(
            "p",
            `Intake frozen. ${project.planning_message || "Evidence and planning queued."}`,
          ),
        );
      const resume = node("a", project.resume.label);
      resume.href = project.resume.href;
      const view = node("button", "View activity");
      view.type = "button";
      view.addEventListener("click", () => selectProject(project));
      card.append(resume, view);
      cards.append(card);
    }
    status.textContent = page.projects.length
      ? `Showing projects ${offset + 1}–${offset + page.projects.length}. Cards refresh every 5 seconds.`
      : offset
        ? "No projects on this page. Use Previous to return."
        : "No projects yet. Upload a synthetic project to begin.";
    previous.disabled = offset === 0;
    next.disabled = !page.has_more;
    if (!selected && page.projects.length) selectProject(page.projects[0]);
    else if (selected && !stream && !eventPoll && generation === 0) {
      const project = page.projects.find((project) => project.id === selected);
      selectProject(project || { id: selected, title: "Selected project" });
    }
  } catch {
    status.textContent =
      "Could not refresh projects. Your last view is kept; checking again shortly.";
  } finally {
    pageBusy = false;
  }
}
previous.addEventListener("click", () => {
  offset = Math.max(0, offset - pageSize);
  void loadCards();
});
next.addEventListener("click", () => {
  offset += pageSize;
  void loadCards();
});
retry.addEventListener("click", () => connect(generation));
const cardsPoll = setInterval(() => void loadCards(), 5000);
window.addEventListener("pagehide", () => {
  stopped = true;
  closeStream();
  clearInterval(eventPoll);
  clearInterval(cardsPoll);
});
void loadCards();

window.addEventListener("pageshow", (event) => {
  if (event.persisted) location.reload();
});
