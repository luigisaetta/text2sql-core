import { connection } from "next/server";
import { callAgent, unreachable } from "@/lib/backend";

// The last requests of the agent, kept in its memory, for the Activity page.
export async function GET() {
  await connection();
  try {
    const upstream = await callAgent("/activity");
    return new Response(await upstream.text(), {
      status: upstream.status,
      headers: { "Content-Type": "application/json" },
    });
  } catch (error) {
    return unreachable(error);
  }
}
