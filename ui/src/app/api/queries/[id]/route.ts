import type { NextRequest } from "next/server";
import { callAgent, unreachable } from "@/lib/backend";

// All the rows of an executed query (the agent LLM sees only the first ones).
export async function GET(_request: NextRequest, ctx: RouteContext<"/api/queries/[id]">) {
  const { id } = await ctx.params;
  try {
    const upstream = await callAgent(`/queries/${encodeURIComponent(id)}`);
    return new Response(await upstream.text(), {
      status: upstream.status,
      headers: { "Content-Type": "application/json" },
    });
  } catch (error) {
    return unreachable(error);
  }
}
