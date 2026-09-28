import { fireEvent, render, screen } from "@testing-library/react";
import { describe, expect, it, vi } from "vitest";

import ErrorPage from "@/app/error";

describe("ErrorPage", () => {
  it("shows a generic recoverable error without raw details", () => {
    const retry = vi.fn();
    render(
      <ErrorPage error={new Error("postgres password secret")} retry={retry} />,
    );
    expect(
      screen.queryByText(/postgres password secret/i),
    ).not.toBeInTheDocument();
    fireEvent.click(screen.getByRole("button", { name: "Try again" }));
    expect(retry).toHaveBeenCalledOnce();
  });
});
