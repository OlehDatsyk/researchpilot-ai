/**
 * API client. The access token lives only in memory; the refresh token is an
 * httpOnly cookie scoped to /api/auth. On a 401 the client refreshes once and retries.
 */

const BASE = (import.meta.env.VITE_API_URL as string | undefined)?.replace(/\/$/, "") ?? "";

let accessToken: string | null = null;
let refreshPromise: Promise<string | null> | null = null;
const listeners = new Set<(token: string | null) => void>();

export class ApiError extends Error {
  status: number;
  fields: { field: string; message: string }[];
  constructor(status: number, message: string, fields: { field: string; message: string }[] = []) {
    super(message);
    this.status = status;
    this.fields = fields;
  }
}

export function setAccessToken(token: string | null) {
  accessToken = token;
  listeners.forEach((l) => l(token));
}

export function onTokenChange(listener: (token: string | null) => void) {
  listeners.add(listener);
  return () => listeners.delete(listener);
}

export function getAccessToken() {
  return accessToken;
}

async function parseError(res: Response): Promise<ApiError> {
  let message = `Request failed (${res.status})`;
  let fields: { field: string; message: string }[] = [];
  try {
    const body = await res.json();
    if (typeof body?.detail === "string") message = body.detail;
    if (Array.isArray(body?.errors)) {
      fields = body.errors;
      if (fields.length) message = fields.map((e) => `${e.field ? `${e.field}: ` : ""}${e.message}`).join("; ");
    }
  } catch {
    /* non-JSON error body */
  }
  if (res.status === 429 && message.startsWith("Request failed")) message = "Too many requests. Please wait a moment.";
  return new ApiError(res.status, message, fields);
}

export async function refreshAccessToken(): Promise<string | null> {
  if (!refreshPromise) {
    refreshPromise = (async () => {
      try {
        const res = await fetch(`${BASE}/api/auth/refresh`, {
          method: "POST",
          credentials: "include",
          headers: { "X-Requested-With": "researchpilot" },
        });
        if (!res.ok) {
          setAccessToken(null);
          return null;
        }
        const body = await res.json();
        setAccessToken(body.access_token);
        return body.access_token as string;
      } catch {
        setAccessToken(null);
        return null;
      } finally {
        setTimeout(() => (refreshPromise = null), 0);
      }
    })();
  }
  return refreshPromise;
}

type Options = { method?: string; body?: unknown; signal?: AbortSignal; raw?: boolean };

async function request(path: string, opts: Options = {}, retry = true): Promise<Response> {
  const headers: Record<string, string> = { "X-Requested-With": "researchpilot" };
  if (opts.body !== undefined) headers["Content-Type"] = "application/json";
  if (accessToken) headers.Authorization = `Bearer ${accessToken}`;
  let res: Response;
  try {
    res = await fetch(`${BASE}${path}`, {
      method: opts.method ?? "GET",
      headers,
      body: opts.body !== undefined ? JSON.stringify(opts.body) : undefined,
      credentials: "include",
      signal: opts.signal,
    });
  } catch (err) {
    if ((err as Error).name === "AbortError") throw err;
    throw new ApiError(0, "Cannot reach the server. Check your connection and that the backend is running.");
  }
  if (res.status === 401 && retry && !path.startsWith("/api/auth/")) {
    const token = await refreshAccessToken();
    if (token) return request(path, opts, false);
  }
  if (!res.ok) throw await parseError(res);
  return res;
}

export async function api<T>(path: string, opts: Options = {}): Promise<T> {
  const res = await request(path, opts);
  if (res.status === 204) return undefined as T;
  return (await res.json()) as T;
}

/** Download an authenticated file (exports) without exposing the token in a URL. */
export async function download(path: string, fallbackName: string): Promise<void> {
  const res = await request(path);
  const blob = await res.blob();
  const disposition = res.headers.get("Content-Disposition") ?? "";
  const match = /filename="([^"]+)"/.exec(disposition);
  const url = URL.createObjectURL(blob);
  const a = document.createElement("a");
  a.href = url;
  a.download = match?.[1] ?? fallbackName;
  document.body.appendChild(a);
  a.click();
  a.remove();
  setTimeout(() => URL.revokeObjectURL(url), 1000);
}

export function qs(params: Record<string, string | number | boolean | undefined | null>): string {
  const sp = new URLSearchParams();
  for (const [k, v] of Object.entries(params)) {
    if (v !== undefined && v !== null && v !== "") sp.set(k, String(v));
  }
  const s = sp.toString();
  return s ? `?${s}` : "";
}
