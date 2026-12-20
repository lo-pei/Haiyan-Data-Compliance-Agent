"use client";

import Link from "next/link";
import { useRef, useState } from "react";

import AppShell from "@/components/AppShell";

// Codex 式「对话」开始窗口（CR-334/336）：极简——一句标题 + 一个输入框；描述任务 → 意图识别 → 带到对应流程入口
type Action = { label: string; href: string };
type Reply = { title: string; body: string; actions: Action[] };
type Message = { id: number; role: "user" | "assistant"; text: string; reply?: Reply };

function routeIntent(raw: string): Reply {
  const text = raw.toLowerCase();
  if (/出境|跨境|境外|海外|transfer|标准合同|安全评估/.test(text)) {
    return {
      title: "数据出境评估",
      body: "按场景问卷答案判定应走「安全评估 / 标准合同备案或认证 / 豁免」哪条路径，并给出义务清单与缺项；结论基于自述，需法务复核。",
      actions: [{ label: "打开数据出境评估", href: "/cross-border" }],
    };
  }
  if (/影响评估|dpia|pia/.test(text)) {
    return {
      title: "影响评估（DPIA）",
      body: "按场景问卷作答，系统按选项分值给出风险等级与结论；支持基于上一版本再评估与差异对比。",
      actions: [{ label: "打开影响评估", href: "/dpia" }],
    };
  }
  if (/产品|网站|网页|app|小程序|商城|平台|接口/.test(text)) {
    return {
      title: "产品 / 平台合规审查",
      body: "输入产品网址或粘贴页面正文：系统抓取取证、做 7 项页面观测并审查隐私政策文本，独立复核角色可给出意见。",
      actions: [{ label: "打开产品审查", href: "/product-review" }],
    };
  }
  if (/事件|泄露|事故/.test(text)) {
    return {
      title: "安全事件响应",
      body: "登记事件后自动判定是否应当通知监管与个人并开始 72 小时计时；支持看板与转整改任务。",
      actions: [{ label: "打开安全事件", href: "/incidents" }],
    };
  }
  if (/整改|整改任务|整改闭环/.test(text)) {
    return {
      title: "整改闭环",
      body: "整改任务支持五状态流转、会签、转派、附件与逾期提醒。",
      actions: [{ label: "打开整改闭环", href: "/remediation" }],
    };
  }
  if (/分级|数据资产|数据源|分类分级/.test(text)) {
    return {
      title: "数据资产分级",
      body: "接入数据库/CSV 同步字段，按分级矩阵识别敏感级别并维护台账与数据地图。",
      actions: [{ label: "打开数据资产", href: "/assets" }],
    };
  }
  if (/审计日志|审计流水/.test(text)) {
    return {
      title: "审计日志",
      body: "查看登录、上传、审查、复核、导出等关键操作流水，可按事件/操作者/时间筛选并导出。",
      actions: [{ label: "打开审计日志", href: "/audit" }],
    };
  }
  if (/法规|法律|法条|第[\d一二三四五六七八九十百]+条|个保法|个人信息保护法|数据安全法|网络安全法|条文/.test(text)) {
    return {
      title: "法规检索与问答",
      body: "可检索三部法律 210 条条文，或发起多轮法规问答；答案附条号引用与适用条件，供人工复核。",
      actions: [{ label: "打开法规检索", href: "/law" }],
    };
  }
  if (/隐私政策|协议|文档|审查|复核|报告/.test(text)) {
    return {
      title: "文档合规审查",
      body: "上传隐私政策或数据协议，系统切分条款后执行内置规则集（可叠加语义通道），输出绑定原文位置与法条依据的风险清单。",
      actions: [{ label: "去上传文档", href: "/workbench" }],
    };
  }
  return {
    title: "还没识别到具体流程",
    body: "可以换个说法再描述一次，或直接从这些入口开始：",
    actions: [
      { label: "文档审查", href: "/workbench" },
      { label: "产品审查", href: "/product-review" },
      { label: "数据出境", href: "/cross-border" },
      { label: "影响评估", href: "/dpia" },
      { label: "法规检索", href: "/law" },
    ],
  };
}

export default function ChatPage() {
  const [input, setInput] = useState("");
  const [messages, setMessages] = useState<Message[]>([]);
  const seq = useRef(1);
  const started = messages.length > 0;
  // Codex 式「选择项目文件夹」：只记录所选文件夹名作为项目上下文，不上传文件
  const [projectName, setProjectName] = useState("");
  const dirInputRef = useRef<HTMLInputElement | null>(null);

  async function pickFolder() {
    const picker = (
      window as unknown as {
        showDirectoryPicker?: (options?: { mode?: string }) => Promise<{ name: string }>;
      }
    ).showDirectoryPicker;
    if (picker) {
      try {
        const handle = await picker.call(window, { mode: "read" });
        setProjectName(handle.name);
      } catch {
        // 用户取消选择
      }
      return;
    }
    const el = dirInputRef.current;
    if (el) {
      el.setAttribute("webkitdirectory", "");
      el.setAttribute("directory", "");
      el.click();
    }
  }

  function onDirPicked(event: React.ChangeEvent<HTMLInputElement>) {
    const file = event.target.files?.[0];
    const name = file?.webkitRelativePath?.split("/")[0] || "";
    if (name) setProjectName(name);
    event.target.value = "";
  }

  function send(raw: string) {
    const text = raw.trim();
    if (!text) return;
    const reply = routeIntent(text);
    setMessages((prev) => [
      ...prev,
      { id: seq.current++, role: "user", text },
      { id: seq.current++, role: "assistant", text: "", reply },
    ]);
    setInput("");
  }

  // Codex 式输入框（CR-337）：大圆角白框；上部输入，底部工具条（左：选择项目文件夹，右：圆形 ↑ 发送）
  function composer(extraClass: string) {
    return (
      <div className={`${extraClass} w-full`}>
        <form
          onSubmit={(event) => {
            event.preventDefault();
            send(input);
          }}
          className="rounded-[26px] border border-line bg-surface shadow-card transition-colors duration-150 focus-within:border-ink/25"
        >
          <textarea
            value={input}
            onChange={(event) => setInput(event.target.value)}
            onKeyDown={(event) => {
              if (event.key === "Enter" && !event.shiftKey) {
                event.preventDefault();
                send(input);
              }
            }}
            rows={2}
            placeholder="有什么合规任务需要处理？"
            style={{ outline: "none" }}
            className="block max-h-56 w-full resize-none bg-transparent px-5 pb-1 pt-4 text-sm leading-6 text-ink outline-none placeholder:text-ink-muted"
          />
          <div className="flex items-center justify-between gap-2 px-3 pb-2.5 pt-1">
            <button
              type="button"
              onClick={() => void pickFolder()}
              title="选择本地文件夹作为项目（仅记录文件夹名，不上传任何文件）"
              className={`flex max-w-[60%] items-center gap-1.5 rounded-full border px-3 py-1.5 text-xs transition-colors duration-150 hover:border-ink hover:text-ink ${
                projectName
                  ? "border-ink/30 text-ink"
                  : "border-line text-ink-muted"
              }`}
            >
              <svg
                viewBox="0 0 16 16"
                fill="none"
                stroke="currentColor"
                strokeWidth="1.4"
                strokeLinecap="round"
                strokeLinejoin="round"
                className="h-3.5 w-3.5 shrink-0"
                aria-hidden="true"
              >
                <path d="M2 4.5a1 1 0 0 1 1-1h3L7.5 5H13a1 1 0 0 1 1 1v5a1 1 0 0 1-1 1H3a1 1 0 0 1-1-1z" />
              </svg>
              <span className="truncate">{projectName || "选择项目文件夹"}</span>
            </button>
            <button
              type="submit"
              disabled={!input.trim()}
              aria-label="发送"
              className="flex h-8 w-8 shrink-0 items-center justify-center rounded-full bg-ink text-base leading-none text-white transition-colors duration-150 hover:bg-ink/90 disabled:bg-line disabled:text-ink-muted"
            >
              ↑
            </button>
          </div>
        </form>
        <input
          ref={dirInputRef}
          type="file"
          className="hidden"
          onChange={onDirPicked}
        />
      </div>
    );
  }

  return (
    <AppShell active="chat">
      {!started ? (
        <div className="flex min-h-[calc(100vh-220px)] flex-col items-center justify-center pb-16">
          <h1 className="select-none font-serif text-[30px] leading-tight text-ink">
            今天要处理什么合规任务？
          </h1>
          {composer("mt-8 max-w-[720px]")}
        </div>
      ) : (
        <div className="mx-auto flex min-h-[calc(100vh-200px)] w-full max-w-[760px] flex-col">
          <div className="flex-1 space-y-4 py-2">
            {messages.map((message) =>
              message.role === "user" ? (
                <div key={message.id} className="flex justify-end">
                  <div className="max-w-[560px] rounded-card bg-accent-weak px-4 py-2 text-sm text-ink">
                    {message.text}
                  </div>
                </div>
              ) : (
                <div
                  key={message.id}
                  className="max-w-[620px] rounded-card border border-line bg-surface px-4 py-3 shadow-card"
                >
                  <div className="select-none text-[11px] text-ink-muted">
                    IDCA 合规助手 · 意图识别
                  </div>
                  <div className="mt-1 font-serif text-base text-ink">
                    {message.reply?.title}
                  </div>
                  <p className="mt-1 text-[13px] leading-relaxed text-ink-muted">
                    {message.reply?.body}
                  </p>
                  <div className="mt-3 flex flex-wrap gap-2">
                    {(message.reply?.actions ?? []).map((action, index) => (
                      <Link
                        key={action.href}
                        href={action.href}
                        className={
                          index === 0
                            ? "inline-block h-8 rounded-control bg-ink px-3 text-xs leading-8 text-paper transition-colors duration-150 hover:bg-ink/90"
                            : "inline-block h-8 rounded-control border border-line px-3 text-xs leading-8 text-ink transition-colors duration-150 hover:border-ink"
                        }
                      >
                        {action.label} →
                      </Link>
                    ))}
                  </div>
                </div>
              ),
            )}
          </div>
          <div className="pb-2">{composer("")}</div>
        </div>
      )}
    </AppShell>
  );
}