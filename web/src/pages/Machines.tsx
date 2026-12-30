import { Plus } from 'lucide-react';
import { useState } from 'react';
import { Link, useNavigate } from 'react-router';
import { call, useApi, type Catalogue, type Detail, type Machine } from '../api';
import { Spark } from '../charts';
import { Ring } from '../Ring';
import { Dialog, Field, Head, Loaded, NumberInput, submit, useAction, useEngineer, useWords } from '../ui';

export function MachineForm({ detail, onClose }: { detail?: Detail; onClose: () => void }) {
  const w = useWords();
  const go = useNavigate();
  const catalogue = useApi<Catalogue>('/bearings');
  const m = detail?.row;
  const [form, setForm] = useState({ code: m?.code ?? '', name: m?.name ?? '', place: m?.place ?? '', bearing: m?.bearing ?? '', balls: m?.balls ?? null, ballMm: detail?.ballMm ?? null, pitchMm: detail?.pitchMm ?? null, angleDeg: detail?.angleDeg ?? (0 as number | null), rpm: m?.rpm ?? null, watchMmS: detail?.watchMmS ?? (4.5 as number | null), actMmS: detail?.actMmS ?? (7.1 as number | null) });
  const { busy, run, note } = useAction();
  const fixed = !!detail && detail.points.length > 0;
  const choose = (name: string) => { const b = catalogue.data?.find((x) => x.name === name); setForm({ ...form, bearing: name, ...(b && !fixed && { balls: b.balls, ballMm: b.ballMm, pitchMm: b.pitchMm, angleDeg: b.angleDeg }) }); };
  const number = (key: 'balls' | 'ballMm' | 'pitchMm' | 'angleDeg' | 'rpm' | 'watchMmS' | 'actMmS', label: Parameters<typeof w.t>[0], lock = false) => <Field label={w.t(label)}><NumberInput required disabled={lock} value={form[key]} onChange={(v) => setForm({ ...form, [key]: v })} /></Field>;
  const save = () => run(async () => { const id = await call<number>(m ? 'PUT' : 'POST', m ? `/machines/${m.id}` : '/machines', form); onClose(); if (!m) void go(`/machines/${id}`); });
  return <Dialog title={w.t(m ? 'machine.edit' : 'machine.new')} onClose={onClose} wide><form onSubmit={submit(save)}>
    <div className="pair"><Field label={w.t('machine.code')} hint={w.t('machine.codeHint')}><input autoFocus={!m} disabled={!!m} required maxLength={40} className="upper" value={form.code} onChange={(e) => setForm({ ...form, code: e.target.value })} /></Field><Field label={w.t('machine.name')}><input required maxLength={100} value={form.name} onChange={(e) => setForm({ ...form, name: e.target.value })} /></Field><Field label={w.t('machine.place')}><input maxLength={100} value={form.place} onChange={(e) => setForm({ ...form, place: e.target.value })} /></Field></div>
    <Field label={w.t('machine.bearing')} hint={w.t(fixed ? 'machine.bearingFixed' : 'machine.bearingHint')}><input required maxLength={40} list="bearings" value={form.bearing} onChange={(e) => choose(e.target.value)} /></Field><datalist id="bearings">{catalogue.data?.map((b) => <option key={b.name}>{b.name}</option>)}</datalist>
    <div className="pair">{number('balls', 'machine.balls', fixed)}{number('ballMm', 'machine.ballMm', fixed)}{number('pitchMm', 'machine.pitchMm', fixed)}{number('angleDeg', 'machine.angle', fixed)}</div>
    <div className="pair">{number('rpm', 'machine.rpm')}{number('watchMmS', 'machine.watch')}{number('actMmS', 'machine.act')}</div><p className="soft">{w.t('machine.limitsHint')}</p>
    <div className="actions"><button className="btn main" disabled={busy}>{w.t('common.save')}</button><button type="button" className="btn" onClick={onClose}>{w.t('common.cancel')}</button></div>{note}
  </form></Dialog>;
}

export function Verdict({ m }: { m: Machine }) {
  const w = useWords();
  return <span className="verdict"><b className={m.state}>{w.t(`state.${m.state}`)}</b>{m.defect && <span>{w.t(`defect.${m.defect}`)}</span>}</span>;
}

export function Machines() {
  const w = useWords();
  const engineer = useEngineer();
  const list = useApi<Machine[]>('/machines');
  const [adding, setAdding] = useState(false);
  return <Loaded from={list}>{(all) => {
    const urgent = all.filter((m) => m.state === 'act');
    const rest = all.filter((m) => m.state !== 'act');
    return <><Head title={urgent.length ? w.t('fleet.urgent', { n: urgent.length, all: all.length }) : w.t('fleet.calm', { all: all.length })} lead={w.t('fleet.lead')}>{engineer && <button className="btn main" onClick={() => setAdding(true)}><Plus />{w.t('machine.new')}</button>}</Head>
      {all.length === 0 && <p className="card empty">{w.t('fleet.none')}</p>}
      {urgent.length > 0 && <ul className="urgent">{urgent.map((m) => <li key={m.id}><Link to={`/machines/${m.id}`} className="card"><Ring balls={m.balls} state={m.state} defect={m.defect} middle={m.middle} size={168} /><div><small>{m.code}{m.place && `, ${m.place}`}</small><h2>{m.name}</h2>{m.low !== null && <strong>{w.left(m.low, m.high!)}</strong>}<Verdict m={m} /><Spark values={m.trend} state={m.state} /></div></Link></li>)}</ul>}
      <ul className="fleet card">{rest.map((m) => <li key={m.id}><Link to={`/machines/${m.id}`}><Ring balls={m.balls} state={m.state} defect={m.defect} middle={m.middle} size={56} /><span className="two"><b>{m.name}</b><small>{m.code}{m.place && `, ${m.place}`}</small></span><Verdict m={m} /><span className="days">{m.low !== null ? w.left(m.low, m.high!) : ''}</span><Spark values={m.trend} state={m.state} /><span className="num">{m.velocity !== null && `${w.n(m.velocity)} mm/s`}</span></Link></li>)}</ul>
      {adding && <MachineForm onClose={() => setAdding(false)} />}</>;
  }}</Loaded>;
}
