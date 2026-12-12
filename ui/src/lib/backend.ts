// Used only by the route handlers: the URL and the bearer key of the agent stay on the Next.js server.

const AGENT_URL = process.env.AGENT_URL ?? "http://127.0.0.1:8000";

/** Call the agent server, adding the bearer key when LOCUS_SERVER_API_KEY is set. */
export function callAgent(path: string, init: RequestInit = {}): Promise<Response> {
  const headers = new Headers(init.headers);
  const key = process.env.LOCUS_SERVER_API_KEY;
  if (key) headers.set("Authorization", `Bearer ${key}`);
  return fetch(`${AGENT_URL}${path}`, { ...init, headers, cache: "no-store" });
}

/** A JSON error response used when the agent server cannot be reached. */
export function unreachable(error: unknown): Response {
  const detail = error instanceof Error ? error.message : String(error);
  return Response.json(
    { detail: `agent server not reachable at ${AGENT_URL}: ${detail}` },
    { status: 502 },
  );
}
