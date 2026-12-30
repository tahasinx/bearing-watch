import { ArrowLeft, Pencil, Upload, Wrench } from 'lucide-react';
import { useState } from 'react';
import { Link, useParams } from 'react-router';
import { call, useApi, type Defect, type Detail, type Spectra } from '../api';
import { Forecast, Spectrum, Trend, Wave } from '../charts';
import { Ring } from '../Ring';
import { Dialog, Field, Loaded, NumberInput, submit, useAction, useEngineer, useWords } from '../ui';
import { MachineForm, Verdict } from './Machines';

const local = (d: Date) => new Date(d.getTime() - d.getTimezoneOffset() * 60_000).toISOString();

function UploadForm({ d, onClose }: { d: Detail; onClose: () => void }) {
  const w = useWords();
  const [file, setFile] = useState<File | null>(null);
  const [form, setForm] = useState({ rate: null as number | null, rpm: d.row.rpm as number | null, temperature: null as number | null, at: local(new Date()).slice(0, 16) });
  const { busy, run, note } = useAction();
  return <Dialog title={w.t('upload.title')} onClose={onClose}><p className="soft">{w.t('upload.text')}</p><form onSubmit={submit(() => run(async () => { await call('POST', `/machines/${d.row.id}/readings`, { ...form, at: new Date(form.at).toISOString(), text: await file!.text() }); onClose(); }))}>
    <Field label={w.t('upload.file')}><input type="file" required accept=".csv,.txt,text/csv,text/plain" onChange={(e) => setFile(e.target.files?.[0] ?? null)} /></Field>
    <div className="pair"><Field label={w.t('upload.rate')} hint={w.t('upload.rateHint')}><NumberInput value={form.rate} onChange={(rate) => setForm({ ...form, rate })} /></Field><Field label={w.t('machine.rpm')}><NumberInput required value={form.rpm} onChange={(rpm) => setForm({ ...form, rpm })} /></Field></div>
    <div className="pair"><Field label={w.t('upload.temperature')}><NumberInput min={-50} value={form.temperature} onChange={(temperature) => setForm({ ...form, temperature })} /></Field><Field label={w.t('upload.at')}><input type="datetime-local" required value={form.at} onChange={(e) => setForm({ ...form, at: e.target.value })} /></Field></div>
    <div className="actions"><button className="btn main" disabled={busy}>{w.t('upload.send')}</button><button type="button" className="btn" onClick={onClose}>{w.t('common.cancel')}</button></div>{note}</form></Dialog>;
}

function ServiceForm({ d, onClose }: { d: Detail; onClose: () => void }) {
  const w = useWords();
  const [form, setForm] = useState({ on: local(new Date()).slice(0, 10), found: '', note: '', failed: false });
  const { busy, run, note } = useAction();
  return <Dialog title={w.t('service.new')} onClose={onClose}><p className="soft">{w.t('service.text')}</p><form onSubmit={submit(() => run(async () => { await call('POST', `/machines/${d.row.id}/services`, form); onClose(); }))}>
    <fieldset><legend>{w.t('service.found')}</legend>{(['outer', 'inner', 'ball', 'none', 'unknown'] as const).map((f) => <label key={f} className="tick"><input type="radio" name="found" required checked={form.found === f} onChange={() => setForm({ ...form, found: f })} />{w.t(`found.${f}`)}</label>)}</fieldset>
    <Field label={w.t('service.on')}><input type="date" required value={form.on} onChange={(e) => setForm({ ...form, on: e.target.value })} /></Field>
    <label className="tick"><input type="checkbox" checked={form.failed} onChange={(e) => setForm({ ...form, failed: e.target.checked })} />{w.t('service.failed')}</label>
    <Field label={w.t('service.note')}><textarea rows={2} maxLength={1000} value={form.note} onChange={(e) => setForm({ ...form, note: e.target.value })} /></Field>
    <div className="actions"><button className="btn main" disabled={busy}>{w.t('service.save')}</button><button type="button" className="btn" onClick={onClose}>{w.t('common.cancel')}</button></div>{note}</form></Dialog>;
}

function Look({ d }: { d: Detail }) {
  const w = useWords();
  const kept = d.points.filter((p) => p.signal);
  const [chosen, setChosen] = useState<number | null>(null);
  const id = chosen ?? kept[kept.length - 1]?.id;
  const page = useApi<Spectra>(id ? `/machines/${d.row.id}/readings/${id}` : null);
  if (!id) return null;
  return <section className="card"><div className="card-top"><h2>{w.t('look.title')}</h2><select aria-label={w.t('look.which')} value={id} onChange={(e) => setChosen(Number(e.target.value))}>{[...kept].reverse().map((p) => <option key={p.id} value={p.id}>{w.moment(p.at)}</option>)}</select></div>
    <Loaded from={page}>{(s) => {
      const marks = (['outer', 'inner', 'ball'] as Defect[]).flatMap((k) => [1, 2, 3].map((n) => ({ at: s.frequencies[k] * n, name: (d.row.defect ? k === d.row.defect : n === 1) ? `${n > 1 ? `${w.n(n)}× ` : ''}${w.t(`short.${k}`)}` : '', tone: k === d.row.defect ? 'hurt' : '' }))).filter((m) => m.name);
      return <div className="looks"><div><h3>{w.t('look.envelope')}</h3><p className="soft">{w.t(d.row.defect ? 'look.envelopeHit' : 'look.envelopeText', { part: d.row.defect ? w.t(`defect.${d.row.defect}`) : '' })}</p><Spectrum data={s.envelope} marks={marks} label={w.t('look.envelope')} unit="m/s²" /></div>
        <div><h3>{w.t('look.wave')}</h3><p className="soft">{w.t('look.waveText')}</p><Wave data={s.wave} label={w.t('look.wave')} /></div>
        <div><h3>{w.t('look.spectrum')}</h3><p className="soft">{w.t('look.spectrumText')}</p><Spectrum data={s.spectrum} marks={[]} label={w.t('look.spectrum')} unit="m/s²" /></div></div>;
    }}</Loaded></section>;
}

export function MachinePage() {
  const w = useWords();
  const engineer = useEngineer();
  const { id } = useParams();
  const page = useApi<Detail>(`/machines/${id}`);
  const [open, setOpen] = useState<'edit' | 'upload' | 'service' | null>(null);
  const close = () => setOpen(null);
  return <><Link className="back" to="/machines"><ArrowLeft />{w.t('nav.machines')}</Link><Loaded from={page}>{(d) => {
    const m = d.row;
    return <><header className="machine-head"><Ring balls={m.balls} state={m.state} defect={m.defect} middle={m.middle} size={190} />
        <div><h1>{m.name}</h1><p className="soft">{m.code}{m.place && `, ${m.place}`}. {w.t('machine.runs', { bearing: m.bearing, rpm: Math.round(m.rpm) })}</p><Verdict m={m} />{m.low !== null ? <p className="says">{w.left(m.low, m.high!)}</p> : <p className="soft">{w.t('machine.learning', { n: d.points.length, all: 11 })}</p>}
          <p className="soft">{w.t(`advice.${m.state}`)}</p>
          {engineer && <div className="actions"><button className="btn main" onClick={() => setOpen('service')}><Wrench />{w.t('service.new')}</button><button className="btn" onClick={() => setOpen('upload')}><Upload />{w.t('upload.title')}</button><button className="btn" onClick={() => setOpen('edit')}><Pencil />{w.t('common.edit')}</button></div>}</div></header>
      {d.reasons.length > 0 && <section className="reasons">{d.reasons.map((r) => <div key={r.what}><span>{w.t(`why.${r.what}`)}</span><b>{r.times === null ? w.t('why.degrees', { n: (r.now - r.before > 0 ? '+' : '') + w.n(r.now - r.before) }) : w.t('why.times', { n: w.n(r.times) })}</b><small>{w.t('why.from', { a: w.n(r.before), b: w.n(r.now) })}</small></div>)}</section>}
      {d.points.length > 1 && <div className="charts"><section className="card"><h2>{w.t('chart.forecast')}</h2><Forecast points={d.points} /></section>
        <section className="card"><h2>{w.t('chart.impacts')}</h2><Trend points={d.points} value={(p) => p.impacts} label={w.t('chart.impacts')} unit="m/s²" /></section>
        <section className="card"><h2>{w.t('chart.velocity')}</h2><Trend points={d.points} value={(p) => p.velocity} limits={[[d.watchMmS, w.t('state.watch'), 'watch'], [d.actMmS, w.t('state.act'), 'act']]} label={w.t('chart.velocity')} unit="mm/s" /></section>
        <section className="card"><h2>{w.t('chart.temperature')}</h2><Trend points={d.points} value={(p) => p.temperature} label={w.t('chart.temperature')} unit="°C" /></section></div>}
      {d.points.length === 0 && <p className="card empty">{w.t('machine.empty')}</p>}
      <Look d={d} />
      <section className="card"><h2>{w.t('service.past')}</h2>{d.services.length === 0 ? <p className="soft">{w.t('service.none')}</p> : <ul className="rows">{d.services.map((s) => <li key={s.id}><div><b>{w.t(`found.${s.found}`)}</b>{s.note && <span>{s.note}</span>}<small>{w.fullDay(s.on)}, {s.by}</small></div><span className={s.said === s.found ? 'good-ink' : 'soft'}>{s.said ? (s.said === s.found ? w.t('service.right') : w.t('service.said', { part: w.t(`defect.${s.said}`) })) : w.t('service.silent')}</span></li>)}</ul>}</section>
      {open === 'edit' && <MachineForm detail={d} onClose={close} />}{open === 'upload' && <UploadForm d={d} onClose={close} />}{open === 'service' && <ServiceForm d={d} onClose={close} />}</>;
  }}</Loaded></>;
}
