const test = require("node:test");
const assert = require("node:assert/strict");
const {forecast, backtest} = require("./forecast.js");

// 2月29日を含む40日間。締切30日前の3月3日までに1〜10件ずつ観測。
function term(id = "sample", count = i => i + 1, length = 40) {
  const days = Array.from({length}, (_, i) => ({
    date: new Date(Date.UTC(2024, 1, 23 + i)).toISOString().slice(0, 10),
    apps: count(i),
  }));
  return {id, start: days[0].date, end: days.at(-1).date, days};
}

test("予測日を含む7日と開始日以来の累計で、翌日から締切までを予測", () => {
  const t = term();
  const snapshot = structuredClone(t);
  assert.deepEqual(forecast(t, "2024-03-03"),
    {actual: 55, remaining: 30, estimate: 265, baseline: 220});
  assert.deepEqual(t, snapshot);
  t.days.reverse();
  assert.equal(forecast(t, "2024-03-03").estimate, 265);
});

test("予測日の翌日以降の申込を参照せず、募集期間外も無視する", () => {
  const t = term();
  t.days.unshift({date: "2024-02-22", apps: 3000});
  t.days.push({date: "2024-05-01", apps: 5000});
  for (const day of t.days.filter(d => d.date > "2024-03-03")) {
    Object.defineProperty(day, "apps", {get() { throw Error("未来の実績を参照"); }});
  }
  assert.equal(forecast(t, "2024-03-03").estimate, 265);
});

test("7日未満・締切日以降は予測がなく、申込0件が7日揃えば予測できる", () => {
  const t = term("zero", () => 0);
  for (const date of ["2024-02-22", "2024-02-28", t.end, "2024-07-01"]) {
    assert.equal(forecast(t, date), null);
  }
  assert.deepEqual(forecast(t, "2024-02-29"),
    {actual: 0, remaining: 33, estimate: 0, baseline: 0});
});

test("7日より前の欠測や重複も累計に影響するため除外する", () => {
  for (const first of [null, -1, 2.5]) {
    const t = term();
    t.days[0].apps = first;
    assert.equal(forecast(t, "2024-03-03"), null);
  }
  const missing = term();
  missing.days.shift();
  assert.equal(forecast(missing, "2024-03-03"), null);
  missing.days.push(missing.days[0]);
  assert.equal(forecast(missing, "2024-03-03"), null);
});

test("締切30日前の予測と最終実績を比べ、過小・過大の両方を丸めずに絶対誤差に含める", () => {
  const b = term("b", i => Number(i === 6));
  const result = backtest([term("a"), b], "2024-06-01");
  assert.equal(result.n, 2);
  assert.deepEqual(result.rows, [
    {id: "a", estimate: 265, baseline: 220, actual: 820},
    {id: "b", estimate: 5, baseline: 4, actual: 1},
  ]);
  assert.equal(result.mae, (555 + 30 / 7) / 2);
  assert.equal(result.baselineMae, (600 + 3) / 2);
});

test("未終了、7日間を確保できない回、実績欠測を検証から除外する", () => {
  const t = term();
  const missing = term("missing");
  missing.days.at(-1).apps = null;
  const short = term("short", () => 1, 36);
  assert.deepEqual(backtest([t, short, missing], t.end),
    {n: 0, mae: null, baselineMae: null, rows: []});
  assert.equal(backtest([t, short, missing], "2024-06-01").n, 1);
  assert.equal(backtest([term("edge", () => 1, 37)], "2024-06-01").mae, 0);
});
