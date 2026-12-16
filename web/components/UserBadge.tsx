"use client";

import { useAuth } from "@/lib/auth";
import { useI18n } from "@/lib/i18n";

// 顶栏右端：登录中的用户 + 退出
export default function UserBadge() {
  const { me, isAdmin, logout } = useAuth();
  const { t } = useI18n();
  if (!me) return null;
  return (
    <div className="flex items-center gap-2 text-sm">
      <span className="flex items-center gap-1.5 rounded-full bg-slate-100 px-3 py-1">
        <span className="font-medium">{me.display_name || me.username}</span>
        {isAdmin && <span className="rounded bg-amber-100 px-1.5 text-xs text-amber-800">{t("adminBadge")}</span>}
      </span>
      <button onClick={logout} className="text-slate-500 hover:text-red-600">
        {t("logout")}
      </button>
    </div>
  );
}
