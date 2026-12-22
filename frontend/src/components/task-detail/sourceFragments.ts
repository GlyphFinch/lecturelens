// Render slices of a verified source, never unverified model or client text.
export function fragments(text: string, quotes: string[] = []) {
  const ranges = quotes.map(quote => ({ at: text.indexOf(quote), length: quote.length }))
    .filter(range => range.at >= 0 && range.length > 0).sort((a, b) => a.at - b.at);
  const parts: { value: string; cited: boolean }[] = [];
  let offset = 0;
  for (const { at, length } of ranges) {
    if (offset < at) parts.push({ value: text.slice(offset, at), cited: false });
    if (offset < at + length) {
      const value = text.slice(Math.max(offset, at), at + length);
      const last = parts.at(-1);
      if (last?.cited) last.value += value;
      else parts.push({ value, cited: true });
    }
    offset = Math.max(offset, at + length);
  }
  if (offset < text.length) parts.push({ value: text.slice(offset), cited: false });
  return parts;
}
