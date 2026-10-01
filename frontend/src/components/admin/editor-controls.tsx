import {
  cloneElement,
  isValidElement,
  useEffect,
  useId,
  useState,
  type ReactElement,
  type ReactNode,
} from "react";

import type {
  AdminMediaResource,
  AdminNamedResource,
  AdminResourceType,
  AdminStorefrontClient,
  InternalDestination,
  StorefrontLink,
} from "@/admin/types";

export function Field({
  label,
  hint,
  children,
}: {
  label: string;
  hint?: string;
  children: ReactNode;
}) {
  const id = useId();
  return (
    <label className="admin-field" htmlFor={id}>
      <span>{label}</span>
      {hint && <small>{hint}</small>}
      {isValidElement(children)
        ? cloneElement(children as ReactElement<{ id?: string }>, { id })
        : children}
    </label>
  );
}

export function ResourcePicker({
  label,
  resourceType,
  selected,
  client,
  multiple = true,
  nullable = true,
  maxSelected = 30,
  onChange,
}: {
  label: string;
  resourceType: AdminResourceType;
  selected: string[];
  client: AdminStorefrontClient;
  multiple?: boolean;
  nullable?: boolean;
  maxSelected?: number;
  onChange: (value: string[]) => void;
}) {
  const [search, setSearch] = useState("");
  const [items, setItems] = useState<
    (AdminMediaResource | AdminNamedResource)[]
  >([]);
  const [selectedItems, setSelectedItems] = useState<
    (AdminMediaResource | AdminNamedResource)[]
  >([]);
  const [cursor, setCursor] = useState<string | null>(null);
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState(false);
  const selectedKey = selected.join(",");
  useEffect(() => {
    let live = true;
    const timer = window.setTimeout(() => {
      setLoading(true);
      setError(false);
      client
        .listResources(resourceType, { search: search || undefined, selected })
        .then((page) => {
          if (live) {
            setItems(page.items);
            setSelectedItems(page.selected);
            setCursor(page.next_cursor);
          }
        })
        .catch(() => {
          if (live) setError(true);
        })
        .finally(() => {
          if (live) setLoading(false);
        });
    }, 150);
    return () => {
      live = false;
      window.clearTimeout(timer);
    };
    // selectedKey deliberately stabilizes selected identifiers as one dependency.
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [client, resourceType, search, selectedKey]);
  const merged = [...selectedItems, ...items].filter(
    (item, index, all) =>
      all.findIndex((candidate) => candidate.id === item.id) === index,
  );
  const toggle = (id: string) =>
    onChange(
      selected.includes(id)
        ? selected.filter((value) => value !== id)
        : multiple
          ? selected.length < maxSelected
            ? [...selected, id]
            : selected
          : [id],
    );
  const loadMore = async () => {
    if (!cursor || loading) return;
    setLoading(true);
    try {
      const page = await client.listResources(resourceType, {
        search: search || undefined,
        cursor,
        selected,
      });
      setItems((current) =>
        [...current, ...page.items].filter(
          (item, index, all) =>
            all.findIndex((candidate) => candidate.id === item.id) === index,
        ),
      );
      setSelectedItems(page.selected);
      setCursor(page.next_cursor);
      setError(false);
    } catch {
      setError(true);
    } finally {
      setLoading(false);
    }
  };
  return (
    <fieldset className="admin-resource-picker">
      <legend>{label}</legend>
      <Field label={`Search ${resourceType}`}>
        <input
          type="search"
          value={search}
          maxLength={100}
          onChange={(event) => setSearch(event.target.value)}
        />
      </Field>
      {nullable && !multiple && (
        <button
          type="button"
          className="button button-quiet"
          onClick={() => onChange([])}
        >
          No selection
        </button>
      )}
      {loading && items.length === 0 && (
        <p role="status">Loading eligible resources…</p>
      )}
      {error && <p role="alert">Eligible resources could not be loaded.</p>}
      {!loading && !error && merged.length === 0 && (
        <p className="admin-empty">No eligible resources found.</p>
      )}
      <ul
        className={
          resourceType === "media" ? "admin-media-grid" : "admin-resource-list"
        }
      >
        {merged.map((resource) => {
          const active = selected.includes(resource.id);
          const media =
            resourceType === "media" ? (resource as AdminMediaResource) : null;
          return (
            <li key={resource.id}>
              <button
                type="button"
                aria-pressed={active}
                aria-label={
                  media
                    ? `${active ? "Deselect" : "Select"} ${media.mime_type.replace("image/", "").toUpperCase()} media, ${media.width} by ${media.height} pixels`
                    : `${active ? "Deselect" : "Select"} ${(resource as AdminNamedResource).name}, slug ${(resource as AdminNamedResource).slug}`
                }
                onClick={() => toggle(resource.id)}
              >
                {media ? (
                  <>
                    {/* eslint-disable-next-line @next/next/no-img-element */}
                    <img
                      src={client.mediaUrl(media.id)}
                      alt=""
                      width={media.width}
                      height={media.height}
                    />
                    <span>
                      {media.width}×{media.height} ·{" "}
                      {media.mime_type.replace("image/", "").toUpperCase()}
                    </span>
                  </>
                ) : (
                  <>
                    <strong>{(resource as AdminNamedResource).name}</strong>
                    <span>/{(resource as AdminNamedResource).slug}</span>
                  </>
                )}
                <span>{active ? "Selected" : "Select"}</span>
              </button>
            </li>
          );
        })}
      </ul>
      {cursor && (
        <button
          type="button"
          className="button button-secondary"
          disabled={loading}
          onClick={() => void loadMore()}
        >
          Load more
        </button>
      )}
    </fieldset>
  );
}

export function LinkEditor({
  value,
  client,
  onChange,
  legend = "Destination",
}: {
  value: StorefrontLink;
  client: AdminStorefrontClient;
  onChange: (value: StorefrontLink) => void;
  legend?: string;
}) {
  return (
    <fieldset className="admin-subfieldset">
      <legend>{legend}</legend>
      <Field label="Link type">
        <select
          value={value.kind}
          onChange={(event) =>
            onChange(
              event.target.value === "external"
                ? {
                    kind: "external",
                    destination: null,
                    target_id: null,
                    query: null,
                    url: "https://",
                  }
                : {
                    kind: "internal",
                    destination: "home",
                    target_id: null,
                    query: null,
                    url: null,
                  },
            )
          }
        >
          <option value="internal">Internal storefront destination</option>
          <option value="external">External HTTPS destination</option>
        </select>
      </Field>
      {value.kind === "external" ? (
        <Field
          label="HTTPS URL"
          hint="HTTPS only; credentials, fragments, custom ports, controls, and backslashes are rejected."
        >
          <input
            value={value.url}
            maxLength={500}
            onChange={(event) =>
              onChange({ ...value, url: event.target.value })
            }
          />
        </Field>
      ) : (
        <>
          <Field label="Internal destination">
            <select
              value={value.destination}
              onChange={(event) => {
                const destination = event.target.value as InternalDestination;
                onChange({
                  kind: "internal",
                  destination,
                  target_id: null,
                  query: destination === "search" ? value.query : null,
                  url: null,
                });
              }}
            >
              <option value="home">Home</option>
              <option value="products">All products</option>
              <option value="product">Product</option>
              <option value="category">Category</option>
              <option value="collection">Collection</option>
              <option value="search">Search</option>
            </select>
          </Field>
          {["product", "category", "collection"].includes(
            value.destination,
          ) && (
            <ResourcePicker
              label="Store resource"
              resourceType={
                value.destination as "product" | "category" | "collection"
              }
              selected={value.target_id ? [value.target_id] : []}
              client={client}
              multiple={false}
              onChange={(selected) =>
                onChange({ ...value, target_id: selected[0] ?? null })
              }
            />
          )}
          {value.destination === "search" && (
            <Field label="Optional search query">
              <input
                value={value.query ?? ""}
                maxLength={100}
                onChange={(event) =>
                  onChange({ ...value, query: event.target.value || null })
                }
              />
            </Field>
          )}
        </>
      )}
    </fieldset>
  );
}

export function MediaSelect({
  label,
  value,
  client,
  nullable = true,
  onChange,
}: {
  label: string;
  value: string | null;
  client: AdminStorefrontClient;
  nullable?: boolean;
  onChange: (value: string | null) => void;
}) {
  return (
    <ResourcePicker
      label={label}
      resourceType="media"
      selected={value ? [value] : []}
      client={client}
      multiple={false}
      nullable={nullable}
      onChange={(selected) => onChange(selected[0] ?? null)}
    />
  );
}

export function MultiResourceSelect({
  label,
  resourceType,
  client,
  selected,
  onChange,
}: {
  label: string;
  resourceType: "product" | "category" | "collection";
  client: AdminStorefrontClient;
  selected: string[];
  onChange: (value: string[]) => void;
}) {
  return (
    <ResourcePicker
      label={label}
      resourceType={resourceType}
      client={client}
      selected={selected}
      maxSelected={12}
      onChange={onChange}
    />
  );
}
