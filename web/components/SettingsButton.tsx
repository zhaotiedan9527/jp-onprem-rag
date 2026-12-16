"use client";

import { useEffect, useRef, useState } from "react";
import ModelSettings from "@/components/ModelSettings";
import { useAuth } from "@/lib/auth";
import { LANGS, setLang, useI18n } from "@/lib/i18n";

// 设置按钮（齿轮）：电脑在右下角；手机、平板在右上角（右下角会挡住发送按钮）。点开后可以切换界面语言
export default function SettingsButton() {
  const { lang, t } = useI18n();
  const { isAdmin } = useAuth();
  const [open, setOpen] = useState(false);
  const ref = useRef<HTMLDivElement>(null);

  // 点菜单外面或按 Esc 关闭
  useEffect(() => {
    if (!open) return;
    const onDown = (e: MouseEvent) => {
      if (ref.current && !ref.current.contains(e.target as Node)) setOpen(false);
    };
    const onKey = (e: KeyboardEvent) => e.key === "Escape" && setOpen(false);
    document.addEventListener("mousedown", onDown);
    document.addEventListener("keydown", onKey);
    return () => {
      document.removeEventListener("mousedown", onDown);
      document.removeEventListener("keydown", onKey);
    };
  }, [open]);

  return (
    <div ref={ref} className="fixed top-2.5 right-3 z-50 lg:top-auto lg:right-4 lg:bottom-4">
      {open && (
        <div className="absolute top-11 right-0 max-h-[calc(100dvh-4rem)] w-[calc(100vw-1.5rem)] max-w-72 overflow-y-auto lg:top-auto lg:bottom-12 lg:max-h-[80vh] lg:w-72 rounded-xl border border-slate-200 bg-white p-3 text-sm shadow-lg">
          <p className="font-semibold">{t("settings")}</p>
          <p className="mt-3 text-xs text-slate-500">{t("language")}</p>
          <div className="mt-1 flex gap-1 rounded-lg bg-slate-100 p-1">
            {LANGS.map((l) => (
              <button
                key={l.code}
                onClick={() => setLang(l.code)}
                aria-pressed={lang === l.code}
                className={`flex-1 rounded-md px-2 py-1 ${lang === l.code ? "bg-white font-medium text-indigo-700 shadow-sm" : "text-slate-600 hover:text-slate-900"}`}
              >
                {l.label}
              </button>
            ))}
          </div>
          <p className="mt-2 text-xs leading-relaxed text-slate-400">{t("languageNote")}</p>
          {isAdmin && <ModelSettings />}
        </div>
      )}
      <button
        onClick={() => setOpen((o) => !o)}
        title={t("settings")}
        aria-label={t("settings")}
        aria-expanded={open}
        className={`flex h-9 w-9 items-center lg:h-10 lg:w-10 justify-center rounded-full border shadow-md transition ${
          open ? "border-indigo-300 bg-indigo-600 text-white" : "border-slate-200 bg-white text-slate-600 hover:text-indigo-600"
        }`}
      >
        {/* 齿轮图标（SVG，不依赖图标库） */}
        <svg viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="1.8" strokeLinecap="round" strokeLinejoin="round" className="h-5 w-5">
          <path d="M12.22 2h-.44a2 2 0 0 0-2 2v.18a2 2 0 0 1-1 1.73l-.43.25a2 2 0 0 1-2 0l-.15-.08a2 2 0 0 0-2.73.73l-.22.38a2 2 0 0 0 .73 2.73l.15.1a2 2 0 0 1 1 1.72v.51a2 2 0 0 1-1 1.74l-.15.09a2 2 0 0 0-.73 2.73l.22.38a2 2 0 0 0 2.73.73l.15-.08a2 2 0 0 1 2 0l.43.25a2 2 0 0 1 1 1.73V20a2 2 0 0 0 2 2h.44a2 2 0 0 0 2-2v-.18a2 2 0 0 1 1-1.73l.43-.25a2 2 0 0 1 2 0l.15.08a2 2 0 0 0 2.73-.73l.22-.39a2 2 0 0 0-.73-2.73l-.15-.08a2 2 0 0 1-1-1.74v-.5a2 2 0 0 1 1-1.74l.15-.09a2 2 0 0 0 .73-2.73l-.22-.38a2 2 0 0 0-2.73-.73l-.15.08a2 2 0 0 1-2 0l-.43-.25a2 2 0 0 1-1-1.73V4a2 2 0 0 0-2-2z" />
          <circle cx="12" cy="12" r="3" />
        </svg>
      </button>
    </div>
  );
}
