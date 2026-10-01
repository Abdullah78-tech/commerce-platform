import type { StorefrontDraftDocument } from "@/admin/types";

export type DraftSection = keyof StorefrontDraftDocument;

const draftSections: readonly DraftSection[] = [
  "branding",
  "theme",
  "navigation",
  "homepage",
];

function same(first: unknown, second: unknown): boolean {
  return JSON.stringify(first) === JSON.stringify(second);
}

export function changedDraftSections(
  base: StorefrontDraftDocument,
  working: StorefrontDraftDocument,
): DraftSection[] {
  return draftSections.filter(
    (section) => !same(base[section], working[section]),
  );
}

export function reapplyChangedDraftSections(
  latest: StorefrontDraftDocument,
  base: StorefrontDraftDocument,
  working: StorefrontDraftDocument,
): StorefrontDraftDocument {
  const merged = structuredClone(latest);
  for (const section of changedDraftSections(base, working)) {
    merged[section] = structuredClone(working[section]) as never;
  }
  return merged;
}
