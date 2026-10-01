import type { CSSProperties } from "react";

import type { PreviewDevice } from "@/admin/types";
import { HomepageSections } from "@/components/homepage-sections";
import { NavigationTree } from "@/components/navigation-tree";
import type { PublicStorefrontPresentation } from "@/storefront/types";

export function StorefrontPreview({
  presentation,
  device,
  onDeviceChange,
}: {
  presentation: PublicStorefrontPresentation;
  device: PreviewDevice;
  onDeviceChange: (device: PreviewDevice) => void;
}) {
  const { branding, theme, navigation, homepage } = presentation;
  const style = {
    "--paper": theme.palette.background,
    "--paper-strong": theme.palette.surface,
    "--ink": theme.palette.text,
    "--ink-soft": theme.palette.muted_text,
    "--line": theme.palette.border,
    "--accent": theme.palette.primary,
    "--accent-soft": theme.palette.surface,
    "--contrast": theme.palette.primary,
    "--primary-text": theme.palette.primary_text,
  } as CSSProperties;
  return (
    <section className="admin-preview" aria-labelledby="preview-heading">
      <div className="admin-preview-toolbar">
        <div>
          <p className="admin-eyebrow">Authenticated draft</p>
          <h2 id="preview-heading">Storefront preview</h2>
        </div>
        <fieldset>
          <legend className="sr-only">Preview device</legend>
          {(["desktop", "tablet", "mobile"] as const).map((value) => (
            <button
              type="button"
              key={value}
              aria-pressed={device === value}
              onClick={() => onDeviceChange(value)}
            >
              {value}
            </button>
          ))}
        </fieldset>
      </div>
      <div className={`admin-preview-frame preview-${device}`}>
        <div
          className="storefront admin-preview-storefront"
          data-theme={theme.preset === "custom" ? "electronics" : theme.preset}
          data-typography={theme.typography}
          data-button-style={theme.button_style}
          data-corner-radius={theme.corner_radius}
          data-spacing-density={theme.spacing_density}
          data-product-card-style={theme.product_card_style}
          data-header-style={theme.header_style}
          data-footer-style={theme.footer_style}
          style={style}
          onClickCapture={(event) => {
            if ((event.target as HTMLElement).closest("a"))
              event.preventDefault();
          }}
        >
          <header className="site-header">
            {branding.announcement_enabled && branding.announcement_text && (
              <p className="store-announcement">{branding.announcement_text}</p>
            )}
            <div className="header-inner">
              <span
                className="wordmark"
                aria-label={`${branding.display_name}, home`}
              >
                {branding.logo ? (
                  // Preview media is authenticated and same-origin.
                  // eslint-disable-next-line @next/next/no-img-element
                  <img
                    src={branding.logo.url}
                    alt={branding.display_name}
                    width={branding.logo.width}
                    height={branding.logo.height}
                  />
                ) : (
                  branding.display_name
                )}
              </span>
              <nav
                className="desktop-navigation"
                aria-label="Draft primary navigation"
              >
                <NavigationTree
                  items={navigation.header}
                  className="navigation-root"
                />
              </nav>
            </div>
          </header>
          <main>
            {homepage.length > 0 ? (
              <HomepageSections sections={homepage} />
            ) : (
              <section className="configured-section page-shell admin-preview-empty">
                <h1>{branding.display_name}</h1>
                <p>Add homepage sections to compose this draft.</p>
              </section>
            )}
          </main>
          <footer className="site-footer">
            <div className="footer-inner page-shell">
              <div>
                <strong>{branding.display_name}</strong>
                {branding.tagline && <p>{branding.tagline}</p>}
              </div>
              <nav aria-label="Draft footer navigation">
                <NavigationTree
                  items={navigation.footer}
                  className="navigation-root"
                />
              </nav>
            </div>
          </footer>
        </div>
      </div>
      <p className="admin-note">
        This preview is rendered directly from validated authenticated draft
        data. It is never exposed through public storefront routes.
      </p>
    </section>
  );
}
