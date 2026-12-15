"use client";
import { useEffect, useMemo } from "react";
import type { Recording } from "@/lib/recorder";

/**
 * The last voice recording, to listen to it, or the error of the microphone (experimental).
 *
 * Args (props):
 *   recording: The recording to play, or null.
 *   error: A message for people, or "".
 *   onDiscard: Called to close the preview.
 */
export function VoicePreview({
  recording,
  error,
  onDiscard,
}: {
  recording: Recording | null;
  error: string;
  onDiscard: () => void;
}) {
  const url = useMemo(() => (recording ? URL.createObjectURL(recording.wav) : ""), [recording]);
  useEffect(() => () => { if (url) URL.revokeObjectURL(url); }, [url]);

  if (!recording && !error) return null;
  return (
    <div className="mx-auto mb-2 flex max-w-4xl items-center gap-3 rounded-xl border border-slate-200 bg-slate-50 px-3 py-2 text-xs text-slate-600">
      {error ? (
        <span className="text-rose-700">{error}</span>
      ) : (
        recording && (
          <>
            <span className="shrink-0">
              Recorded {recording.seconds.toFixed(1)} s · {Math.round(recording.wav.size / 1024)} KB
            </span>
            <audio controls src={url} className="h-8 flex-1" />
          </>
        )
      )}
      <button type="button" onClick={onDiscard} className="ml-auto shrink-0 rounded-md px-2 py-0.5 hover:bg-slate-200 hover:text-slate-800">
        Discard
      </button>
    </div>
  );
}
