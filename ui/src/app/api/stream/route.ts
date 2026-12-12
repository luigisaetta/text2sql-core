import { callAgent, unreachable } from "@/lib/backend";

// One turn of the agent: forwards the SSE stream of POST /stream to the browser.
export async function POST(request: Request) {
  const body = await request.text();
  let upstream: Response;
  try {
    upstream = await callAgent("/stream", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body,
      signal: request.signal,
    });
  } catch (error) {
    return unreachable(error);
  }
  if (!upstream.ok || !upstream.body) {
    return new Response(await upstream.text(), { status: upstream.status });
  }
  return new Response(upstream.body, {
    headers: {
      "Content-Type": "text/event-stream",
      "Cache-Control": "no-cache, no-transform",
      "X-Accel-Buffering": "no",
    },
  });
}
