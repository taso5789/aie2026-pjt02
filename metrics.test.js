const test = require('node:test');
const assert = require('node:assert/strict');
const { totals, progress, previousComparison } = require('./metrics.js');

// 合成データ。配列はセッション、フォーム、GA4 送信、広告費の順。
const search = 'Paid Search';
const social = 'Paid Social';
test('前回は同一講座の直前の回に限り、短い方の日数にそろえ、各回の目標で割る', () => {
  const a = {courseId:'t', id:'old', end:'2029-01-12', target:50, days:[{apps:20}]};
  const b = {...a, id:'prior', end:'2029-02-01', days:[{apps:15}]};
  const c = {...a, start:'2029-03-01', id:'now', end:'2029-03-03', target:40,
    days:[{apps:10}, {apps:20}]};
  const other = {...b, courseId:'another', end:'2029-02-28'};
  assert.deepEqual(previousComparison(c,[a,c,other,b]), {
    id:'prior', length:1, previous:{apps:15, rate:0.3}, current:{apps:10, rate:0.25},
  });
  assert.equal(previousComparison(c,[c,other]), null);
  assert.equal(previousComparison(c,[{...b,days:[{apps:null}]}]).previous.rate, null);
});

test('直近の締切日が同じ候補はマスタの行順によらず列挙し、前回比を保留する', () => {
  const first = {courseId:'c1', id:'t1', end:'2024-02-29', target:20, days:[{apps:2}]};
  const second = {...first, id:'t0', days:[{apps:16}]};
  const current = {...first, id:'t2', start:'2024-03-01', end:'2024-03-10', days:[{apps:10}]};
  const terms = [first, second, current, {...first,id:'old',end:'2024-02-28'},
    {...first,id:'other',courseId:'c2'}, {...first,id:'overlap',end:current.start}];
  for (const rows of [terms, [...terms].reverse()]) {
    assert.deepEqual(previousComparison(current, rows), {ambiguous:['t0','t1']});
    const next = {...current, id:'next', start:'2024-03-11', end:'2024-03-15'};
    assert.equal(previousComparison(next, rows).id, 't2');
  }
});

const days = [
  { date: '2024-02-28', apps: 7, channels: {
    [search]: [100, 40, 8, 2400], [social]: [50, 20, 3, 300], Direct: [50, 10, 5, 0],
  } },
  { date: '2024-02-29', apps: 5, channels: {
    [search]: [30, 7, 2, 200], [social]: [10, 4, 2, 500], Direct: [80, 19, 1, 0],
  } },
];

function check(actual, expected) {
  for (const [key, value] of Object.entries(expected)) {
    assert.equal(actual[key], value, key);
  }
}

test('期間合計から CVR を算出し、CPA の分母に広告経由の送信だけを含める', () => {
  check(totals(days), {
    apps: 12, sessions: 320, form: 100, submit: 21, cost: 3400,
    cvr: 21 / 320, cpa: 3400 / 15, formRate: 100 / 320, completionRate: 21 / 100,
  });
});

test('チャネルを切り替えても申込実数は変わらず、非広告の CPA は計算しない', () => {
  const snapshot = structuredClone(days);
  check(totals(days, search), {
    apps: 12, sessions: 130, form: 47, submit: 10, cost: 2600,
    cvr: 10 / 130, cpa: 260,
  });
  check(totals(days, social), { apps: 12, submit: 5, cost: 800, cpa: 160 });
  check(totals(days, 'Direct'), { apps: 12, submit: 6, cost: 0, cvr: 6 / 130, cpa: null });
  assert.deepEqual(days, snapshot);
});

test('費用欠測は対象チャネルと全体の費用・CPA のみに波及する', () => {
  const partial = structuredClone(days);
  partial[1].channels[search][3] = null;
  check(totals(partial, 'all'), { apps: 12, submit: 21, cvr: 21 / 320, cost: null, cpa: null });
  check(totals(partial, search), { cost: null, cpa: null });
  check(totals(partial, social), { cost: 800, cpa: 160 });
  check(totals(partial, 'Direct'), { cost: 0, cpa: null });
});

test('GA4 全欠測日を含む期間は部分和を出さず、別系統の申込実績は保持する', () => {
  const partial = [days[0], { ...days[1], channels: {} }];
  for (const channel of ['all', search, 'Direct']) {
    check(totals(partial, channel), {
      apps: 12, sessions: null, form: null, submit: null, cvr: null, cpa: null,
    });
  }
});

test('一部チャネルがない日は当該チャネルの流入ゼロとして扱う', () => {
  const partial = structuredClone(days);
  delete partial[1].channels.Direct;
  check(totals(partial, 'Direct'), { apps: 12, sessions: 50, form: 10, submit: 5, cvr: 5 / 50 });
  check(totals([partial[1]], 'Direct'), { apps: 5, sessions: 0, submit: 0, cvr: null });
});

test('GA4 だけが欠測しても、広告費・表示回数・クリック数・本申込を残す', () => {
  const data = [
    {apps: 5, channels: {[search]: [100, 20, 3, 500, 300, 45], [social]: [80, 10, 2, 400, 240, 28]}},
    {apps: 2, channels: {[search]: [null,null,null,200,100,20], [social]: [null,null,null,0,0,0]}},
  ];
  check(totals(data), {apps:7, sessions:null, form:null, submit:null, paidSubmit:null,
    cvr:null, cpa:null, cost:1100, impressions:640, clicks:93});
  check(totals(data,search), {cost:700, impressions:400, clicks:65, cpa:null});
  check(totals([data[1]],social), {cost:0, impressions:0, clicks:0, cpa:null});
  check(totals([data[0]],search), {cost:500, cpa:500/3, submit:3});
});

test('広告の追加列が欠けても独立した費用、件数、CPA は維持する', () => {
  const single = [{apps:2,channels:{[search]:[20,4,2,100,null,5], [social]:[0,0,0,0,0,0]}}];
  check(totals(single), {cost:100, cpa:50, impressions:null, clicks:5});
  check(totals(single,'Direct'), {impressions:null, clicks:null, cpa:null});
});

test('観測された 0 と未観測を区別し、広告送信ゼロなら CPA は計算しない', () => {
  const zero = [{ ...days[0], apps: 0, channels: {
    [search]: [20, 1, 0, 100], [social]: [0, 0, 0, 0], Direct: [10, 8, 7, 0],
  } }];
  check(totals(zero), { apps: 0, sessions: 30, cost: 100, cvr: 7 / 30, cpa: null });
  check(totals(zero, search), { cvr: 0, cpa: null });
  check(totals(zero, social), { cvr: null, cpa: null });
});

const term = {
  start: '2024-02-28', end: '2024-03-01', target: 20,
  days: [...days, { ...days[1], date: '2024-03-01', apps: 11 }],
};

test('開始日とうるう日を含め、集計日より後の実績を除く', () => {
  check(progress(term, term.start), { apps: 7, rate: 7 / 20, pace: 1 / 3, remaining: 2, gap: -13 });
  check(progress(term, '2024-02-29'), { apps: 12, rate: 12 / 20, pace: 2 / 3, remaining: 1, gap: -8 });
});

test('締切以降は経過率のみ上限を設け、目標超過分は保持する', () => {
  for (const asOf of [term.end, '2024-03-15']) {
    check(progress(term, asOf), { apps: 23, rate: 23 / 20, pace: 1, remaining: 0, gap: 3 });
  }
});

test('1日限りの募集で目標 0 の場合、達成率は算出しない', () => {
  const single = { ...term, end: term.start, days: [days[0]], target: 0 };
  check(progress(single, term.start), { apps: 7, rate: null, pace: 1, remaining: 0 });
});

test('申込欠測日は過去の達成率や GA4 指標に影響させない', () => {
  const partial = structuredClone(term);
  partial.days[1].apps = null;
  check(totals(partial.days), { apps: null, sessions: 440, submit: 26 });
  check(progress(partial, term.start), { apps: 7, rate: 7 / 20 });
  check(progress(partial, term.end), { apps: null, rate: null, gap: null, pace: 1 });
});

test('募集開始前と空の期間では未観測の値を 0 として扱わない', () => {
  check(totals([]), { apps: null, sessions: null, submit: null, cost: null, cvr: null, cpa: null });
  check(progress(term, '2024-02-27'), { apps: null, rate: null, pace: 0, remaining: 3, gap: null });
});

test('期間外の実績を除外し、期間内の日付が欠けたら達成率を出さない', () => {
  const expanded = {
    ...term,
    days: [
      { ...days[0], date: '2024-02-27', apps: 50 },
      ...term.days,
      { ...days[1], date: '2024-03-02', apps: 60 },
    ],
  };
  check(progress(expanded, '2024-03-02'), { apps: 23, rate: 23 / 20 });
  const missing = { ...term, days: [term.days[0], term.days[2]] };
  check(progress(missing, term.end), { apps: null, rate: null, pace: 1, gap: null });
});

test('残りの必要件数を日割りで切り上げ、達成後は 0、締切後は未算出とする', () => {
  check(progress(term, term.start), { perDay: 7 }); // 残り 13 件を 2 日で集める。
  check(progress({ ...term, target: 6 }, term.start), { perDay: 0 });
  check(progress(term, term.end), { perDay: null });
});
