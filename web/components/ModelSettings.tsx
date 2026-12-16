"use client";

import { useEffect, useState } from "react";
import { fetchModel, saveModel, shortModel, testModel, type ModelInfo, type ModelTest } from "@/lib/api";
import { useI18n } from "@/lib/i18n";
import { useRerankPref } from "@/lib/prefs";

// 设置菜单里的「回答模型」（只有 admin 能看到）：本地 Ollama ⇄ RunPod（填 Pod ID）
export default function ModelSettings() {
  const { t } = useI18n();
  const [info, setInfo] = useState<ModelInfo | null>(null);
  const [backend, setBackend] = useState<"ollama" | "pod">("ollama");
  const [podId, setPodId] = useState("");
  const [msg, setMsg] = useState<{ ok: boolean; text: string } | null>(null);
  const [busy, setBusy] = useState(false);
  const [useRerank, setUseRerank] = useRerankPref();
  const rerankOk = !!info?.reranker; // 当前使用的后端有 reranker（RunPod）才可以打开

  useEffect(() => {
    fetchModel()
      .then((m) => {
        setInfo(m);
        setBackend(m.backend);
        setPodId(m.pod_id);
      })
      .catch((e) => setMsg({ ok: false, text: String(e instanceof Error ? e.message : e) }));
  }, []);

  const showTest = (r: ModelTest) =>
    setMsg(
      r.ok
        ? { ok: true, text: t("connOk", { ms: r.ms, models: (r.models ?? []).join(", ") || "—" }) }
        : { ok: false, text: t("connFail", { error: r.error ?? "" }) },
    );

  async function run(f: () => Promise<void>) {
    setBusy(true);
    setMsg(null);
    try {
      await f();
    } catch (e) {
      setMsg({ ok: false, text: String(e instanceof Error ? e.message : e) });
    } finally {
      setBusy(false);
    }
  }

  const test = () => run(async () => showTest(await testModel(backend, podId.trim())));
  const save = () =>
    run(async () => {
      const m = await saveModel(backend, podId.trim());
      setInfo(m);
      setMsg({ ok: true, text: `${t("saved")}：${m.model}` });
      window.dispatchEvent(new Event("model:changed")); // 页面上的 reranker 开关、模型名跟着更新
    });

  return (
    <div className="mt-4 border-t border-slate-100 pt-3">
      <p className="text-xs text-slate-500">{t("modelSection")}</p>
      {info && (
        <p className="mt-1 text-xs text-slate-400" title={info.model}>
          {t("currentModel", { model: `${shortModel(info.model, info.label)} · ${info.backend === "pod" ? t("backendPod") : t("backendOllama")}` })}
        </p>
      )}
      <div className="mt-2 flex flex-col gap-1">
        {(["ollama", "pod"] as const).map((b) => {
          const full = b === "ollama" ? info?.ollama_model : info?.pod_model;
          const label = b === "ollama" ? info?.ollama_label : info?.pod_label;
          return (
            <label key={b} className="flex items-center gap-2 rounded-md px-1 py-1 whitespace-nowrap hover:bg-slate-50">
              <input type="radio" name="backend" checked={backend === b} onChange={() => setBackend(b)} />
              <span>{b === "ollama" ? t("backendOllama") : t("backendPod")}</span>
              <span className="ml-auto rounded bg-slate-100 px-1.5 text-xs text-slate-500" title={full}>
                {shortModel(full, label, b)}
              </span>
            </label>
          );
        })}
      </div>
      {backend === "pod" && (
        <div className="mt-2">
          <input
            value={podId}
            onChange={(e) => setPodId(e.target.value)}
            placeholder={t("podId")}
            spellCheck={false}
            className="w-full rounded-md border border-slate-300 px-2 py-1 font-mono text-xs focus:border-indigo-400 focus:outline-none"
          />
          <p className="mt-1 text-xs text-slate-400">{t("podIdHint")}</p>
          {info && !info.api_key_set && <p className="mt-1 text-xs text-amber-700">{t("apiKeyMissing")}</p>}
        </div>
      )}
      <div className="mt-2 flex gap-2">
        <button onClick={test} disabled={busy} className="rounded-md border border-slate-300 px-2 py-1 text-xs disabled:opacity-40">
          {t("testConn")}
        </button>
        <button onClick={save} disabled={busy} className="rounded-md bg-indigo-600 px-2 py-1 text-xs text-white disabled:opacity-40">
          {t("save")}
        </button>
      </div>
      <label
        className={`mt-3 flex items-center gap-2 ${rerankOk ? "" : "opacity-40"}`}
        title={rerankOk ? t("rerankHint") : t("rerankPodOnly")}
      >
        <input type="checkbox" disabled={!rerankOk} checked={rerankOk && useRerank} onChange={(e) => setUseRerank(e.target.checked)} />
        <span>Reranker</span>
        <span className="text-xs text-slate-400">{rerankOk ? t("rerankHint") : t("rerankPodOnly")}</span>
      </label>
      {msg && <p className={`mt-2 text-xs break-all ${msg.ok ? "text-emerald-700" : "text-red-600"}`}>{msg.text}</p>}
      <p className="mt-2 text-xs text-slate-400">{t("modelNote")}</p>
    </div>
  );
}
