import type { ThemeConfiguration, ThemePreset } from "@/admin/types";

export const themePresets: Record<
  Exclude<ThemePreset, "custom">,
  ThemeConfiguration
> = {
  electronics: {
    preset: "electronics",
    palette: {
      background: "#FFFFFF",
      surface: "#F3F4F6",
      text: "#111827",
      muted_text: "#4B5563",
      primary: "#1D4ED8",
      primary_text: "#FFFFFF",
      border: "#D1D5DB",
    },
    typography: "modern",
    button_style: "solid",
    corner_radius: "subtle",
    spacing_density: "comfortable",
    product_card_style: "bordered",
    header_style: "minimal",
    footer_style: "columns",
  },
  beauty: {
    preset: "beauty",
    palette: {
      background: "#FFF9F7",
      surface: "#F5E8E5",
      text: "#281B1C",
      muted_text: "#674F52",
      primary: "#7B2F48",
      primary_text: "#FFFFFF",
      border: "#D8C4C7",
    },
    typography: "editorial",
    button_style: "soft",
    corner_radius: "rounded",
    spacing_density: "spacious",
    product_card_style: "minimal",
    header_style: "centered",
    footer_style: "editorial",
  },
  furniture: {
    preset: "furniture",
    palette: {
      background: "#F7F4EE",
      surface: "#E9E1D5",
      text: "#242018",
      muted_text: "#635B4E",
      primary: "#405642",
      primary_text: "#FFFFFF",
      border: "#C9BEAD",
    },
    typography: "geometric",
    button_style: "outline",
    corner_radius: "sharp",
    spacing_density: "comfortable",
    product_card_style: "elevated",
    header_style: "utility",
    footer_style: "columns",
  },
};

export function copyThemePreset(
  preset: Exclude<ThemePreset, "custom">,
): ThemeConfiguration {
  return structuredClone(themePresets[preset]);
}
