"use client";

// Codex 式深色胶囊悬停提示（CR-342），CR-357 起抽到 components 供对话页与侧栏共用：
// 父元素需带 `group relative`；支持快捷键块。
export function TooltipHint({ label, shortcut }: { label: string; shortcut?: string }) {
  return (
    <span className="pointer-events-none absolute bottom-full left-1/2 z-50 mb-2 inline-flex h-7 -translate-x-1/2 items-center justify-center gap-1.5 whitespace-nowrap rounded-full bg-[#1f1f1f] px-2.5 text-center text-xs font-normal leading-none text-white opacity-0 shadow-card transition-opacity duration-150 group-hover:opacity-100 group-focus-visible:opacity-100">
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
