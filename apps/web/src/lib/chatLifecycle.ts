// 新对话事件：侧栏「新对话」、TopBar 新建对话（Ctrl+N）共用。
// 对话页监听后立即清空当前会话；如果不在对话页则导航到 / 即可。
export const NEW_CHAT_EVENT = "idca:new-chat";
export const SELECT_PROJECT_EVENT = "idca:select-project";
export const NEW_PROJECT_EVENT = "idca:new-project";
export const PROJECT_REGISTERED_EVENT = "idca:project-registered";
export const SESSION_SELECTED_EVENT = "idca:session-selected";

export type RegisteredProjectDetail = {
  name: string;
  folderPath?: string;
};

export function requestNewChat(): void {
  if (typeof window === "undefined") return;
  window.dispatchEvent(new Event(NEW_CHAT_EVENT));
}

export function requestSelectProject(name: string): void {
  if (typeof window === "undefined") return;
  window.dispatchEvent(
    new CustomEvent<string>(SELECT_PROJECT_EVENT, { detail: name }),
  );
}

export function requestNewProject(): void {
  if (typeof window === "undefined") return;
  window.dispatchEvent(new Event(NEW_PROJECT_EVENT));
}

export function requestOpenSession(id: string): void {
  if (typeof window === "undefined") return;
  window.dispatchEvent(
    new CustomEvent<string>(SESSION_SELECTED_EVENT, { detail: id }),
  );
}

export function notifyProjectRegistered(detail: RegisteredProjectDetail): void {
  if (typeof window === "undefined") return;
  window.dispatchEvent(
    new CustomEvent<RegisteredProjectDetail>(PROJECT_REGISTERED_EVENT, {
      detail,
    }),
  );
}
