import Link from "next/link";

import { englishMessages } from "@/i18n/messages/en";

export function EmptyState() {
  return (
    <section className="empty-state">
      <span aria-hidden="true">◇</span>
      <h2>{englishMessages.products.emptyTitle}</h2>
      <p>{englishMessages.products.emptyDescription}</p>
      <Link className="text-link" href="/products">
        {englishMessages.products.clear}
      </Link>
    </section>
  );
}
