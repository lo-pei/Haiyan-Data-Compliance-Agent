// 从任意页面打开账号设置弹窗并定位到指定分区（目前用于模型选择器底部的
// 「配置自定义模型」入口，进入「模型与用量」）。
export const OPEN_MODEL_SETTINGS_EVENT = "idca:open-model-settings";

export function requestOpenModelSettings(): void {
  if (typeof window === "undefined") return;
  window.dispatchEvent(new Event(OPEN_MODEL_SETTINGS_EVENT));
}
