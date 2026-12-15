# Web UI of the SQL agent

Next.js app (App Router, TypeScript, Tailwind, Recharts) for the agent in [`../agent`](../agent):
ask a question; the conversation, the result tables and the charts are in the centre, the
progress of each step and the generated SQL in the panel on the left, with the tokens of
each question and of the session.

Start it with the agent server from the repository root: `scripts/start_agent_ui.sh`
(see [agent/README.md](../agent/README.md)). Alone: `npm run dev` (port 3000), with
`AGENT_URL` and `LOCUS_SERVER_API_KEY` pointing to a running agent server.

| Path | Role |
|---|---|
| `src/app/page.tsx` | the page: activity panel (progress and SQL) on the left, conversation and input in the centre |
| `src/app/api/*` | route handlers that forward to the agent server, adding the bearer key |
| `src/lib/stream.ts` | reads the server-sent events and updates a turn |
| `src/lib/progress.ts` | the progress messages of the steps |
| `src/components/` | activity panel, steps, SQL block, conversation turn, result table, chart, answer, tokens |
| `src/lib/samples.ts` | the example questions of the empty conversation (about the schema, valid for any schema) |
| `src/lib/recorder.ts`, `src/components/VoiceButton.tsx` | voice questions (experimental, macOS only): records a WAV at 16 kHz and gets its text from the agent server |

Checks: `npx tsc --noEmit` and `npm run lint`.
