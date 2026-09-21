import { render, screen } from "@testing-library/react";
import { describe, expect, it } from "vitest";

import HomePage from "@/app/page";
import { englishMessages } from "@/i18n/messages/en";

describe("HomePage", () => {
  it("renders the translated primary heading", () => {
    render(<HomePage />);

    expect(
      screen.getByRole("heading", {
        level: 1,
        name: englishMessages.home.title,
      }),
    ).toBeInTheDocument();
  });
});
