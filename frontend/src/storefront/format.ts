import type { PublicPrice } from "@/storefront/types";

const POWERS_OF_TEN = [1, 10, 100, 1000, 10_000, 100_000, 1_000_000] as const;

export function formatMinorUnits(price: PublicPrice, locale = "en-US"): string {
  const divisor = POWERS_OF_TEN[price.minor_unit_count];
  if (!divisor || !Number.isSafeInteger(price.amount_minor))
    return "Price unavailable";
  return new Intl.NumberFormat(locale, {
    style: "currency",
    currency: price.currency_code,
    minimumFractionDigits: price.minor_unit_count,
    maximumFractionDigits: price.minor_unit_count,
  }).format(price.amount_minor / divisor);
}

export function majorToMinor(
  value: string | undefined,
  minorUnitCount: number,
): number | undefined {
  if (!value || value.length > 24 || !/^\d+(?:\.\d+)?$/.test(value))
    return undefined;
  const [whole, fraction = ""] = value.split(".");
  if (fraction.length > minorUnitCount) return undefined;
  const padded = fraction.padEnd(minorUnitCount, "0");
  const amount = Number(`${whole}${padded}`);
  return Number.isSafeInteger(amount) && amount <= 9_000_000_000_000_000_000
    ? amount
    : undefined;
}
