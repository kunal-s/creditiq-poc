import { useEffect, useRef, useState } from "react";
import type { ChangeChart, ChartSpec, ChatLabels, SeriesChart } from "./types.ts";

// Pictures of an answer's table, drawn from the figures the service laid out (never from the model's words): columns
// side by side for each period, a line over the periods, or one bar per line from a shared zero. The same figures are
// in the rows below, so a picture is a second view of them and never their only record. Colour is the two-series pair
// the host's theme names series-1 and series-2; every word and figure is ink.
// Test ids: copilot-charts (the group), copilot-chart (one, data-chart its id), copilot-chart-readout (the period under
// the pointer and its figures), copilot-chart-band (one per period), copilot-chart-item (one per line of a change chart).

const H = 132;
const PAD = { top: 8, right: 6, bottom: 20, left: 38 };
const GAP = 2;
const SERIES = [
  { fill: "fill-series-1", stroke: "stroke-series-1", swatch: "bg-series-1" },
  { fill: "fill-series-2", stroke: "stroke-series-2", swatch: "bg-series-2" },
] as const;
const CAP = 100;
const CAPTION = "text-[10.5px] font-semibold uppercase tracking-wide text-muted-foreground";
const CARD = "m-0 rounded-lg border border-border bg-surface px-3 py-2.5";

function amount(v: number, decimals: number, unit: string): string {
  const text = v.toLocaleString("en-IN", { minimumFractionDigits: decimals, maximumFractionDigits: decimals });
  return text.replace("-", "−") + unit;
}

/** The axis's end: the next round number at or beyond v (1, 2, 2.5 or 5 times a power of ten). */
function nice(v: number): number {
  if (v <= 0) return 1;
  const p = 10 ** Math.floor(Math.log10(v));
  for (const m of [1, 2, 2.5, 5, 10]) if (m * p >= v) return m * p;
  return 10 * p;
}

/** A bar's outline with its data end rounded: the top of a bar above zero, the bottom of one below. */
function bar(x: number, y: number, w: number, h: number, below: boolean): string {
  const r = Math.max(0, Math.min(3, w / 2, h));
  if (below) return `M${x},${y}H${x + w}V${y + h - r}Q${x + w},${y + h} ${x + w - r},${y + h}H${x + r}Q${x},${y + h} ${x},${y + h - r}Z`;
  return `M${x},${y + h}V${y + r}Q${x},${y} ${x + r},${y}H${x + w - r}Q${x + w},${y} ${x + w},${y + r}V${y + h}Z`;
}

/** The width the plot has to draw in, so its text stays the size it is written at whatever the panel's width. */
function useWidth() {
  const ref = useRef<HTMLDivElement | null>(null);
  const [width, setWidth] = useState(0);
  useEffect(() => {
    const el = ref.current;
    if (!el || typeof ResizeObserver === "undefined") return;
    const observer = new ResizeObserver((entries) => {
      const w = entries[0]?.contentRect.width;
      if (w) setWidth(Math.round(w));
    });
    observer.observe(el);
    return () => observer.disconnect();
  }, []);
  return [ref, width] as const;
}

function heading(chart: ChartSpec, labels: ChatLabels): string {
  const title = labels.charts?.titles[chart.id] ?? "";
  return title.replace("{name}", "name" in chart && chart.name ? chart.name : "").trim();
}

/** Columns side by side for each period, or a line over the periods, on one axis that includes zero. */
function SeriesPlot({ chart, labels }: { chart: SeriesChart; labels: ChatLabels }) {
  const [ref, width] = useWidth();
  const [hover, setHover] = useState<number | null>(null);
  const series = chart.series.slice(0, SERIES.length);
  const n = chart.categories.length;
  const figures = series.flatMap((s) => s.values).filter((v): v is number => v !== null);
  const highest = Math.max(0, ...figures);
  const lowest = Math.min(0, ...figures);
  const lo = lowest < 0 ? -nice(-lowest) : 0;
  // Zero is always on the axis: figures all below it (an overdraft's balances) hang from zero at the top.
  const hi = highest > 0 ? nice(highest) : lo < 0 ? 0 : 1;
  const plotW = Math.max(0, width - PAD.left - PAD.right);
  const plotH = H - PAD.top - PAD.bottom;
  const step = plotW / Math.max(1, n);
  const y = (v: number) => PAD.top + ((hi - v) / (hi - lo)) * plotH;
  const centre = (i: number) => PAD.left + i * step + step / 2;
  const ticks = hi === 0 ? [lo, lo / 2, 0] : lo < 0 ? [lo, 0, hi] : [0, hi / 2, hi];
  // The readout names the period under the pointer; left alone, the latest period that has a figure.
  let latest = n - 1;
  while (latest > 0 && series.every((s) => s.values[latest] == null)) latest -= 1;
  const shown = hover ?? latest;
  // Every period is named while the names fit side by side; otherwise every nth, from the first.
  const widest = Math.max(0, ...chart.categories.map((c) => c.length)) * 5.6 + 8;
  const every = Math.max(1, Math.ceil(widest / Math.max(1, step)));
  // Thin marks: a bar is at most 14px wide, or 24px where there are only a few periods to fill the plot.
  const barW = Math.max(2, Math.min(n <= 4 ? 24 : 14, (step * 0.72 - GAP * (series.length - 1)) / series.length));
  const groupW = barW * series.length + GAP * (series.length - 1);
  const title = heading(chart, labels);
  const described = labels.charts?.description.replace("{title}", title) ?? title;

  return (
    <figure className={CARD} data-testid="copilot-chart" data-chart={chart.id}>
      {title && <figcaption className={CAPTION}>{title}</figcaption>}
      <div className="mt-1 flex flex-wrap items-baseline gap-x-3 gap-y-0.5 text-[11.5px]" data-testid="copilot-chart-readout">
        <span className="tabular font-medium text-foreground">{chart.categories[shown] ?? ""}</span>
        {series.map((s, j) => {
          const v = s.values[shown];
          return (
            <span key={s.key} className="inline-flex items-center gap-1.5 text-muted-foreground">
              <span className={"h-2 w-2 rounded-sm " + (SERIES[j]?.swatch ?? "")} aria-hidden />
              {labels.columns[s.key] ?? s.key}
              <span className="tabular text-foreground">{v == null ? "—" : amount(v, chart.decimals, chart.unit)}</span>
            </span>
          );
        })}
      </div>
      <div ref={ref} className="mt-1" style={{ height: H }}>
        {width > 0 && (
          <svg width={width} height={H} viewBox={`0 0 ${width} ${H}`} role="img" aria-label={described} className="block" onPointerLeave={() => setHover(null)}>
            {ticks.map((v) => (
              <g key={v}>
                <line x1={PAD.left} x2={width - PAD.right} y1={y(v)} y2={y(v)} className={v === 0 && lo < 0 ? "stroke-muted-foreground/50" : "stroke-border"} strokeWidth={1} />
                <text x={PAD.left - 6} y={y(v) + 3} textAnchor="end" className="tabular fill-muted-foreground text-[10px]">
                  {Number(v.toFixed(2)).toLocaleString("en-IN").replace("-", "−")}
                </text>
              </g>
            ))}
            {chart.categories.map((c, i) => (
              <g key={i} data-testid="copilot-chart-band" onPointerEnter={() => setHover(i)}>
                <rect x={PAD.left + i * step} y={PAD.top} width={step} height={plotH} className={hover === i ? "fill-surface-muted" : "fill-transparent"} />
                {chart.kind === "columns" &&
                  series.map((s, j) => {
                    const v = s.values[i];
                    if (v == null || v === 0) return null;
                    const x = PAD.left + i * step + (step - groupW) / 2 + j * (barW + GAP);
                    return <path key={s.key} d={bar(x, y(Math.max(0, v)), barW, Math.abs(y(v) - y(0)), v < 0)} className={SERIES[j]?.fill} />;
                  })}
                {(i % every === 0 || n <= 2) && (
                  <text x={centre(i)} y={H - 5} textAnchor="middle" className="tabular fill-muted-foreground text-[10px]">
                    {c}
                  </text>
                )}
              </g>
            ))}
            {chart.kind === "line" &&
              series.map((s, j) => {
                const points = s.values.map((v, i) => (v == null ? null : ([centre(i), y(v)] as const)));
                // A period with no figure breaks the line: the two sides are not joined across it.
                const d = points.map((p, i) => (p ? `${points[i - 1] ? "L" : "M"}${p[0]},${p[1]}` : "")).join("");
                return (
                  <g key={s.key} className="pointer-events-none">
                    <path d={d} fill="none" strokeWidth={2} strokeLinejoin="round" strokeLinecap="round" className={SERIES[j]?.stroke} />
                    {points.map((p, i) => p && <circle key={i} cx={p[0]} cy={p[1]} r={hover === i ? 4.5 : 3.5} strokeWidth={2} className={(SERIES[j]?.fill ?? "") + " stroke-surface"} />)}
                  </g>
                );
              })}
          </svg>
        )}
      </div>
    </figure>
  );
}

/** One bar per line from a shared zero: a rise to the right, a fall to the left, each with its percentage in ink. */
function ChangeBars({ chart, labels }: { chart: ChangeChart; labels: ChatLabels }) {
  // The scale ends at the largest move, or at CAP per cent when one is larger: a bar beyond it runs to the edge with a
  // break near its end, so one swing (a profit turned to a loss) does not flatten every other bar. Its figure is in ink.
  const most = Math.min(Math.max(...chart.items.map((i) => Math.abs(i.value)), 0), CAP);
  const falls = chart.items.some((i) => i.value < 0);
  const zero = falls ? "50%" : "0%";
  const title = heading(chart, labels);
  return (
    <figure className={CARD} data-testid="copilot-chart" data-chart={chart.id}>
      {title && <figcaption className={CAPTION}>{title}</figcaption>}
      <ul className="mt-1.5 flex flex-col gap-2">
        {chart.items.map((item, i) => {
          const size = Math.abs(item.value);
          const share = most > 0 ? (Math.min(size, most) / most) * (falls ? 50 : 100) : 0;
          const fell = item.value < 0;
          return (
            <li key={i} title={item.detail} data-testid="copilot-chart-item" className="grid grid-cols-[minmax(0,1fr)_auto] items-baseline gap-x-2 gap-y-1 text-[12px] leading-snug">
              <span className="min-w-0 break-words text-foreground/80">{item.label}</span>
              <span className="tabular text-right text-foreground">{item.text}</span>
              <span className="relative col-span-2 block h-2" aria-hidden>
                <span className="absolute -inset-y-0.5 w-px bg-muted-foreground/40" style={{ left: zero }} />
                {share > 0 && (
                  <span
                    className={"absolute inset-y-0 min-w-[2px] " + (fell ? "rounded-l bg-series-2" : "rounded-r bg-series-1")}
                    style={fell ? { right: "50%", width: `${share}%` } : { left: zero, width: `${share}%` }}
                  >
                    {size > most && <span className="absolute inset-y-0 w-0.5 bg-surface" style={fell ? { left: 6 } : { right: 6 }} />}
                  </span>
                )}
              </span>
            </li>
          );
        })}
      </ul>
    </figure>
  );
}

export function Charts({ charts, labels }: { charts: ChartSpec[]; labels: ChatLabels }) {
  if (charts.length === 0) return null;
  return (
    <div className="mt-2.5 flex flex-col gap-2" data-testid="copilot-charts">
      {charts.map((chart, i) =>
        chart.kind === "change" ? <ChangeBars key={i} chart={chart} labels={labels} /> : <SeriesPlot key={i} chart={chart} labels={labels} />,
      )}
    </div>
  );
}
