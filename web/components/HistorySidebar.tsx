"use client";

import { useEffect, useState } from "react";
import { clearHistory, deleteHistory, fetchHistory, type HistoryItem } from "@/lib/api";

type Props = {
  user: string; // 社员番号，未登录 = guest
  refreshKey: number; // 有新的问答保存后 +1 → 重新读取
  activeId: number | null;
  disabled?: boolean; // 正在生成回答时不能切换
  onOpen: (id: number) => void;
  onDeleted: (id: number | "all") => void;
  onNew: () => void;
};

// 按「今日 / 昨日 / 過去7日間 / それ以前」分组
function groupOf(iso: string): string {
  const d = new Date(iso);
  const today = new Date();
  today.setHours(0, 0, 0, 0);
  const days = Math.floor((today.getTime() - new Date(d.getFullYear(), d.getMonth(), d.getDate()).getTime()) / 86400000);
  if (days <= 0) return "今日";
  if (days === 1) return "昨日";
  if (days < 7) return "過去7日間";
  return "それ以前";
}

export default function HistorySidebar({ user, refreshKey, activeId, disabled, onOpen, onDeleted, onNew }: Props) {
  const [items, setItems] = useState<HistoryItem[]>([]);
  const [q, setQ] = useState("");
  const [error, setError] = useState("");
  const [confirmId, setConfirmId] = useState<number | null>(null); // 删除要点两次，防止误删
  const [confirmAll, setConfirmAll] = useState(false);

  // 用户、关键词变化或有新记录时重新读取（输入关键词时等 300ms 再查，避免每打一个字都请求）
  useEffect(() => {
    const t = setTimeout(() => {
      fetchHistory(user, q.trim() || undefined)
        .then((h) => {
          setItems(h);
          setError("");
        })
        .catch((e) => setError(e instanceof Error ? e.message : String(e)));
    }, q ? 300 : 0);
    return () => clearTimeout(t);
  }, [user, q, refreshKey]);

  async function remove(id: number) {
    try {
      await deleteHistory(user, id);
      setItems((xs) => xs.filter((x) => x.id !== id));
      onDeleted(id);
    } catch (e) {
      setError(e instanceof Error ? e.message : String(e));
    }
    setConfirmId(null);
  }

  async function removeAll() {
    try {
      await clearHistory(user);
      setItems([]);
      onDeleted("all");
    } catch (e) {
      setError(e instanceof Error ? e.message : String(e));
    }
    setConfirmAll(false);
  }

  const groups: [string, HistoryItem[]][] = [];
  for (const it of items) {
    const g = groupOf(it.created_at);
    const last = groups[groups.length - 1];
    if (last && last[0] === g) last[1].push(it);
    else groups.push([g, [it]]);
  }

  return (
    <aside className="hidden w-64 shrink-0 flex-col border-r border-slate-200 bg-slate-50 md:flex">
      <div className="flex flex-col gap-2 p-3">
        <button
          onClick={onNew}
          disabled={disabled}
          className="rounded-lg border border-slate-300 bg-white px-3 py-1.5 text-sm hover:border-indigo-400 hover:bg-indigo-50 disabled:opacity-40"
        >
          ＋ 新しい会話
        </button>
        <input
          value={q}
          onChange={(e) => setQ(e.target.value)}
          placeholder="履歴を検索"
          className="rounded-lg border border-slate-300 bg-white px-3 py-1.5 text-sm focus:border-indigo-400 focus:outline-none"
        />
      </div>

      <div className="min-h-0 flex-1 overflow-y-auto px-2 pb-2">
        {error && <p className="px-2 text-xs text-red-600">履歴を読み込めません：{error}</p>}
        {!error && items.length === 0 && (
          <p className="px-2 py-4 text-center text-xs text-slate-400">{q ? "見つかりません" : "まだ履歴はありません"}</p>
        )}
        {groups.map(([g, xs]) => (
          <div key={g} className="mb-2">
            <p className="px-2 py-1 text-xs font-medium text-slate-400">{g}</p>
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
                  title={`${it.question}\n${new Date(it.created_at).toLocaleString("ja-JP")}`}
                  className="min-w-0 flex-1 truncate text-left"
                >
                  {it.mode === "agent" && <span className="mr-1">🔧</span>}
                  {it.question}
                </button>
                {confirmId === it.id ? (
                  <span className="flex shrink-0 gap-1">
                    <button onClick={() => remove(it.id)} className="rounded bg-red-600 px-1.5 text-xs text-white">
                      削除
                    </button>
                    <button onClick={() => setConfirmId(null)} className="rounded bg-slate-200 px-1.5 text-xs">
                      戻る
                    </button>
                  </span>
                ) : (
                  <button
                    onClick={() => setConfirmId(it.id)}
                    title="削除"
                    className="shrink-0 rounded px-1 text-slate-400 opacity-0 group-hover:opacity-100 hover:bg-slate-300 hover:text-red-600"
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
              <span className="text-slate-600">全部削除しますか？</span>
              <button onClick={removeAll} className="rounded bg-red-600 px-2 py-0.5 text-white">
                はい
              </button>
              <button onClick={() => setConfirmAll(false)} className="rounded bg-slate-200 px-2 py-0.5">
                いいえ
              </button>
            </div>
          ) : (
            <button onClick={() => setConfirmAll(true)} className="text-slate-500 hover:text-red-600">
              履歴を全部削除
            </button>
          )}
        </div>
      )}
    </aside>
  );
}
