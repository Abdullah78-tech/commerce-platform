import Link from "next/link";

import type { StorefrontConfiguration } from "@/storefront/types";

export function StoreFooter({
  configuration,
}: {
  configuration: StorefrontConfiguration;
}) {
  return (
    <footer className="site-footer">
      <div className="footer-inner">
        <div>
          <p className="wordmark">{configuration.name}</p>
          <p className="footer-note">
            A carefully considered online collection.
          </p>
        </div>
        <nav aria-label="Footer navigation">
          <Link href="/products">Shop all</Link>
          <Link href="/search">Search</Link>
        </nav>
        <p className="footer-legal">
          Secure public catalogue · Prices in {configuration.currency.code}
        </p>
      </div>
    </footer>
  );
}
