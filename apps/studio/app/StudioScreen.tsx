import type { ReactNode } from "react";
import {
  StudioNav,
  type NavSection,
} from "../workspace/components/StudioNav.tsx";
import "./studio-theme.css";

export function StudioScreen({
  active,
  projectId,
  children,
}: {
  active: NavSection;
  projectId?: string | null;
  children: ReactNode;
}) {
  return (
    <div className="studio-screen">
      <StudioNav active={active} projectId={projectId} />
      {children}
    </div>
  );
}
