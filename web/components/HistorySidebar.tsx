"use client";

import { useEffect, useState } from "react";
import { clearHistory, deleteHistory, fetchHistory, type HistoryItem } from "@/lib/api";
import { useI18n, type Key } from "@/lib/i18n";

type Props = {
  asUser?: string; // admin 切换了测试员工时：那个员工的历史（普通用户由登录信息决定）
  refreshKey: number; // 有新的问答保存后 +1 → 重新读取
  activeId: number | null;
  disabled?: boolean; // 正在生成回答时不能切换
  onOpen: (id: number) => void;
  onDeleted: (id: number | "all") => void;
  onNew: () => void;
  open?: boolean; // 手机：抽屉是否打开（电脑上一直显示）
  onClose?: () => void;
};

// 按「今天 / 昨天 / 最近 7 天 / 更早」分组（返回词典的 key）
function groupOf(iso: string): Key {
  const d = new Date(iso);
  const today = new Date();
  today.setHours(0, 0, 0, 0);
  const days = Math.floor((today.getTime() - new Date(d.getFullYear(), d.getMonth(), d.getDate()).getTime()) / 86400000);
  if (days <= 0) return "today";
  if (days === 1) return "yesterday";
  if (days < 7) return "last7";
  return "older";
}

export default function HistorySidebar({ asUser, refreshKey, activeId, disabled, onOpen, onDeleted, onNew, open, onClose }: Props) {
  const { t, locale } = useI18n();
  const [items, setItems] = useState<HistoryItem[]>([]);
  const [q, setQ] = useState("");
  const [error, setError] = useState("");
  const [confirmId, setConfirmId] = useState<number | null>(null); // 删除要点两次，防止误删
  const [confirmAll, setConfirmAll] = useState(false);

  // 用户、关键词变化或有新记录时重新读取（输入关键词时等 300ms 再查，避免每打一个字都请求）
  useEffect(() => {
    const t = setTimeout(() => {
      fetchHistory(asUser, q.trim() || undefined)
        .then((h) => {
          setItems(h);
          setError("");
        })
        .catch((e) => setError(e instanceof Error ? e.message : String(e)));
    }, q ? 300 : 0);
    return () => clearTimeout(t);
  }, [asUser, q, refreshKey]);

  async function remove(id: number) {
    try {
      await deleteHistory(asUser, id);
      setItems((xs) => xs.filter((x) => x.id !== id));
      onDeleted(id);
    } catch (e) {
      setError(e instanceof Error ? e.message : String(e));
    }
    setConfirmId(null);
  }

  async function removeAll() {
    try {
      await clearHistory(asUser);
      setItems([]);
      onDeleted("all");
    } catch (e) {
      setError(e instanceof Error ? e.message : String(e));
    }
    setConfirmAll(false);
  }

  const groups: [Key, HistoryItem[]][] = [];
  for (const it of items) {
    const g = groupOf(it.created_at);
    const last = groups[groups.length - 1];
    if (last && last[0] === g) last[1].push(it);
    else groups.push([g, [it]]);
  }

  return (
    <>
    {open && <div className="fixed inset-0 z-30 bg-black/30 md:hidden" onClick={onClose} />}
    <aside
      className={`${open ? "fixed inset-y-0 left-0 z-40 flex w-72 max-w-[85vw] shadow-xl" : "hidden"} shrink-0 flex-col border-r border-slate-200 bg-slate-50 md:static md:z-auto md:flex md:w-64 md:shadow-none`}
    >
      <div className="flex flex-col gap-2 p-3">
        <div className="flex gap-2">
          <button
            onClick={onNew}
            disabled={disabled}
            className="flex-1 rounded-lg border border-slate-300 bg-white px-3 py-1.5 text-sm hover:border-indigo-400 hover:bg-indigo-50 disabled:opacity-40"
          >
            {t("newChat")}
          </button>
          <button onClick={onClose} aria-label={t("collapse")} className="rounded-lg px-2 text-lg text-slate-400 hover:bg-slate-200 md:hidden">
            ×
          </button>
        </div>
        <input
          value={q}
          onChange={(e) => setQ(e.target.value)}
          placeholder={t("searchHistory")}
          className="rounded-lg border border-slate-300 bg-white px-3 py-1.5 text-base focus:border-indigo-400 md:text-sm focus:outline-none"
        />
      </div>

      <div className="min-h-0 flex-1 overflow-y-auto px-2 pb-2">
        {error && <p className="px-2 text-xs text-red-600">{t("historyLoadError")}：{error}</p>}
        {!error && items.length === 0 && (
          <p className="px-2 py-4 text-center text-xs text-slate-400">{q ? t("notFound") : t("noHistory")}</p>
        )}
        {groups.map(([g, xs]) => (
          <div key={g} className="mb-2">
            <p className="px-2 py-1 text-xs font-medium text-slate-400">{t(g)}</p>
            {xs.map((it) => (
              <div
                key={it.id}
                className={`group flex items-center gap-1 rounded-md px-2 py-1.5 text-sm ${
                  activeId === it.id ? "bg-indigo-100 text-indigo-900" : "hover:bg-slate-200/70"
                }`}
              >
                <button
                  onClick={() => !disabled && onOpen(it.id)}
                  disabled={disabled}
                  title={`${it.question}\n${new Date(it.created_at).toLocaleString(locale)}`}
                  className="min-w-0 flex-1 truncate text-left"
                >
                  {it.mode === "agent" && <span className="mr-1">🔧</span>}
                  {it.question}
                </button>
                {confirmId === it.id ? (
                  <span className="flex shrink-0 gap-1">
                    <button onClick={() => remove(it.id)} className="rounded bg-red-600 px-1.5 text-xs text-white">
                      {t("delete")}
                    </button>
                    <button onClick={() => setConfirmId(null)} className="rounded bg-slate-200 px-1.5 text-xs">
                      {t("back")}
                    </button>
                  </span>
                ) : (
                  <button
                    onClick={() => setConfirmId(it.id)}
                    title={t("delete")}
                    className="shrink-0 rounded px-1 text-slate-400 md:opacity-0 md:group-hover:opacity-100 hover:bg-slate-300 hover:text-red-600"
                  >
                    ×
                  </button>
                )}
              </div>
            ))}
          </div>
        ))}
      </div>

      {items.length > 0 && (
        <div className="border-t border-slate-200 p-3 text-xs">
          {confirmAll ? (
            <div className="flex items-center gap-2">
              <span className="text-slate-600">{t("clearConfirm")}</span>
              <button onClick={removeAll} className="rounded bg-red-600 px-2 py-0.5 text-white">
                {t("yes")}
              </button>
              <button onClick={() => setConfirmAll(false)} className="rounded bg-slate-200 px-2 py-0.5">
                {t("no")}
              </button>
            </div>
          ) : (
            <button onClick={() => setConfirmAll(true)} className="text-slate-500 hover:text-red-600">
              {t("clearAll")}
            </button>
          )}
        </div>
      )}
    </aside>
    </>
  );
}
