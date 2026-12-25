export const SUPPORTED_CITIES = [
  "Bengaluru",
  "Chennai",
  "Delhi",
  "Hyderabad",
  "Mumbai",
  "Pune",
] as const;

export const DIET_OPTIONS = [
  { value: "veg", label: "Veg", hint: "Vegetarian only" },
  { value: "egg", label: "Egg", hint: "Veg + Eggetarian" },
  { value: "nonveg", label: "Non-Veg", hint: "All dishes" },
  { value: "jain", label: "Jain", hint: "Jain-friendly only" },
] as const;

export const COMMON_ALLERGENS = [
  "dairy",
  "gluten",
  "peanut",
  "tree_nut",
  "soy",
  "egg",
  "shellfish",
] as const;

export function formatAllergenLabel(raw: string): string {
  return raw.trim().replace(/_/g, " ");
}

export type Diet = (typeof DIET_OPTIONS)[number]["value"];

export interface UserInfo {
  id: string;
  email: string;
  created_at: string;
}

export interface Profile {
  user_id: string;
  address: string | null;
  lat: number | null;
  lng: number | null;
  city: string;
  diet: string;
  allergens: string[];
  default_budget: number | null;
  updated_at: string;
}

export interface AuthResponse {
  token: string;
  user: UserInfo;
  profile: Profile;
}

export interface EvalTokenResponse {
  token: string;
  user_id: string;
  profile: Profile;
}

export interface EvalTokenPayload {
  city: string;
  diet: string;
  allergens: string[];
  default_budget?: number | null;
}

export interface RegisterPayload {
  email: string;
  password: string;
  city: string;
  diet: string;
  allergens: string[];
  address?: string | null;
  default_budget?: number | null;
}

export interface LoginPayload {
  email: string;
  password: string;
}

export interface ProfileUpdatePayload {
  address?: string | null;
  city?: string;
  diet?: string;
  allergens?: string[];
  default_budget?: number | null;
}

export interface RestaurantSummary {
  id: string;
  name: string;
  city: string;
  cuisine: string;
  rating: number;
  price_band: number;
  open_hours: string;
  is_open_flag: boolean;
  is_open_now: boolean;
  eta_minutes: number;
  matching_dish_count: number;
  min_dish_price: number;
}

export interface RestaurantListResponse {
  restaurants: RestaurantSummary[];
  count: number;
}

export interface DishSummary {
  id: string;
  restaurant_id: string;
  name: string;
  veg_type: string;
  jain_friendly: boolean;
  spice_level: number;
  allergens: string[];
  price: number;
  prep_minutes: number;
  rating: number;
}

export interface MenuRestaurantInfo {
  id: string;
  name: string;
  city: string;
  cuisine: string;
  rating: number;
  price_band: number;
  open_hours: string;
  is_open_flag: boolean;
  is_open_now: boolean;
  eta_minutes: number | null;
}

export interface MenuResponse {
  restaurant: MenuRestaurantInfo;
  dishes: DishSummary[];
  hidden_unsafe_count: number;
}

export interface DishSearchItem extends DishSummary {
  restaurant_name: string;
  city: string;
  cuisine: string;
  is_open_flag: boolean;
  is_open_now: boolean;
  eta_minutes: number;
}

export interface DishSearchResponse {
  dishes: DishSearchItem[];
  count: number;
}

export interface CartItem {
  dish_id: string;
  dish_name?: string;
  name: string;
  unit_price?: number;
  price: number;
  quantity: number;
  line_total?: number;
  veg_type?: string;
  allergens?: string[];
  spice_level?: number;
  jain_friendly?: boolean;
}

export interface Cart {
  cart_id: string | null;
  restaurant_id: string | null;
  restaurant_name: string | null;
  items: CartItem[];
  subtotal: number;
  total: number;
  max_budget: number | null;
  extra_allergens: string[];
  is_empty: boolean;
}

export interface OrderPreviewItem {
  dish_id?: string;
  dish_name?: string;
  name: string;
  quantity: number;
  unit_price?: number;
  price: number;
  line_total?: number;
}

export interface OrderPreview {
  confirmation_id: string;
  restaurant_id?: string | null;
  restaurant_name: string | null;
  items: OrderPreviewItem[];
  total: number;
  subtotal?: number;
  eta_minutes: number | null;
  address: string | null;
  expires_at: string | null;
  is_high_value: boolean;
  requires_high_value_confirm: boolean;
  warnings: string[];
}

export type OrderStatus =
  | "PLACED"
  | "CONFIRMED"
  | "PREPARING"
  | "OUT_FOR_DELIVERY"
  | "DELIVERED"
  | "CANCELLED";

export interface OrderItem {
  dish_id?: string;
  dish_name?: string;
  name: string;
  quantity: number;
  unit_price?: number;
  price: number;
  line_total?: number;
}

export interface Order {
  order_id: string;
  id?: string;
  restaurant_id?: string | null;
  restaurant_name?: string | null;
  items: OrderItem[];
  total: number;
  subtotal?: number;
  status: OrderStatus | string;
  eta_minutes?: number | null;
  address?: string | null;
  placed_at?: string | null;
  created_at?: string | null;
  updated_at?: string | null;
  cancelled_at?: string | null;
  can_cancel?: boolean;
}

export interface ToolTrace {
  id: string;
  name: string;
  args?: Record<string, unknown> | unknown;
  result?: unknown;
  status: "running" | "done" | "error";
}

export interface ChatMessage {
  id: string;
  role: "user" | "assistant" | "system";
  content: string;
  timestamp?: string;
  traces?: ToolTrace[];
  preview?: OrderPreview | null;
  orderPlaced?: Order | Record<string, unknown> | null;
  isError?: boolean;
}

export interface ChatHistoryEntry {
  id?: string;
  role?: "user" | "assistant" | "system" | "tool";
  content?: string;
  message?: string;
  created_at?: string;
  timestamp?: string;
  tool_calls?: Array<{
    id?: string;
    name?: string;
    args?: unknown;
    result?: unknown;
  }>;
  traces?: ToolTrace[];
}

export interface ChatStreamEvent {
  type:
    | "tool_call"
    | "tool_result"
    | "preview"
    | "order_placed"
    | "token"
    | "done"
    | "error"
    | string;
  [key: string]: unknown;
}
