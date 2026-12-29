"use client";

// Codex 式深色悬停提示（CR-342），CR-357 起抽到 components 供对话页与侧栏共用：
// 父元素需带 `group relative`；支持快捷键块。
export function TooltipHint({
  label,
  shortcut,
  placement = "top",
  alignEnd = false,
}: {
  label: string;
  shortcut?: string;
  alignEnd?: boolean;
  placement?: "top" | "bottom";
}) {
  return (
    <span className={`pointer-events-none absolute ${alignEnd ? "right-0" : "left-1/2 -translate-x-1/2"} z-50 inline-flex h-7 items-center justify-center gap-1.5 whitespace-nowrap rounded-md bg-[#1f1f1f] px-2.5 text-center text-xs font-normal leading-none text-white opacity-0 shadow-card transition-opacity duration-150 group-hover:opacity-100 group-focus-visible:opacity-100 ${placement === "bottom" ? "top-full mt-2" : "bottom-full mb-2"}`}>
      <span className="leading-none">{label}</span>
      {shortcut ? (
        <span className="inline-flex h-[18px] items-center rounded-[6px] bg-white/15 px-1.5 font-mono text-xs leading-none text-white/90">
          {shortcut}
        </span>
      ) : null}
    </span>
  );
}

export default TooltipHint;
