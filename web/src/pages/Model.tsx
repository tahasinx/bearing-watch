import { useApi, type Report } from '../api';
import type { Key } from '../messages';
import { Head, Loaded, useWords } from '../ui';

export function ModelPage() {
  const w = useWords();
  const page = useApi<Report>('/model');
  return <><Head title={w.t('model.title')} lead={w.t('model.lead')} /><Loaded from={page}>{({ report: r, here }) => {
    const most = Math.max(...r.by_days_left.map((b) => Math.max(b.error, b.rule)));
    return <><section className="card"><h2>{w.t('model.here')}</h2><p className="soft">{w.t(here.opened ? 'model.hereText' : 'model.hereNone')}</p>
        {here.opened > 0 && <dl className="score">{([['model.right', here.defect_right, here.opened], ['model.warned', here.warned, here.opened], ['model.nothing', here.for_nothing, here.replaced], ['model.unseen', here.failed_unseen, here.replaced]] as [Key, number, number][]).map(([k, n, all]) => <div key={k}><dt>{w.t(k)}</dt><dd>{w.t('model.of', { n, all })}</dd></div>)}</dl>}</section>
      <section className="card"><h2>{w.t('model.test')}</h2><p className="soft">{w.t('model.testText', { n: r.bearings, train: r.trained_on, keep: r.calibrated_on })}</p>
        <dl className="score"><div><dt>{w.t('model.error')}</dt><dd>{w.t('model.days', { n: r.error })}</dd><small>{w.t('model.errorRule', { rule: r.error_rule, guess: r.error_guess })}</small></div><div><dt>{w.t('model.late')}</dt><dd>{w.t('model.days', { n: r.error_last_two_weeks })}</dd></div><div><dt>{w.t('model.covered')}</dt><dd>{w.percent(r.covered)}</dd><small>{w.t('model.wanted', { n: w.percent(r.wanted) })}</small></div>
          <div><dt>{w.t('model.inTime')}</dt><dd>{w.t('model.of', { n: r.warned_three_days_before, all: r.bearings })}</dd><small>{w.t('model.median', { n: r.median_warning_days })}</small></div><div><dt>{w.t('model.false')}</dt><dd>{w.n(r.false_alarms)}</dd><small>{w.t('model.quiet', { n: r.quiet_days })}</small></div><div><dt>{w.t('model.part')}</dt><dd>{w.t('model.of', { n: r.defect_right, all: r.bearings })}</dd></div></dl></section>
      <section className="card"><h2>{w.t('model.chart')}</h2><p className="soft">{w.t('model.chartText')}</p><ul className="pairs">{r.by_days_left.map((b) => <li key={b.from}><span>{w.t('model.range', { a: b.from, b: b.to })}</span><div><i className="rule" style={{ width: `${(b.rule / most) * 100}%` }} /><b>{w.n(b.rule)}</b></div><div><i style={{ width: `${(b.error / most) * 100}%` }} /><b>{w.n(b.error)}</b></div></li>)}</ul><p className="legend"><i className="key rule" />{w.t('model.rule')}<i className="key" />{w.t('model.this')}</p></section>
      <section className="card"><h2>{w.t('model.careful')}</h2><ul className="plain-list">{(['model.c1', 'model.c2', 'model.c3', 'model.c4'] as const).map((k) => <li key={k}>{w.t(k)}</li>)}</ul></section></>;
  }}</Loaded></>;
}
