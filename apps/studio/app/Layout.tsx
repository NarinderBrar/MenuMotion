import { NavLink, Outlet } from "react-router";
import { paths } from "./routes.ts";

/** Shell around every Studio page: top bar with navigation, then the page. */
export function Layout() {
  return (
    <>
      <header className="topbar">
        <NavLink to={paths.home} className="brand">
          MenuMotion
        </NavLink>
        <nav aria-label="Main">
          <NavLink to={paths.profile}>Profile</NavLink>
        </nav>
      </header>
      <main className="page">
        <Outlet />
      </main>
    </>
  );
}
