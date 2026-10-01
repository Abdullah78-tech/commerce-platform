import "./admin.css";

import type { ReactNode } from "react";

export const metadata = {
  title: "Commerce Studio",
  robots: { index: false, follow: false },
};

export default function AdminLayout({ children }: { children: ReactNode }) {
  return <div className="admin-root">{children}</div>;
}
