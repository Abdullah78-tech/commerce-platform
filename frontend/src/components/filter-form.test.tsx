import { render, screen } from "@testing-library/react";
import { describe, expect, it } from "vitest";

import { FilterForm } from "@/components/filter-form";

describe("FilterForm", () => {
  it("restores URL-owned filter state", () => {
    render(
      <FilterForm
        parameters={{
          q: "camera",
          min: "10",
          available: "true",
          sort: "price_asc",
          attribute: "material:metal",
        }}
        categories={[]}
        collections={[]}
        currency={{ code: "USD", minor_unit_count: 2 }}
      />,
    );
    expect(
      screen.getByRole("searchbox", { name: "Search products" }),
    ).toHaveValue("camera");
    expect(
      screen.getByRole("checkbox", { name: "Available only" }),
    ).toBeChecked();
    expect(screen.getByRole("combobox", { name: "Sort by" })).toHaveValue(
      "price_asc",
    );
    expect(
      screen.getByRole("textbox", { name: "Attribute filter" }),
    ).toHaveValue("material:metal");
  });
});
