"use client";

import Link from "next/link";
import { usePathname } from "next/navigation";
import { useAuth } from "@/lib/auth";
import { useI18n } from "@/lib/i18n";

// 顶栏左侧：Logo + 「チャット / 評価」切换（两个页面共用）
export default function NavTabs() {
  const path = usePathname();
  const { t } = useI18n();
  const { isAdmin } = useAuth();
  // 「評価」只有 admin 能看到
  const tabs = [{ href: "/", label: t("navChat") }, ...(isAdmin ? [{ href: "/eval", label: t("navEval") }] : [])];
  return (
    <div className="flex items-center gap-2 md:gap-4">
      <div className="flex items-center gap-2" title={t("appTitle")}>
        <div className="flex h-8 w-8 shrink-0 items-center justify-center rounded-lg bg-indigo-600 text-sm font-bold text-white">規</div>
        {/* 手机上只留「規」图标，省地方 */}
        <div className="hidden sm:block">
          <h1 className="text-base font-semibold leading-tight">{t("appTitle")}</h1>
          <p className="hidden text-xs text-slate-500 2xl:block">{t("appSubtitle")}</p>
        </div>
      </div>
      <nav className="flex gap-1 rounded-lg bg-slate-100 p-1 text-sm">
        {tabs.map((t) => {
          const active = t.href === "/" ? path === "/" : path.startsWith(t.href);
          return (
            <Link
              key={t.href}
              href={t.href}
              className={`rounded-md px-2.5 py-1 whitespace-nowrap md:px-3 ${active ? "bg-white font-medium text-indigo-700 shadow-sm" : "text-slate-600 hover:text-slate-900"}`}
            >
              {t.label}
            </Link>
          );
        })}
      </nav>
    </div>
  );
}
