// Запросы к Backend. Сессия — httpOnly-cookie, поэтому токенов в коде нет.

export class ApiError extends Error {
  constructor(
    public status: number,
    message: string,
  ) {
    super(message);
  }
}

/** Вызывается при 401 — интерфейс переходит на страницу входа. */
let onUnauthorized: () => void = () => {};
export function setUnauthorizedHandler(handler: () => void) {
  onUnauthorized = handler;
}

function errorText(body: unknown, status: number): string {
  if (body && typeof body === "object" && "detail" in body) {
    const detail = (body as { detail: unknown }).detail;
    if (typeof detail === "string") return detail;
    if (Array.isArray(detail)) return "Проверьте введённые данные";
  }
  if (status >= 500) return "Сервер не смог выполнить запрос. Подробности — в окне Backend.";
  return `Ошибка ${status}`;
}

export async function api<T>(path: string, init: RequestInit = {}): Promise<T> {
  let response: Response;
  try {
    response = await fetch(path, {
      credentials: "same-origin",
      ...init,
      headers: {
        ...(init.body ? { "Content-Type": "application/json" } : {}),
        ...init.headers,
      },
    });
  } catch {
    throw new ApiError(0, "Нет связи с сервером. Проверьте, что Backend запущен.");
  }
  if (response.status === 204) return undefined as T;
  const body = await response.json().catch(() => null);
  if (!response.ok) {
    if (response.status === 401 && !path.endsWith("/auth/login")) onUnauthorized();
    throw new ApiError(response.status, errorText(body, response.status));
  }
  return body as T;
}

export const post = <T>(path: string, data?: unknown) =>
  api<T>(path, { method: "POST", body: data === undefined ? undefined : JSON.stringify(data) });

export const del = (path: string) => api<void>(path, { method: "DELETE" });

export function query(params: Record<string, string | number | null | undefined>): string {
  const search = new URLSearchParams();
  for (const [key, value] of Object.entries(params)) {
    if (value !== null && value !== undefined && value !== "") search.set(key, String(value));
  }
  const text = search.toString();
  return text ? `?${text}` : "";
}

// --- Типы ответов (как в backend/smartvision_backend/schemas.py)

export type Role = "admin" | "owner" | "staff";

export interface StoreAccess {
  id: string;
  name: string;
  role: Role;
}

export interface Me {
  id: number | null;
  email: string;
  name: string;
  is_admin: boolean;
  stores: StoreAccess[];
}

export interface EventItem {
  id: string;
  store_id: string;
  type: string;
  type_title: string;
  type_emoji: string;
  occurred_at: string;
  occurred_at_local: string;
  camera_id: number;
  camera_name: string;
  customer_id: number;
  customer_number: number;
  customer_label: string;
  session_id: string;
  confidence: number | null;
  bbox: { x1: number; y1: number; x2: number; y2: number } | null;
  details: Record<string, unknown>;
  appearance: string | null;
  snapshot_url: string | null;
}

export interface EventPage {
  items: EventItem[];
  total: number;
  limit: number;
  offset: number;
}

export interface EventType {
  type: string;
  title: string;
  emoji: string;
  implemented: boolean;
  experimental: boolean;
}

export interface Camera {
  id: number;
  store_id: string;
  camera_key: string;
  name: string;
  last_event_at: string | null;
  connection: "online" | "offline" | "unknown";
  status: string | null;
  last_heartbeat_at: string | null;
  source_type: string | null;
  source_label: string | null;
  frame_width: number | null;
  frame_height: number | null;
  fps: number | null;
  live_url: string | null;
  role: CameraRole | null;
  actions_enabled: boolean;
}

export interface Summary {
  day: string;
  visitors: number;
  left_view: number;
  events: number;
  avg_dwell_seconds: number | null;
  cameras_total: number;
  cameras_online: number;
  actions: number | null;
  checkout_approaches: number | null;
  entered: number | null;
  exits: number | null;
  hourly: { hour: number; visitors: number }[];
  last_7_days: { date: string; visitors: number }[];
}

export interface Customer {
  id: number;
  number: number;
  label: string;
  camera_id: number;
  camera_name: string;
  session_id: string;
  first_seen_at: string;
  last_seen_at: string;
  dwell_seconds: number;
  in_view: boolean;
  left_view: boolean;
  appearance: string | null;
  events_count: number;
  snapshot_url: string | null;
  snapshot_bbox: { x1: number; y1: number; x2: number; y2: number } | null;
}

export interface SystemInfo {
  version: string;
  retention_days: number;
  timezone: string;
  telegram_enabled: boolean;
  telegram_bot: string | null;
}

export interface Subscription {
  id: number;
  store_id: string;
  chat_type: string;
  chat_title: string;
  notify_types: string[];
  created_at: string;
}

export interface LinkCode {
  code: string;
  expires_at: string;
  deep_link: string | null;
}

/** Состояние, которое отдаёт сам Agent (локальный просмотр). */
export interface LiveState {
  camera_name: string;
  status: string;
  source_type: string;
  can_restart: boolean;
  paused: boolean;
  fps: number;
  frame_width: number | null;
  frame_height: number | null;
  customers_session: number;
  in_view: { number: number; label: string; seconds: number }[];
  events: number;
  detector: string;
}

export type CameraRole = "floor" | "entrance" | "checkout";

export const cameraRoleText: Record<CameraRole, string> = {
  floor: "Торговый зал",
  entrance: "У входа",
  checkout: "Над кассой",
};

/** Событие определено экспериментальным анализом действий — возможна ошибка. */
export function isExperimental(event: { details: Record<string, unknown> }): boolean {
  return event.details?.experimental === true;
}
