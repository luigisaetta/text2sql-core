"use client";
import { useEffect, useRef, useState } from "react";
import { startRecording, type Recorder, type Recording } from "@/lib/recorder";
import { Mic, Spinner, Stop } from "./icons";

// A voice question is short: the recording stops by itself after this many seconds.
const MAX_SECONDS = 30;

type State = "idle" | "starting" | "recording" | "processing";

/**
 * The microphone button of the question box (experimental): click to start, click to stop.
 *
 * Args (props):
 *   disabled: No recording while the agent is answering.
 *   onRecorded: Receives the recording as a mono WAV at 16 kHz.
 *   onError: Receives a message for people when the microphone or the recording fails.
 */
export function VoiceButton({
  disabled,
  onRecorded,
  onError,
}: {
  disabled: boolean;
  onRecorded: (recording: Recording) => void;
  onError: (message: string) => void;
}) {
  const [state, setState] = useState<State>("idle");
  const [seconds, setSeconds] = useState(0);
  const recorder = useRef<Recorder | null>(null);

  const stop = async () => {
    const active = recorder.current;
    if (!active) return;
    recorder.current = null;
    setState("processing");
    try {
      onRecorded(await active.stop());
    } catch (error) {
      onError(error instanceof Error ? error.message : "The recording failed.");
    }
    setState("idle");
  };

  const start = async () => {
    setState("starting");
    try {
      recorder.current = await startRecording();
      setSeconds(0);
      setState("recording");
    } catch (error) {
      onError(error instanceof Error ? error.message : "The microphone could not be opened.");
      setState("idle");
    }
  };

  // the timer of the recording, and the stop at MAX_SECONDS
  useEffect(() => {
    if (state !== "recording") return;
    const timer = setInterval(() => setSeconds((s) => s + 1), 1000);
    return () => clearInterval(timer);
  }, [state]);
  useEffect(() => {
    if (state === "recording" && seconds >= MAX_SECONDS) void stop();
  });

  // release the microphone if the page goes away while recording
  useEffect(() => () => recorder.current?.cancel(), []);

  if (state === "recording") {
    return (
      <button
        type="button"
        onClick={stop}
        className="flex h-10 items-center gap-2 rounded-xl bg-rose-600 px-3 text-sm font-medium text-white tabular-nums hover:bg-rose-500"
        aria-label="Stop recording"
        title="Stop recording"
      >
        <span className="h-2 w-2 animate-pulse rounded-full bg-white" />
        0:{String(seconds).padStart(2, "0")}
        <Stop />
      </button>
    );
  }
  const working = state === "starting" || state === "processing";
  return (
    <button
      type="button"
      onClick={start}
      disabled={disabled || working}
      className="flex h-10 w-10 items-center justify-center rounded-xl text-slate-500 hover:bg-slate-100 hover:text-slate-800 disabled:text-slate-300 disabled:hover:bg-transparent"
      aria-label="Ask with your voice"
      title={`Ask with your voice (experimental, at most ${MAX_SECONDS} s)`}
    >
      {working ? <Spinner /> : <Mic />}
    </button>
  );
}
