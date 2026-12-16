"use client";

// 浏览器里记住的小设置（目前只有 Reranker 开关）。设置菜单里改，聊天页立刻生效
import { useCallback, useSyncExternalStore } from "react";

const KEY = "use-rerank";
const listeners = new Set<() => void>();
const subscribe = (cb: () => void) => {
  listeners.add(cb);
  return () => listeners.delete(cb);
};
const read = () => typeof window !== "undefined" && window.localStorage.getItem(KEY) === "1";

export function useRerankPref(): [boolean, (v: boolean) => void] {
  const v = useSyncExternalStore(subscribe, read, () => false);
  const set = useCallback((on: boolean) => {
    window.localStorage.setItem(KEY, on ? "1" : "0");
    listeners.forEach((cb) => cb());
  }, []);
  return [v, set];
}
