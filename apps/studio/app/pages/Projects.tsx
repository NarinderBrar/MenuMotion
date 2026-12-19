import { Link } from "react-router";
import { useCallback, useEffect, useRef, useState } from "react";
import { useSearchParams } from "react-router";
import { paths } from "../routes.ts";
import { StudioScreen } from "../StudioScreen.tsx";
import { ApiError, request } from "../api.ts";
import {
  activityTitleText,
  cardsStatusText,
  cardStatus,
  eventMessage,
  plainActivity,
  eventTime,
  isValidProjectId,
  mergeEvents,
  nextOffset,
  previousOffset,
  shouldAcceptEvent,
} from "./projects.ts";
import type {
  ActivityEvent,
  ActivityPage,
  DashboardPage,
  ProjectSummary,
} from "./projects.ts";
import "./projects.css";
import { NewProjectCard } from "./Upload.tsx";
import "./upload.css";

export function ProjectsPage() {
  // Activity opens only when asked: from a card's Activity button, or an explicit
  // ?project= link. The address is never rewritten (owner, 2026-11-13).
  const [searchParams] = useSearchParams();
  const rawProject = searchParams.get("project");
  // Activity is for us when debugging: /?debug=1 shows it on each card.
  const debug = searchParams.get("debug") === "1";
  const [selected, setSelected] = useState<string | null>(
    isValidProjectId(rawProject) ? rawProject : null,
  );

  const [projects, setProjects] = useState<ProjectSummary[]>([]);
  const [offset, setOffset] = useState(0);
  const [hasMore, setHasMore] = useState(false);
  const [cardsStatus, setCardsStatus] = useState("Loading projects…");
  const [events, setEvents] = useState<ActivityEvent[]>([]);
  const [activityStatus, setActivityStatus] = useState(
    "Select a project to view activity.",
  );
  const [activityTitle, setActivityTitle] = useState("Project activity");
  const [retryVisible, setRetryVisible] = useState(false);
  const [deleting, setDeleting] = useState<string | null>(null);
  const [technical, setTechnical] = useState(false);

  const selectedRef = useRef<string | null>(selected);
  const projectsRef = useRef<ProjectSummary[]>(projects);
  const offsetRef = useRef(0);
  const cursorRef = useRef("0");
  const generationRef = useRef(0);
  const streamRef = useRef<EventSource | null>(null);
  const reconnectTimerRef = useRef<number | undefined>(undefined);
  const eventPollRef = useRef<number | undefined>(undefined);
  const pageBusyRef = useRef(false);
  const eventBusyRef = useRef(false);
  const stoppedRef = useRef(false);

  // Declared first so its setup runs before the other effects: "stopped" means
  // the page has really unmounted, not that an effect is re-running.
  useEffect(() => {
    stoppedRef.current = false;
    return () => {
      stoppedRef.current = true;
    };
  }, []);

  useEffect(() => {
    projectsRef.current = projects;
  }, [projects]);

  const closeStream = useCallback(() => {
    streamRef.current?.close();
    streamRef.current = null;
    window.clearTimeout(reconnectTimerRef.current);
  }, []);

  const clearEventPoll = useCallback(() => {
    window.clearInterval(eventPollRef.current);
    eventPollRef.current = undefined;
  }, []);

  const accept = useCallback((event: ActivityEvent) => {
    if (!shouldAcceptEvent(event, cursorRef.current)) return;
    cursorRef.current = event.id;
    setEvents((current) => mergeEvents(current, [event]));
  }, []);

  const loadCards = useCallback(async () => {
    if (pageBusyRef.current || stoppedRef.current) return;
    pageBusyRef.current = true;
    const wantedOffset = offsetRef.current;
    try {
      const page = await request<DashboardPage>(
        `/v1/dashboard?limit=20&offset=${wantedOffset}`,
      );
      if (offsetRef.current !== wantedOffset) return;
      setProjects(page.projects);
      setHasMore(page.has_more);
      setCardsStatus(cardsStatusText(wantedOffset, page.projects.length));
      if (selectedRef.current) {
        const project = page.projects.find(
          (candidate) => candidate.id === selectedRef.current,
        );
        if (project) setActivityTitle(activityTitleText(project.title));
      }
    } catch {
      setCardsStatus(
        "Could not refresh projects. Your last view is kept; checking again shortly.",
      );
    } finally {
      pageBusyRef.current = false;
    }
  }, []);

  async function deleteProject(id: string) {
    setDeleting(id);
    try {
      // 204 No Content, so the shared JSON request helper is not used here.
      const response = await fetch(`/v1/projects/${id}`, {
        method: "DELETE",
        headers: { "X-MenuMotion-Local-Request": "1" },
      });
      if (!response.ok && response.status !== 404) {
        setCardsStatus(
          response.status === 409
            ? "This project is still busy (an upload or job is running). Try again in a minute."
            : "Could not delete the project. Try again.",
        );
        return;
      }
      if (selectedRef.current === id) setSelected(null);
      await loadCards();
    } finally {
      setDeleting(null);
    }
  }

  const pollActivity = useCallback(
    async (token: number, projectId: string) => {
      if (
        eventBusyRef.current ||
        token !== generationRef.current ||
        !projectId ||
        stoppedRef.current
      )
        return;
      eventBusyRef.current = true;
      try {
        let page: ActivityPage;
        do {
          page = await request<ActivityPage>(
            `/v1/projects/${projectId}/events?after=${cursorRef.current}`,
          );
          if (token !== generationRef.current) return;
          for (const event of page.events) accept(event);
        } while (page.has_more && token === generationRef.current);
        if (!streamRef.current) {
          setActivityStatus(
            "Activity is up to date. Checking every 3 seconds.",
          );
        }
        void loadCards();
      } catch (error) {
        if (token !== generationRef.current) return;
        const status = error instanceof ApiError ? error.status : undefined;
        setActivityStatus(
          status === 404
            ? "This project is no longer available."
            : "Activity could not be refreshed. Your last view is kept; retrying shortly.",
        );
        if (status === 404 || status === 409) {
          clearEventPoll();
          setRetryVisible(status !== 404);
        }
      } finally {
        eventBusyRef.current = false;
      }
    },
    [accept, clearEventPoll, loadCards],
  );

  const fallback = useCallback(
    (token: number, projectId: string) => {
      if (token !== generationRef.current || stoppedRef.current) return;
      closeStream();
      setRetryVisible(true);
      setActivityStatus(
        "Live updates unavailable. Checking for activity every 3 seconds.",
      );
      void pollActivity(token, projectId);
      clearEventPoll();
      eventPollRef.current = window.setInterval(
        () => void pollActivity(token, projectId),
        3000,
      );
    },
    [clearEventPoll, closeStream, pollActivity],
  );

  const connect = useCallback(
    (token: number, projectId: string) => {
      closeStream();
      clearEventPoll();
      if (!projectId || stoppedRef.current || token !== generationRef.current)
        return;
      if (typeof window.EventSource !== "function") {
        fallback(token, projectId);
        return;
      }
      setRetryVisible(false);
      setActivityStatus("Connecting to live activity…");
      const source = new EventSource(
        `/v1/projects/${projectId}/events/stream?after=${cursorRef.current}`,
      );
      streamRef.current = source;
      let failures = 0;
      source.onopen = () => {
        if (token !== generationRef.current || source !== streamRef.current)
          return;
        failures = 0;
        window.clearTimeout(reconnectTimerRef.current);
        setActivityStatus("Live activity connected.");
      };
      source.addEventListener("activity", (message) => {
        if (token !== generationRef.current || source !== streamRef.current)
          return;
        const data = (message as MessageEvent<string>).data;
        accept(JSON.parse(data) as ActivityEvent);
        void loadCards();
      });
      source.addEventListener("unavailable", () => {
        if (token !== generationRef.current || source !== streamRef.current)
          return;
        closeStream();
        setActivityStatus("This project is no longer available.");
        setRetryVisible(false);
        void loadCards();
      });
      source.addEventListener("retry", () => fallback(token, projectId));
      source.onerror = () => {
        if (token !== generationRef.current || source !== streamRef.current)
          return;
        setActivityStatus(
          "Connection interrupted. Reconnecting from the last received event…",
        );
        if (++failures >= 2) {
          fallback(token, projectId);
        } else {
          window.clearTimeout(reconnectTimerRef.current);
          reconnectTimerRef.current = window.setTimeout(
            () => fallback(token, projectId),
            6000,
          );
        }
      };
      reconnectTimerRef.current = window.setTimeout(
        () => fallback(token, projectId),
        6000,
      );
    },
    [accept, clearEventPoll, closeStream, fallback, loadCards],
  );

  useEffect(() => {
    selectedRef.current = selected;
    const token = ++generationRef.current;
    closeStream();
    clearEventPoll();
    cursorRef.current = "0";
    setEvents([]);
    if (!selected) {
      setActivityTitle("Project activity");
      setActivityStatus("Select a project to view activity.");
      setRetryVisible(false);
      return;
    }
    const project = projectsRef.current.find(
      (candidate) => candidate.id === selected,
    );
    setActivityTitle(activityTitleText(project?.title));
    connect(token, selected);
    return () => {
      closeStream();
      clearEventPoll();
    };
  }, [selected, closeStream, clearEventPoll, connect]);

  useEffect(() => {
    void loadCards();
    const cardsPoll = window.setInterval(() => void loadCards(), 5000);
    return () => window.clearInterval(cardsPoll);
  }, [loadCards]);

  const changePage = (direction: 1 | -1) => {
    const next =
      direction === 1
        ? nextOffset(offsetRef.current)
        : previousOffset(offsetRef.current);
    offsetRef.current = next;
    setOffset(next);
    void loadCards();
  };

  // A second click on the same card's Activity closes the panel.
  const chooseProject = (projectId: string) => {
    setSelected((current) => (current === projectId ? null : projectId));
  };

  const retryLive = () => {
    if (selected) connect(generationRef.current, selected);
  };

  return (
    <StudioScreen active="projects">
      <main className="page projects-main" id="main-content">
        <section
          className="stack projects-page"
          aria-labelledby="projects-title"
        >
          <header className="projects-heading">
            <div className="projects-heading-left">
              <span className="projects-title-badge" aria-hidden="true">
                <svg
                  viewBox="0 0 24 24"
                  width="24"
                  height="24"
                  fill="none"
                  stroke="currentColor"
                  strokeWidth="1.8"
                >
                  <path d="M3 7a2 2 0 0 1 2-2h5l2 2h7a2 2 0 0 1 2 2v9a2 2 0 0 1-2 2H5a2 2 0 0 1-2-2Z" />
                  <path d="M3 10h18" />
                </svg>
              </span>
              <div>
                <h1 id="projects-title">Projects</h1>
                <p>Upload research files or pick up where you left off.</p>
              </div>
            </div>
            <Link to={paths.upload} className="projects-upload-btn">
              + Upload Paper
            </Link>
          </header>
          <p className="status" role="status" aria-live="polite">
            {cardsStatus}
          </p>
          {/* Row 1: start a new project. Row 2: existing projects (owner, 2026-11-13). */}
          <NewProjectCard />
          {projects.length > 0 && (
            <h2 className="projects-subtitle">Your projects</h2>
          )}
          <div className="projects-grid" aria-label="Your projects">
            {projects.map((project) => {
              return (
                <article
                  className="project-card"
                  key={project.id}
                  data-project-id={project.id}
                >
                  {/* The whole card opens the project where it was left (stretched link). */}
                  <h2>
                    <Link className="card-link" to={project.resume.href}>
                      {project.title}
                    </Link>
                  </h2>
                  <p>{cardStatus(project)}</p>
                  {debug && (
                    <button
                      type="button"
                      className="link-like card-over"
                      onClick={() => chooseProject(project.id)}
                    >
                      Activity
                    </button>
                  )}
                  <button
                    type="button"
                    className="delete-project card-over"
                    aria-label={`Delete ${project.title}`}
                    title="Delete project"
                    disabled={deleting === project.id}
                    onClick={(e) => {
                      e.stopPropagation();
                      void deleteProject(project.id);
                    }}
                  >
                    <svg
                      viewBox="0 0 24 24"
                      aria-hidden="true"
                      focusable="false"
                    >
                      <path d="M4 7h16M10 11v6M14 11v6M6 7l1 12a1 1 0 0 0 1 1h8a1 1 0 0 0 1-1l1-12M9 7V4h6v3" />
                    </svg>
                  </button>
                </article>
              );
            })}
          </div>
          {(offset > 0 || hasMore) && (
            <nav className="projects-pagination" aria-label="Project pages">
              <button
                type="button"
                disabled={offset === 0}
                onClick={() => changePage(-1)}
              >
                Previous
              </button>
              <button
                type="button"
                disabled={!hasMore}
                onClick={() => changePage(1)}
              >
                Next
              </button>
            </nav>
          )}
          {selected && (
            <section
              className="activity-panel"
              aria-labelledby="activity-title"
            >
              <h2 id="activity-title">{activityTitle}</h2>
              <p className="status" role="status" aria-live="polite">
                {activityStatus}
              </p>
              {retryVisible && (
                <button type="button" onClick={retryLive}>
                  Retry live updates
                </button>
              )}
              <ol aria-label="Project activity">
                {technical
                  ? events.map((event) => (
                      <li key={event.id}>
                        <span>{eventMessage(event)}</span>
                        <time>{eventTime(event.created_at)}</time>
                      </li>
                    ))
                  : plainActivity(events).map((item) => (
                      <li key={item.id}>
                        <span>{item.text}</span>
                        <time>{eventTime(item.created_at)}</time>
                      </li>
                    ))}
              </ol>
              <label className="technical-toggle">
                <input
                  type="checkbox"
                  checked={technical}
                  onChange={(event) => setTechnical(event.target.checked)}
                />
                Show technical log
              </label>
            </section>
          )}
        </section>
      </main>
    </StudioScreen>
  );
}
