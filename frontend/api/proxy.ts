/**
 * Vercel Edge Function: the only public entry point to the TENDEROS API.
 *
 * The browser talks to this site's own /api/*; this function forwards each request to the private backend
 * (BACKEND_URL, e.g. a tunnel) and attaches a shared secret the backend requires. Neither the backend address
 * nor the secret ever reaches the browser or the repository - both live in Vercel environment variables.
 * Responses are passed through as streams, so Server-Sent Events and file downloads work unchanged.
 */
export const config = { runtime: "edge" };

const HOP_BY_HOP = ["host", "connection", "keep-alive", "transfer-encoding", "upgrade", "x-proxy-secret", "x-client-ip",
  "content-length"];

export default async function handler(request: Request): Promise<Response> {
  const backend = process.env.BACKEND_URL;
  const secret = process.env.PROXY_SHARED_SECRET;
  if (!backend || !secret) {
    return Response.json({ detail: "The demo backend is not configured." }, { status: 503 });
  }
  const incoming = new URL(request.url);
  const path = incoming.searchParams.get("__path") ?? "";
  incoming.searchParams.delete("__path");
  // Vercel also appends the rewrite's own `path` parameter; drop it when it is that duplicate, so the
  // backend sees the query exactly as the browser sent it.
  if (incoming.searchParams.get("path") === path) incoming.searchParams.delete("path");
  const query = incoming.searchParams.toString();
  const target = `${backend.replace(/\/+$/, "")}/api/${path}${query ? `?${query}` : ""}`;

  const headers = new Headers(request.headers);
  HOP_BY_HOP.forEach((name) => headers.delete(name));
  headers.set("X-Proxy-Secret", secret);
  // The visitor's address as Vercel saw it, so the backend can throttle sign-in attempts per visitor.
  // A value sent by the browser is discarded above; only this function can set it.
  const visitor = (request.headers.get("x-real-ip") ?? request.headers.get("x-forwarded-for") ?? "").split(",")[0].trim();
  if (visitor) headers.set("X-Client-IP", visitor);

  const hasBody = request.method !== "GET" && request.method !== "HEAD";
  try {
    const upstream = await fetch(target, {
      method: request.method,
      headers,
      body: hasBody ? request.body : undefined,
      redirect: "manual",
      // @ts-expect-error duplex is required to stream a request body and is not yet in the DOM typings
      duplex: "half",
    });
    const responseHeaders = new Headers(upstream.headers);
    ["connection", "keep-alive", "transfer-encoding"].forEach((name) => responseHeaders.delete(name));
    // A redirect issued by the backend names the backend's own address. Point it back at this site instead,
    // so the private address is never sent to a browser.
    const location = responseHeaders.get("location");
    if (location) {
      const resolved = new URL(location, target);
      if (resolved.origin === new URL(target).origin) {
        responseHeaders.set("location", resolved.pathname + resolved.search);
      }
    }
    return new Response(upstream.body, { status: upstream.status, headers: responseHeaders });
  } catch {
    return Response.json({ detail: "The demo backend is not reachable right now. Please try again shortly." },
      { status: 502 });
  }
}
