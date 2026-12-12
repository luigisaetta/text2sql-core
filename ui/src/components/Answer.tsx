import type { ReactNode } from "react";

/** Render **bold** and `code` inside one line of text. */
function inline(text: string): ReactNode[] {
  return text.split(/(\*\*[^*]+\*\*|`[^`]+`)/g).map((part, i) => {
    // bold may contain `code`: render its inside again
    if (part.startsWith("**") && part.endsWith("**")) return <strong key={i}>{inline(part.slice(2, -2))}</strong>;
    if (part.startsWith("`") && part.endsWith("`")) {
      return <code key={i} className="rounded bg-slate-100 px-1 font-mono text-[0.9em]">{part.slice(1, -1)}</code>;
    }
    return part;
  });
}

/** The cells of a Markdown table row: "| a | b |" -> ["a", "b"]. */
function cells(line: string): string[] {
  return line.trim().replace(/^\|/, "").replace(/\|$/, "").split("|").map((cell) => cell.trim());
}

/** A Markdown table: the first row is the header; the |---| separator is dropped. */
function Table({ lines }: { lines: string[] }) {
  const rows = lines.filter((line) => !/^\s*\|?[\s:|-]+\|?\s*$/.test(line)).map(cells);
  const [header, ...body] = rows;
  return (
    <div className="overflow-x-auto rounded-lg ring-1 ring-slate-200">
      <table className="w-full text-left text-sm">
        <thead className="bg-slate-50 text-xs text-slate-500">
          <tr>{header.map((cell, i) => <th key={i} className="px-3 py-2 font-semibold">{inline(cell)}</th>)}</tr>
        </thead>
        <tbody className="divide-y divide-slate-100">
          {body.map((row, i) => (
            <tr key={i}>{row.map((cell, j) => <td key={j} className="px-3 py-2 align-top">{inline(cell)}</td>)}</tr>
          ))}
        </tbody>
      </table>
    </div>
  );
}

/** The answer of the agent: paragraphs, headings, lists, tables, bold and code (a small Markdown subset). */
export function Answer({ text, streaming }: { text: string; streaming: boolean }) {
  const blocks: ReactNode[] = [];
  let items: string[] = [];
  let ordered = false;
  let table: string[] = [];
  const flush = () => {
    if (table.length) {
      blocks.push(<Table key={blocks.length} lines={table} />);
      table = [];
    }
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
    if (line.trim().startsWith("|")) {
      if (items.length) flush();
      table.push(line);
      continue;
    }
    const heading = line.match(/^\s*#{1,6}\s+(.*)$/);
    if (heading) {
      flush();
      blocks.push(<p key={blocks.length} className="font-semibold text-slate-900">{inline(heading[1])}</p>);
      continue;
    }
    const bullet = line.match(/^\s*[-*•]\s+(.*)$/);
    const numbered = line.match(/^\s*\d+[.)]\s+(.*)$/);
    const item = bullet ?? numbered;
    if (item) {
      if (table.length) flush();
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
