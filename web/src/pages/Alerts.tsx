import { Check } from 'lucide-react';
import { Link } from 'react-router';
import { call, useApi, type Alert } from '../api';
import { Head, Loaded, useAction, useEngineer, useWords } from '../ui';

export function Alerts() {
  const w = useWords();
  const engineer = useEngineer();
  const list = useApi<Alert[]>('/alerts');
  const { busy, run, note } = useAction();
  const row = (a: Alert) => <li key={a.id} className={a.endedAt ? 'ended' : a.state}><div><Link to={`/machines/${a.machineId}`}><b>{a.name}</b></Link><span>{w.t(`alert.${a.state === 'act' ? 'act' : 'watch'}`)}{a.defect && `, ${w.t(`defect.${a.defect}`)}`}{a.low !== null && `. ${w.left(a.low, a.high!)}`}</span><small>{a.code}, {w.moment(a.at)}{a.endedAt && `. ${w.t('alert.ended', { time: w.moment(a.endedAt) })}`}</small></div>
    {a.seenBy ? <small>{w.t('alert.seenBy', { name: a.seenBy })}</small> : engineer && !a.endedAt && <button className="btn" disabled={busy} onClick={() => run(async () => { await call('POST', `/alerts/${a.id}/seen`); })}><Check />{w.t('alert.see')}</button>}</li>;
  return <><Head title={w.t('nav.alerts')} lead={w.t('alert.lead')} />{note}<Loaded from={list}>{(all) => {
    const [now, past] = [all.filter((a) => !a.endedAt), all.filter((a) => a.endedAt)];
    return <>{now.length === 0 ? <p className="card empty">{w.t('alert.none')}</p> : <ul className="card alerts">{now.map(row)}</ul>}{past.length > 0 && <><h2>{w.t('alert.past')}</h2><ul className="card alerts">{past.map(row)}</ul></>}</>;
  }}</Loaded></>;
}
