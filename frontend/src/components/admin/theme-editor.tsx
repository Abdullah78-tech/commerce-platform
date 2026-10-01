import { contrastRatio } from "@/admin/contracts";
import { copyThemePreset } from "@/admin/presets";
import type {
  ThemeConfiguration,
  ThemePalette,
  ThemePreset,
} from "@/admin/types";
import { Field } from "@/components/admin/editor-controls";

const paletteLabels: Record<keyof ThemePalette, string> = {
  background: "Page background",
  surface: "Surface",
  text: "Primary text",
  muted_text: "Muted text",
  primary: "Primary control",
  primary_text: "Primary control text",
  border: "Borders",
};

export function ThemeEditor({
  value,
  readOnly,
  onChange,
}: {
  value: ThemeConfiguration;
  readOnly: boolean;
  onChange: (value: ThemeConfiguration) => void;
}) {
  const ratios = [
    [
      "Text on background",
      contrastRatio(value.palette.text, value.palette.background),
    ],
    [
      "Text on surface",
      contrastRatio(value.palette.text, value.palette.surface),
    ],
    [
      "Muted text",
      contrastRatio(value.palette.muted_text, value.palette.background),
    ],
    [
      "Primary control",
      contrastRatio(value.palette.primary_text, value.palette.primary),
    ],
  ] as const;
  const selectPreset = (preset: ThemePreset) => {
    if (preset === "custom") onChange({ ...value, preset });
    else onChange(copyThemePreset(preset));
  };
  return (
    <fieldset className="admin-editor-grid" disabled={readOnly}>
      <legend className="sr-only">Controlled storefront theme</legend>
      <Field label="Starting preset">
        <select
          value={value.preset}
          onChange={(event) => selectPreset(event.target.value as ThemePreset)}
        >
          <option value="electronics">Electronics</option>
          <option value="beauty">Beauty</option>
          <option value="furniture">Furniture</option>
          <option value="custom">Custom controlled tokens</option>
        </select>
      </Field>
      <button
        type="button"
        className="button button-secondary admin-align-end"
        disabled={value.preset === "custom"}
        onClick={() =>
          value.preset !== "custom" && onChange(copyThemePreset(value.preset))
        }
      >
        Restore preset
      </button>
      <div className="admin-palette admin-span-full">
        {(Object.keys(paletteLabels) as (keyof ThemePalette)[]).map((token) => (
          <label key={token}>
            <span>{paletteLabels[token]}</span>
            <input
              type="color"
              value={value.palette[token]}
              onChange={(event) =>
                onChange({
                  ...value,
                  preset: "custom",
                  palette: {
                    ...value.palette,
                    [token]: event.target.value.toUpperCase(),
                  },
                })
              }
            />
            <code>{value.palette[token]}</code>
          </label>
        ))}
      </div>
      <section
        className="admin-contrast admin-span-full"
        aria-labelledby="contrast-heading"
      >
        <h3 id="contrast-heading">Contrast feedback</h3>
        <ul>
          {ratios.map(([label, ratio]) => (
            <li
              key={label}
              className={ratio >= 4.5 ? "contrast-pass" : "contrast-fail"}
            >
              <strong>{label}</strong> {ratio.toFixed(2)}:1 —{" "}
              {ratio >= 4.5 ? "AA pass" : "Needs adjustment"}
            </li>
          ))}
        </ul>
      </section>
      {(
        [
          ["Typography", "typography", ["modern", "editorial", "geometric"]],
          ["Buttons", "button_style", ["solid", "outline", "soft"]],
          [
            "Corner radius",
            "corner_radius",
            ["sharp", "subtle", "rounded", "pill"],
          ],
          [
            "Spacing",
            "spacing_density",
            ["compact", "comfortable", "spacious"],
          ],
          [
            "Product cards",
            "product_card_style",
            ["minimal", "bordered", "elevated"],
          ],
          ["Header", "header_style", ["minimal", "centered", "utility"]],
          ["Footer", "footer_style", ["compact", "columns", "editorial"]],
        ] as const
      ).map(([label, key, options]) => (
        <Field label={label} key={key}>
          <select
            value={value[key]}
            onChange={(event) =>
              onChange({
                ...value,
                preset: "custom",
                [key]: event.target.value,
              })
            }
          >
            {options.map((option) => (
              <option value={option} key={option}>
                {option.replaceAll("_", " ")}
              </option>
            ))}
          </select>
        </Field>
      ))}
      <p className="admin-note admin-span-full">
        CSS, scripts, external font URLs, and tracking code are never accepted.
        Only these bounded tokens are published.
      </p>
    </fieldset>
  );
}
