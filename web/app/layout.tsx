import type { Metadata } from "next";
import "./globals.css";
import SettingsButton from "@/components/SettingsButton";
import { AuthGate, AuthProvider } from "@/lib/auth";
import { I18nProvider } from "@/lib/i18n";

export const metadata: Metadata = {
  title: "社内規程 QA",
  description: "オンプレ RAG：就業規則に根拠付きで回答 / On-prem RAG with cited answers",
};

export default function RootLayout({ children }: LayoutProps<"/">) {
  return (
    <html lang="ja" className="h-full antialiased">
      <body className="h-full">
        <I18nProvider>
          <AuthProvider>
            <AuthGate>{children}</AuthGate>
            <SettingsButton />
          </AuthProvider>
        </I18nProvider>
      </body>
    </html>
  );
}
