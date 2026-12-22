export type ReadingTable = { headings: string[]; rows: string[][]; end: number };

function cells(line: string) {
  // A vertical bar can be an operator in code or an absolute value in TeX.
  const parts = line.slice(1, -1).split(/(`[^`\n]+`|\\\([^\n]*?\\\)|(?<!\\)\$[^$\n]+\$|\\\||\|)/g);
  const result = [""];
  for (const part of parts) {
    if (part === "|") result.push("");
    else result[result.length - 1] += part === "\\|" ? "|" : part;
  }
  return result.map(value => value.trim());
}

/** Only consume a complete rectangle. On ambiguity retain all text and
 * let the normal renderer interpret citations at their original offsets. */
export function readTable(text: string, start: number, linked: (id: string) => boolean): ReadingTable | undefined {
  let at = start;
  const lines: string[][] = [];
  let end = start;
  while (at < text.length) {
    const next = text.indexOf("\n", at);
    const line = text.slice(at, next < 0 ? text.length : next);
    if (!/^[ \t]*\|/.test(line)) break;
    const last = line.lastIndexOf("|");
    const suffix = line.slice(last + 1).trim();
    if (suffix && !/^(?:\[[A-Za-z0-9-]+\])+$/.test(suffix)) return;
    const row = line.slice(0, last + 1).trimStart();
    for (const match of row.matchAll(/\[([A-Za-z0-9-]+)\]/g)) if (linked(match[1]!)) return;
    const values = cells(row);
    if (values.length < 2 || (lines[0] && values.length !== lines[0].length)) return;
    if (lines.length === 1 && !values.every(value => /^:?-+:?$/.test(value))) return;
    lines.push(values);
    end = at + last + 1;
    if (next < 0 || suffix) break;
    at = next + 1;
  }
  if (lines.length < 3 || lines[0]!.some(value => !value)) return;
  return { headings: lines[0]!, rows: lines.slice(2), end };
}
