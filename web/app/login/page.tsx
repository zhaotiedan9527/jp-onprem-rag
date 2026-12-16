"use client";

import { useEffect, useState } from "react";
import { NOTICE_KEY, useAuth } from "@/lib/auth";
import { useI18n } from "@/lib/i18n";

export default function LoginPage() {
  const { t } = useI18n();
  const { login, status } = useAuth();
  const [username, setUsername] = useState("");
  const [password, setPassword] = useState("");
  const [error, setError] = useState("");
  const [busy, setBusy] = useState(false);
  const [kicked, setKicked] = useState(false);

  // 别处登录了同一账号、这里被踢下线时，显示一次提示
  useEffect(() => {
    if (window.sessionStorage.getItem(NOTICE_KEY) === "replaced") {
      window.sessionStorage.removeItem(NOTICE_KEY);
      setKicked(true); // eslint-disable-line react-hooks/set-state-in-effect
    }
  }, []);

  async function submit(e: React.FormEvent) {
    e.preventDefault();
    setBusy(true);
    setError("");
    try {
      await login(username, password); // 成功后 AuthProvider 会跳到首页
    } catch (err) {
      setError(err instanceof Error ? err.message : String(err));
    } finally {
      setBusy(false);
    }
  }

  return (
    <div className="flex h-full items-center justify-center bg-slate-50 px-4">
      <form onSubmit={submit} className="w-full max-w-sm rounded-2xl border border-slate-200 bg-white p-8 shadow-sm">
        <div className="flex items-center gap-2">
          <div className="flex h-9 w-9 items-center justify-center rounded-lg bg-indigo-600 font-bold text-white">規</div>
          <div>
            <h1 className="font-semibold">{t("appTitle")}</h1>
            <p className="text-xs text-slate-500">{t("appSubtitle")}</p>
          </div>
        </div>
        <h2 className="mt-6 text-lg font-semibold">{t("loginHeading")}</h2>
        {kicked && (
          <p className="mt-3 rounded-md bg-amber-50 px-3 py-2 text-sm text-amber-800">{t("kickedOut")}</p>
        )}
        <label className="mt-4 block text-sm text-slate-600">{t("username")}</label>
        <input
          value={username}
          onChange={(e) => setUsername(e.target.value)}
          autoComplete="username"
          autoFocus
          required
          className="mt-1 w-full rounded-lg border border-slate-300 px-3 py-2 focus:border-indigo-400 focus:outline-none"
        />
        <label className="mt-3 block text-sm text-slate-600">{t("password")}</label>
        <input
          type="password"
          value={password}
          onChange={(e) => setPassword(e.target.value)}
          autoComplete="current-password"
          required
          className="mt-1 w-full rounded-lg border border-slate-300 px-3 py-2 focus:border-indigo-400 focus:outline-none"
        />
        {error && <p className="mt-3 text-sm text-red-600">{error}</p>}
        <button
          type="submit"
          disabled={busy || status === "loading"}
          className="mt-5 w-full rounded-lg bg-indigo-600 py-2 text-white disabled:opacity-50"
        >
          {busy ? t("loggingIn") : t("loginButton")}
        </button>
        <p className="mt-4 text-xs leading-relaxed text-slate-400">{t("loginHint")}</p>
      </form>
    </div>
  );
}
