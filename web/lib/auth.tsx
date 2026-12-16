"use client";

// 登录状态：token 存在浏览器（localStorage），用户信息从 /auth/me 取。
// 没登录（或 token 过期）→ 跳到 /login。admin 才能看「評価」页、切换测试员工、切换模型。
import { usePathname, useRouter } from "next/navigation";
import { createContext, useCallback, useContext, useEffect, useState } from "react";
import { apiLogin, fetchMe, getToken, setToken, type Me } from "@/lib/api";

type Status = "loading" | "in" | "out";
type Ctx = {
  status: Status;
  me: Me | null;
  isAdmin: boolean;
  login: (username: string, password: string) => Promise<void>;
  logout: () => void;
};
const AuthContext = createContext<Ctx | null>(null);

export function AuthProvider({ children }: { children: React.ReactNode }) {
  const [me, setMe] = useState<Me | null>(null);
  const [status, setStatus] = useState<Status>("loading");
  const router = useRouter();
  const path = usePathname();

  const logout = useCallback(() => {
    setToken(null);
    setMe(null);
    setStatus("out");
  }, []);

  // 打开页面时：有 token 就问后端「我是谁」（顺便确认 token 还有效）
  useEffect(() => {
    let alive = true;
    const p = getToken() ? fetchMe() : Promise.reject(new Error("no token"));
    p.then((u) => {
      if (!alive) return;
      setMe(u);
      setStatus("in");
    }).catch(() => alive && logout());
    const onExpired = () => logout();
    window.addEventListener("auth:expired", onExpired); // 任何请求返回 401 时
    return () => {
      alive = false;
      window.removeEventListener("auth:expired", onExpired);
    };
  }, [logout]);

  // 没登录 → 登录页；已登录还在登录页 → 首页
  useEffect(() => {
    if (status === "out" && path !== "/login") router.replace("/login");
    if (status === "in" && path === "/login") router.replace("/");
  }, [status, path, router]);

  const login = useCallback(async (username: string, password: string) => {
    const { token, user } = await apiLogin(username, password);
    setToken(token);
    setMe(user);
    setStatus("in");
  }, []);

  return (
    <AuthContext.Provider value={{ status, me, isAdmin: me?.role === "admin", login, logout }}>{children}</AuthContext.Provider>
  );
}

export function useAuth(): Ctx {
  const c = useContext(AuthContext);
  if (!c) throw new Error("useAuth must be used inside <AuthProvider>");
  return c;
}

// 页面的「门卫」：没登录时不渲染页面（页面里的请求也就不会发出去）；評価页只有 admin 能进
const ADMIN_ONLY = ["/eval"];

export function AuthGate({ children }: { children: React.ReactNode }) {
  const { status, isAdmin } = useAuth();
  const path = usePathname();
  const router = useRouter();
  const adminPage = ADMIN_ONLY.some((p) => path.startsWith(p));
  useEffect(() => {
    if (status === "in" && adminPage && !isAdmin) router.replace("/");
  }, [status, adminPage, isAdmin, router]);
  if (path === "/login") return <>{children}</>;
  if (status !== "in" || (adminPage && !isAdmin)) {
    return <div className="flex h-full items-center justify-center text-sm text-slate-400">…</div>;
  }
  return <>{children}</>;
}
