import { render, screen } from "@testing-library/react";
import { describe, expect, it } from "vitest";

import { RichDescription } from "@/components/rich-description";
import type { PublicDescription } from "@/storefront/types";

function description(document: unknown, plainText = "Safe fallback") {
  return { document, plain_text: plainText } as PublicDescription;
}

describe("RichDescription", () => {
  it("renders marks while keeping text that resembles HTML escaped", () => {
    render(
      <RichDescription
        description={description({
          type: "doc",
          content: [
            {
              type: "paragraph",
              content: [
                {
                  type: "text",
                  text: "Bold",
                  marks: [{ type: "bold" }],
                },
                { type: "text", text: " and " },
                {
                  type: "text",
                  text: "italic",
                  marks: [{ type: "italic" }],
                },
                {
                  type: "text",
                  text: " <img src=x onerror=alert(1)>",
                },
              ],
            },
          ],
        })}
      />,
    );
    expect(screen.getByText("Bold").tagName).toBe("STRONG");
    expect(screen.getByText("italic").tagName).toBe("EM");
    expect(
      screen.getByText(/<img src=x onerror=alert\(1\)>/),
    ).toBeInTheDocument();
    expect(document.querySelector("img")).toBeNull();
  });

  it("preserves H2, H3, and H4 levels", () => {
    render(
      <RichDescription
        description={description({
          type: "doc",
          content: [2, 3, 4].map((level) => ({
            type: "heading",
            attrs: { level },
            content: [{ type: "text", text: `Heading ${level}` }],
          })),
        })}
      />,
    );
    expect(screen.getByRole("heading", { level: 2 })).toHaveTextContent(
      "Heading 2",
    );
    expect(screen.getByRole("heading", { level: 3 })).toHaveTextContent(
      "Heading 3",
    );
    expect(screen.getByRole("heading", { level: 4 })).toHaveTextContent(
      "Heading 4",
    );
  });

  it("renders bullet lists, ordered lists, list items, and hard breaks", () => {
    render(
      <RichDescription
        description={description({
          type: "doc",
          content: [
            {
              type: "bullet_list",
              content: [
                {
                  type: "list_item",
                  content: [
                    {
                      type: "paragraph",
                      content: [
                        { type: "text", text: "First" },
                        { type: "hard_break" },
                        { type: "text", text: "line" },
                      ],
                    },
                  ],
                },
              ],
            },
            {
              type: "ordered_list",
              content: [
                {
                  type: "list_item",
                  content: [
                    {
                      type: "paragraph",
                      content: [{ type: "text", text: "Second" }],
                    },
                  ],
                },
              ],
            },
          ],
        })}
      />,
    );
    expect(document.querySelectorAll("ul")).toHaveLength(1);
    expect(document.querySelectorAll("ol")).toHaveLength(1);
    expect(document.querySelectorAll("li")).toHaveLength(2);
    expect(document.querySelectorAll("br")).toHaveLength(1);
  });

  it("renders validated HTTP and HTTPS links with safe external attributes", () => {
    render(
      <RichDescription
        description={description({
          type: "doc",
          content: [
            {
              type: "paragraph",
              content: [
                {
                  type: "text",
                  text: "HTTP",
                  marks: [
                    { type: "link", attrs: { href: "http://example.com/a" } },
                  ],
                },
                { type: "text", text: " " },
                {
                  type: "text",
                  text: "HTTPS",
                  marks: [
                    {
                      type: "link",
                      attrs: { href: "https://example.com/b?q=1#part" },
                    },
                  ],
                },
              ],
            },
          ],
        })}
      />,
    );
    for (const link of screen.getAllByRole("link")) {
      expect(link).toHaveAttribute("target", "_blank");
      expect(link).toHaveAttribute("rel", "noopener noreferrer");
    }
  });

  it.each([
    "javascript:alert(1)",
    "data:text/html,bad",
    "file:///private/path",
    "//example.com/path",
    "https://bad host.example/path",
  ])("does not render the unsafe link %s as an anchor", (href) => {
    render(
      <RichDescription
        description={description(
          {
            type: "doc",
            content: [
              {
                type: "paragraph",
                content: [
                  {
                    type: "text",
                    text: "Unsafe",
                    marks: [{ type: "link", attrs: { href } }],
                  },
                ],
              },
            ],
          },
          "Safe fallback",
        )}
      />,
    );
    expect(screen.queryByRole("link")).toBeNull();
    expect(screen.getByText("Safe fallback")).toBeInTheDocument();
  });

  it.each([
    {
      type: "doc",
      content: [{ type: "blockquote", content: [] }],
    },
    {
      type: "doc",
      content: [
        {
          type: "paragraph",
          content: [
            { type: "text", text: "Unknown", marks: [{ type: "script" }] },
          ],
        },
      ],
    },
    {
      type: "doc",
      content: [],
      version: 1,
    },
  ])(
    "uses plain text when nodes, marks, or fields are unsupported",
    (document) => {
      render(
        <RichDescription
          description={description(document, "Safe fallback")}
        />,
      );
      expect(screen.getByText("Safe fallback")).toBeInTheDocument();
    },
  );

  it("falls back before recursively rendering an excessively deep document", () => {
    let nested: unknown = {
      type: "paragraph",
      content: [{ type: "text", text: "Too deep" }],
    };
    for (let index = 0; index < 9; index += 1) {
      nested = {
        type: "bullet_list",
        content: [{ type: "list_item", content: [nested] }],
      };
    }
    render(
      <RichDescription
        description={description(
          { type: "doc", content: [nested] },
          "Depth fallback",
        )}
      />,
    );
    expect(screen.getByText("Depth fallback")).toBeInTheDocument();
    expect(screen.queryByText("Too deep")).toBeNull();
  });
});
