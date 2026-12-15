import { callAgent, unreachable } from "@/lib/backend";

// A voice question (experimental, macOS only): forwards the WAV to POST /transcribe.
export async function POST(request: Request) {
  const body = await request.arrayBuffer();
  try {
    const upstream = await callAgent("/transcribe", {
      method: "POST",
      headers: { "Content-Type": "audio/wav" },
      body,
      signal: request.signal,
    });
    return new Response(await upstream.text(), {
      status: upstream.status,
      headers: { "Content-Type": "application/json" },
    });
  } catch (error) {
    return unreachable(error);
  }
}
