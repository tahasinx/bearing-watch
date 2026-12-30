import type { Defect, State } from './api';
import { useWords } from './ui';

/** The bearing itself: as many balls as it has, the damaged part marked, and the days it has left around it. */
export function Ring({ balls, state, defect, middle, size = 72, label }: { balls: number; state: State; defect: Defect | null; middle: number | null; size?: number; label?: string }) {
  const w = useWords();
  const n = Math.min(balls, 17);
  const radius = Math.min(6.2, (Math.PI * 25) / n - 0.6);
  const share = middle === null ? 0 : Math.min(1, middle / 60);
  const round = 2 * Math.PI * 45;
  const at = (i: number) => { const a = (i / n) * 2 * Math.PI - Math.PI / 2; return [50 + 25 * Math.cos(a), 50 + 25 * Math.sin(a)] as const; };
  return <svg className={`ring ${state}`} viewBox="0 0 100 100" width={size} height={size} role="img" aria-label={label ?? `${w.t(`state.${state}`)}${defect ? `, ${w.t(`defect.${defect}`)}` : ''}`}>
    <circle cx="50" cy="50" r="45" className="left-track" />
    {share > 0 && <circle cx="50" cy="50" r="45" className="left" strokeDasharray={`${share * round} ${round}`} transform="rotate(-90 50 50)" />}
    <circle cx="50" cy="50" r="34.5" className={`race ${defect === 'outer' ? 'hurt' : ''}`} />
    <circle cx="50" cy="50" r="15.5" className={`race ${defect === 'inner' ? 'hurt' : ''}`} />
    {Array.from({ length: n }, (_, i) => { const [x, y] = at(i); return <circle key={i} cx={x} cy={y} r={radius} className={`ball ${defect === 'ball' && i === 1 ? 'hurt' : ''}`} />; })}
    {defect === 'outer' && <path d="M66 19l3.5 6 5-4" className="crack" />}{defect === 'inner' && <path d="M58 37l1 6-6-1" className="crack" />}
  </svg>;
}
