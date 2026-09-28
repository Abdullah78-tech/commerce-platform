import { Fragment, type ReactNode } from "react";

import { parsePublicDescription } from "@/storefront/contracts";
import type {
  PublicDescription,
  PublicDescriptionDocument,
  PublicDescriptionMark,
  PublicDescriptionNode,
} from "@/storefront/types";

function renderText(
  text: string,
  marks: PublicDescriptionMark[] | undefined,
  key: string,
): ReactNode {
  let result: ReactNode = text;
  for (const mark of marks ?? []) {
    switch (mark.type) {
      case "bold":
        result = <strong>{result}</strong>;
        break;
      case "italic":
        result = <em>{result}</em>;
        break;
      case "underline":
        result = <u>{result}</u>;
        break;
      case "link":
        result = (
          <a href={mark.attrs.href} target="_blank" rel="noopener noreferrer">
            {result}
          </a>
        );
        break;
    }
  }
  return <Fragment key={key}>{result}</Fragment>;
}

function renderNode(node: PublicDescriptionNode, key: string): ReactNode {
  if (node.type === "text") {
    return renderText(node.text, node.marks, key);
  }
  if (node.type === "hard_break") return <br key={key} />;

  const children = node.content.map((child, index) =>
    renderNode(child, `${key}-${index}`),
  );
  switch (node.type) {
    case "paragraph":
      return <p key={key}>{children}</p>;
    case "heading":
      if (node.attrs.level === 2) return <h2 key={key}>{children}</h2>;
      if (node.attrs.level === 3) return <h3 key={key}>{children}</h3>;
      return <h4 key={key}>{children}</h4>;
    case "bullet_list":
      return <ul key={key}>{children}</ul>;
    case "ordered_list":
      return <ol key={key}>{children}</ol>;
    case "list_item":
      return <li key={key}>{children}</li>;
  }
}

function renderDocument(document: PublicDescriptionDocument): ReactNode {
  return document.content.map((node, index) =>
    renderNode(node, `description-${index}`),
  );
}

export function RichDescription({
  description,
}: {
  description: PublicDescription;
}) {
  let safeDescription: PublicDescription | null = null;
  try {
    safeDescription = parsePublicDescription(description);
  } catch {}
  return (
    <div className="rich-description">
      {safeDescription ? (
        renderDocument(safeDescription.document)
      ) : (
        <p>{String(description.plain_text ?? "").slice(0, 50_000)}</p>
      )}
    </div>
  );
}
