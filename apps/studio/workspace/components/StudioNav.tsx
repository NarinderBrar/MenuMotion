import { Link } from "react-router";
import { paths } from "../../app/routes.ts";
import type { ReactNode } from "react";
import logoUrl from "../assets/menumotion-logo-white.png";
import "./studio-nav.css";
import { TokenUsage } from "./TokenUsage.tsx";
import { OperationControl } from "./OperationControl.tsx";

export type NavSection =
  | "projects"
  | "storyboard"
  | "preferences"
  | "check"
  | "render"
  | "review"
  | "publish";

/** Brand and profile controls for pages outside the project workflow. */
export function StudioNav({
  active,
  projectId: _projectId,
}: {
  active?: NavSection;
  projectId?: string | null | undefined;
} = {}) {
  if (active && active !== "projects") return null;

  return (
    <header className="workspace-header modern-top-navbar">
      <div className="nav-left-brand">
        <Link
          to={paths.projects}
          className="brand-logo-link"
          aria-label="MenuMotion"
        >
          <img
            src={logoUrl}
            alt=""
            className="brand-logo-img"
            width="67.2"
            height="24"
          />
        </Link>
        <span className="nav-item-link visually-hidden" aria-hidden="true" />
      </div>

      <div className="nav-right-user">
        <button
          type="button"
          className="nav-icon-btn"
          title="Help"
          aria-label="Help"
        >
          ?
        </button>
        <button
          type="button"
          className="nav-icon-btn"
          title="Notifications"
          aria-label="Notifications"
        >
          🔔
        </button>
        <Link
          to={paths.profile}
          className="nav-avatar-circle"
          title="User profile"
        >
          S
        </Link>
      </div>
    </header>
  );
}

/** Project subbar under the top bar: back arrow, title, meta subtitle, and workflow stage navigation. */
export function ProjectBar({
  title,
  meta,
  projectId,
  activeSection,
  children,
}: {
  title: string;
  meta: string;
  projectId?: string | null | undefined;
  activeSection?: NavSection;
  children?: ReactNode;
}) {
  const id = projectId || null;
  return (
    <div className="workspace-action-subbar">
      <div className="subbar-left">
        <Link
          to={paths.projects}
          className="subbar-back-arrow"
          title="Back to Projects"
          aria-label="Back to projects"
        >
          ←
        </Link>
        <div className="subbar-headings">
          <h1>{title}</h1>
          <span className="subbar-meta">{meta}</span>
        </div>
      </div>
      <div className="subbar-right">
        {id && <TokenUsage key={id} projectId={id} />}
        {id &&
        activeSection &&
        ["preferences", "check", "storyboard", "render", "review"].includes(
          activeSection,
        ) ? (
          <OperationControl key={id} projectId={id} />
        ) : null}
        {id ? (
          <nav
            className="nav-links-pills project-stage-nav"
            aria-label="Main navigation"
          >
            <Link
              to={paths.preferences(id)}
              className={`nav-item-link${activeSection === "preferences" ? " active" : ""}`}
              aria-current={
                activeSection === "preferences" ? "page" : undefined
              }
            >
              <span className="nav-icon">⚙</span> Preferences
            </Link>
            <Link
              to={paths.check(id)}
              className={`nav-item-link${activeSection === "check" ? " active" : ""}`}
              aria-current={activeSection === "check" ? "page" : undefined}
            >
              <span className="nav-icon">✎</span> Prompt
            </Link>
            <Link
              to={paths.storyboard(id)}
              className={`nav-item-link${activeSection === "storyboard" ? " active" : ""}`}
              aria-current={activeSection === "storyboard" ? "page" : undefined}
            >
              <span className="nav-icon">▶</span> Storyboard
            </Link>
            <Link
              to={paths.render(id)}
              className={`nav-item-link${activeSection === "render" ? " active" : ""}`}
              aria-current={activeSection === "render" ? "page" : undefined}
            >
              <span className="nav-icon">▷</span> Render
            </Link>
            <Link
              to={paths.review(id)}
              className={`nav-item-link${activeSection === "review" ? " active" : ""}`}
              aria-current={activeSection === "review" ? "page" : undefined}
            >
              <span className="nav-icon">👁</span> Review
            </Link>
            <Link
              to={`${paths.review(id)}#publish`}
              className={`nav-item-link${activeSection === "publish" ? " active" : ""}`}
              aria-current={activeSection === "publish" ? "page" : undefined}
            >
              <span className="nav-icon">🚀</span> Publish
            </Link>
          </nav>
        ) : null}
        {children ? (
          <div className="subbar-right-actions">{children}</div>
        ) : null}
      </div>
    </div>
  );
}
