import type { ReactNode } from "react";
import "./workflow-layout.css";

export function WorkflowPage({
  children,
  className = "",
}: {
  children: ReactNode;
  className?: string;
}) {
  return (
    <main className="page">
      <div className={`page check-page ${className}`}>{children}</div>
    </main>
  );
}

export function WorkflowHeader({
  title,
  subtitle,
  failed = false,
  children,
}: {
  title: string;
  subtitle: string;
  failed?: boolean;
  children: ReactNode;
}) {
  return (
    <header className="check-header">
      <div className="check-title-row">
        <div
          className={`check-title-badge${failed ? " failed" : ""}`}
          aria-hidden="true"
        >
          <svg
            viewBox="0 0 24 24"
            fill="none"
            stroke="currentColor"
            strokeWidth="2"
            width="24"
            height="24"
          >
            {failed ? (
              <>
                <circle cx="12" cy="12" r="10" />
                <path d="M12 8v4m0 4h.01" />
              </>
            ) : (
              <>
                <polygon points="12 2 2 7 12 12 22 7 12 2" />
                <polyline points="2 17 12 22 22 17" />
                <polyline points="2 12 12 17 22 12" />
              </>
            )}
          </svg>
        </div>
        <div>
          <h1>{title}</h1>
          <p className="check-subtitle">{subtitle}</p>
        </div>
      </div>
      {children}
    </header>
  );
}
