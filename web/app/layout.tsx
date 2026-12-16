import type { Metadata, Viewport } from "next";
import "./globals.css";
import SettingsButton from "@/components/SettingsButton";
import { AuthGate, AuthProvider } from "@/lib/auth";
import { I18nProvider } from "@/lib/i18n";

export const metadata: Metadata = {
  title: "社内規程 QA",
  description: "オンプレ RAG：就業規則に根拠付きで回答 / On-prem RAG with cited answers",
};

// 手机：按设备宽度显示；viewportFit=cover 让底部输入框能避开 iPhone 的 Home 条
export const viewport: Viewport = { width: "device-width", initialScale: 1, viewportFit: "cover" };

export default function RootLayout({ children }: LayoutProps<"/">) {
  return (
    <html lang="ja" className="h-full antialiased">
      <body className="h-dvh">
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
