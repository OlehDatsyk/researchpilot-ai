import { type ClassValue, clsx } from "clsx";
import { twMerge } from "tailwind-merge";

export function cn(...inputs: ClassValue[]) {
  return twMerge(clsx(inputs));
}

export function formatDate(value?: string | null, withTime = false): string {
  if (!value) return "—";
  const d = new Date(value);
  if (Number.isNaN(d.getTime())) return "—";
  return d.toLocaleString(undefined, withTime
    ? { year: "numeric", month: "short", day: "numeric", hour: "2-digit", minute: "2-digit" }
    : { year: "numeric", month: "short", day: "numeric" });
}

export function relativeTime(value?: string | null): string {
  if (!value) return "";
  const diff = Date.now() - new Date(value).getTime();
  const mins = Math.round(diff / 60000);
  if (mins < 1) return "just now";
  if (mins < 60) return `${mins} min ago`;
  const hours = Math.round(mins / 60);
  if (hours < 24) return `${hours} h ago`;
  const days = Math.round(hours / 24);
  if (days < 30) return `${days} d ago`;
  return formatDate(value);
}

/** Only http(s) links are rendered as clickable anchors (blocks javascript:, data:, etc.). */
export function safeHttpUrl(url?: string | null): string | null {
  if (!url) return null;
  try {
    const parsed = new URL(url);
    if (parsed.protocol !== "http:" && parsed.protocol !== "https:") return null;
    if (parsed.username || parsed.password) return null;
    return parsed.toString();
  } catch {
    return null;
  }
}

export function storageGet(key: string): string | null {
  try {
    return window.localStorage.getItem(key);
  } catch {
    return null;
  }
}

export function storageSet(key: string, value: string | null): void {
  try {
    if (value === null) window.localStorage.removeItem(key);
    else window.localStorage.setItem(key, value);
  } catch {
    /* storage unavailable (private mode) - non-critical preference */
  }
}

export const DEPTH_LABEL: Record<string, string> = {
  quick: "Quick overview",
  standard: "Standard research",
  deep: "Deep research",
};

export const CATEGORY_LABEL: Record<string, string> = {
  news: "News",
  academic: "Academic",
  government: "Government",
  organization: "Organization",
  company: "Company",
  reference: "Reference",
  blog: "Blog",
  other: "Other",
};

export const ACCESS_LABEL: Record<string, string> = {
  not_checked: "Not checked",
  accessible: "Accessible",
  inaccessible: "Not accessible",
  blocked_by_robots: "Blocked by robots.txt",
  blocked_unsafe_url: "Blocked (unsafe URL)",
  unsupported_content: "Non-HTML content",
};
