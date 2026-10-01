"use client";

import { useEffect, useState } from "react";
import { useRouter } from "next/navigation";

import { AdminApiError, listAuthorizedStores } from "@/admin/client";
import type { AuthorizedStore } from "@/admin/types";

export function StoreChooser() {
  const router = useRouter();
  const [search, setSearch] = useState("");
  const [stores, setStores] = useState<AuthorizedStore[]>([]);
  const [cursor, setCursor] = useState<string | null>(null);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);
  useEffect(() => {
    let live = true;
    const timer = window.setTimeout(() => {
      setLoading(true);
      setError(null);
      listAuthorizedStores({ search: search || undefined })
        .then((page) => {
          if (live) {
            setStores(page.items);
            setCursor(page.next_cursor);
          }
        })
        .catch((caught) => {
          if (live)
            setError(
              caught instanceof AdminApiError
                ? caught.message
                : "Authorized stores could not be loaded.",
            );
        })
        .finally(() => {
          if (live) setLoading(false);
        });
    }, 150);
    return () => {
      live = false;
      window.clearTimeout(timer);
    };
  }, [search]);
  const loadMore = async () => {
    if (!cursor || loading) return;
    setLoading(true);
    try {
      const page = await listAuthorizedStores({
        search: search || undefined,
        cursor,
      });
      setStores((current) => [...current, ...page.items]);
      setCursor(page.next_cursor);
    } catch (caught) {
      setError(
        caught instanceof AdminApiError
          ? caught.message
          : "Authorized stores could not be loaded.",
      );
    } finally {
      setLoading(false);
    }
  };
  return (
    <section
      className="admin-store-browser"
      aria-labelledby="store-browser-title"
    >
      <h2 id="store-browser-title">Choose an authorized store</h2>
      <label className="admin-field">
        <span>Search stores</span>
        <input
          type="search"
          value={search}
          maxLength={100}
          onChange={(event) => setSearch(event.target.value)}
        />
      </label>
      {loading && stores.length === 0 && (
        <p role="status">Loading authorized stores…</p>
      )}
      {error && (
        <p role="alert" className="admin-field-error">
          {error}
        </p>
      )}
      {!loading && !error && stores.length === 0 && (
        <p className="admin-empty">No active authorized stores found.</p>
      )}
      <ul className="admin-store-list">
        {stores.map((store) => (
          <li key={store.id}>
            <button
              type="button"
              onClick={() =>
                router.push(`/admin/stores/${store.id}/storefront`)
              }
            >
              <strong>{store.name}</strong>
              <span>/{store.slug}</span>
              <small>
                {store.authorization_scope === "platform"
                  ? "Platform administration"
                  : store.role?.replaceAll("_", " ")}
              </small>
            </button>
          </li>
        ))}
      </ul>
      {cursor && (
        <button
          type="button"
          className="button button-secondary"
          disabled={loading}
          onClick={() => void loadMore()}
        >
          Load more stores
        </button>
      )}
    </section>
  );
}
