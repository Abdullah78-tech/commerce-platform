"use client";

import Link from "next/link";
import Image from "next/image";
import { useEffect, useRef, useState } from "react";

import { BagIcon, CloseIcon, MenuIcon, SearchIcon } from "@/components/icons";
import { NavigationTree } from "@/components/navigation-tree";
import { englishMessages } from "@/i18n/messages/en";
import type {
  PublicCategory,
  PublicCollection,
  StorefrontConfiguration,
} from "@/storefront/types";

type Props = {
  configuration: StorefrontConfiguration;
  categories: PublicCategory[];
  collections: PublicCollection[];
};

export function StoreHeader({ configuration, categories, collections }: Props) {
  const [open, setOpen] = useState(false);
  const closeButton = useRef<HTMLButtonElement>(null);
  const menuButton = useRef<HTMLButtonElement>(null);
  const navigation = useRef<HTMLElement>(null);

  useEffect(() => {
    if (!open) return;
    closeButton.current?.focus();
    const onKeyDown = (event: KeyboardEvent) => {
      if (event.key === "Escape") {
        setOpen(false);
        menuButton.current?.focus();
      } else if (event.key === "Tab") {
        const focusable = Array.from(
          navigation.current?.querySelectorAll<HTMLElement>(
            "a[href], button:not([disabled]), input:not([disabled]), select:not([disabled])",
          ) ?? [],
        );
        const first = focusable[0];
        const last = focusable.at(-1);
        if (event.shiftKey && document.activeElement === first && last) {
          event.preventDefault();
          last.focus();
        } else if (
          !event.shiftKey &&
          document.activeElement === last &&
          first
        ) {
          event.preventDefault();
          first.focus();
        }
      }
    };
    document.addEventListener("keydown", onKeyDown);
    document.body.classList.add("navigation-open");
    return () => {
      document.removeEventListener("keydown", onKeyDown);
      document.body.classList.remove("navigation-open");
    };
  }, [open]);

  const close = () => {
    setOpen(false);
    menuButton.current?.focus();
  };
  const branding = configuration.presentation?.branding;
  const publishedNavigation = configuration.presentation?.navigation.header;
  const displayName = branding?.display_name ?? configuration.name;
  const navigationItems = publishedNavigation ?? null;
  return (
    <header className="site-header">
      <a className="skip-link" href="#main-content">
        Skip to content
      </a>
      {branding?.announcement_enabled && branding.announcement_text && (
        <p className="store-announcement">{branding.announcement_text}</p>
      )}
      <div className="header-inner">
        <button
          ref={menuButton}
          className="icon-button menu-button"
          type="button"
          aria-expanded={open}
          aria-controls="mobile-navigation"
          onClick={() => setOpen(true)}
        >
          <MenuIcon className="icon" />
          <span className="sr-only">{englishMessages.navigation.menu}</span>
        </button>
        <Link className="wordmark" href="/" aria-label={`${displayName}, home`}>
          {branding?.logo ? (
            <Image
              src={branding.logo.url}
              alt={displayName}
              width={branding.logo.width}
              height={branding.logo.height}
              unoptimized
            />
          ) : (
            <span>{displayName}</span>
          )}
        </Link>
        <nav className="desktop-navigation" aria-label="Primary navigation">
          {navigationItems ? (
            <NavigationTree
              items={navigationItems}
              className="navigation-root"
            />
          ) : (
            <>
              <Link href="/products">{englishMessages.navigation.shop}</Link>
              {categories.slice(0, 3).map((category) => (
                <Link
                  key={category.slug}
                  href={`/categories/${encodeURIComponent(category.slug)}`}
                >
                  {category.name}
                </Link>
              ))}
              {collections.slice(0, 1).map((collection) => (
                <Link
                  key={collection.slug}
                  href={`/collections/${encodeURIComponent(collection.slug)}`}
                >
                  {collection.name}
                </Link>
              ))}
            </>
          )}
        </nav>
        <div className="header-actions">
          <span
            className="currency-pill"
            aria-label={`Prices in ${configuration.currency.code}`}
          >
            {configuration.currency.code}
          </span>
          <Link
            className="icon-button"
            href="/search"
            aria-label={englishMessages.navigation.search}
          >
            <SearchIcon className="icon" />
          </Link>
          <button
            className="icon-button cart-button"
            type="button"
            disabled
            aria-describedby="cart-unavailable"
          >
            <BagIcon className="icon" />
            <span className="sr-only">{englishMessages.navigation.cart}</span>
          </button>
          <span className="sr-only" id="cart-unavailable">
            {englishMessages.navigation.cartUnavailable}
          </span>
        </div>
      </div>
      {open && (
        <button
          className="navigation-backdrop"
          type="button"
          aria-label="Dismiss navigation"
          onClick={close}
        />
      )}
      {open && (
        <aside
          ref={navigation}
          id="mobile-navigation"
          className="mobile-navigation"
          data-open="true"
          aria-modal="true"
          role="dialog"
          aria-label="Mobile navigation"
        >
          <div className="mobile-navigation-top">
            <span className="wordmark">{displayName}</span>
            <button
              ref={closeButton}
              className="icon-button"
              type="button"
              onClick={close}
            >
              <CloseIcon className="icon" />
              <span className="sr-only">
                {englishMessages.navigation.close}
              </span>
            </button>
          </div>
          <form className="mobile-search" action="/search" role="search">
            <label className="sr-only" htmlFor="mobile-search">
              {englishMessages.products.searchLabel}
            </label>
            <input
              id="mobile-search"
              name="q"
              maxLength={100}
              placeholder={englishMessages.products.searchPlaceholder}
            />
            <button
              type="submit"
              aria-label={englishMessages.navigation.search}
            >
              <SearchIcon className="icon" />
            </button>
          </form>
          <nav aria-label="Mobile primary navigation" onClick={close}>
            {navigationItems ? (
              <NavigationTree
                items={navigationItems}
                className="navigation-root"
              />
            ) : (
              <>
                <Link href="/">{englishMessages.navigation.home}</Link>
                <Link href="/products">{englishMessages.navigation.shop}</Link>
                {categories.map((category) => (
                  <Link
                    key={category.slug}
                    href={`/categories/${encodeURIComponent(category.slug)}`}
                  >
                    {category.name}
                  </Link>
                ))}
                {collections.map((collection) => (
                  <Link
                    key={collection.slug}
                    href={`/collections/${encodeURIComponent(collection.slug)}`}
                  >
                    {collection.name}
                  </Link>
                ))}
              </>
            )}
          </nav>
          <p className="mobile-currency">
            {configuration.currency.code} /{" "}
            {englishMessages.navigation.cartUnavailable}
          </p>
        </aside>
      )}
    </header>
  );
}
