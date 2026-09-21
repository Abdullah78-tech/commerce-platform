import type { Metadata } from "next";

import { englishMessages } from "@/i18n/messages/en";

import "./globals.css";

export const metadata: Metadata = {
  title: englishMessages.metadata.title,
  description: englishMessages.metadata.description,
};

export default function RootLayout({ children }: LayoutProps<"/">) {
  return (
    <html lang="en" className="h-full antialiased">
      <body className="flex min-h-full flex-col">{children}</body>
    </html>
  );
}
