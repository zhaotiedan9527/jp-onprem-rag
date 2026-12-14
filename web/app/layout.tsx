import type { Metadata } from "next";
import "./globals.css";

export const metadata: Metadata = {
  title: "社内規程 QA",
  description: "オンプレ RAG：就業規則に根拠付きで回答",
};

export default function RootLayout({ children }: LayoutProps<"/">) {
  return (
    <html lang="ja" className="h-full antialiased">
      <body className="h-full">{children}</body>
    </html>
  );
}
