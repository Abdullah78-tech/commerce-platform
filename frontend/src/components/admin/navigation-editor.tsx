import { useState } from "react";

import type {
  NavigationConfiguration,
  NavigationItem,
  AdminStorefrontClient,
} from "@/admin/types";
import { Field, LinkEditor } from "@/components/admin/editor-controls";

function newItem(
  existing: NavigationItem[],
  prefix: string,
  reserved: NavigationItem[] = [],
): NavigationItem {
  const keys = new Set(
    [...existing, ...reserved].flatMap((item) => [
      item.key,
      ...item.children.map((child) => child.key),
    ]),
  );
  let position = keys.size + 1;
  while (keys.has(`${prefix}-${position}`)) position += 1;
  return {
    key: `${prefix}-${position}`,
    label: "New link",
    enabled: true,
    link: {
      kind: "internal",
      destination: "home",
      target_id: null,
      query: null,
      url: null,
    },
    children: [],
  };
}

function move<T>(values: T[], from: number, to: number): T[] {
  if (to < 0 || to >= values.length || from === to) return values;
  const next = [...values];
  const [item] = next.splice(from, 1);
  next.splice(to, 0, item!);
  return next;
}

function NavigationItemEditor({
  item,
  client,
  child,
  readOnly,
  onChange,
  onRemove,
}: {
  item: NavigationItem;
  client: AdminStorefrontClient;
  child: boolean;
  readOnly: boolean;
  onChange: (item: NavigationItem) => void;
  onRemove: () => void;
}) {
  return (
    <details
      className={child ? "admin-nav-item admin-nav-child" : "admin-nav-item"}
      open
    >
      <summary>
        <span>{item.label || "Untitled link"}</span>
        <span
          className={item.enabled ? "status-pill status-draft" : "status-pill"}
        >
          {item.enabled ? "Enabled" : "Disabled"}
        </span>
      </summary>
      <div className="admin-card-body">
        <div className="admin-inline-fields">
          <Field label="Stable key">
            <input
              value={item.key}
              maxLength={64}
              onChange={(event) =>
                onChange({ ...item, key: event.target.value })
              }
            />
          </Field>
          <Field label="Visible label">
            <input
              value={item.label}
              maxLength={80}
              onChange={(event) =>
                onChange({ ...item, label: event.target.value })
              }
            />
          </Field>
          <label className="admin-check">
            <input
              type="checkbox"
              checked={item.enabled}
              onChange={(event) =>
                onChange({ ...item, enabled: event.target.checked })
              }
            />
            Enabled
          </label>
        </div>
        <LinkEditor
          value={item.link}
          client={client}
          onChange={(link) => onChange({ ...item, link })}
        />
        {!readOnly && (
          <button
            type="button"
            className="button button-danger"
            onClick={onRemove}
          >
            Remove link
          </button>
        )}
      </div>
    </details>
  );
}

function NavigationList({
  title,
  values,
  client,
  readOnly,
  onChange,
  reserved,
}: {
  title: string;
  values: NavigationItem[];
  client: AdminStorefrontClient;
  readOnly: boolean;
  onChange: (items: NavigationItem[]) => void;
  reserved: NavigationItem[];
}) {
  const [dragged, setDragged] = useState<number | null>(null);
  return (
    <section
      className="admin-nav-list"
      aria-labelledby={`${title.toLowerCase()}-navigation-heading`}
    >
      <div className="admin-section-heading">
        <div>
          <p className="admin-eyebrow">Two-level navigation</p>
          <h3 id={`${title.toLowerCase()}-navigation-heading`}>{title}</h3>
        </div>
        {!readOnly && (
          <button
            type="button"
            className="button button-secondary"
            onClick={() =>
              onChange([
                ...values,
                newItem(values, title.toLowerCase(), reserved),
              ])
            }
            disabled={values.length >= 20}
          >
            Add parent link
          </button>
        )}
      </div>
      <ol className="admin-reorder-list">
        {values.map((item, index) => (
          <li
            key={item.key}
            draggable={!readOnly}
            onDragStart={() => setDragged(index)}
            onDragOver={(event) => event.preventDefault()}
            onDrop={() => {
              if (dragged !== null) onChange(move(values, dragged, index));
              setDragged(null);
            }}
          >
            <div
              className="admin-reorder-controls"
              aria-label={`Reorder ${item.label}`}
            >
              <span aria-hidden="true">⋮⋮</span>
              <button
                type="button"
                disabled={readOnly || index === 0}
                onClick={() => onChange(move(values, index, index - 1))}
                aria-label={`Move ${item.label} up`}
              >
                ↑
              </button>
              <button
                type="button"
                disabled={readOnly || index === values.length - 1}
                onClick={() => onChange(move(values, index, index + 1))}
                aria-label={`Move ${item.label} down`}
              >
                ↓
              </button>
            </div>
            <NavigationItemEditor
              item={item}
              client={client}
              child={false}
              readOnly={readOnly}
              onChange={(updated) =>
                onChange(
                  values.map((value, position) =>
                    position === index ? updated : value,
                  ),
                )
              }
              onRemove={() =>
                onChange(values.filter((_, position) => position !== index))
              }
            />
            <ol className="admin-child-list">
              {item.children.map((child, childIndex) => (
                <li key={child.key}>
                  <div
                    className="admin-reorder-controls"
                    aria-label={`Reorder ${child.label}`}
                  >
                    <button
                      type="button"
                      disabled={readOnly || childIndex === 0}
                      onClick={() =>
                        onChange(
                          values.map((value, position) =>
                            position === index
                              ? {
                                  ...value,
                                  children: move(
                                    value.children,
                                    childIndex,
                                    childIndex - 1,
                                  ),
                                }
                              : value,
                          ),
                        )
                      }
                      aria-label={`Move ${child.label} up`}
                    >
                      ↑
                    </button>
                    <button
                      type="button"
                      disabled={
                        readOnly || childIndex === item.children.length - 1
                      }
                      onClick={() =>
                        onChange(
                          values.map((value, position) =>
                            position === index
                              ? {
                                  ...value,
                                  children: move(
                                    value.children,
                                    childIndex,
                                    childIndex + 1,
                                  ),
                                }
                              : value,
                          ),
                        )
                      }
                      aria-label={`Move ${child.label} down`}
                    >
                      ↓
                    </button>
                  </div>
                  <NavigationItemEditor
                    item={child}
                    client={client}
                    child
                    readOnly={readOnly}
                    onChange={(updated) =>
                      onChange(
                        values.map((value, position) =>
                          position === index
                            ? {
                                ...value,
                                children: value.children.map((entry, target) =>
                                  target === childIndex ? updated : entry,
                                ),
                              }
                            : value,
                        ),
                      )
                    }
                    onRemove={() =>
                      onChange(
                        values.map((value, position) =>
                          position === index
                            ? {
                                ...value,
                                children: value.children.filter(
                                  (_, target) => target !== childIndex,
                                ),
                              }
                            : value,
                        ),
                      )
                    }
                  />
                </li>
              ))}
            </ol>
            {!readOnly && item.children.length < 10 && (
              <button
                type="button"
                className="button button-quiet admin-add-child"
                onClick={() =>
                  onChange(
                    values.map((value, position) =>
                      position === index
                        ? {
                            ...value,
                            children: [
                              ...value.children,
                              newItem(values, `${item.key}-child`, reserved),
                            ],
                          }
                        : value,
                    ),
                  )
                }
              >
                Add child under {item.label}
              </button>
            )}
          </li>
        ))}
      </ol>
      {values.length === 0 && (
        <p className="admin-empty">No links configured.</p>
      )}
    </section>
  );
}

export function NavigationEditor({
  value,
  client,
  readOnly,
  onChange,
}: {
  value: NavigationConfiguration;
  client: AdminStorefrontClient;
  readOnly: boolean;
  onChange: (value: NavigationConfiguration) => void;
}) {
  return (
    <fieldset className="admin-navigation-editor" disabled={readOnly}>
      <legend className="sr-only">Header and footer navigation</legend>
      <NavigationList
        title="Header"
        values={value.header}
        client={client}
        readOnly={readOnly}
        onChange={(header) => onChange({ ...value, header })}
        reserved={value.footer}
      />
      <NavigationList
        title="Footer"
        values={value.footer}
        client={client}
        readOnly={readOnly}
        onChange={(footer) => onChange({ ...value, footer })}
        reserved={value.header}
      />
      <p className="admin-note">
        Navigation is limited to parents and one child level. Policy
        destinations are unavailable until store-scoped policy content exists.
      </p>
    </fieldset>
  );
}
