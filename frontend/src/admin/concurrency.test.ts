import { describe, expect, it } from "vitest";

import {
  changedDraftSections,
  reapplyChangedDraftSections,
} from "@/admin/concurrency";
import { adminDocumentFixture } from "@/admin/test-fixtures";

describe("storefront draft concurrency", () => {
  it("reapplies only locally changed sections over the latest server draft", () => {
    const base = adminDocumentFixture();
    const working = structuredClone(base);
    working.branding.display_name = "Local branding";
    const latest = structuredClone(base);
    latest.branding.tagline = "Server tagline";
    latest.theme.typography = "editorial";

    expect(changedDraftSections(base, working)).toEqual(["branding"]);
    expect(reapplyChangedDraftSections(latest, base, working)).toEqual({
      ...latest,
      branding: working.branding,
    });
  });

  it("returns the latest server document when there are no local changes", () => {
    const base = adminDocumentFixture();
    const latest = structuredClone(base);
    latest.navigation.header[0]!.label = "Server navigation";

    expect(reapplyChangedDraftSections(latest, base, base)).toEqual(latest);
  });
});
