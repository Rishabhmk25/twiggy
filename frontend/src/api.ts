import type {
  AuthResponse,
  Cart,
  ChatHistoryEntry,
  ChatStreamEvent,
  DishSearchResponse,
  EvalTokenPayload,
  EvalTokenResponse,
  LoginPayload,
  MenuResponse,
  Order,
  OrderPreview,
  Profile,
  ProfileUpdatePayload,
  RegisterPayload,
  RestaurantListResponse,
} from "./types";

const TOKEN_STORAGE_KEY = "twiggy_genie_token";
const API_BASE = ((import.meta.env.VITE_API_BASE_URL as string | undefined) ?? "").replace(/\/+$/, "");

function apiUrl(path: string): string {
  return path.startsWith("http") ? path : `${API_BASE}${path}`;
}

export class ApiError extends Error {
  status: number;
  constructor(status: number, message: string) {
    super(message);
    this.name = "ApiError";
    this.status = status;
  }
}

export function getStoredToken(): string | null {
  try {
    return window.localStorage.getItem(TOKEN_STORAGE_KEY);
  } catch {
    return null;
  }
}

export function setStoredToken(token: string): void {
  try {
    window.localStorage.setItem(TOKEN_STORAGE_KEY, token);
  } catch {
    // ignore storage errors
  }
}

export function clearStoredToken(): void {
  try {
    window.localStorage.removeItem(TOKEN_STORAGE_KEY);
  } catch {
    // ignore storage errors
  }
}

async function parseErrorMessage(res: Response): Promise<string> {
  const fallback = `Request failed (${res.status})`;
  try {
    const data = await res.json();
    if (typeof data?.detail === "string") return data.detail;
    if (data?.detail && typeof data.detail === "object" && !Array.isArray(data.detail)) {
      if (typeof data.detail.message === "string") return data.detail.message;
      if (typeof data.detail.code === "string") return data.detail.code;
    }
    if (Array.isArray(data?.detail)) {
      return data.detail
        .map((d: { msg?: string }) => d?.msg ?? JSON.stringify(d))
        .join("; ");
    }
    if (typeof data?.error === "string") return data.error;
    if (typeof data?.message === "string") return data.message;
    return fallback;
  } catch {
    try {
      const text = await res.text();
      return text || fallback;
    } catch {
      return fallback;
    }
  }
}

async function request<T>(
  path: string,
  options: RequestInit = {},
  token?: string | null,
): Promise<T> {
  const headers = new Headers(options.headers);
  if (!headers.has("Accept")) {
    headers.set("Accept", "application/json");
  }
  if (options.body && !headers.has("Content-Type")) {
    headers.set("Content-Type", "application/json");
  }
  const effectiveToken = token ?? getStoredToken();
  if (effectiveToken && !headers.has("Authorization")) {
    headers.set("Authorization", `Bearer ${effectiveToken}`);
  }

  const res = await fetch(apiUrl(path), { ...options, headers });
  if (!res.ok) {
    throw new ApiError(res.status, await parseErrorMessage(res));
  }
  if (res.status === 204) {
    return undefined as T;
  }
  const text = await res.text();
  if (!text) return undefined as T;
  return JSON.parse(text) as T;
}

// Health
export async function checkHealth(): Promise<{ status?: string }> {
  return request<{ status?: string }>("/health", {}, null);
}

// Auth & Profile
export async function createEvalToken(
  payload: EvalTokenPayload,
): Promise<EvalTokenResponse> {
  return request<EvalTokenResponse>(
    "/api/eval/token",
    {
      method: "POST",
      body: JSON.stringify(payload),
    },
    null,
  );
}

export async function registerUser(
  payload: RegisterPayload,
): Promise<AuthResponse> {
  return request<AuthResponse>(
    "/api/auth/register",
    {
      method: "POST",
      body: JSON.stringify(payload),
    },
    null,
  );
}

export async function loginUser(payload: LoginPayload): Promise<AuthResponse> {
  return request<AuthResponse>(
    "/api/auth/login",
    {
      method: "POST",
      body: JSON.stringify(payload),
    },
    null,
  );
}

export async function revokeCurrentToken(token: string | null): Promise<void> {
  if (!token) return;
  try {
    await request<{ revoked: boolean }>(
      "/api/auth/revoke",
      { method: "POST" },
      token,
    );
  } catch {
    // Best-effort revocation; always finish client-side sign-out.
  }
}

export async function fetchProfile(): Promise<Profile> {
  return request<Profile>("/api/profile");
}

export async function updateProfile(
  payload: ProfileUpdatePayload,
): Promise<Profile> {
  return request<Profile>("/api/profile", {
    method: "PATCH",
    body: JSON.stringify(payload),
  });
}

// Search / Discovery
export interface RestaurantQuery {
  query?: string;
  cuisine?: string;
  max_price?: number;
  max_eta?: number;
  open_now_only?: boolean;
}

export async function fetchRestaurants(
  params: RestaurantQuery = {},
): Promise<RestaurantListResponse> {
  const qs = new URLSearchParams();
  if (params.query) qs.set("query", params.query);
  if (params.cuisine) qs.set("cuisine", params.cuisine);
  if (params.max_price != null && params.max_price > 0) {
    qs.set("max_price", String(params.max_price));
  }
  if (params.max_eta != null && params.max_eta > 0) {
    qs.set("max_eta", String(params.max_eta));
  }
  if (params.open_now_only) qs.set("open_now_only", "true");
  const suffix = qs.toString() ? `?${qs.toString()}` : "";
  return request<RestaurantListResponse>(`/api/restaurants${suffix}`);
}

export async function fetchRestaurantMenu(
  restaurantId: string,
): Promise<MenuResponse> {
  return request<MenuResponse>(
    `/api/restaurants/${encodeURIComponent(restaurantId)}/menu`,
  );
}

export interface DishQuery {
  query?: string;
  cuisine?: string;
  max_price?: number;
  max_eta?: number;
  max_spice?: number;
  open_now_only?: boolean;
}

export async function fetchDishes(
  params: DishQuery = {},
): Promise<DishSearchResponse> {
  const qs = new URLSearchParams();
  if (params.query) qs.set("query", params.query);
  if (params.cuisine) qs.set("cuisine", params.cuisine);
  if (params.max_price != null && params.max_price > 0) {
    qs.set("max_price", String(params.max_price));
  }
  if (params.max_eta != null && params.max_eta > 0) {
    qs.set("max_eta", String(params.max_eta));
  }
  if (params.max_spice != null) qs.set("max_spice", String(params.max_spice));
  if (params.open_now_only) qs.set("open_now_only", "true");
  const suffix = qs.toString() ? `?${qs.toString()}` : "";
  return request<DishSearchResponse>(`/api/dishes${suffix}`);
}

// Cart & Orders
export async function fetchCart(): Promise<Cart> {
  return request<Cart>("/api/cart");
}

export async function addCartItem(payload: {
  dish_id: string;
  quantity: number;
  extra_allergens?: string[];
  max_budget?: number | null;
}): Promise<Cart> {
  return request<Cart>("/api/cart/items", {
    method: "POST",
    body: JSON.stringify(payload),
  });
}

export async function updateCartItemQty(
  dishId: string,
  quantity: number,
): Promise<Cart> {
  return request<Cart>(`/api/cart/items/${encodeURIComponent(dishId)}`, {
    method: "PATCH",
    body: JSON.stringify({ quantity }),
  });
}

export async function clearCart(): Promise<void> {
  await request<unknown>("/api/cart", { method: "DELETE" });
}

export async function previewCart(): Promise<OrderPreview> {
  return request<OrderPreview>("/api/cart/preview", { method: "POST" });
}

export async function fetchOrders(): Promise<Order[]> {
  const data = await request<Order[] | { orders?: Order[] }>("/api/orders");
  if (Array.isArray(data)) return data;
  if (data && Array.isArray(data.orders)) return data.orders;
  return [];
}

export async function fetchOrder(orderId: string): Promise<Order> {
  return request<Order>(`/api/orders/${encodeURIComponent(orderId)}`);
}

export async function cancelOrder(orderId: string): Promise<Order> {
  return request<Order>(`/api/orders/${encodeURIComponent(orderId)}/cancel`, {
    method: "POST",
  });
}

// Chat & Consent
export async function fetchChatHistory(): Promise<ChatHistoryEntry[]> {
  const data = await request<
    ChatHistoryEntry[] | { messages?: ChatHistoryEntry[]; history?: ChatHistoryEntry[] }
  >("/api/chat/history");
  if (Array.isArray(data)) return data;
  if (data && Array.isArray(data.messages)) return data.messages;
  if (data && Array.isArray(data.history)) return data.history;
  return [];
}

export async function clearChatHistory(): Promise<void> {
  await request<unknown>("/api/chat/history", { method: "DELETE" });
}

export async function confirmOrder(payload: {
  confirmation_id: string;
  confirm_high_value: boolean;
}): Promise<Order | Record<string, unknown>> {
  return request<Order | Record<string, unknown>>("/api/chat/confirm", {
    method: "POST",
    body: JSON.stringify(payload),
  });
}

export async function streamChat(
  message: string,
  onEvent: (event: ChatStreamEvent) => void,
  signal?: AbortSignal,
): Promise<void> {
  const token = getStoredToken();
  const headers: Record<string, string> = {
    "Content-Type": "application/json",
    Accept: "text/event-stream",
  };
  if (token) {
    headers.Authorization = `Bearer ${token}`;
  }

  const res = await fetch(apiUrl("/api/chat"), {
    method: "POST",
    headers,
    body: JSON.stringify({ message }),
    signal,
  });

  if (!res.ok) {
    throw new ApiError(res.status, await parseErrorMessage(res));
  }

  const contentType = res.headers.get("content-type") ?? "";
  if (!res.body || contentType.includes("application/json")) {
    const data = await res.json();
    if (typeof data?.reply === "string") {
      onEvent({ type: "token", text: data.reply, content: data.reply });
    }
    onEvent({ type: "done", ...data });
    return;
  }

  const reader = res.body.getReader();
  const decoder = new TextDecoder();
  let buffer = "";

  const processLine = (rawLine: string) => {
    const line = rawLine.trim();
    if (!line || line.startsWith(":")) return;
    if (!line.startsWith("data:")) return;
    const jsonStr = line.slice(5).trim();
    if (!jsonStr || jsonStr === "[DONE]") {
      onEvent({ type: "done" });
      return;
    }
    try {
      const parsed = JSON.parse(jsonStr) as ChatStreamEvent;
      if (parsed && typeof parsed === "object") {
        onEvent(parsed);
      }
    } catch {
      onEvent({ type: "token", text: jsonStr });
    }
  };

  while (true) {
    const { done, value } = await reader.read();
    if (done) break;
    buffer += decoder.decode(value, { stream: true });
    const parts = buffer.split(/\r?\n/);
    buffer = parts.pop() ?? "";
    for (const part of parts) {
      processLine(part);
    }
  }

  if (buffer.trim()) {
    processLine(buffer);
  }
}

export function formatINR(value: number | null | undefined): string {
  if (value == null || Number.isNaN(value)) return "₹0";
  return `₹${Math.round(value).toLocaleString("en-IN")}`;
}

export function formatOrderStatus(status: string): string {
  return status.replace(/_/g, " ");
}

export function canCancelStatus(status: string): boolean {
  const s = status.toUpperCase();
  return s === "PLACED" || s === "CONFIRMED";
}
