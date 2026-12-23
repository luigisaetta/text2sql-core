import type { NextRequest } from "next/server";
import { callAgent, unreachable } from "@/lib/backend";

// The figures of the admin pages: only these views are passed to the agent server.
const VIEWS = new Set(["overview", "requests", "tables", "settings"]);

export async function GET(request: NextRequest, ctx: RouteContext<"/api/admin/[view]">) {
  const { view } = await ctx.params;
  if (!VIEWS.has(view)) return Response.json({ detail: "unknown view" }, { status: 404 });
  try {
    const upstream = await callAgent(`/admin/${view}${request.nextUrl.search}`);
    return new Response(await upstream.text(), {
      status: upstream.status,
      headers: { "Content-Type": "application/json" },
    });
  } catch (error) {
    return unreachable(error);
  }
}
