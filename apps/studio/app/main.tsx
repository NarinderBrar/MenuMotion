import { StrictMode } from "react";
import { createRoot } from "react-dom/client";
import { createBrowserRouter, RouterProvider } from "react-router";
import "./app.css";
import { projectRoutes } from "./routes.ts";
import { Layout } from "./Layout.tsx";
import { RenderPage } from "./pages/Render.tsx";
import { CheckPage } from "./pages/Check.tsx";
import { PreferencesPage } from "./pages/Preferences.tsx";
import { NotFoundPage } from "./pages/NotFound.tsx";
import { ProfilePage } from "./pages/Profile.tsx";
import { ProjectsPage } from "./pages/Projects.tsx";
import { ReviewPage } from "./pages/Review.tsx";
import { UploadPage } from "./pages/Upload.tsx";

const router = createBrowserRouter([
  // Preferences and Prompt carry the storyboard's top bar instead of the plain Studio shell.
  // The dashboard and project workflow share the Studio navigation and dark theme.
  { path: "/", element: <ProjectsPage /> },
  { path: "/projects", element: <ProjectsPage /> },
  { path: "/upload", element: <UploadPage /> },
  { path: projectRoutes.preferences, element: <PreferencesPage /> },
  { path: projectRoutes.check, element: <CheckPage /> },
  { path: projectRoutes.render, element: <RenderPage /> },
  { path: projectRoutes.review, element: <ReviewPage /> },
  { path: "/profile", element: <ProfilePage /> },
  {
    path: projectRoutes.storyboard,
    lazy: async () => ({
      Component: (await import("../workspace/StoryboardPage.tsx"))
        .StoryboardPage,
    }),
  },
  { path: "*", element: <NotFoundPage /> },
]);

createRoot(document.getElementById("root")!).render(
  <StrictMode>
    <RouterProvider router={router} />
  </StrictMode>,
);
