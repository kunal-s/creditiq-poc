import type { ChangeChart, ChartSpec, PendingAction, SeriesChart, SseEvent, Terminal, TurnResult } from "./types.ts";

export function parseBlock(block: string): SseEvent | null {
  let event = "message";
  const data: string[] = [];
  for (const line of block.split("\n")) {
    if (line.startsWith("event:")) event = line.slice(6).trim();
    else if (line.startsWith("data:")) data.push(line.slice(5).replace(/^ /, ""));
  }
  if (data.length === 0) return null;
  try {
    return { event, data: JSON.parse(data.join("\n")) as unknown };
  } catch {
    return null;
  }
}

/** Server-sent events from a fetch body (EventSource cannot POST or send a bearer token). */
export async function* parseSse(body: ReadableStream<Uint8Array>): AsyncGenerator<SseEvent> {
  const reader = body.getReader();
  const decoder = new TextDecoder();
  let buffer = "";
  for (;;) {
    const { done, value } = await reader.read();
    if (done) break;
    buffer = (buffer + decoder.decode(value, { stream: true })).replace(/\r\n/g, "\n");
    for (let i = buffer.indexOf("\n\n"); i >= 0; i = buffer.indexOf("\n\n")) {
      const event = parseBlock(buffer.slice(0, i));
      buffer = buffer.slice(i + 2);
      if (event) yield event;
    }
  }
  const last = parseBlock(buffer.trim());
  if (last) yield last;
}

const TERMINALS: Terminal[] = ["answer", "ask_user", "cannot_do", "confirm"];

export function asFormat(v: unknown): "text" | "table" | "draft" {
  return v === "table" || v === "draft" ? v : "text";
}

/** A pending action from the service, or null when it is absent or not shaped as expected. */
export function asAction(data: unknown): PendingAction | null {
  if (typeof data !== "object" || data === null) return null;
  const d = data as Record<string, unknown>;
  if (typeof d["id"] !== "string" || typeof d["fields"] !== "object" || d["fields"] === null) return null;
  const fields: Record<string, string> = {};
  for (const [k, v] of Object.entries(d["fields"])) {
    if (typeof v !== "string") return null;
    fields[k] = v;
  }
  return { id: d["id"], fields };
}

const text = (v: unknown): v is string => typeof v === "string";
const figure = (v: unknown): v is number => typeof v === "number" && Number.isFinite(v);

function asChart(v: unknown): ChartSpec | null {
  if (typeof v !== "object" || v === null) return null;
  const c = v as Record<string, unknown>;
  if (!text(c["id"]) || !text(c["unit"]) || !figure(c["decimals"])) return null;
  const base = { id: c["id"], unit: c["unit"], decimals: Math.max(0, Math.min(6, Math.trunc(c["decimals"]))) };
  if (c["kind"] === "change") {
    const items = (Array.isArray(c["items"]) ? c["items"] : []).filter(
      (i): i is ChangeChart["items"][number] =>
        typeof i === "object" && i !== null && text(i.label) && figure(i.value) && text(i.text) && text(i.detail),
    );
    return items.length > 0 ? { ...base, kind: "change", items } : null;
  }
  if (c["kind"] !== "columns" && c["kind"] !== "line") return null;
  const categories = Array.isArray(c["categories"]) ? c["categories"].filter(text) : [];
  // Every series has one figure (or none) for each period: a ragged one is not drawn.
  const series = (Array.isArray(c["series"]) ? c["series"] : []).filter(
    (s): s is SeriesChart["series"][number] =>
      typeof s === "object" &&
      s !== null &&
      text(s.key) &&
      Array.isArray(s.values) &&
      s.values.length === categories.length &&
      s.values.every((n: unknown) => n === null || figure(n)),
  );
  if (categories.length === 0 || series.length === 0) return null;
  return { ...base, kind: c["kind"], categories, series, ...(text(c["name"]) ? { name: c["name"] } : {}) };
}

/** The pictures the service sent with an answer; one that is not shaped as expected is left out, never guessed at. */
export function asCharts(v: unknown): ChartSpec[] {
  return (Array.isArray(v) ? v : []).map(asChart).filter((c): c is ChartSpec => c !== null);
}

export function asTurnResult(data: unknown): TurnResult | null {
  if (typeof data !== "object" || data === null) return null;
  const d = data as Record<string, unknown>;
  if (typeof d["text"] !== "string" || typeof d["session_id"] !== "string") return null;
  if (!TERMINALS.includes(d["terminal"] as Terminal)) return null;
  const list = <T,>(v: unknown): T[] => (Array.isArray(v) ? (v as T[]) : []);
  return {
    session_id: d["session_id"],
    terminal: d["terminal"] as Terminal,
    text: d["text"],
    columns: list<string>(d["columns"]),
    rows: list<Record<string, string>>(d["rows"]),
    sources: list(d["sources"]),
    action: asAction(d["action"]),
    format: asFormat(d["format"]),
    followUps: list<unknown>(d["follow_ups"]).filter((f): f is string => typeof f === "string"),
    charts: asCharts(d["charts"]),
  };
}
