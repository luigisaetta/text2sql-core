import { callAgent, unreachable } from "@/lib/backend";

// The thumbs up or down of the user on an answer, with an optional note.
export async function POST(request: Request) {
  try {
    const upstream = await callAgent("/feedback", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: await request.text(),
    });
    return new Response(await upstream.text(), {
      status: upstream.status,
      headers: { "Content-Type": "application/json" },
    });
  } catch (error) {
    return unreachable(error);
  }
}
