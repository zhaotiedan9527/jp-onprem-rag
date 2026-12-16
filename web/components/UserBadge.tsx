"use client";

import { useAuth } from "@/lib/auth";
import { useI18n } from "@/lib/i18n";

// 顶栏右端：登录中的用户 + 退出
export default function UserBadge() {
  const { me, isAdmin, logout } = useAuth();
  const { t } = useI18n();
  if (!me) return null;
  return (
    <div className="flex items-center gap-1.5 text-sm md:gap-2">
      <span className="flex min-w-0 items-center gap-1.5 rounded-full bg-slate-100 px-2.5 py-1 md:px-3">
        <span className="max-w-[6rem] truncate font-medium md:max-w-none">{me.display_name || me.username}</span>
        {isAdmin && <span className="hidden rounded bg-amber-100 px-1.5 text-xs text-amber-800 sm:inline">{t("adminBadge")}</span>}
      </span>
      {/* 手机：退出只显示图标 */}
      <button onClick={logout} title={t("logout")} aria-label={t("logout")} className="text-slate-500 hover:text-red-600">
        <span className="hidden whitespace-nowrap md:inline">{t("logout")}</span>
        <svg viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="1.8" strokeLinecap="round" strokeLinejoin="round" className="h-5 w-5 md:hidden">
          <path d="M9 21H5a2 2 0 0 1-2-2V5a2 2 0 0 1 2-2h4" />
          <path d="m16 17 5-5-5-5" />
          <path d="M21 12H9" />
        </svg>
      </button>
    </div>
  );
}
