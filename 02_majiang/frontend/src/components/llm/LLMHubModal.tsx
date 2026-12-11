import React, { useCallback, useEffect, useState } from "react";
import {
  CheckCircle2,
  Cpu,
  FileInput,
  KeyRound,
  Loader2,
  Plus,
  RefreshCw,
  Trash2,
  Wifi,
  X,
  XCircle,
} from "lucide-react";
import { api } from "../../services/api";
import { useGameStore } from "../../stores/gameStore";
import type { LLMProfileMeta, LLMTestResult } from "../../types/majiang";

export const LLMHubModal: React.FC = () => {
  const { llmHubOpen, setLlmHubOpen, loadMeta } = useGameStore();
  const [profiles, setProfiles] = useState<LLMProfileMeta[]>([]);
  const [loading, setLoading] = useState(false);
  const [tab, setTab] = useState<"list" | "edit" | "import">("list");
  const [notice, setNotice] = useState<{ tone: "ok" | "err"; text: string } | null>(null);

  // Per-profile test results
  const [testingId, setTestingId] = useState<string | null>(null);
  const [testResults, setTestResults] = useState<Record<string, LLMTestResult>>({});

  // Add/Edit form state
  const [formProfileId, setFormProfileId] = useState("");
  const [formName, setFormName] = useState("");
  const [formProvider, setFormProvider] = useState("openai_compatible");
  const [formBaseUrl, setFormBaseUrl] = useState("https://api.openai.com/v1");
  const [formModel, setFormModel] = useState("");
  const [formApiKey, setFormApiKey] = useState("");
  const [formTemp, setFormTemp] = useState(0.3);
  const [formTimeout, setFormTimeout] = useState(20);
  const [isEditingExisting, setIsEditingExisting] = useState(false);
  const [saving, setSaving] = useState(false);

  // Import .env state
  const [envPath, setEnvPath] = useState("/home/master/data/api/ww.env");
  const [envContent, setEnvContent] = useState("");
  const [importing, setImporting] = useState(false);

  const fetchProfiles = useCallback(async () => {
    setLoading(true);
    try {
      const res = await api.listLLMProfiles();
      setProfiles(res.profiles);
    } catch (err) {
      setNotice({
        tone: "err",
        text: err instanceof Error ? err.message : "加载模型配置失败",
      });
    } finally {
      setLoading(false);
    }
  }, []);

  useEffect(() => {
    if (llmHubOpen) {
      setNotice(null);
      fetchProfiles();
    }
  }, [llmHubOpen, fetchProfiles]);

  if (!llmHubOpen) return null;

  const startNewProfile = () => {
    setIsEditingExisting(false);
    setFormProfileId("");
    setFormName("");
    setFormProvider("openai_compatible");
    setFormBaseUrl("https://api.openai.com/v1");
    setFormModel("");
    setFormApiKey("");
    setFormTemp(0.3);
    setFormTimeout(20);
    setNotice(null);
    setTab("edit");
  };

  const startEditProfile = (p: LLMProfileMeta) => {
    setIsEditingExisting(true);
    setFormProfileId(p.profile_id);
    setFormName(p.name || p.profile_id);
    setFormProvider(p.provider || "openai_compatible");
    setFormBaseUrl(p.base_url || "https://api.openai.com/v1");
    setFormModel(p.model);
    setFormApiKey(""); // Never prefill plaintext key; blank preserves existing key
    setFormTemp(p.temperature ?? 0.3);
    setFormTimeout(p.timeout_seconds ?? 20);
    setNotice(null);
    setTab("edit");
  };

  const handleSaveProfile = async (e: React.FormEvent) => {
    e.preventDefault();
    setSaving(true);
    setNotice(null);
    try {
      await api.upsertLLMProfile({
        profile_id: formProfileId.trim(),
        name: formName.trim() || formProfileId.trim(),
        provider: formProvider.trim() || "openai_compatible",
        base_url: formBaseUrl.trim(),
        model: formModel.trim(),
        api_key: formApiKey.trim() || null,
        temperature: Number(formTemp),
        timeout_seconds: Number(formTimeout),
      });
      await fetchProfiles();
      await loadMeta();
      setFormApiKey("");
      setNotice({
        tone: "ok",
        text: `已安全保存配置「${formProfileId.trim()}」（密钥已写入 0600 本地私有文件，即时生效）`,
      });
      setTab("list");
    } catch (err) {
      setNotice({
        tone: "err",
        text: err instanceof Error ? err.message : "保存失败",
      });
    } finally {
      setSaving(false);
    }
  };

  const handleDeleteProfile = async (pid: string) => {
    setNotice(null);
    try {
      await api.deleteLLMProfile(pid);
      await fetchProfiles();
      await loadMeta();
      setNotice({ tone: "ok", text: `已删除本地配置「${pid}」` });
    } catch (err) {
      setNotice({
        tone: "err",
        text: err instanceof Error ? err.message : "删除失败",
      });
    }
  };

  const handleTestProfile = async (pid: string) => {
    setTestingId(pid);
    setNotice(null);
    try {
      const res = await api.testLLMConnection({ profile_id: pid, timeout_seconds: 25 });
      setTestResults((prev) => ({ ...prev, [pid]: res }));
    } catch (err) {
      setTestResults((prev) => ({
        ...prev,
        [pid]: {
          ok: false,
          profile_id: pid,
          model: "",
          base_url: "",
          latency_ms: 0,
          json_mode_used: false,
          error: err instanceof Error ? err.message : "测通请求失败",
        },
      }));
    } finally {
      setTestingId(null);
    }
  };

  const handleImportEnv = async () => {
    setImporting(true);
    setNotice(null);
    try {
      const res = await api.importLLMEnv({
        env_path: envContent.trim() ? null : envPath.trim() || null,
        env_content: envContent.trim() || null,
      });
      await fetchProfiles();
      await loadMeta();
      const importedNames = res.imported.map((p) => p.profile_id).join("、");
      const skipMsg = res.skipped.length ? `；跳过 ${res.skipped.length} 项（${res.skipped.join("；")}）` : "";
      setNotice({
        tone: res.imported.length > 0 ? "ok" : "err",
        text:
          res.imported.length > 0
            ? `已导入对话模型配置：${importedNames}${skipMsg}`
            : `未导入任何 openai-chat 配置${skipMsg}`,
      });
      if (res.imported.length > 0) {
        setEnvContent("");
        setTab("list");
      }
    } catch (err) {
      setNotice({
        tone: "err",
        text: err instanceof Error ? err.message : "导入失败",
      });
    } finally {
      setImporting(false);
    }
  };

  return (
    <div className="fixed inset-0 z-50 flex items-center justify-center bg-[#2b2118]/40 p-4 backdrop-blur-[2px]">
      <div className="gilt-panel flex max-h-[88vh] w-full max-w-2xl flex-col rounded-[6px] shadow-[0_24px_64px_rgba(43,33,24,0.26)]">
        {/* Header */}
        <div className="flex items-center justify-between border-b border-[#e2d3b8] bg-[#faf4e8] px-5 py-3.5 rounded-t-[6px]">
          <div className="flex items-center gap-2.5">
            <div className="flex h-8 w-8 items-center justify-center rounded-[4px] border border-[#155d41] bg-[#1b6e4e] text-[#fff6d6]">
              <Cpu className="h-4 w-4" />
            </div>
            <div>
              <h3 className="text-base font-black tracking-wider text-[#2a1f14]">
                AI 模型接入中心
              </h3>
              <p className="text-[11px] text-[#7c6448]">
                多厂商热配置 · 密钥 0600 本地隔离脱敏 · 一键实测连通与延迟
              </p>
            </div>
          </div>
          <button
            type="button"
            onClick={() => setLlmHubOpen(false)}
            className="p-1 text-[#7c6448] hover:text-[#2a1f14] cursor-pointer"
          >
            <X className="h-5 w-5" />
          </button>
        </div>

        {/* Sub-nav */}
        <div className="flex items-center justify-between border-b border-[#e2d3b8] px-5 py-2 text-xs">
          <div className="flex items-center gap-1.5">
            <button
              type="button"
              onClick={() => setTab("list")}
              className={`rounded-[3px] border px-3 py-1 font-bold transition cursor-pointer ${
                tab === "list"
                  ? "border-[#c79a4b] bg-[#fdf3dc] text-[#8a5713]"
                  : "border-transparent text-[#7c6448] hover:text-[#2a1f14]"
              }`}
            >
              模型列表 ({profiles.filter((p) => !p.is_mock).length})
            </button>
            <button
              type="button"
              onClick={startNewProfile}
              className={`inline-flex items-center gap-1 rounded-[3px] border px-3 py-1 font-bold transition cursor-pointer ${
                tab === "edit"
                  ? "border-[#155d41] bg-[#1b6e4e] text-white"
                  : "border-transparent text-[#7c6448] hover:text-[#2a1f14]"
              }`}
            >
              <Plus className="h-3.5 w-3.5" />
              {isEditingExisting ? "编辑模型" : "新增模型"}
            </button>
            <button
              type="button"
              onClick={() => {
                setNotice(null);
                setTab("import");
              }}
              className={`inline-flex items-center gap-1 rounded-[3px] border px-3 py-1 font-bold transition cursor-pointer ${
                tab === "import"
                  ? "border-[#c79a4b] bg-[#fdf3dc] text-[#8a5713]"
                  : "border-transparent text-[#7c6448] hover:text-[#2a1f14]"
              }`}
            >
              <FileInput className="h-3.5 w-3.5" />
              导入 .env
            </button>
          </div>
          <button
            type="button"
            onClick={fetchProfiles}
            className="inline-flex items-center gap-1 text-[11px] font-semibold text-[#7c6448] hover:text-[#2a1f14] cursor-pointer"
          >
            <RefreshCw className={`h-3 w-3 ${loading ? "animate-spin" : ""}`} />
            刷新
          </button>
        </div>

        {/* Notice banner */}
        {notice && (
          <div
            className={`mx-5 mt-3 rounded-[3px] border px-3 py-2 text-xs font-semibold ${
              notice.tone === "ok"
                ? "border-[#86efac] bg-[#edf9f2] text-[#14532d]"
                : "border-[#fca5a5] bg-[#fef2f2] text-[#b91c1c]"
            }`}
          >
            {notice.text}
          </div>
        )}

        {/* Body */}
        <div className="flex-1 overflow-y-auto p-5 text-xs">
          {tab === "list" && (
            <div className="space-y-2.5">
              {profiles.map((p) => {
                const tr = testResults[p.profile_id];
                const isTesting = testingId === p.profile_id;
                const canDelete = !p.is_mock && (p.source === "local_secrets" || p.source === "env_import");

                return (
                  <div
                    key={p.profile_id}
                    className="rounded-[4px] border border-[#e0d1b5] bg-white p-3.5 space-y-2 shadow-xs"
                  >
                    <div className="flex flex-wrap items-center justify-between gap-2">
                      <div className="flex items-center gap-2">
                        <span className="text-sm font-black text-[#2a1f14]">
                          {p.name || p.profile_id}
                        </span>
                        <span className="rounded-[2px] bg-[#fdf3dc] px-1.5 py-0.5 font-mono text-[10px] font-bold text-[#8a5713]">
                          {p.profile_id}
                        </span>
                        {p.is_mock ? (
                          <span className="rounded-[2px] border border-[#d6c29f] bg-[#faf4e8] px-1.5 py-0.5 text-[10px] text-[#7c6448]">
                            离线 Mock
                          </span>
                        ) : p.api_key_configured ? (
                          <span className="inline-flex items-center gap-1 rounded-[2px] border border-[#86efac] bg-[#edf9f2] px-1.5 py-0.5 text-[10px] font-bold text-[#15803d]">
                            <KeyRound className="h-2.5 w-2.5" />
                            {p.api_key_masked || "本地免密"}
                          </span>
                        ) : (
                          <span className="rounded-[2px] border border-[#f59e0b]/60 bg-[#fef8e8] px-1.5 py-0.5 text-[10px] font-bold text-[#9a5b0c]">
                            未配 Key
                          </span>
                        )}
                      </div>

                      <div className="flex items-center gap-1.5">
                        <button
                          type="button"
                          disabled={isTesting}
                          onClick={() => handleTestProfile(p.profile_id)}
                          className="inline-flex items-center gap-1 rounded-[3px] border border-[#c79a4b] bg-[#fdf3dc] px-2.5 py-1 text-[11px] font-bold text-[#8a5713] hover:bg-[#fae7be] disabled:opacity-50 cursor-pointer"
                        >
                          {isTesting ? (
                            <Loader2 className="h-3 w-3 animate-spin" />
                          ) : (
                            <Wifi className="h-3 w-3 text-[#15803d]" />
                          )}
                          测试连通
                        </button>
                        {!p.is_mock && (
                          <button
                            type="button"
                            onClick={() => startEditProfile(p)}
                            className="rounded-[3px] border border-[#d6c29f] bg-[#faf4e8] px-2 py-1 text-[11px] font-semibold text-[#5c4934] hover:border-[#b8832a] cursor-pointer"
                          >
                            编辑
                          </button>
                        )}
                        {canDelete && (
                          <button
                            type="button"
                            onClick={() => handleDeleteProfile(p.profile_id)}
                            title="删除本地配置"
                            className="rounded-[3px] border border-[#fca5a5] bg-[#fef2f2] p-1 text-[#dc2626] hover:bg-[#fee2e2] cursor-pointer"
                          >
                            <Trash2 className="h-3.5 w-3.5" />
                          </button>
                        )}
                      </div>
                    </div>

                    <div className="flex flex-wrap items-center gap-x-4 gap-y-1 font-mono text-[11px] text-[#6e5a42]">
                      <span>模型：{p.model}</span>
                      {p.base_url && <span className="truncate max-w-[340px]">地址：{p.base_url}</span>}
                    </div>

                    {tr && (
                      <div
                        className={`flex items-center justify-between gap-2 rounded-[3px] border px-2.5 py-1.5 text-[11px] ${
                          tr.ok
                            ? "border-[#86efac] bg-[#edf9f2] text-[#14532d]"
                            : "border-[#fca5a5] bg-[#fef2f2] text-[#991b1b]"
                        }`}
                      >
                        <div className="flex items-center gap-1.5">
                          {tr.ok ? (
                            <CheckCircle2 className="h-3.5 w-3.5 shrink-0 text-[#15803d]" />
                          ) : (
                            <XCircle className="h-3.5 w-3.5 shrink-0 text-[#dc2626]" />
                          )}
                          <span>
                            {tr.ok
                              ? `连通成功 · ${tr.latency_ms}ms · JSON模式=${tr.json_mode_used ? "原生" : "自动降级"}`
                              : `连通失败：${tr.error || "未知错误"}`}
                          </span>
                        </div>
                        {tr.ok && tr.prompt_tokens !== undefined && (
                          <span className="font-mono text-[10px] font-semibold text-[#15803d]">
                            Tokens: {tr.prompt_tokens}+{tr.completion_tokens ?? 0}
                          </span>
                        )}
                      </div>
                    )}
                  </div>
                );
              })}
            </div>
          )}

          {tab === "edit" && (
            <form onSubmit={handleSaveProfile} className="space-y-3.5">
              <div className="grid grid-cols-2 gap-3">
                <label className="block space-y-1">
                  <span className="font-semibold text-[#5c4934]">配置 ID（英文/数字/下划线）*</span>
                  <input
                    required
                    disabled={isEditingExisting}
                    placeholder="例如：ww / deepseek / ollama_qwen"
                    value={formProfileId}
                    onChange={(e) => setFormProfileId(e.target.value)}
                    className="w-full rounded-[3px] border border-[#d6c29f] bg-white px-2.5 py-1.5 font-mono text-[#2a1f14] disabled:opacity-60 focus:border-[#1b6e4e] focus:outline-none"
                  />
                </label>
                <label className="block space-y-1">
                  <span className="font-semibold text-[#5c4934]">显示名称</span>
                  <input
                    placeholder="例如：WW GPT-6.1"
                    value={formName}
                    onChange={(e) => setFormName(e.target.value)}
                    className="w-full rounded-[3px] border border-[#d6c29f] bg-white px-2.5 py-1.5 text-[#2a1f14] focus:border-[#1b6e4e] focus:outline-none"
                  />
                </label>
              </div>

              <div className="grid grid-cols-2 gap-3">
                <label className="block space-y-1">
                  <span className="font-semibold text-[#5c4934]">模型名称 (Model) *</span>
                  <input
                    required
                    placeholder="例如：gpt-6.1-sol / deepseek-flash"
                    value={formModel}
                    onChange={(e) => setFormModel(e.target.value)}
                    className="w-full rounded-[3px] border border-[#d6c29f] bg-white px-2.5 py-1.5 font-mono text-[#2a1f14] focus:border-[#1b6e4e] focus:outline-none"
                  />
                </label>
                <label className="block space-y-1">
                  <span className="font-semibold text-[#5c4934]">Provider 标识</span>
                  <input
                    placeholder="openai_compatible / deepseek / ollama"
                    value={formProvider}
                    onChange={(e) => setFormProvider(e.target.value)}
                    className="w-full rounded-[3px] border border-[#d6c29f] bg-white px-2.5 py-1.5 font-mono text-[#2a1f14] focus:border-[#1b6e4e] focus:outline-none"
                  />
                </label>
              </div>

              <label className="block space-y-1">
                <span className="font-semibold text-[#5c4934]">Base URL（自动兼容 /v1、/api/v3 与无后缀地址）*</span>
                <input
                  required
                  placeholder="https://www.aiwanwu.cc/v1"
                  value={formBaseUrl}
                  onChange={(e) => setFormBaseUrl(e.target.value)}
                  className="w-full rounded-[3px] border border-[#d6c29f] bg-white px-2.5 py-1.5 font-mono text-[#2a1f14] focus:border-[#1b6e4e] focus:outline-none"
                />
              </label>

              <label className="block space-y-1">
                <span className="font-semibold text-[#5c4934]">
                  API Key（{isEditingExisting ? "留空则保留已保存的密钥" : "仅写入 0600 本地私有文件，绝不回显明文"}）
                </span>
                <input
                  type="password"
                  autoComplete="off"
                  placeholder={isEditingExisting ? "••••••••（留空不修改）" : "sk-...（本地 Ollama 可留空）"}
                  value={formApiKey}
                  onChange={(e) => setFormApiKey(e.target.value)}
                  className="w-full rounded-[3px] border border-[#d6c29f] bg-white px-2.5 py-1.5 font-mono text-[#2a1f14] focus:border-[#1b6e4e] focus:outline-none"
                />
              </label>

              <div className="grid grid-cols-2 gap-3">
                <label className="block space-y-1">
                  <span className="font-semibold text-[#5c4934]">Temperature (0~2)</span>
                  <input
                    type="number"
                    step={0.1}
                    min={0}
                    max={2}
                    value={formTemp}
                    onChange={(e) => setFormTemp(Number(e.target.value))}
                    className="w-full rounded-[3px] border border-[#d6c29f] bg-white px-2.5 py-1.5 font-mono text-[#2a1f14]"
                  />
                </label>
                <label className="block space-y-1">
                  <span className="font-semibold text-[#5c4934]">单次超时 (秒)</span>
                  <input
                    type="number"
                    min={5}
                    max={120}
                    value={formTimeout}
                    onChange={(e) => setFormTimeout(Number(e.target.value))}
                    className="w-full rounded-[3px] border border-[#d6c29f] bg-white px-2.5 py-1.5 font-mono text-[#2a1f14]"
                  />
                </label>
              </div>

              <div className="flex justify-end gap-2 pt-2">
                <button
                  type="button"
                  onClick={() => setTab("list")}
                  className="rounded-[3px] border border-[#d6c29f] bg-white px-4 py-1.5 font-semibold text-[#5c4934] hover:bg-[#faf4e8] cursor-pointer"
                >
                  取消
                </button>
                <button
                  type="submit"
                  disabled={saving}
                  className="seal-button rounded-[3px] px-5 py-1.5 font-bold text-white disabled:opacity-50 cursor-pointer"
                >
                  {saving ? "保存中…" : "安全保存并即时生效"}
                </button>
              </div>
            </form>
          )}

          {tab === "import" && (
            <div className="space-y-4">
              <div className="rounded-[4px] border border-[#e0d1b5] bg-[#faf4e8] p-3 text-[11px] leading-relaxed text-[#5c4934]">
                支持标准 6 变量 <code className="font-mono font-bold text-[#8a5713]">.env</code> 格式（
                <code className="font-mono">API_NAME / API_PROVIDER / API_BASE_URL / API_KEY / API_MODEL / API_PROTOCOL</code>
                ）。仅自动导入 <code className="font-mono font-bold text-[#15803d]">openai-chat</code> 对话模型，自动跳过{" "}
                <code className="font-mono font-bold text-[#b45309]">openai-images</code> 等非对话协议。
              </div>

              <label className="block space-y-1">
                <span className="font-semibold text-[#5c4934]">本机 .env 文件或目录路径</span>
                <input
                  value={envPath}
                  onChange={(e) => setEnvPath(e.target.value)}
                  placeholder="/home/master/data/api/ww.env 或 /home/master/data/api"
                  className="w-full rounded-[3px] border border-[#d6c29f] bg-white px-2.5 py-1.5 font-mono text-[#2a1f14] focus:border-[#1b6e4e] focus:outline-none"
                />
              </label>

              <label className="block space-y-1">
                <span className="font-semibold text-[#5c4934]">或直接粘贴 6 变量 .env 内容（优先于路径）</span>
                <textarea
                  rows={5}
                  placeholder={"API_NAME=my_llm\nAPI_BASE_URL=https://...\nAPI_KEY=sk-...\nAPI_MODEL=...\nAPI_PROTOCOL=openai-chat"}
                  value={envContent}
                  onChange={(e) => setEnvContent(e.target.value)}
                  className="w-full rounded-[3px] border border-[#d6c29f] bg-white px-2.5 py-1.5 font-mono text-[11px] text-[#2a1f14] focus:border-[#1b6e4e] focus:outline-none"
                />
              </label>

              <div className="flex justify-end gap-2">
                <button
                  type="button"
                  disabled={importing}
                  onClick={handleImportEnv}
                  className="seal-button inline-flex items-center gap-1.5 rounded-[3px] px-5 py-1.5 font-bold text-white disabled:opacity-50 cursor-pointer"
                >
                  {importing ? <Loader2 className="h-3.5 w-3.5 animate-spin" /> : <FileInput className="h-3.5 w-3.5" />}
                  安全导入到本地配置
                </button>
              </div>
            </div>
          )}
        </div>
      </div>
    </div>
  );
};
