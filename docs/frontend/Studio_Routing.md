# Unified Studio routing

The Studio has one React root, one React Router tree and one Vite application
build. Its project pages use these canonical paths:

| Page | Path |
| --- | --- |
| Check Inputs | `/projects/:projectId/check` |
| Storyboard | `/projects/:projectId/storyboard` |
| Render | `/projects/:projectId/render` |
| Review | `/projects/:projectId/review` |

`app/routes.ts` owns browser URL builders and route patterns. API-generated
storyboard links use `menumotion_api.studio_routes.storyboard_url`. An optional
`?scene=...` selects the initial scene, including returns from final review.

`workspace/StoryboardPage.tsx` is lazy-loaded by the Studio router. It creates a
fresh editor session for each project ID, cancels pending loading/polling work
on unmount, and disposes the editor's autosave timer. It does not call createRoot
or read a project ID from the query string. Feature source files remain in
`workspace/`, which is no longer an independently served application.

SPA navigation drains pending saves before leaving the editor. If saving fails
or conflicts, a dialog keeps local edits available and lets the user stay,
retry saving, or explicitly leave without saving. Reload/close still uses the
existing before-unload guard. Internal project links use router navigation.

Only `build:app` is needed to build the Studio. The workspace Vite config,
HTML entry point, build commands, Docker copy and server mount are removed.
`/workspace`, its query-string addresses, and its assets return 404 with no
redirect. No backward-compatibility route is provided.

Editor styles are scoped to `.storyboard-screen`, so the editor's lazy-loaded
stylesheet does not change Check Inputs or Render after navigation. All app
entry points share one CSP that permits local upload storage and the exact
isolated lab origin. The lab retains its separate build, origin and sandbox.

Regression checks cover direct links, refresh, back/forward navigation, project
switching, autosave before navigation, failed saves, conflicts, explicit discard,
planning recovery, the Render handoff, stylesheet isolation, initial scene
selection, shared CSP, and rejection of the retired path.

Projects and Check Inputs share `app/StudioScreen.tsx` and the scoped dark palette
in `app/studio-theme.css`. The dashboard uses the same Studio navigation, blue
accents and dark card surfaces as the project workflow.
