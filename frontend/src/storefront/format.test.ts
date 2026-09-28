import { describe, expect, it } from "vitest";

import { formatMinorUnits, majorToMinor } from "@/storefront/format";

describe("currency formatting", () => {
  it("formats authoritative integer minor units without floating-point input", () => {
    expect(
      formatMinorUnits({
        amount_minor: 12345,
        currency_code: "USD",
        minor_unit_count: 2,
      }),
    ).toBe("$123.45");
    expect(
      formatMinorUnits({
        amount_minor: 500,
        currency_code: "JPY",
        minor_unit_count: 0,
      }),
    ).toBe("¥500");
  });

  it("converts bounded major-unit filters exactly", () => {
    expect(majorToMinor("19.9", 2)).toBe(1990);
    expect(majorToMinor("19.999", 2)).toBeUndefined();
    expect(majorToMinor("-1", 2)).toBeUndefined();
  });
});
