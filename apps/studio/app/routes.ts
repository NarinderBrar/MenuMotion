// Every Studio address in one place. Pages link with these helpers instead of
// writing paths by hand, so a route change is a one-line edit.
export const projectRoutes = {
  preferences: "/projects/:projectId/preferences",
  check: "/projects/:projectId/check",
  storyboard: "/projects/:projectId/storyboard",
  render: "/projects/:projectId/render",
  review: "/projects/:projectId/review",
} as const;

export const paths = {
  home: "/",
  projects: "/",
  profile: "/profile",
  upload: "/upload",
  project: (id: string) => `/projects/${encodeURIComponent(id)}`,
  preferences: (id: string) =>
    `/projects/${encodeURIComponent(id)}/preferences`,
  // The Prompt page keeps its /check address (owner, 2026-11-20: only labels change).
  check: (id: string) => `/projects/${encodeURIComponent(id)}/check`,
  storyboard: (id: string, scene?: string) =>
    `/projects/${encodeURIComponent(id)}/storyboard${scene ? `?${new URLSearchParams({ scene })}` : ""}`,
  render: (id: string) => `/projects/${encodeURIComponent(id)}/render`,
  review: (id: string) => `/projects/${encodeURIComponent(id)}/review`,
} as const;
