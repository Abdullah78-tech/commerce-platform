import { useState } from "react";

import type {
  AdminStorefrontClient,
  HomepageConfiguration,
  HomepageSection,
  StorefrontLink,
  TrustFeature,
} from "@/admin/types";
import {
  Field,
  LinkEditor,
  MediaSelect,
  MultiResourceSelect,
} from "@/components/admin/editor-controls";

const sectionLabels: Record<HomepageSection["type"], string> = {
  hero: "Hero",
  announcement: "Announcement",
  featured_products: "Featured products",
  featured_categories: "Featured categories",
  featured_collections: "Featured collections",
  image_with_text: "Image with text",
  trust_features: "Trust features",
  newsletter: "Newsletter placeholder",
};

const internalHome: StorefrontLink = {
  kind: "internal",
  destination: "home",
  target_id: null,
  query: null,
  url: null,
};

function uniqueKey(type: HomepageSection["type"], sections: HomepageSection[]) {
  const keys = new Set(sections.map((section) => section.key));
  let index = sections.length + 1;
  while (keys.has(`${type}-${index}`)) index += 1;
  return `${type}-${index}`;
}

function createSection(
  type: HomepageSection["type"],
  sections: HomepageSection[],
): HomepageSection {
  const base = { key: uniqueKey(type, sections), enabled: true };
  if (type === "hero")
    return {
      ...base,
      type,
      title: "Welcome",
      body: null,
      media_asset_id: null,
      media_alt_text: null,
      decorative: false,
      call_to_action_label: null,
      call_to_action_link: null,
    };
  if (type === "announcement")
    return { ...base, type, text: "A considered announcement", link: null };
  if (type === "featured_products")
    return {
      ...base,
      type,
      title: "Featured products",
      product_ids: [],
    };
  if (type === "featured_categories")
    return {
      ...base,
      type,
      title: "Featured categories",
      category_ids: [],
    };
  if (type === "featured_collections")
    return {
      ...base,
      type,
      title: "Featured collections",
      collection_ids: [],
    };
  if (type === "image_with_text")
    return {
      ...base,
      type,
      title: "Our story",
      body: "Tell customers what makes this store distinctive.",
      media_asset_id: "",
      media_alt_text: "",
      image_position: "start",
      link_label: null,
      link: null,
    };
  if (type === "trust_features")
    return {
      ...base,
      type,
      title: "Why shop with us",
      features: [
        {
          icon: "quality",
          title: "Considered quality",
          body: "Selected with care and presented clearly.",
        },
      ],
    };
  return {
    ...base,
    type,
    title: "Keep in touch",
    body: "Newsletter subscriptions will be available in a future release.",
  };
}

function move<T>(values: T[], from: number, to: number): T[] {
  if (to < 0 || to >= values.length || from === to) return values;
  const next = [...values];
  const [item] = next.splice(from, 1);
  next.splice(to, 0, item!);
  return next;
}

function OptionalLink({
  label,
  value,
  client,
  onChange,
}: {
  label: string;
  value: StorefrontLink | null;
  client: AdminStorefrontClient;
  onChange: (value: StorefrontLink | null) => void;
}) {
  return (
    <div className="admin-optional-link">
      <label className="admin-check">
        <input
          type="checkbox"
          checked={value !== null}
          onChange={(event) =>
            onChange(
              event.target.checked ? structuredClone(internalHome) : null,
            )
          }
        />
        {label}
      </label>
      {value && (
        <LinkEditor value={value} client={client} onChange={onChange} />
      )}
    </div>
  );
}

function SectionFields({
  section,
  client,
  onChange,
}: {
  section: HomepageSection;
  client: AdminStorefrontClient;
  onChange: (section: HomepageSection) => void;
}) {
  const update = (patch: object) =>
    onChange({ ...section, ...patch } as HomepageSection);
  if (section.type === "hero") {
    return (
      <>
        <Field label="Heading">
          <input
            value={section.title}
            maxLength={160}
            onChange={(event) => update({ title: event.target.value })}
          />
        </Field>
        <Field label="Body">
          <textarea
            value={section.body ?? ""}
            maxLength={500}
            rows={3}
            onChange={(event) => update({ body: event.target.value || null })}
          />
        </Field>
        <MediaSelect
          label="Hero media"
          value={section.media_asset_id}
          client={client}
          onChange={(media_asset_id) =>
            update({
              media_asset_id,
              media_alt_text: media_asset_id ? section.media_alt_text : null,
              decorative: media_asset_id ? section.decorative : false,
            })
          }
        />
        {section.media_asset_id && (
          <>
            <label className="admin-check">
              <input
                type="checkbox"
                checked={section.decorative}
                onChange={(event) =>
                  update({
                    decorative: event.target.checked,
                    media_alt_text: event.target.checked
                      ? null
                      : section.media_alt_text,
                  })
                }
              />
              Media is decorative
            </label>
            {!section.decorative && (
              <Field label="Meaningful media alt text">
                <input
                  required
                  value={section.media_alt_text ?? ""}
                  maxLength={300}
                  onChange={(event) =>
                    update({ media_alt_text: event.target.value })
                  }
                />
              </Field>
            )}
          </>
        )}
        <label className="admin-check">
          <input
            type="checkbox"
            checked={section.call_to_action_link !== null}
            onChange={(event) =>
              update({
                call_to_action_link: event.target.checked
                  ? structuredClone(internalHome)
                  : null,
                call_to_action_label: event.target.checked ? "Explore" : null,
              })
            }
          />
          Show call to action
        </label>
        {section.call_to_action_link && (
          <>
            <Field label="Call-to-action label">
              <input
                value={section.call_to_action_label ?? ""}
                maxLength={80}
                onChange={(event) =>
                  update({ call_to_action_label: event.target.value })
                }
              />
            </Field>
            <LinkEditor
              value={section.call_to_action_link}
              client={client}
              onChange={(call_to_action_link) =>
                update({ call_to_action_link })
              }
            />
          </>
        )}
      </>
    );
  }
  if (section.type === "announcement") {
    return (
      <>
        <Field label="Announcement">
          <input
            value={section.text}
            maxLength={300}
            onChange={(event) => update({ text: event.target.value })}
          />
        </Field>
        <OptionalLink
          label="Link this announcement"
          value={section.link}
          client={client}
          onChange={(link) => update({ link })}
        />
      </>
    );
  }
  if (section.type === "featured_products") {
    return (
      <>
        <Field label="Heading">
          <input
            value={section.title}
            maxLength={120}
            onChange={(event) => update({ title: event.target.value })}
          />
        </Field>
        <MultiResourceSelect
          label="Publicly eligible products"
          resourceType="product"
          client={client}
          selected={section.product_ids}
          onChange={(product_ids) => update({ product_ids })}
        />
      </>
    );
  }
  if (section.type === "featured_categories") {
    return (
      <>
        <Field label="Heading">
          <input
            value={section.title}
            maxLength={120}
            onChange={(event) => update({ title: event.target.value })}
          />
        </Field>
        <MultiResourceSelect
          label="Active categories"
          resourceType="category"
          client={client}
          selected={section.category_ids}
          onChange={(category_ids) => update({ category_ids })}
        />
      </>
    );
  }
  if (section.type === "featured_collections") {
    return (
      <>
        <Field label="Heading">
          <input
            value={section.title}
            maxLength={120}
            onChange={(event) => update({ title: event.target.value })}
          />
        </Field>
        <MultiResourceSelect
          label="Active collections"
          resourceType="collection"
          client={client}
          selected={section.collection_ids}
          onChange={(collection_ids) => update({ collection_ids })}
        />
      </>
    );
  }
  if (section.type === "image_with_text") {
    return (
      <>
        <Field label="Heading">
          <input
            value={section.title}
            maxLength={160}
            onChange={(event) => update({ title: event.target.value })}
          />
        </Field>
        <Field label="Body">
          <textarea
            value={section.body}
            maxLength={1000}
            rows={4}
            onChange={(event) => update({ body: event.target.value })}
          />
        </Field>
        <MediaSelect
          label="Image"
          value={section.media_asset_id || null}
          client={client}
          nullable={false}
          onChange={(media_asset_id) =>
            update({ media_asset_id: media_asset_id ?? "" })
          }
        />
        <Field
          label="Meaningful image alt text"
          hint="Required. Never inferred from filenames, paths, or identifiers."
        >
          <input
            required
            value={section.media_alt_text}
            maxLength={300}
            onChange={(event) => update({ media_alt_text: event.target.value })}
          />
        </Field>
        <Field label="Image position">
          <select
            value={section.image_position}
            onChange={(event) => update({ image_position: event.target.value })}
          >
            <option value="start">Start</option>
            <option value="end">End</option>
          </select>
        </Field>
        <label className="admin-check">
          <input
            type="checkbox"
            checked={section.link !== null}
            onChange={(event) =>
              update({
                link: event.target.checked
                  ? structuredClone(internalHome)
                  : null,
                link_label: event.target.checked ? "Learn more" : null,
              })
            }
          />
          Show link
        </label>
        {section.link && (
          <>
            <Field label="Link label">
              <input
                value={section.link_label ?? ""}
                maxLength={80}
                onChange={(event) => update({ link_label: event.target.value })}
              />
            </Field>
            <LinkEditor
              value={section.link}
              client={client}
              onChange={(link) => update({ link })}
            />
          </>
        )}
      </>
    );
  }
  if (section.type === "trust_features") {
    return (
      <>
        <Field label="Optional heading">
          <input
            value={section.title ?? ""}
            maxLength={120}
            onChange={(event) => update({ title: event.target.value || null })}
          />
        </Field>
        {section.features.map((feature, index) => (
          <fieldset
            className="admin-subfieldset"
            key={`${feature.icon}:${index}`}
          >
            <legend>Trust feature {index + 1}</legend>
            <Field label="Icon">
              <select
                value={feature.icon}
                onChange={(event) => {
                  const features = [...section.features];
                  features[index] = {
                    ...feature,
                    icon: event.target.value as TrustFeature["icon"],
                  };
                  update({ features });
                }}
              >
                {(
                  [
                    "delivery",
                    "quality",
                    "returns",
                    "secure",
                    "support",
                    "warranty",
                  ] as const
                ).map((icon) => (
                  <option value={icon} key={icon}>
                    {icon}
                  </option>
                ))}
              </select>
            </Field>
            <Field label="Title">
              <input
                value={feature.title}
                maxLength={80}
                onChange={(event) => {
                  const features = [...section.features];
                  features[index] = { ...feature, title: event.target.value };
                  update({ features });
                }}
              />
            </Field>
            <Field label="Body">
              <input
                value={feature.body}
                maxLength={200}
                onChange={(event) => {
                  const features = [...section.features];
                  features[index] = { ...feature, body: event.target.value };
                  update({ features });
                }}
              />
            </Field>
            <button
              type="button"
              className="button button-danger"
              disabled={section.features.length === 1}
              onClick={() =>
                update({
                  features: section.features.filter(
                    (_, position) => position !== index,
                  ),
                })
              }
            >
              Remove feature
            </button>
          </fieldset>
        ))}
        <button
          type="button"
          className="button button-secondary"
          disabled={section.features.length >= 6}
          onClick={() =>
            update({
              features: [
                ...section.features,
                {
                  icon: "support",
                  title: "Helpful support",
                  body: "Clear assistance when it is needed.",
                },
              ],
            })
          }
        >
          Add trust feature
        </button>
      </>
    );
  }
  return (
    <>
      <Field label="Heading">
        <input
          value={section.title}
          maxLength={120}
          onChange={(event) => update({ title: event.target.value })}
        />
      </Field>
      <Field label="Body">
        <textarea
          value={section.body ?? ""}
          maxLength={300}
          rows={3}
          onChange={(event) => update({ body: event.target.value || null })}
        />
      </Field>
      <p className="admin-warning">
        Newsletter signup is intentionally disabled and non-submitting until a
        secure subscription foundation exists.
      </p>
    </>
  );
}

export function HomepageEditor({
  value,
  client,
  readOnly,
  onChange,
}: {
  value: HomepageConfiguration;
  client: AdminStorefrontClient;
  readOnly: boolean;
  onChange: (value: HomepageConfiguration) => void;
}) {
  const [addType, setAddType] = useState<HomepageSection["type"]>("hero");
  const [dragged, setDragged] = useState<number | null>(null);
  const sections = value.sections;
  const changeSection = (index: number, section: HomepageSection) =>
    onChange({
      sections: sections.map((value, position) =>
        position === index ? section : value,
      ),
    });
  return (
    <fieldset className="admin-homepage-editor" disabled={readOnly}>
      <legend className="sr-only">Homepage sections</legend>
      <div className="admin-builder-toolbar">
        <Field label="Section type">
          <select
            value={addType}
            onChange={(event) =>
              setAddType(event.target.value as HomepageSection["type"])
            }
          >
            {(Object.keys(sectionLabels) as HomepageSection["type"][]).map(
              (type) => (
                <option value={type} key={type}>
                  {sectionLabels[type]}
                </option>
              ),
            )}
          </select>
        </Field>
        <button
          type="button"
          className="button button-primary"
          disabled={sections.length >= 30}
          onClick={() =>
            onChange({
              sections: [...sections, createSection(addType, sections)],
            })
          }
        >
          Add section
        </button>
      </div>
      <ol className="admin-section-list">
        {sections.map((section, index) => (
          <li
            key={section.key}
            draggable={!readOnly}
            onDragStart={() => setDragged(index)}
            onDragOver={(event) => event.preventDefault()}
            onDrop={() => {
              if (dragged !== null)
                onChange({ sections: move(sections, dragged, index) });
              setDragged(null);
            }}
          >
            <div
              className="admin-reorder-controls"
              aria-label={`Reorder ${sectionLabels[section.type]}`}
            >
              <span aria-hidden="true">⋮⋮</span>
              <button
                type="button"
                disabled={readOnly || index === 0}
                onClick={() =>
                  onChange({ sections: move(sections, index, index - 1) })
                }
                aria-label={`Move ${sectionLabels[section.type]} up`}
              >
                ↑
              </button>
              <button
                type="button"
                disabled={readOnly || index === sections.length - 1}
                onClick={() =>
                  onChange({ sections: move(sections, index, index + 1) })
                }
                aria-label={`Move ${sectionLabels[section.type]} down`}
              >
                ↓
              </button>
            </div>
            <details className="admin-section-card" open={index === 0}>
              <summary>
                <span>{sectionLabels[section.type]}</span>
                <code>{section.key}</code>
                <span
                  className={
                    section.enabled ? "status-pill status-draft" : "status-pill"
                  }
                >
                  {section.enabled ? "Enabled" : "Disabled"}
                </span>
              </summary>
              <div className="admin-card-body">
                <div className="admin-inline-fields">
                  <Field label="Stable key">
                    <input
                      value={section.key}
                      maxLength={64}
                      onChange={(event) =>
                        changeSection(index, {
                          ...section,
                          key: event.target.value,
                        })
                      }
                    />
                  </Field>
                  <label className="admin-check">
                    <input
                      type="checkbox"
                      checked={section.enabled}
                      onChange={(event) =>
                        changeSection(index, {
                          ...section,
                          enabled: event.target.checked,
                        })
                      }
                    />
                    Enabled
                  </label>
                </div>
                <SectionFields
                  section={section}
                  client={client}
                  onChange={(updated) => changeSection(index, updated)}
                />
                <div className="admin-card-actions">
                  <button
                    type="button"
                    className="button button-secondary"
                    disabled={sections.length >= 30}
                    onClick={() => {
                      const duplicate = structuredClone(section);
                      duplicate.key = uniqueKey(section.type, sections);
                      onChange({
                        sections: [
                          ...sections.slice(0, index + 1),
                          duplicate,
                          ...sections.slice(index + 1),
                        ],
                      });
                    }}
                  >
                    Duplicate safely
                  </button>
                  <button
                    type="button"
                    className="button button-danger"
                    onClick={() =>
                      onChange({
                        sections: sections.filter(
                          (_, position) => position !== index,
                        ),
                      })
                    }
                  >
                    Remove section
                  </button>
                </div>
              </div>
            </details>
          </li>
        ))}
      </ol>
      {sections.length === 0 && (
        <p className="admin-empty">
          No homepage sections yet. Add one to begin composing the storefront.
        </p>
      )}
    </fieldset>
  );
}
