import { IconArrowLeft } from "../components/icons";
import { ButtonLink } from "../components/ui";

export function NotFoundPage() {
  return (
    <section className="not-found">
      <p className="not-found-code" aria-hidden="true">
        404
      </p>
      <h1>Page not found</h1>
      <p className="muted">There is nothing at this address. It may have moved, or the link may be mistyped.</p>
      <ButtonLink to="/">
        <IconArrowLeft size={18} /> Ask a question instead
      </ButtonLink>
    </section>
  );
}
