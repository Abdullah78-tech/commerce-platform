import { notFound } from "next/navigation";

import type { EditorSection } from "@/admin/types";
import { StorefrontAdmin } from "@/components/admin/storefront-admin";

const sections = new Set<EditorSection>([
  "overview",
  "branding",
  "theme",
  "navigation",
  "homepage",
  "preview",
]);
const UUID =
  /^[0-9a-f]{8}-[0-9a-f]{4}-[1-8][0-9a-f]{3}-[89ab][0-9a-f]{3}-[0-9a-f]{12}$/i;

export default async function StorefrontAdminPage({
  params,
}: {
  params: Promise<{ storeId: string; section?: string[] }>;
}) {
  const { storeId, section } = await params;
  if (!UUID.test(storeId)) notFound();
  if (section && section.length > 1) notFound();
  const active = section?.[0] ?? "overview";
  if (!sections.has(active as EditorSection)) notFound();
  return (
    <StorefrontAdmin
      storeId={storeId}
      activeSection={active as EditorSection}
    />
  );
}
