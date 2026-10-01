"use client";

import Link from "next/link";
import { useEffect, useMemo, useRef, useState, type MouseEvent } from "react";
import { useRouter } from "next/navigation";

import {
  changedDraftSections,
  reapplyChangedDraftSections,
} from "@/admin/concurrency";
import { AdminContractError, parseDraftDocument } from "@/admin/contracts";
import { AdminApiError, HttpAdminStorefrontClient } from "@/admin/client";
import { buildDraftPreview } from "@/admin/preview";
import type {
  AdminStorefrontClient,
  EditorSection,
  PreviewDevice,
  StorefrontDraftBundle,
  StorefrontDraftDocument,
} from "@/admin/types";
import { BrandingEditor } from "@/components/admin/branding-editor";
import { HomepageEditor } from "@/components/admin/homepage-editor";
import { NavigationEditor } from "@/components/admin/navigation-editor";
import { StorefrontPreview } from "@/components/admin/storefront-preview";
import { ThemeEditor } from "@/components/admin/theme-editor";

const sections: { id: EditorSection; label: string; description: string }[] = [
  {
    id: "overview",
    label: "Overview",
    description: "Draft and publishing status",
  },
  {
    id: "branding",
    label: "Branding",
    description: "Identity, logo, and contacts",
  },
  { id: "theme", label: "Theme", description: "Controlled visual tokens" },
  {
    id: "navigation",
    label: "Navigation",
    description: "Header and footer hierarchy",
  },
  { id: "homepage", label: "Homepage", description: "Section composition" },
  {
    id: "preview",
    label: "Preview",
    description: "Responsive authenticated draft",
  },
];

function errorMessage(error: unknown): {
  message: string;
  path?: string;
  kind?: string;
} {
  if (error instanceof AdminContractError)
    return { message: error.message, path: error.path, kind: "validation" };
  if (error instanceof AdminApiError)
    return { message: error.message, kind: error.kind };
  return {
    message: "An unexpected storefront editor error occurred.",
    kind: "service",
  };
}

export function StorefrontAdmin({
  storeId,
  activeSection,
  client: providedClient,
}: {
  storeId: string;
  activeSection: EditorSection;
  client?: AdminStorefrontClient;
}) {
  const router = useRouter();
  const client = useMemo(
    () => providedClient ?? new HttpAdminStorefrontClient(storeId),
    [providedClient, storeId],
  );
  const [bundle, setBundle] = useState<StorefrontDraftBundle | null>(null);
  const [working, setWorking] = useState<StorefrontDraftDocument | null>(null);
  const [loading, setLoading] = useState(true);
  const [saving, setSaving] = useState(false);
  const [publishing, setPublishing] = useState(false);
  const [publishOpen, setPublishOpen] = useState(false);
  const [device, setDevice] = useState<PreviewDevice>("desktop");
  const [notice, setNotice] = useState<string | null>(null);
  const [error, setError] = useState<{
    message: string;
    path?: string;
    kind?: string;
  } | null>(null);
  const [conflict, setConflict] = useState(false);
  const dialogRef = useRef<HTMLDialogElement>(null);
  const publishButtonRef = useRef<HTMLButtonElement>(null);
  const cancelButtonRef = useRef<HTMLButtonElement>(null);
  const publishingRef = useRef(false);

  const load = async (mode: "replace" | "reapply" = "replace") => {
    const localChanges =
      mode === "reapply" && bundle && working
        ? changedDraftSections(bundle.document, working)
        : [];
    const localDocument = working;
    setLoading(true);
    setError(null);
    try {
      const latest = await client.load();
      setBundle(latest);
      const next =
        localDocument && bundle && localChanges.length > 0
          ? reapplyChangedDraftSections(
              latest.document,
              bundle.document,
              localDocument,
            )
          : structuredClone(latest.document);
      setWorking(next);
      setConflict(false);
      setNotice(
        mode === "reapply"
          ? "The latest server version is loaded beneath your edits. Review and save to reapply them."
          : null,
      );
    } catch (caught) {
      setError(errorMessage(caught));
    } finally {
      setLoading(false);
    }
  };

  useEffect(() => {
    // Loading a newly selected client intentionally resets this client-owned view.
    // eslint-disable-next-line react-hooks/set-state-in-effect
    void load();
    // The client is stable for one selected store.
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [client]);

  const changes =
    bundle && working ? changedDraftSections(bundle.document, working) : [];
  const dirty = changes.length > 0;

  useEffect(() => {
    if (!dirty) return;
    const warn = (event: BeforeUnloadEvent) => event.preventDefault();
    const currentUrl = window.location.href;
    const guardBack = () => {
      if (!window.confirm("Leave and discard unsaved storefront changes?"))
        window.history.pushState(null, "", currentUrl);
    };
    window.addEventListener("beforeunload", warn);
    window.addEventListener("popstate", guardBack);
    return () => {
      window.removeEventListener("beforeunload", warn);
      window.removeEventListener("popstate", guardBack);
    };
  }, [dirty]);

  useEffect(() => {
    const dialog = dialogRef.current;
    if (!dialog) return;
    if (publishOpen && !dialog.open) {
      dialog.showModal();
      cancelButtonRef.current?.focus();
    } else if (!publishOpen && dialog.open) dialog.close();
  }, [publishOpen]);

  const confirmNavigation = () =>
    !dirty || window.confirm("Leave and discard unsaved storefront changes?");
  const guardLink = (event: MouseEvent<HTMLAnchorElement>) => {
    if (!confirmNavigation()) event.preventDefault();
  };
  const logout = async () => {
    if (!confirmNavigation()) return;
    try {
      await client.logout();
      router.replace("/admin/login");
      router.refresh();
    } catch (caught) {
      setError(errorMessage(caught));
    }
  };

  if (loading && !bundle) {
    return (
      <main className="admin-state" aria-busy="true">
        <div className="admin-spinner" aria-hidden="true" />
        <h1>Loading storefront editor</h1>
        <p>Authorizing this store and loading its current draft.</p>
      </main>
    );
  }
  if (!bundle || !working) {
    const authentication = error?.kind === "authentication";
    return (
      <main className="admin-state" role="alert">
        <span className="admin-state-mark" aria-hidden="true">
          !
        </span>
        <h1>
          {authentication
            ? "Administrator sign-in required"
            : error?.kind === "forbidden"
              ? "Store access denied"
              : "Storefront editor unavailable"}
        </h1>
        <p>{error?.message ?? "The selected store could not be loaded."}</p>
        <div className="admin-state-actions">
          {authentication && (
            <Link
              className="button button-primary"
              href={`/admin/login?next=${encodeURIComponent(`/admin/stores/${storeId}/storefront`)}`}
              onClick={guardLink}
            >
              Sign in
            </Link>
          )}
          <button
            className="button button-secondary"
            type="button"
            onClick={() => void load()}
          >
            Try again
          </button>
          <Link
            className="button button-quiet"
            href="/admin"
            onClick={guardLink}
          >
            Choose another store
          </Link>
        </div>
      </main>
    );
  }

  const canManage = bundle.context.can_manage;
  const activeChanged =
    activeSection !== "overview" &&
    activeSection !== "preview" &&
    changes.includes(activeSection);
  const saveCurrent = async () => {
    if (!canManage || !activeChanged) return;
    setSaving(true);
    setError(null);
    setNotice(null);
    try {
      parseDraftDocument(working);
      let version: number;
      if (activeSection === "branding")
        version = await client.saveBranding(bundle.version, working.branding);
      else if (activeSection === "theme")
        version = await client.saveTheme(bundle.version, working.theme);
      else if (activeSection === "navigation")
        version = await client.saveNavigation(
          bundle.version,
          working.navigation,
        );
      else
        version = await client.saveHomepage(bundle.version, working.homepage);
      setBundle({
        ...bundle,
        version,
        document: {
          ...bundle.document,
          [activeSection]: structuredClone(working[activeSection]),
        },
      });
      setNotice(
        version === bundle.version
          ? "Draft already matched the server. No new revision was created."
          : `${sections.find((section) => section.id === activeSection)?.label} saved as draft version ${version}.`,
      );
    } catch (caught) {
      const next = errorMessage(caught);
      setError(next);
      setConflict(next.kind === "stale");
    } finally {
      setSaving(false);
    }
  };

  const publish = async () => {
    if (!canManage || dirty || publishingRef.current) return;
    publishingRef.current = true;
    setPublishing(true);
    setError(null);
    try {
      const published = await client.publish(bundle.version);
      setBundle({
        ...bundle,
        version: published.version,
        published_at: published.published_at,
        published,
        document: structuredClone(published.document),
      });
      setWorking(structuredClone(published.document));
      setNotice("Storefront published successfully.");
      setPublishOpen(false);
    } catch (caught) {
      const next = errorMessage(caught);
      setError(next);
      setConflict(next.kind === "stale");
    } finally {
      publishingRef.current = false;
      setPublishing(false);
    }
  };

  let preview = null;
  let previewError: ReturnType<typeof errorMessage> | null = null;
  if (activeSection === "preview") {
    try {
      preview = buildDraftPreview(working, bundle.context, client);
    } catch (caught) {
      previewError = errorMessage(caught);
    }
  }

  const route = `/admin/stores/${storeId}/storefront`;
  return (
    <div className="admin-shell">
      <aside className="admin-sidebar">
        <Link className="admin-brand" href="/admin" onClick={guardLink}>
          Commerce Studio
        </Link>
        <div className="admin-store-identity">
          <span>Selected store</span>
          <strong>{bundle.context.store_name}</strong>
          {bundle.context.authorization_scope === "platform" && (
            <small>Platform administration</small>
          )}
        </div>
        <nav aria-label="Storefront editor sections">
          <ul>
            {sections.map((section) => (
              <li key={section.id}>
                <Link
                  href={
                    section.id === "overview" ? route : `${route}/${section.id}`
                  }
                  aria-current={
                    activeSection === section.id ? "page" : undefined
                  }
                  onClick={(event) => {
                    guardLink(event);
                  }}
                >
                  <strong>{section.label}</strong>
                  <span>{section.description}</span>
                </Link>
              </li>
            ))}
          </ul>
        </nav>
        <Link className="admin-switch-store" href="/admin" onClick={guardLink}>
          Switch store
        </Link>
        <button
          type="button"
          className="button button-quiet"
          onClick={() => void logout()}
        >
          Sign out
        </button>
      </aside>
      <main className="admin-main">
        <header className="admin-topbar">
          <div>
            <p className="admin-eyebrow">Storefront presentation</p>
            <h1>
              {sections.find((section) => section.id === activeSection)?.label}
            </h1>
          </div>
          <div className="admin-status-group" aria-live="polite">
            <span
              className={`status-pill ${dirty ? "status-unsaved" : "status-draft"}`}
            >
              {dirty
                ? `${changes.length} unsaved area${changes.length === 1 ? "" : "s"}`
                : `Draft v${bundle.version}`}
            </span>
            <span
              className={`status-pill ${bundle.published_at ? "status-published" : ""}`}
            >
              {bundle.published_at
                ? `Published ${new Date(bundle.published_at).toLocaleString()}`
                : "Not published"}
            </span>
          </div>
        </header>

        {!canManage && (
          <div className="admin-readonly" role="status">
            <strong>Read-only presentation access.</strong> Store owners and
            store administrators can save and publish; your role can review
            drafts and previews.
          </div>
        )}
        {error && (
          <div className="admin-error" role="alert">
            <strong>
              {error.kind === "validation"
                ? "Review this draft"
                : "Action not completed"}
            </strong>
            <p>{error.message}</p>
            {error.path && <code>{error.path}</code>}
            {conflict && (
              <div className="admin-error-actions">
                <button
                  type="button"
                  className="button button-secondary"
                  onClick={() => void load("replace")}
                >
                  Reload server draft
                </button>
                <button
                  type="button"
                  className="button button-primary"
                  onClick={() => void load("reapply")}
                >
                  Load latest and reapply my edits
                </button>
              </div>
            )}
          </div>
        )}
        {notice && (
          <div className="admin-success" role="status">
            {notice}
          </div>
        )}

        {activeSection === "overview" && (
          <section
            className="admin-overview"
            aria-labelledby="overview-heading"
          >
            <div className="admin-hero-panel">
              <p className="admin-eyebrow">Versioned publishing</p>
              <h2 id="overview-heading">
                Shape the public storefront without exposing the draft.
              </h2>
              <p>
                Each save creates an immutable revision only when content
                changes. Publishing is explicit, store-scoped, and protected by
                optimistic concurrency.
              </p>
              <Link
                className="button button-primary"
                href={`${route}/branding`}
                onClick={guardLink}
              >
                Start with branding
              </Link>
            </div>
            <div className="admin-metric-grid">
              <article>
                <span>Draft version</span>
                <strong>{bundle.version}</strong>
                <p>
                  {dirty ? "Local edits not saved" : "Aligned with the server"}
                </p>
              </article>
              <article>
                <span>Published</span>
                <strong>{bundle.published_at ? "Live" : "Draft only"}</strong>
                <p>
                  {bundle.published_at
                    ? new Date(bundle.published_at).toLocaleString()
                    : "No public presentation yet"}
                </p>
              </article>
              <article>
                <span>Role</span>
                <strong>
                  {bundle.context.authorization_scope === "platform"
                    ? "Platform admin"
                    : bundle.context.role?.replaceAll("_", " ")}
                </strong>
                <p>{canManage ? "May edit and publish" : "Review access"}</p>
              </article>
            </div>
          </section>
        )}
        {activeSection === "branding" && (
          <BrandingEditor
            value={working.branding}
            client={client}
            readOnly={!canManage}
            onChange={(branding) => setWorking({ ...working, branding })}
          />
        )}
        {activeSection === "theme" && (
          <ThemeEditor
            value={working.theme}
            readOnly={!canManage}
            onChange={(theme) => setWorking({ ...working, theme })}
          />
        )}
        {activeSection === "navigation" && (
          <NavigationEditor
            value={working.navigation}
            client={client}
            readOnly={!canManage}
            onChange={(navigation) => setWorking({ ...working, navigation })}
          />
        )}
        {activeSection === "homepage" && (
          <HomepageEditor
            value={working.homepage}
            client={client}
            readOnly={!canManage}
            onChange={(homepage) => setWorking({ ...working, homepage })}
          />
        )}
        {activeSection === "preview" && preview && (
          <StorefrontPreview
            presentation={preview}
            device={device}
            onDeviceChange={setDevice}
          />
        )}
        {activeSection === "preview" && previewError && (
          <div className="admin-error" role="alert">
            <strong>Preview unavailable</strong>
            <p>{previewError.message}</p>
            {previewError.path && <code>{previewError.path}</code>}
          </div>
        )}

        <footer className="admin-actionbar">
          <div>
            <strong>{dirty ? "Unsaved draft changes" : "Draft saved"}</strong>
            <span>
              {activeChanged
                ? "Save this section before publishing."
                : dirty
                  ? "Open each changed section to save it."
                  : "Ready for review or publishing."}
            </span>
          </div>
          <div>
            {canManage &&
              activeSection !== "overview" &&
              activeSection !== "preview" && (
                <button
                  type="button"
                  className="button button-secondary"
                  disabled={!activeChanged || saving}
                  onClick={() => void saveCurrent()}
                >
                  {saving ? "Saving…" : "Save draft"}
                </button>
              )}
            {canManage && (
              <button
                type="button"
                className="button button-primary"
                disabled={dirty || publishing || bundle.version === 0}
                onClick={() => setPublishOpen(true)}
                ref={publishButtonRef}
              >
                Publish storefront
              </button>
            )}
          </div>
        </footer>
        <dialog
          ref={dialogRef}
          className="admin-dialog"
          aria-labelledby="publish-heading"
          aria-describedby="publish-description"
          aria-modal="true"
          onCancel={(event) => {
            event.preventDefault();
            if (!publishing) setPublishOpen(false);
          }}
          onClose={() => {
            setPublishOpen(false);
            publishButtonRef.current?.focus();
          }}
        >
          <p className="admin-eyebrow">Public change</p>
          <h2 id="publish-heading">Publish draft version {bundle.version}?</h2>
          <p id="publish-description">
            This replaces the public presentation with the currently saved
            draft. Unpublished edits are never included.
          </p>
          <div className="admin-dialog-actions">
            <button
              ref={cancelButtonRef}
              type="button"
              className="button button-quiet"
              onClick={() => setPublishOpen(false)}
            >
              Cancel
            </button>
            <button
              type="button"
              className="button button-primary"
              disabled={publishing}
              onClick={() => void publish()}
            >
              {publishing ? "Publishing…" : "Confirm publish"}
            </button>
          </div>
        </dialog>
      </main>
    </div>
  );
}
