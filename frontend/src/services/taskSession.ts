export type TaskKind = "analyze" | "grade";

export interface PersistedTaskSession {
  taskId: string;
  paper?: string | null;
  task?: any;
  updatedAt: number;
}

const STORAGE_PREFIX = "db-gradex.task.";

function getStorageKey(kind: TaskKind) {
  return `${STORAGE_PREFIX}${kind}`;
}

export function loadTaskSession(kind: TaskKind): PersistedTaskSession | null {
  if (typeof window === "undefined") return null;
  const raw = window.localStorage.getItem(getStorageKey(kind));
  if (!raw) return null;
  try {
    return JSON.parse(raw) as PersistedTaskSession;
  } catch {
    window.localStorage.removeItem(getStorageKey(kind));
    return null;
  }
}

export function saveTaskSession(kind: TaskKind, payload: Omit<PersistedTaskSession, "updatedAt">) {
  if (typeof window === "undefined") return;
  const value: PersistedTaskSession = {
    ...payload,
    updatedAt: Date.now(),
  };
  window.localStorage.setItem(getStorageKey(kind), JSON.stringify(value));
}

export function clearTaskSession(kind: TaskKind) {
  if (typeof window === "undefined") return;
  window.localStorage.removeItem(getStorageKey(kind));
}

export function isTerminalTask(task: any) {
  return task?.status === "done" || task?.status === "error";
}
