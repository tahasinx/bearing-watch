import { readdirSync, readFileSync } from 'node:fs';
import { expect, test } from 'vitest';
import { ticks } from './charts';
import { messages } from './messages';

const holes = (s: string) => [...s.matchAll(/\{(\w+)\}/g)].map((m) => m[1]).sort();
const read = (dir: string, end: RegExp) => readdirSync(dir, { recursive: true, encoding: 'utf8' }).filter((f) => end.test(f)).map((f) => readFileSync(`${dir}/${f}`, 'utf8')).join('\n');

test('both languages fill in the same values, and Bangla is written in Bangla', () => {
  for (const [key, [en, bn]] of Object.entries(messages)) { expect(holes(bn), key).toEqual(holes(en)); if (key !== 'common.language') expect(bn, key).toMatch(/[\u0980-\u09ff]/); }
});

test('every rule the server can break has a sentence', () => {
  const source = read('../bearing_watch', /\.py$/);
  const codes = [...source.matchAll(/RuleError\(\s*"([\w.]+)"/g)].map((m) => m[1]!).concat([...source.matchAll(/missing\("(\w+)"\)/g)].map((m) => `notFound.${m[1]}`), [...source.matchAll(/ValueError\("(signal|rate)"\)/g)].map((m) => `reading.${m[1]}`), [...source.matchAll(/text\([^"\n]*"(\w+\.\w+)"\)/g)].map((m) => m[1]!));
  expect(codes.length).toBeGreaterThan(40);
  for (const code of codes) expect(messages, code).toHaveProperty([`error.${code}`]);
});

test('no sentence is left over', () => {
  const pages = read('src', /\.tsx?$/).replace(/export const messages[\s\S]*?as const satisfies/, '');
  expect(Object.keys(messages).filter((key) => !/^(error|role|state|defect|short|found|advice|why|alert|land)\./.test(key) && !pages.includes(`'${key}'`))).toEqual([]);
});

test('axis steps are round and reach the top', () => {
  expect(ticks(60)).toEqual([0, 20, 40, 60]);
  expect(ticks(7.4)).toEqual([0, 2, 4, 6, 8]);
  for (const max of [0.03, 0.9, 3.3, 47, 812]) expect(ticks(max).at(-1)!).toBeGreaterThanOrEqual(max - 1e-9);
});
