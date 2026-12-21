"use client";
import { useState } from "react";

type State = "idle" | "note" | "sending" | "sent" | "failed";

/** Thumbs up or down on an answer; the thumbs down asks for an optional note. */
export function FeedbackBar({ requestId }: { requestId: string }) {
  const [state, setState] = useState<State>("idle");
  const [rating, setRating] = useState<number | null>(null);
  const [note, setNote] = useState("");

  async function send(value: number, text: string) {
    setRating(value);
    setState("sending");
    try {
      const response = await fetch("/api/feedback", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ request_id: requestId, rating: value, note: text }),
      });
      setState(response.ok ? "sent" : "failed");
    } catch {
      setState("failed");
    }
  }

  if (state === "sent") {
    return <p className="text-xs text-slate-400">{rating === 1 ? "👍" : "👎"} Thanks for the feedback.</p>;
  }
  const button = (selected: boolean) =>
    `rounded-md px-2 py-1 text-sm ring-1 ${
      selected ? "bg-indigo-50 ring-indigo-300" : "ring-slate-200 hover:bg-slate-50"
    } disabled:opacity-50`;
  return (
    <div className="space-y-2">
      <div className="flex items-center gap-2 text-xs text-slate-500">
        <span>Was this answer right?</span>
        <button
          type="button"
          aria-label="Thumbs up"
          disabled={state === "sending"}
          onClick={() => send(1, "")}
          className={button(rating === 1)}
        >
          👍
        </button>
        <button
          type="button"
          aria-label="Thumbs down"
          disabled={state === "sending"}
          onClick={() => {
            setRating(-1);
            setState("note");
          }}
          className={button(rating === -1)}
        >
          👎
        </button>
        {state === "failed" && <span className="text-rose-600">The feedback was not saved.</span>}
      </div>
      {state === "note" && (
        <div className="flex items-start gap-2">
          <textarea
            value={note}
            onChange={(e) => setNote(e.target.value)}
            maxLength={2000}
            rows={2}
            placeholder="What was wrong? (optional)"
            className="flex-1 rounded-lg border border-slate-200 bg-surface px-3 py-1.5 text-sm outline-none focus:border-indigo-400"
          />
          <button
            type="button"
            onClick={() => send(-1, note)}
            className="rounded-lg bg-indigo-600 px-3 py-1.5 text-sm font-medium text-white hover:bg-indigo-700"
          >
            Send
          </button>
        </div>
      )}
    </div>
  );
}
