"use strict";

const paidChannels = new Set(["Paid Search", "Paid Social"]);
const ratio = (n, d) => n == null || !d ? null : n / d;

// A missing value makes its sum unknown. A recorded zero remains zero.
function sum(values) {
  if (!values.length || values.some(v => v == null)) return null;
  return values.reduce((a, b) => a + b, 0);
}

function totals(days, channel = "all") {
  const apps = sum(days.map(d => d.apps));
  const missingDay = days.some(d => !Object.keys(d.channels).length);
  const all = channel === "all";
  const paid = all || paidChannels.has(channel);
  const rows = days.flatMap(d => Object.entries(d.channels)
    .filter(([key]) => all || key === channel));
  const ads = rows.filter(([key]) => paidChannels.has(key));
  // In a recorded GA4 day a channel with no sessions has no row.
  const column = (source, index) =>
    !days.length || missingDay ? null : source.length ? sum(source.map(([, v]) => v[index])) : 0;
  const sessions = column(rows, 0);
  const form = column(rows, 1);
  const submit = column(rows, 2);
  const paidSubmit = submit == null ? null : column(ads, 2);
  // The last three columns come from ad platforms. GA4 gaps affect only the denominator.
  const adColumn = index => paid && ads.length ? column(ads, index) : null;
  const cost = paid ? adColumn(3) : 0;
  return {
    apps, sessions, form, submit, paidSubmit, cost,
    impressions: adColumn(4), clicks: adColumn(5),
    cvr: ratio(submit, sessions), cpa: paid ? ratio(cost, paidSubmit) : null,
    formRate: ratio(form, sessions), completionRate: ratio(submit, form),
  };
}

function progress(term, asOf) {
  const day = iso => Date.parse(iso + "T00:00:00Z") / 86400000;
  const duration = day(term.end) - day(term.start) + 1;
  const elapsed = Math.max(0, Math.min(duration, day(asOf) - day(term.start) + 1));
  const observed = term.days.filter(d => d.date >= term.start && d.date <= term.end && d.date <= asOf);
  const apps = observed.length === elapsed ? sum(observed.map(d => d.apps)) : null;
  const rate = ratio(apps, term.target);
  const pace = elapsed / duration;
  const remaining = duration - elapsed;
  const gap = apps == null ? null : apps - term.target;
  const perDay = remaining && gap != null ? Math.ceil(Math.max(0, -gap) / remaining) : null;
  return {apps, rate, pace, remaining, gap, perDay};
}

// Match by stable course ID and elapsed days, even when target or duration changes.
function previousComparison(term, terms) {
  const eligible = terms.filter(t => t.courseId === term.courseId && t.end < term.start);
  if (!eligible.length || !term.days.length) return null;
  const latest = eligible.reduce((end, t) => t.end > end ? t.end : end, "");
  const candidates = eligible.filter(t => t.end === latest);
  // Master row order cannot determine which of several simultaneous rounds to compare.
  if (candidates.length > 1) return {ambiguous: candidates.map(t => t.id).sort()};
  const [previous] = candidates;
  const length = Math.min(previous.days.length, term.days.length);
  if (!length) return null;
  const snapshot = t => {
    const apps = sum(t.days.slice(0, length).map(d => d.apps));
    return {apps, rate: ratio(apps, t.target)};
  };
  return {length, id: previous.id, current: snapshot(term), previous: snapshot(previous)};
}

if (typeof module !== "undefined") module.exports = {totals, progress, previousComparison};
