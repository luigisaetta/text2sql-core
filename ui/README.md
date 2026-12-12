# Web UI of the SQL agent

Next.js app (App Router, TypeScript, Tailwind) for the agent in [`../agent`](../agent):
ask a question, follow the two steps (SQL generation, execution), read the SQL, the rows
and the answer, and see the tokens of each question and of the session.

Start it with the agent server from the repository root: `scripts/start_agent_ui.sh`
(see [agent/README.md](../agent/README.md)). Alone: `npm run dev` (port 3000), with
`AGENT_URL` and `LOCUS_SERVER_API_KEY` pointing to a running agent server.

| Path | Role |
|---|---|
| `src/app/page.tsx` | the page: activity panel (progress and SQL) on the left, conversation and input in the centre |
| `src/app/api/*` | route handlers that forward to the agent server, adding the bearer key |
| `src/lib/stream.ts` | reads the server-sent events and updates a turn |
| `src/lib/progress.ts` | the progress messages of the steps |
| `src/components/` | activity panel, steps, SQL block, conversation turn, result table, answer, tokens |
| `src/lib/samples.ts` | the example questions of the empty conversation (SH sample schema) |

Checks: `npx tsc --noEmit` and `npm run lint`.
