// Regression tests for Snapshot history alignment.
// Run: node --test scripts/test_history.mjs
// Covers: real index.json invariants, grouping / nearest-day / tick positioning
// via the page's own helpers (DOM-stubbed), and the CSS geometry contract that
// makes thumb stops deterministic (custom track/thumb sized by --history-thumb,
// ticks inset by half of it). Pixel-perfect UA rendering is verified by preview.
import { test } from 'node:test';
import assert from 'node:assert/strict';
import { readFileSync, existsSync } from 'node:fs';
import vm from 'node:vm';

const html = readFileSync(new URL('../index.html', import.meta.url), 'utf8');
const blocks = [...html.matchAll(/<script>([\s\S]*?)<\/script>/g)].map(m => m[1]);
const code = blocks.sort((a, b) => b.length - a.length)[0];
assert.ok(code?.includes('function buildHistoryMonths'), 'inline script with history helpers not found');

const MONTHS_LINE = code.match(/const MONTHS = \[[^\]]*\];/)[0];
const ESC_LINE = code.match(/const esc = .*;/)[0];
const HELPERS = code.slice(code.indexOf('function buildHistoryMonths'), code.indexOf('function renderHistoryLabel'));

function makeCtx(entries) {
  const els = {};
  const mkEl = () => ({
    style: { setProperty(k, v) { this[k] = v; } }, textContent: '', innerHTML: '', disabled: false, value: '0', min: '', max: '', step: '',
    clientWidth: 1000, _tickEls: [], classList: { toggle() {} },
    querySelectorAll() { return this._tickEls; },
  });
  const viewCalls = [];
  const sandbox = {
    console,
    document: { getElementById: id => (els[id] ??= mkEl()), querySelectorAll: () => [] },
    renderHistoryLabel() {},
    getComputedStyle() { return { getPropertyValue: () => '16px' }; },
    viewHistory(g) { viewCalls.push(g); },
    clearTimeout() {}, setTimeout() { return 0; },
    TEST_ENTRIES: entries,
  };
  sandbox.window = sandbox;
  vm.createContext(sandbox);
  vm.runInContext(`
    ${MONTHS_LINE}
    ${ESC_LINE}
    let historyEntries = TEST_ENTRIES, historyMonths = [], historyMonthIndex = -1, historyLoadTimer = null;
    ${HELPERS}
    globalThis.__api = {
      buildHistoryMonths, currentHistoryMonth, historyGlobalIndex, nearestHistoryLocalIndex,
      layoutHistoryTicks, renderHistoryMonth, syncHistoryUIToGlobal, switchHistoryMonth, updateHistoryFill,
      get months() { return historyMonths; },
      get monthIndex() { return historyMonthIndex; },
      set monthIndex(v) { historyMonthIndex = v; },
    };
  `, sandbox);
  return { api: sandbox.__api, viewCalls, el: id => (els[id] ??= mkEl()) };
}

const FIXTURE = ['2026-11-21', '2026-11-22', '2026-11-23', '2026-11-25', '2026-11-27', '2026-11-30',
  '2026-12-03', '2026-12-04', '2026-12-05', '2026-12-08', '2026-12-09', '2026-12-10', '2026-12-11']
  .map(date => ({ date, changes: ['x'] }));

test('inline script parses', () => {
  new vm.Script(code);
});

test('data invariant: index.json sorted, unique, valid dates, files exist, <=31/month', () => {
  const idx = JSON.parse(readFileSync(new URL('../data/history/index.json', import.meta.url), 'utf8'));
  const dates = idx.entries.map(e => e.date);
  assert.ok(dates.length > 0, 'no entries');
  for (const d of dates) assert.match(d, /^\d{4}-\d{2}-\d{2}$/, `bad date ${d}`);
  assert.ok(dates.every((d, i) => i === 0 || dates[i - 1] < d), 'entries must be strictly increasing (unique + sorted)');
  const byMonth = {};
  for (const d of dates) byMonth[d.slice(0, 7)] = (byMonth[d.slice(0, 7)] || 0) + 1;
  for (const [m, n] of Object.entries(byMonth)) assert.ok(n <= 31, `${m} has ${n} entries`);
  for (const d of dates) assert.ok(existsSync(new URL(`../data/history/${d}.json`, import.meta.url)), `missing data/history/${d}.json`);
});

test('grouping: months in order, correct stop counts and labels', () => {
  const { api } = makeCtx(FIXTURE);
  api.buildHistoryMonths();
  assert.equal(api.months.length, 2);
  assert.equal(api.months[0].entries.length, 6);
  assert.equal(api.months[1].entries.length, 7);
  assert.equal(api.months[0].label, 'NOV 2026');
  assert.equal(api.months[1].label, 'DEC 2026');
});

test('nearest-day landing, ties go to the earlier snapshot', () => {
  const { api } = makeCtx(FIXTURE);
  api.buildHistoryMonths();
  assert.equal(api.nearestHistoryLocalIndex(api.months[1], 27), 6); // DEC 27 -> DEC 11
  assert.equal(api.nearestHistoryLocalIndex(api.months[0], 11), 0); // NOV 11 -> NOV 21
  assert.equal(api.nearestHistoryLocalIndex(api.months[0], 26), 3); // tie 25/27 -> 25
});

test('tick alignment: left% = i/(n-1), DAY 1 badge does not shift its number', () => {
  const { api, el } = makeCtx(FIXTURE);
  api.buildHistoryMonths();
  api.renderHistoryMonth(0, 2);
  const html2 = el('historyTicks').innerHTML;
  assert.ok(html2.includes('left:0%'), 'first tick at 0%');
  assert.ok(html2.includes('left:40%'), 'third tick (23) at 40%');
  assert.ok(html2.includes('left:100%'), 'last tick at 100%');
  assert.ok(html2.includes('<span class="tick-day">21<em class="history-first">DAY 1</em></span>'), 'badge inside tick-day');
  assert.equal(el('historySlider').max, '5');
  assert.equal(el('historySlider').value, '2');
  assert.equal(el('historyPrevMonth').disabled, true);
  assert.equal(el('historyNextMonth').disabled, false);
});

test('layout: wide = one row, narrow = staggered two rows at same x', () => {
  const { api, el } = makeCtx(FIXTURE);
  api.buildHistoryMonths();
  api.renderHistoryMonth(0, 0);
  const ticks = el('historyTicks');
  ticks._tickEls = Array.from({ length: 6 }, () => ({ style: {}, offsetHeight: 14 }));
  ticks.clientWidth = 1000;
  api.layoutHistoryTicks();
  assert.equal(ticks.style.height, '14px');
  assert.ok(ticks._tickEls.every(t => t.style.top === '0px'));
  ticks.clientWidth = 80;
  api.layoutHistoryTicks();
  assert.equal(ticks.style.height, '28px');
  assert.equal(ticks._tickEls.map(t => t.style.top).join(','), '0px,14px,0px,14px,0px,14px');
});

test('month switch lands on nearest day and loads the right global entry', () => {
  const { api, el, viewCalls } = makeCtx(FIXTURE);
  api.buildHistoryMonths();
  api.monthIndex = 1;
  el('historySlider').value = '6'; // DEC 11
  api.switchHistoryMonth(-1);
  assert.equal(viewCalls.at(-1), 0); // NOV 21
  api.switchHistoryMonth(1);
  assert.equal(viewCalls.at(-1), 12); // DEC 11
});

test('syncHistoryUIToGlobal restores month + local stop', () => {
  const { api, el } = makeCtx(FIXTURE);
  api.buildHistoryMonths();
  api.syncHistoryUIToGlobal(12);
  assert.equal(api.monthIndex, 1);
  assert.equal(el('historySlider').value, '6');
  api.syncHistoryUIToGlobal(0);
  assert.equal(api.monthIndex, 0);
  assert.equal(el('historySlider').value, '0');
});

test('fill: --history-fill ends at thumb centre, not full track', () => {
  const { api, el } = makeCtx(FIXTURE);
  api.buildHistoryMonths();
  api.renderHistoryMonth(0, 2); // NOV stop 2/5, slider stub width 1000, thumb 16
  assert.equal(el('historySlider').style['--history-fill'], '40.16%'); // (8 + 0.4*984)/1000
  api.renderHistoryMonth(1, 6); // latest stop
  assert.equal(el('historySlider').style['--history-fill'], '99.2%'); // (8 + 984)/1000
});

test('CSS geometry contract: deterministic thumb, ticks inset by thumb/2', () => {
  assert.match(html, /\.history-slider\{[^}]*-webkit-appearance:none/);
  assert.match(html, /\.history-slider\{[^}]*appearance:none/);
  assert.match(html, /\.history-slider::-webkit-slider-runnable-track\{[^}]*height:var\(--history-track\)[^}]*var\(--history-fill/);
  assert.match(html, /\.history-slider::-moz-range-track\{[^}]*height:var\(--history-track\)[^}]*background:var\(--fill\)/);
  assert.match(html, /\.history-slider::-moz-range-progress\{[^}]*background:var\(--accent\)/);
  assert.match(html, /\.history-slider::-webkit-slider-thumb\{[^}]*width:var\(--history-thumb\)/);
  assert.match(html, /\.history-slider::-moz-range-thumb\{[^}]*width:var\(--history-thumb\)/);
  assert.match(html, /\.history-ticks\{[^}]*margin-inline:calc\(var\(--history-thumb\)\/2\)/);
  assert.match(html, /#historyPanel\{--history-thumb:20px\}/);
});
