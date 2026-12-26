"use client";
import { AdminShell, Tile } from "@/components/AdminShell";
import { type SettingItem, type SettingSection, type SettingsView, useAdminView } from "@/lib/admin";

const NO_PARAMS = {};

/** A value of config.toml: booleans as on/off pills, the rest as text. */
function Value({ value }: { value: SettingItem["value"] }) {
  if (typeof value === "boolean") {
    return (
      <span
        className={`rounded-full px-2 py-0.5 text-xs font-medium ring-1 ${
          value ? "bg-emerald-50 text-emerald-700 ring-emerald-200" : "bg-slate-100 text-slate-500 ring-slate-200"
        }`}
      >
        {value ? "on" : "off"}
      </span>
    );
  }
  const text = value === null || value === "" ? "—" : String(value);
  return (
    <span className="font-medium break-words text-slate-800 tabular-nums" title={text}>
      {text}
    </span>
  );
}

/** Whether a part of the agent is running, next to the title of its section. */
function RunningPill({ on }: { on: boolean }) {
  return (
    <span
      className={`inline-flex items-center gap-1 rounded-full px-2 py-0.5 text-[11px] font-medium ring-1 ${
        on ? "bg-emerald-50 text-emerald-700 ring-emerald-200" : "bg-slate-100 text-slate-500 ring-slate-200"
      }`}
    >
      <span className={`h-1.5 w-1.5 rounded-full ${on ? "bg-emerald-500" : "bg-slate-400"}`} />
      {on ? "running" : "not running"}
    </span>
  );
}

/** One section of config.toml as a card: key, value and what a change needs. */
function SectionCard({ section, running }: { section: SettingSection; running?: boolean }) {
  return (
    <section className="overflow-hidden rounded-xl border border-slate-200 bg-surface shadow-sm">
      <header className="flex items-start justify-between gap-3 border-b border-slate-100 px-4 py-3">
        <div>
          <h2 className="text-sm font-semibold text-slate-800">{section.title}</h2>
          <p className="text-xs text-slate-500">{section.description}</p>
        </div>
        <div className="flex shrink-0 items-center gap-2">
          {running !== undefined && <RunningPill on={running} />}
          <code className="rounded-md bg-slate-100 px-1.5 py-0.5 font-mono text-[11px] text-slate-500">[{section.name}]</code>
        </div>
      </header>
      <dl className="divide-y divide-slate-100">
        {section.items.map((entry) => (
          <div key={entry.key} className="flex items-start justify-between gap-4 px-4 py-2 text-sm">
            <dt className="shrink-0 pt-0.5 font-mono text-xs text-slate-500">{entry.key}</dt>
            <dd className="min-w-0 text-right">
              <Value value={entry.value} />
              {entry.needs && (
                <p className="mt-0.5 text-[11px] text-amber-700" title="What a change of this setting needs, besides a restart">
                  ↻ {entry.needs}
                </p>
              )}
            </dd>
          </div>
        ))}
      </dl>
    </section>
  );
}

const when = (iso?: string | null) =>
  iso ? new Date(iso).toLocaleString([], { dateStyle: "medium", timeStyle: "short" }) : "never";

/** The tiles at the top: version, schema, what is indexed and the models. */
function Summary({ data }: { data: SettingsView }) {
  const index = data.index;
  return (
    <div className="grid grid-cols-2 gap-3 md:grid-cols-3 xl:grid-cols-6">
      <Tile label="Version" value={data.version} note="text2sql-core" />
      <Tile label="Schema" value={data.schema_owner} note="schema_owner" />
      {index.error ? (
        <div className="col-span-2 rounded-xl border border-rose-200 bg-rose-50 px-4 py-3 text-sm text-rose-700 shadow-sm">
          <p className="text-[11px] font-semibold tracking-wider uppercase">Index</p>
          <p className="mt-1 break-words">Not read: {index.error}</p>
        </div>
      ) : (
        <>
          <Tile label="Tables indexed" value={(index.tables ?? 0).toLocaleString()} note={`last update: ${when(index.last_indexed)}`} />
          <Tile label="Few-shot examples" value={(index.examples ?? 0).toLocaleString()} note="in the store" />
        </>
      )}
      <Tile label="SQL model" value={data.sql_model.replace(/^openai\./, "")} note={data.sql_model.startsWith("openai.") ? "openai." : "[llm] model"} />
      <Tile label="Embeddings" value={data.embedding_model.replace(/^(openai|cohere)\./, "")} note={data.embedding_model.split(".")[0]} />
    </div>
  );
}

/** The configuration in use, read-only: what the agent and the library read at the start. */
export default function AdminSettingsPage() {
  const { data, error, reload } = useAdminView<SettingsView>("settings", NO_PARAMS);
  const running: Record<string, boolean | undefined> = {
    "agent.admin": data?.running.admin,
    "agent.voice": data?.running.voice,
    "agent.telemetry": data?.running.telemetry,
  };
  return (
    <AdminShell
      title="Settings"
      description="The configuration of the library and of the agent in use, with the state of the schema index."
      onRefresh={reload}
      error={error}
    >
      <div className="flex gap-3 rounded-xl bg-indigo-50 px-4 py-3 text-sm text-indigo-900 ring-1 ring-indigo-100">
        <span aria-hidden className="mt-0.5 flex h-5 w-5 shrink-0 items-center justify-center rounded-full bg-indigo-600 text-[11px] font-bold text-white">
          i
        </span>
        <p>
          <span className="font-semibold">Read-only.</span> The agent reads <code className="font-mono text-xs">config.toml</code> once,
          at the start: to change a setting, edit the file and restart the agent server. The settings marked
          <span className="mx-1 text-amber-700">↻</span>need one more step. The DB connections and the secrets stay in
          <code className="mx-1 font-mono text-xs">.env</code>and are never shown here.
        </p>
      </div>
      {data && (
        <>
          <Summary data={data} />
          <div className="gap-4 lg:columns-2">
            {data.sections.map((section) => (
              <div key={section.name} className="mb-4 break-inside-avoid">
                <SectionCard section={section} running={running[section.name]} />
              </div>
            ))}
          </div>
        </>
      )}
    </AdminShell>
  );
}
