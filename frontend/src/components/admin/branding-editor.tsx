import type {
  AdminStorefrontClient,
  BrandingConfiguration,
} from "@/admin/types";
import { Field, MediaSelect } from "@/components/admin/editor-controls";

export function BrandingEditor({
  value,
  client,
  readOnly,
  onChange,
}: {
  value: BrandingConfiguration;
  client: AdminStorefrontClient;
  readOnly: boolean;
  onChange: (value: BrandingConfiguration) => void;
}) {
  const update = <K extends keyof BrandingConfiguration>(
    key: K,
    next: BrandingConfiguration[K],
  ) => onChange({ ...value, [key]: next });
  return (
    <fieldset className="admin-editor-grid" disabled={readOnly}>
      <legend className="sr-only">Brand presentation</legend>
      <Field
        label="Store display name"
        hint="Used as the accessible logo name when a logo image is selected."
      >
        <input
          required
          value={value.display_name}
          maxLength={200}
          onChange={(event) => update("display_name", event.target.value)}
        />
      </Field>
      <Field label="Tagline">
        <input
          value={value.tagline ?? ""}
          maxLength={240}
          onChange={(event) => update("tagline", event.target.value || null)}
        />
      </Field>
      <label className="admin-check">
        <input
          type="checkbox"
          checked={value.announcement_enabled}
          onChange={(event) =>
            update("announcement_enabled", event.target.checked)
          }
        />
        Show announcement bar
      </label>
      <Field label="Announcement text">
        <input
          value={value.announcement_text ?? ""}
          maxLength={300}
          onChange={(event) =>
            update("announcement_text", event.target.value || null)
          }
        />
      </Field>
      <MediaSelect
        label="Logo"
        value={value.logo_asset_id}
        client={client}
        onChange={(asset) => update("logo_asset_id", asset)}
      />
      <MediaSelect
        label="Compact mark / favicon"
        value={value.favicon_asset_id}
        client={client}
        onChange={(asset) => update("favicon_asset_id", asset)}
      />
      <MediaSelect
        label="Social sharing image"
        value={value.social_image_asset_id}
        client={client}
        onChange={(asset) => update("social_image_asset_id", asset)}
      />
      <Field label="Support email">
        <input
          type="email"
          value={value.support_email ?? ""}
          maxLength={254}
          onChange={(event) =>
            update("support_email", event.target.value || null)
          }
        />
      </Field>
      <Field
        label="Support phone"
        hint="Use international E.164 format, such as +12065550100."
      >
        <input
          type="tel"
          value={value.support_phone ?? ""}
          maxLength={16}
          onChange={(event) =>
            update("support_phone", event.target.value || null)
          }
        />
      </Field>
      <fieldset className="admin-subfieldset admin-span-full">
        <legend>Social links</legend>
        {value.social_links.map((link, index) => (
          <div
            className="admin-inline-fields"
            key={`${link.platform}:${index}`}
          >
            <Field label={`Platform ${index + 1}`}>
              <select
                value={link.platform}
                onChange={(event) => {
                  const links = [...value.social_links];
                  links[index] = {
                    ...link,
                    platform: event.target.value as typeof link.platform,
                  };
                  update("social_links", links);
                }}
              >
                {(
                  [
                    "facebook",
                    "instagram",
                    "linkedin",
                    "pinterest",
                    "tiktok",
                    "x",
                    "youtube",
                  ] as const
                ).map((platform) => (
                  <option value={platform} key={platform}>
                    {platform}
                  </option>
                ))}
              </select>
            </Field>
            <Field label="HTTPS URL">
              <input
                value={link.url}
                maxLength={500}
                onChange={(event) => {
                  const links = [...value.social_links];
                  links[index] = { ...link, url: event.target.value };
                  update("social_links", links);
                }}
              />
            </Field>
            <button
              type="button"
              className="button button-quiet"
              onClick={() =>
                update(
                  "social_links",
                  value.social_links.filter(
                    (_, position) => position !== index,
                  ),
                )
              }
            >
              Remove
            </button>
          </div>
        ))}
        <button
          type="button"
          className="button button-secondary"
          disabled={value.social_links.length >= 10}
          onClick={() =>
            update("social_links", [
              ...value.social_links,
              { platform: "instagram", url: "https://" },
            ])
          }
        >
          Add social link
        </button>
      </fieldset>
    </fieldset>
  );
}
