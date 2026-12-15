// Record a voice question from the microphone as a WAV file, mono at 16 kHz.
//
// The browser records in its own format (WebM/Opus in Chrome, MP4/AAC in Safari); the
// recording is then decoded and resampled here, so the agent server receives the format the
// speech model reads and needs no audio converter (ffmpeg).

export const SAMPLE_RATE = 16_000;

export type Recording = { wav: Blob; seconds: number };

export type Recorder = {
  /** Stop recording and return the WAV; the microphone is released. */
  stop: () => Promise<Recording>;
  /** Stop recording and drop the audio; the microphone is released. */
  cancel: () => void;
};

/**
 * Start recording from the default microphone. The browser asks for the permission first.
 *
 * Throws an Error with a message for people when there is no microphone or no permission.
 */
export async function startRecording(): Promise<Recorder> {
  if (!navigator.mediaDevices?.getUserMedia || typeof MediaRecorder === "undefined") {
    throw new Error("This browser cannot record audio here (it needs https or localhost).");
  }
  let stream: MediaStream;
  try {
    stream = await navigator.mediaDevices.getUserMedia({ audio: { channelCount: 1, echoCancellation: true, noiseSuppression: true } });
  } catch (error) {
    throw new Error(microphoneError(error));
  }
  const recorder = new MediaRecorder(stream);
  const chunks: Blob[] = [];
  recorder.ondataavailable = (event) => {
    if (event.data.size) chunks.push(event.data);
  };
  const release = () => stream.getTracks().forEach((track) => track.stop());
  recorder.start();

  return {
    stop: () =>
      new Promise<Recording>((resolve, reject) => {
        recorder.onstop = async () => {
          release();
          try {
            resolve(await toWav(new Blob(chunks, { type: recorder.mimeType })));
          } catch {
            reject(new Error("The recording could not be read."));
          }
        };
        recorder.stop();
      }),
    cancel: () => {
      recorder.onstop = release;
      recorder.stop();
    },
  };
}

/** A message for people from the error of getUserMedia. */
function microphoneError(error: unknown): string {
  const name = error instanceof DOMException ? error.name : "";
  if (name === "NotAllowedError") return "Microphone access was denied: allow it in the browser settings.";
  if (name === "NotFoundError") return "No microphone found.";
  return "The microphone could not be opened.";
}

/** Decode a recording and resample it to a mono WAV at SAMPLE_RATE. */
async function toWav(recording: Blob): Promise<Recording> {
  const context = new AudioContext();
  let decoded: AudioBuffer;
  try {
    decoded = await context.decodeAudioData(await recording.arrayBuffer());
  } finally {
    await context.close();
  }
  // An offline context with one channel at 16 kHz mixes down and resamples in one step.
  const length = Math.max(1, Math.ceil(decoded.duration * SAMPLE_RATE));
  const offline = new OfflineAudioContext(1, length, SAMPLE_RATE);
  const source = offline.createBufferSource();
  source.buffer = decoded;
  source.connect(offline.destination);
  source.start();
  const mono = (await offline.startRendering()).getChannelData(0);
  return { wav: encodeWav(mono), seconds: decoded.duration };
}

/** Encode samples in [-1, 1] as a 16-bit PCM WAV file. */
function encodeWav(samples: Float32Array): Blob {
  const header = 44;
  const buffer = new ArrayBuffer(header + samples.length * 2);
  const view = new DataView(buffer);
  const text = (offset: number, value: string) => {
    for (let i = 0; i < value.length; i++) view.setUint8(offset + i, value.charCodeAt(i));
  };
  text(0, "RIFF");
  view.setUint32(4, 36 + samples.length * 2, true);
  text(8, "WAVE");
  text(12, "fmt ");
  view.setUint32(16, 16, true); // size of the fmt chunk
  view.setUint16(20, 1, true); // PCM
  view.setUint16(22, 1, true); // mono
  view.setUint32(24, SAMPLE_RATE, true);
  view.setUint32(28, SAMPLE_RATE * 2, true); // bytes per second
  view.setUint16(32, 2, true); // bytes per sample
  view.setUint16(34, 16, true); // bits per sample
  text(36, "data");
  view.setUint32(40, samples.length * 2, true);
  samples.forEach((sample, i) => {
    const clipped = Math.max(-1, Math.min(1, sample));
    view.setInt16(header + i * 2, clipped < 0 ? clipped * 0x8000 : clipped * 0x7fff, true);
  });
  return new Blob([buffer], { type: "audio/wav" });
}

/**
 * Send a recording to the agent server and return its text.
 *
 * Throws an Error with a message for people when the transcription fails.
 */
export async function transcribe(recording: Recording): Promise<string> {
  const response = await fetch("/api/transcribe", { method: "POST", body: recording.wav });
  const data = await response.json().catch(() => ({}));
  if (!response.ok) throw new Error(`Transcription failed: ${data.detail ?? response.statusText}`);
  return String(data.text ?? "");
}
