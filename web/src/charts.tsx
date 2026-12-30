import { useId, useRef, useState, type PointerEvent, type ReactNode } from 'react';
import type { Point } from './api';
import { useWords } from './ui';

const [W, H, L, B] = [720, 230, 46, 26];
/** Round steps for the axis, so its labels stay easy to read. */
export function ticks(max: number): number[] {
  const unit = 10 ** Math.floor(Math.log10(max || 1));
  const step = [0.1, 0.2, 0.25, 0.5, 1, 2, 2.5, 5].map((m) => m * unit).find((s) => max / s <= 4) ?? unit * 5;
  return Array.from({ length: Math.ceil(max / step - 1e-9) + 1 }, (_, i) => i * step);
}

/** The part all charts share: axes, a line that follows the pointer or the arrow keys, and what stands there. */
function Frame({ x, top, axis, children, tip, label, unit }: { x: number[]; top: number; axis: [number, string][]; children: (px: (i: number) => number, py: (v: number) => number) => ReactNode; tip: (i: number) => ReactNode; label: string; unit?: string }) {
  const w = useWords();
  const [at, setAt] = useState<number | null>(null);
  const box = useRef<SVGSVGElement>(null);
  const [x0, x1] = [x[0]!, x[x.length - 1]!];
  const place = (v: number) => L + ((v - x0) / (x1 - x0 || 1)) * (W - L - 8);
  const steps = ticks(top);
  const high = steps[steps.length - 1]!;
  const py = (v: number) => H - B - (Math.max(0, v) / high) * (H - B - 10);
  const point = (e: PointerEvent) => {
    const r = box.current!.getBoundingClientRect();
    const v = x0 + (((e.clientX - r.left) / r.width) * W - L) / (W - L - 8) * (x1 - x0);
    setAt(x.reduce((best, value, i) => (Math.abs(value - v) < Math.abs(x[best]! - v) ? i : best), 0));
  };
  return <div className="plot">
    {unit && <small className="unit">{unit}</small>}
    <svg ref={box} viewBox={`0 0 ${W} ${H}`} role="img" aria-label={label} tabIndex={0} onPointerMove={point} onPointerLeave={() => setAt(null)} onBlur={() => setAt(null)}
      onKeyDown={(e) => { const go = { ArrowLeft: -1, ArrowRight: 1 }[e.key]; if (go) { e.preventDefault(); setAt((n) => Math.min(x.length - 1, Math.max(0, (n ?? (go > 0 ? -1 : x.length)) + go))); } }}>
      {steps.map((s) => <g key={s}><path d={`M${L} ${py(s)}H${W - 8}`} className="grid" /><text x={L - 8} y={py(s) + 4} textAnchor="end">{w.n(s)}</text></g>)}
      {axis.map(([v, name]) => <text key={v} x={place(v)} y={H - 6} textAnchor={place(v) > W - 40 ? 'end' : place(v) < L + 20 ? 'start' : 'middle'}>{name}</text>)}
      {children((i) => place(x[i]!), py)}
      {at !== null && <path d={`M${place(x[at]!)} 10V${H - B}`} className="cursor" />}
    </svg>
    {at !== null && <div className="tip" style={{ left: `${(place(x[at]!) / W) * 100}%`, translate: place(x[at]!) > W / 2 ? 'calc(-100% - 10px) 0' : '10px 0' }}>{tip(at)}</div>}
  </div>;
}
const line = (points: (readonly [number, number])[]) => (points.length ? `M${points.map((p) => `${p[0].toFixed(1)} ${p[1].toFixed(1)}`).join('L')}` : '');

function days(points: Point[], w: ReturnType<typeof useWords>): [number, string][] {
  const every = Math.max(1, Math.floor(points.length / 5));
  return points.filter((_, i) => i % every === 0).map((p) => [Date.parse(p.at), w.day(p.at)]);
}

/** One figure over time, with the limits it is judged by. */
export function Trend({ points, value, limits = [], label, unit }: { points: Point[]; value: (p: Point) => number | null; limits?: [number, string, string][]; label: string; unit: string }) {
  const w = useWords();
  const shown = points.filter((p) => value(p) !== null);
  if (shown.length < 2) return <p className="soft">{w.t('chart.few')}</p>;
  const values = shown.map((p) => value(p)!);
  const most = Math.max(...values);
  const near = limits.filter(([v]) => v <= most * 1.8);
  return <Frame x={shown.map((p) => Date.parse(p.at))} top={Math.max(most, ...near.map(([v]) => v)) * 1.05} axis={days(shown, w)} label={label} unit={unit} tip={(i) => <><b>{w.exact(Math.round(values[i]! * 100) / 100)} {unit}</b><small>{w.moment(shown[i]!.at)}</small></>}>{(px, py) => <>
    {near.map(([v, name, tone]) => <g key={name} className={`limit ${tone}`}><path d={`M${L} ${py(v)}H${W - 8}`} /><text x={W - 10} y={py(v) - 5} textAnchor="end">{name}</text></g>)}
    <path d={line(values.map((v, i) => [px(i), py(v)]))} className="series" /></>}</Frame>;
}

/** What the forecast said on each day: the range, and the middle of it. */
export function Forecast({ points }: { points: Point[] }) {
  const w = useWords();
  const shown = points.filter((p) => p.middle !== null);
  if (shown.length < 2) return <p className="soft">{w.t('chart.few')}</p>;
  return <Frame x={shown.map((p) => Date.parse(p.at))} top={60} axis={days(shown, w)} label={w.t('chart.forecast')} unit={w.t('unit.daysLeft')} tip={(i) => { const p = shown[i]!; return <><b>{w.left(p.low!, p.high!)}</b><small>{w.moment(p.at)}</small></>; }}>{(px, py) => <>
    <path d={`${line(shown.map((p, i) => [px(i), py(p.high!)]))}L${[...shown.keys()].reverse().map((i) => `${px(i).toFixed(1)} ${py(shown[i]!.low!).toFixed(1)}`).join('L')}Z`} className="range" />
    <path d={line(shown.map((p, i) => [px(i), py(p.middle!)]))} className="series" /></>}</Frame>;
}

/** A spectrum with a mark where each kind of damage would knock. */
export function Spectrum({ data, marks, label, unit }: { data: [number, number][]; marks: { at: number; name: string; tone?: string }[]; label: string; unit: string }) {
  const w = useWords();
  const clip = useId();
  const top = Math.max(...data.map((d) => d[1]));
  const last = data[data.length - 1]![0];
  const axis = ticks(last).filter((t) => t <= last).map((t) => [t, `${w.n(t)}`] as [number, string]);
  return <Frame x={data.map((d) => d[0])} top={top * 1.12} axis={axis} label={label} unit={unit} tip={(i) => <><b>{w.n(data[i]![0])} Hz</b><small>{w.exact(Math.round(data[i]![1] * 1000) / 1000)} {unit}</small></>}>{(px, py) => {
    const place = (f: number) => px(0) + ((f - data[0]![0]) / (last - data[0]![0])) * (px(data.length - 1) - px(0));
    return <g clipPath={`url(#${clip})`}><clipPath id={clip}><rect x={L} y={0} width={W - L - 4} height={H - B} /></clipPath>
      {marks.filter((m) => m.at <= last).map((m, i) => <g key={`${m.name}${m.at}`} className={`mark-line ${m.tone ?? ''}`}><path d={`M${place(m.at)} 10V${H - B}`} />{m.name && <text x={place(m.at) + 4} y={m.tone ? 20 : 20 + i * 18}>{m.name}</text>}</g>)}
      <path d={line(data.map((d, i) => [px(i), py(d[1])]))} className="series thin" /></g>;
  }}</Frame>;
}

/** The raw signal, up and down around zero. */
export function Wave({ data, label }: { data: [number, number][]; label: string }) {
  const most = Math.max(...data.map((d) => Math.abs(d[1]))) || 1;
  const last = data[data.length - 1]![0];
  const w = useWords();
  return <div className="plot"><small className="unit">m/s²</small><svg viewBox={`0 0 ${W} 150`} role="img" aria-label={label}><path d={`M${L} 65H${W - 8}`} className="grid" /><text x={L - 8} y={20} textAnchor="end">{w.n(most)}</text><text x={L - 8} y={118} textAnchor="end">{w.n(-most)}</text>
    <path d={line(data.map((d) => [L + (d[0] / last) * (W - L - 8), 65 - (d[1] / most) * 52]))} className="series thin" />{[0, 50, 100, 150, 200].filter((t) => t < last).map((t) => <text key={t} x={L + (t / last) * (W - L - 8)} y={142} textAnchor={t ? 'middle' : 'start'}>{w.n(t)} ms</text>)}</svg></div>;
}

export function Spark({ values, state }: { values: number[]; state: string }) {
  if (values.length < 2) return <span className="spark" />;
  const [low, high] = [Math.min(...values), Math.max(...values)];
  return <svg className={`spark ${state}`} viewBox="0 0 120 32" preserveAspectRatio="none" aria-hidden="true"><path d={line(values.map((v, i) => [(i / (values.length - 1)) * 118 + 1, 29 - ((v - low) / Math.max(high - low, low * 0.6)) * 26]))} /></svg>;
}
