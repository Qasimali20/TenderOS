const TOKEN_KEY = "tenderos.token";

export class ApiError extends Error {
  constructor(public status: number, message: string, public detail?: unknown) {
    super(message);
  }
}

export const auth = {
  get token(): string | null { return sessionStorage.getItem(TOKEN_KEY); },
  set(token: string) { sessionStorage.setItem(TOKEN_KEY, token); },
  clear() { sessionStorage.removeItem(TOKEN_KEY); },
};

function message(detail: unknown, fallback: string): string {
  if (typeof detail === "string") return detail;
  if (detail && typeof detail === "object") {
    const d = detail as { message?: string; problems?: string[]; unscored?: string[]; pending?: string[] };
    if (Array.isArray(detail)) return (detail as { msg?: string }[]).map((e) => e.msg).filter(Boolean).join("; ") || fallback;
    const extra = d.problems ?? d.unscored ?? d.pending;
    return [d.message, extra?.join("; ")].filter(Boolean).join(" ") || fallback;
  }
  return fallback;
}

async function request<T>(method: string, path: string, body?: unknown, raw = false): Promise<T> {
  const headers: Record<string, string> = {};
  if (auth.token) headers.Authorization = `Bearer ${auth.token}`;
  let payload: BodyInit | undefined;
  if (body instanceof FormData) payload = body;
  else if (body !== undefined) { headers["Content-Type"] = "application/json"; payload = JSON.stringify(body); }
  const response = await fetch(`/api${path}`, { method, headers, body: payload });
  if (response.status === 401 && auth.token) {
    auth.clear();
    window.dispatchEvent(new Event("tenderos:signed-out"));
  }
  if (!response.ok) {
    const data = await response.json().catch(() => null);
    throw new ApiError(response.status, message(data?.detail, `Request failed (${response.status})`), data?.detail);
  }
  if (raw) return response as unknown as T;
  return (response.status === 204 ? undefined : await response.json()) as T;
}

export const api = {
  get: <T>(path: string) => request<T>("GET", path),
  post: <T>(path: string, body?: unknown) => request<T>("POST", path, body ?? {}),
  put: <T>(path: string, body?: unknown) => request<T>("PUT", path, body),
  patch: <T>(path: string, body?: unknown) => request<T>("PATCH", path, body),
  upload: <T>(path: string, form: FormData) => request<T>("POST", path, form),
  /** Download a generated file through an authenticated request and hand it to the browser. */
  async download(method: "GET" | "POST", path: string, fallbackName: string) {
    const response = await request<Response>(method, path, method === "POST" ? {} : undefined, true);
    const name = /filename="([^"]+)"/.exec(response.headers.get("Content-Disposition") ?? "")?.[1] ?? fallbackName;
    const url = URL.createObjectURL(await response.blob());
    const a = Object.assign(document.createElement("a"), { href: url, download: name });
    a.click();
    URL.revokeObjectURL(url);
  },
  /** URLs for <img> and EventSource, which cannot send an Authorization header. */
  pageImage: (documentId: string, page: number, highlight?: string) =>
    `/api/documents/${documentId}/pages/${page}/image?access_token=${encodeURIComponent(auth.token ?? "")}` +
    (highlight ? `&highlight=${encodeURIComponent(highlight.slice(0, 600))}` : ""),
  streamUrl: (workflowId: string) => `/api/workflows/${workflowId}/stream?access_token=${encodeURIComponent(auth.token ?? "")}`,
};
