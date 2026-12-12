import type { ReactNode } from "react";

/** Render **bold** and `code` inside one line of text. */
function inline(text: string): ReactNode[] {
  return text.split(/(\*\*[^*]+\*\*|`[^`]+`)/g).map((part, i) => {
    if (part.startsWith("**") && part.endsWith("**")) return <strong key={i}>{part.slice(2, -2)}</strong>;
    if (part.startsWith("`") && part.endsWith("`")) {
      return <code key={i} className="rounded bg-slate-100 px-1 font-mono text-[0.9em]">{part.slice(1, -1)}</code>;
    }
    return part;
  });
}

/** The answer of the agent: paragraphs, lists, bold and code (a small Markdown subset). */
export function Answer({ text, streaming }: { text: string; streaming: boolean }) {
  const blocks: ReactNode[] = [];
  let items: string[] = [];
  let ordered = false;
  const flush = () => {
    if (items.length) {
      const list = items.map((item, i) => <li key={i}>{inline(item)}</li>);
      blocks.push(
        ordered ? (
          <ol key={blocks.length} className="list-decimal space-y-0.5 pl-5">{list}</ol>
        ) : (
          <ul key={blocks.length} className="list-disc space-y-0.5 pl-5">{list}</ul>
        ),
      );
      items = [];
    }
  };
  for (const line of text.split("\n")) {
    const bullet = line.match(/^\s*[-*•]\s+(.*)$/);
    const numbered = line.match(/^\s*\d+[.)]\s+(.*)$/);
    const item = bullet ?? numbered;
    if (item) {
      if (items.length && ordered !== Boolean(numbered)) flush();
      ordered = Boolean(numbered);
      items.push(item[1]);
      continue;
    }
    flush();
    if (line.trim()) blocks.push(<p key={blocks.length}>{inline(line.trim())}</p>);
  }
  flush();
  return (
    <div className="space-y-2 text-[15px] leading-relaxed text-slate-800">
      {blocks}
      {streaming && <span className="inline-block h-4 w-1.5 animate-pulse bg-indigo-400 align-middle" />}
    </div>
  );
}
