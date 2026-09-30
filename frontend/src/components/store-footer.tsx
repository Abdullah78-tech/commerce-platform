import Link from "next/link";

import { englishMessages } from "@/i18n/messages/en";
import { NavigationTree } from "@/components/navigation-tree";
import type { StorefrontConfiguration } from "@/storefront/types";

export function StoreFooter({
  configuration,
}: {
  configuration: StorefrontConfiguration;
}) {
  const branding = configuration.presentation?.branding;
  const publishedNavigation = configuration.presentation?.navigation.footer;
  const navigation = publishedNavigation ?? null;
  const displayName = branding?.display_name ?? configuration.name;
  return (
    <footer className="site-footer">
      <div className="footer-inner">
        <div>
          <p className="wordmark">{displayName}</p>
          <p className="footer-note">
            {branding?.tagline ?? "A carefully considered online collection."}
          </p>
        </div>
        <nav aria-label="Footer navigation">
          {navigation ? (
            <NavigationTree items={navigation} className="navigation-root" />
          ) : (
            <>
              <Link href="/products">Shop all</Link>
              <Link href="/search">Search</Link>
            </>
          )}
        </nav>
        <p className="footer-legal">
          Secure public catalogue · Prices in {configuration.currency.code}
        </p>
        {(branding?.support_email || branding?.support_phone) && (
          <address className="footer-contact">
            {branding.support_email && (
              <a href={`mailto:${branding.support_email}`}>
                {branding.support_email}
              </a>
            )}
            {branding.support_phone && (
              <a href={`tel:${branding.support_phone}`}>
                {branding.support_phone}
              </a>
            )}
          </address>
        )}
        {branding && branding.social_links.length > 0 && (
          <nav
            className="footer-socials"
            aria-label={englishMessages.presentation.socialLinks}
          >
            {branding.social_links.map((item) => (
              <a
                key={item.platform}
                href={item.url}
                target="_blank"
                rel="noopener noreferrer external"
              >
                {item.platform}
              </a>
            ))}
          </nav>
        )}
      </div>
    </footer>
  );
}
