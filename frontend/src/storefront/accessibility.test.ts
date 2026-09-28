import { describe, expect, it } from "vitest";

function luminance(hex: string): number {
  const channels = hex
    .slice(1)
    .match(/.{2}/g)!
    .map((value) => Number.parseInt(value, 16) / 255)
    .map((value) =>
      value <= 0.04045 ? value / 12.92 : ((value + 0.055) / 1.055) ** 2.4,
    );
  return 0.2126 * channels[0]! + 0.7152 * channels[1]! + 0.0722 * channels[2]!;
}

function contrast(first: string, second: string): number {
  const [bright, dark] = [luminance(first), luminance(second)].sort(
    (a, b) => b - a,
  );
  return (bright! + 0.05) / (dark! + 0.05);
}

describe("theme contrast tokens", () => {
  it.each([
    ["electronics", "#111820", "#f4f6f8"],
    ["beauty", "#3a1828", "#f8f1e8"],
    ["furniture", "#2e291f", "#eee8dc"],
    ["electronics muted", "#59636f", "#ffffff"],
    ["beauty muted", "#755b65", "#fffaf4"],
    ["furniture muted", "#6a6253", "#f9f4ea"],
  ])("keeps %s text above WCAG AA", (_name, foreground, background) => {
    expect(contrast(foreground, background)).toBeGreaterThanOrEqual(4.5);
  });
});
