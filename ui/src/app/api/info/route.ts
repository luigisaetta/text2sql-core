import { connection } from "next/server";
import { callAgent, unreachable } from "@/lib/backend";

// Model and schema of the agent, for the header of the UI.
export async function GET() {
  await connection();
  try {
    const upstream = await callAgent("/info");
    return new Response(await upstream.text(), {
      status: upstream.status,
      headers: { "Content-Type": "application/json" },
    });
  } catch (error) {
    return unreachable(error);
  }
}
