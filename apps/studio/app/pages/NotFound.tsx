import { Link } from "react-router";
import { paths } from "../routes.ts";

export function NotFoundPage() {
  return (
    <section className="stack">
      <h1>Page not found</h1>
      <p>This address does not exist in MenuMotion.</p>
      <p>
        <Link to={paths.home}>Go to the home page</Link>
      </p>
    </section>
  );
}
