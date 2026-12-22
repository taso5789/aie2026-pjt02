"use strict";

// CSV 取込時に検証した暦日を UTC の日数で扱い、時差と夏時間の影響を避ける。
const forecastDay = iso => Date.parse(iso + "T00:00:00Z") / 86400000;

function applicationHistory(term, through) {
  const first = forecastDay(term.start);
  const seen = new Set();
  let actual = 0, weekly = 0;
  for (const row of term.days) {
    const day = forecastDay(row.date);
    if (!Number.isFinite(day)) return null;
    if (day < first || day > through) continue;
    if (seen.has(day) || !Number.isSafeInteger(row.apps) || row.apps < 0) return null;
    seen.add(day);
    actual += row.apps;
    if (day > through - 7) weekly += row.apps;
  }
  const elapsed = through - first + 1;
  return seen.size === elapsed ? {actual, weekly, elapsed} : null;
}

function projectApplications(term, cutoff) {
  const remaining = forecastDay(term.end) - cutoff;
  if (!(remaining > 0)) return null;
  const history = applicationHistory(term, cutoff);
  if (!history || history.elapsed < 7) return null;
  const {actual, weekly, elapsed} = history;
  return {
    actual, remaining,
    estimate: actual + weekly * remaining / 7,
    baseline: actual + actual * remaining / elapsed,
  };
}

function forecast(term, asOf) {
  const result = projectApplications(term, forecastDay(asOf));
  if (!result) return null;
  return {...result, estimate: Math.round(result.estimate), baseline: Math.round(result.baseline)};
}

function backtest(terms, asOf) {
  const today = forecastDay(asOf);
  const rows = [];
  let error = 0, baselineError = 0;
  for (const term of terms) {
    const end = forecastDay(term.end);
    if (!(end < today)) continue;
    const prediction = projectApplications(term, end - 30);
    if (!prediction) continue;
    const final = applicationHistory(term, end);
    if (!final) continue;

    // 丸めは表示用のみ。各募集回に同じ重みを与え、丸め前の予測値で MAE を測る。
    const {estimate, baseline} = prediction;
    error += Math.abs(estimate - final.actual);
    baselineError += Math.abs(baseline - final.actual);
    rows.push({id: term.id, estimate: Math.round(estimate), baseline: Math.round(baseline),
               actual: final.actual});
  }
  const n = rows.length;
  return {n, mae: n ? error / n : null, baselineMae: n ? baselineError / n : null, rows};
}

if (typeof module !== "undefined") module.exports = {forecast, backtest};
