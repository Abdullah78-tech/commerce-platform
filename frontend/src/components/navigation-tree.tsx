import Link from "next/link";

import type { PublicNavigationItem } from "@/storefront/types";

function NavigationLink({ item }: { item: PublicNavigationItem }) {
  return item.external ? (
    <a href={item.href} target="_blank" rel="noopener noreferrer external">
      {item.label}
    </a>
  ) : (
    <Link href={item.href}>{item.label}</Link>
  );
}

export function NavigationTree({
  items,
  className,
}: {
  items: PublicNavigationItem[];
  className?: string;
}) {
  return (
    <ul className={className}>
      {items.map((item, index) => (
        <li key={`${item.href}:${item.label}:${index}`}>
          <NavigationLink item={item} />
          {item.children.length > 0 && (
            <NavigationTree
              items={item.children}
              className="navigation-children"
            />
          )}
        </li>
      ))}
    </ul>
  );
}
