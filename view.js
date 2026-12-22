"use strict";

const $ = id => document.getElementById(id);
const model = JSON.parse($("source").textContent);
const terms = model.terms.filter(t => t.days.length)
  .sort((a, b) => Number(a.end < model.asOf) - Number(b.end < model.asOf) || a.end.localeCompare(b.end));
let selected = terms[0], metric = "submit", daily = [];
const names = {sessions:"セッション", form:"フォーム遷移", submit:"GA4 申込完了", cvr:"CVR", cpa:"広告 CPA"};
const trends = {...names, formRate:"フォーム遷移率", completionRate:"フォームからの完了率"};
const rates = new Set(["cvr","formRate","completionRate"]);
const fmt = (n, digits = 0) => n == null ? "—" :
  n.toLocaleString("ja-JP", {minimumFractionDigits:digits, maximumFractionDigits:digits});
const pct = n => n == null ? "—" : fmt(100*n, 2) + "%";
const value = (key, n) => n == null ? "—" : rates.has(key) ? pct(n) :
  key === "cpa" ? fmt(n, 2) + "円" : fmt(n);
const mmdd = iso => iso.slice(5).replace("-", "/");

function add(parent, tag, text, cls) {
  const node = document.createElement(tag);
  if (text != null) node.textContent = text;
  if (cls) node.className = cls;
  parent.append(node);
  return node;
}

function drawProgress() {
  $("terms").replaceChildren();
  for (const t of terms) {
    const closed = t.end < model.asOf;
    if (closed && !$("past").checked) continue;
    const p = progress(t, model.asOf);
    const late = p.rate != null && p.rate < p.pace;
    const status = p.rate == null ? "未計測" : p.rate >= 1 ? "達成" :
      closed ? "未達" : late ? "遅れ" : "順調";
    const tr = add($("terms"), "tr", null, t === selected ? "selected" : "");
    const btn = add(add(tr,"th"), "button", t.name);
    add(btn,"span",t.id);
    btn.setAttribute("aria-pressed", t === selected);
    tr.onclick = () => {
      selectTerm(t);
      $("terms").querySelector("button[aria-pressed=true]").focus({preventScroll:true});
    };
    add(add(tr,"td",fmt(p.apps)), "small", " / " + fmt(t.target));
    const cell = add(tr,"td",null,late ? "late" : "");
    const track = add(cell,"span",null,"track");
    add(track,"i").style.width = Math.min(100,100*p.rate) + "%";
    add(track,"b").style.left = Math.min(100,100*p.pace) + "%";
    cell.append(pct(p.rate));
    cell.title = "期間経過率 " + pct(p.pace);
    add(tr,"td",(p.gap > 0 ? "+" : "") + fmt(p.gap)).dataset.label = "目標との差";
    add(tr,"td",closed ? "終了" : p.remaining ? p.remaining + "日" : "本日締切").dataset.label = "残り";
    add(tr,"td",fmt(p.perDay)).dataset.label = "必要件数 / 日";
    add(add(tr,"td"),"span",status,"badge" + (late ? " late" : ""));
  }
}

function showForecast(t) {
  const f = forecast(t, model.asOf);
  $("projection").textContent = f ? t.name + " の着地見込み　" + fmt(f.baseline) +
    " 件　/　目標 " + fmt(t.target) + " 件　　予測の根拠を見る" : "終了した募集回で予測精度を見る";
  $("assumptions").textContent = f ? "申込実績 " + fmt(f.actual) + " 件に、募集開始からの日平均 × 残り " +
    f.remaining + " 日分を加えた参考値です。直近7日の日平均を使うと " + fmt(f.estimate) +
    " 件です。締切間際の増減や施策の影響は考慮していません。" :
    "見込みは募集期間中で残り1日以上、開始から欠測なく7日以上の申込実績がある場合に表示します。";
}

function showBacktest() {
  const test = backtest(terms,model.asOf);
  $("backtestBox").hidden = !test.n;
  $("accuracy").textContent = !test.n ? "検証できる終了済みの募集回がありません。" :
    "終了した " + test.n + " 回の締切30日前にさかのぼると、最終実績との平均絶対誤差は開始からの平均で " +
    fmt(test.baselineMae,2) + " 件、直近7日で " + fmt(test.mae,2) + " 件でした。予測値は表示前の値で検証しています。";
  if (test.n && test.rows.every(r => r.baseline < r.actual && r.estimate < r.actual))
    $("accuracy").textContent += " どちらの方法も全回で実績を下回りました。";
  for (const result of test.rows) {
    const row = add($("pastForecasts"),"tr");
    add(row,"th",result.id);
    for (const k of ["baseline","estimate","actual"]) add(row,"td",fmt(result[k]) + " 件");
  }
}

function selectTerm(t) {
  selected = t;
  for (const input of [$("start"), $("end")]) {
    input.min = t.days[0].date;
    input.max = t.days.at(-1).date;
  }
  $("analysisTitle").textContent = t.name + " の流入分析　" + t.id;
  $("period").textContent = "募集 " + t.start + " 〜 " + t.end +
    "　経過率 " + pct(progress(t,model.asOf).pace);
  drawProgress();
  showForecast(t);
  const compare = previousComparison(t,terms);
  const panel = $("comparison");
  panel.hidden = !compare;
  panel.replaceChildren();
  if (compare?.ambiguous) {
    add(panel,"strong","前回との比較を保留");
    add(panel,"span","直近の締切日が同じ募集回が複数あります。候補は " +
      compare.ambiguous.join("、") + " です。");
  } else if (compare) {
    const label = k => fmt(k.apps) + " 件（" + pct(k.rate) + "）";
    add(panel,"strong","募集開始から " + compare.length + " 日間で比較");
    add(panel,"span","選択回 " + t.id + "　" + label(compare.current));
    add(panel,"span","前回 " + compare.id + "　" + label(compare.previous));
    if (compare.current.apps != null && compare.previous.apps != null) {
      const diff = compare.current.apps - compare.previous.apps;
      add(panel,"b","前回比 " + (diff > 0 ? "+" : "") + fmt(diff) + " 件",diff < 0 ? "late" : "");
    }
  }
  setRange(0);
}

function setRange(n) {
  const days = selected.days;
  $("start").value = days[Math.max(0, days.length - (n || days.length))].date;
  $("end").value = days.at(-1).date;
  refresh();
}

function refresh() {
  const start = $("start").value, end = $("end").value, channel = $("channel").value;
  const valid = start && end && start <= end && start >= $("start").min && end <= $("end").max;
  $("error").hidden = !!valid;
  $("result").hidden = !valid;
  $("channelPanel").hidden = !valid;
  for (const b of $("ranges").children) {
    const count = Number(b.dataset.count);
    const full = start === $("start").min;
    b.setAttribute("aria-pressed", valid && end === $("end").max &&
      (count ? !full && start === selected.days.at(-count)?.date : full) ? "true" : "false");
  }
  if (!valid) {
    $("error").textContent = "開始日と終了日を " + $("start").min + " 〜 " + $("end").max + " の範囲で順に指定してください。";
    return;
  }
  const days = selected.days.filter(d => start <= d.date && d.date <= end);
  const all = totals(days), t = channel === "all" ? all : totals(days,channel);
  const paid = channel === "all" || paidChannels.has(channel);
  $("adDetails").hidden = !paid;
  $("adDetails").textContent = paid ?
    "広告媒体の集計　表示回数 " + fmt(t.impressions) + "　／　クリック数 " + fmt(t.clicks) : "";
  drawChannels(days,channel);
  daily = days.map(d => ({date:d.date,...totals([d],channel)}));
  $("reconciliation").textContent = days.length + "日間の全チャネル合計　申込実績 " + fmt(all.apps) +
    " 件　/　GA4 完了 " + fmt(all.submit) + " 件";
  const hints = {
    sessions:"LP 到達数", form:"到達の " + pct(t.formRate), submit:"遷移の " + pct(t.completionRate),
    cvr:"完了 ÷ 到達", cpa:t.cost == null ? "広告費に欠測あり" :
      channel !== "all" && !paidChannels.has(channel) ? "広告対象外" : "広告費 " + fmt(t.cost) + "円",
  };
  for (const b of $("metrics").children) {
    const key = b.dataset.key;
    b.querySelector("strong").textContent = key === "cpa" && t.cost == null ? "欠測" : value(key,t[key]);
    b.querySelector("small").textContent = hints[key];
  }
  $("dailyBody").replaceChildren();
  for (const d of daily) {
    const row = add($("dailyBody"),"tr");
    add(row,"th",d.date);
    for (const k of ["sessions","form","formRate","submit","completionRate","cvr","cost","cpa"])
      add(row,"td",(k==="cost" || k==="cpa") && d.cost == null ? "欠測" : value(k,d[k]));
  }
  $("dailyBody").parentElement.parentElement.scrollTop = 0;
  $("reason").textContent = t.sessions == null ?
    "GA4 に未記録の日があるため、流入・転換率・CPA は算出できません。" +
      (paid && t.cost == null ? " 広告の記録も不足しています。" : "") :
    t.cost == null ? "広告データに未記録の日を含むため広告費・CPA は欠測です。日別の数値で該当日を確認できます。" :
    channel !== "all" && !paidChannels.has(channel) ? "このチャネルは広告の対象外です。CPA は算出しません。" :
    t.paidSubmit === 0 ? "広告経由の GA4 完了が 0 件のため、CPA は算出できません。" :
    "広告 CPA は広告経由の GA4 完了 1 件あたりの費用です（" + fmt(t.cost) + " 円 ÷ " + fmt(t.paidSubmit) + " 件）。";
  chart();
}

function drawChannels(days,selectedChannel) {
  $("comparePeriod").textContent = selected.id + "　" + days[0].date + " 〜 " + days.at(-1).date;
  const host = $("channels");
  host.replaceChildren();
  for (const c of model.channels) {
    const t = totals(days,c);
    const row = add(host,"tr",null,c === selectedChannel ? "selected" : "");
    const btn = add(add(row,"th"),"button",c);
    btn.setAttribute("aria-pressed", c === selectedChannel);
    row.onclick = () => {
      $("channel").value = c;
      refresh();
      $("channel").focus({preventScroll:true});
      $("detail").scrollIntoView();
    };
    for (const k of ["sessions","form","formRate","submit","completionRate","cvr","cpa"]) {
      const cell = add(row,"td",k === "cpa" && t.cost == null ? "欠測" : value(k,t[k]));
      if (k === "cvr") cell.className = "conversion";
    }
  }
}

function chart() {
  if ($("result").hidden || !daily.length) return;
  for (const b of $("metrics").children) b.setAttribute("aria-pressed", b.dataset.key === metric);
  $("trend").value = metric;
  const label = trends[metric] + " の推移　" + $("channel").selectedOptions[0].text;
  $("chartLabel").textContent = label;
  $("point").textContent = "";
  const host = $("chart");
  host.replaceChildren();
  const w = host.clientWidth, h = host.clientHeight;
  const valid = daily.filter(d => d[metric] != null);
  if (!valid.length) {
    add(host,"p",metric === "cpa" && !paidChannels.has($("channel").value) && $("channel").value !== "all"
      ? "このチャネルは広告の対象外です。" : "算出できる日がありません。","note");
    return;
  }
  const svg = document.createElementNS("http://www.w3.org/2000/svg","svg");
  svg.setAttribute("viewBox", "0 0 " + w + " " + h);
  svg.setAttribute("role","img");
  svg.setAttribute("aria-label", label + "。日別の値は下の表で確認できます。");
  host.append(svg);
  function draw(tag, attrs, text) {
    const node = document.createElementNS(svg.namespaceURI,tag);
    for (const [name,v] of Object.entries(attrs)) node.setAttribute(name,v);
    if (text != null) node.textContent = text;
    svg.append(node);
    return node;
  }
  const left = metric === "cpa" ? 80 : 55, right = w-25, bottom = h-28;
  const factor = rates.has(metric) ? 100 : 1;
  const max = Math.max(1, ...valid.map(d => d[metric]*factor));
  const scale = 10 ** Math.floor(Math.log10(max/4));
  const step = Math.ceil(max/4/scale) * scale;
  const x = i => left + (daily.length > 1 ? i/(daily.length-1) : .5) * (right-left);
  const y = n => bottom - n * factor / (4*step) * (bottom-16);
  for (let i = 0; i <= 4; i++) {
    const pos = y(i*step/factor);
    draw("line",{x1:left,x2:right,y1:pos,y2:pos,stroke:"#e0e9e7"});
    draw("text",{x:left-10,y:pos+4,"text-anchor":"end"},
      fmt(step*i,step<1 ? 1 : 0) + (rates.has(metric) ? "%" : metric === "cpa" ? "円" : ""));
  }
  const ticks = Math.max(2, Math.min(daily.length, Math.floor((right-left)/66)+1));
  const indices = new Set(Array.from({length:ticks},(_,i) => Math.round((daily.length-1)*i/(ticks-1))));
  for (const i of indices) draw("text",{x:x(i),y:h-7,"text-anchor":"middle"},mmdd(daily[i].date));
  let path = "", join = false;
  daily.forEach((d,i) => {
    if (d[metric] == null) { join = false; return; }
    path += (join ? "L" : "M") + x(i) + " " + y(d[metric]) + " ";
    join = true;
    if (daily.length < 22 || daily[i-1]?.[metric] == null || daily[i+1]?.[metric] == null)
      draw("circle",{cx:x(i),cy:y(d[metric]),r:3,fill:"#096c59"});
  });
  draw("path",{d:path,stroke:"#096c59","stroke-width":2.5,"stroke-linejoin":"round",fill:"none"});
  const cursor = draw("line",{y1:10,y2:bottom,stroke:"#87999a","stroke-dasharray":"4 4"});
  const dot = draw("circle",{r:5,fill:"#096c59",stroke:"white","stroke-width":2});
  function inspect(i) {
    const d = daily[i];
    cursor.setAttribute("x1",x(i)); cursor.setAttribute("x2",x(i));
    dot.setAttribute("cx",x(i)); dot.setAttribute("cy",y(d[metric]));
    dot.setAttribute("visibility",d[metric] == null ? "hidden" : "visible");
    $("point").textContent = mmdd(d.date) + "　" + value(metric,d[metric]);
  }
  svg.onpointermove = ev => inspect(Math.round((daily.length-1) *
    Math.max(0,Math.min(1,(ev.clientX-svg.getBoundingClientRect().left-left)/(right-left)))));
  inspect(daily.length-1);
}

$("asOf").textContent = model.asOf;
for (const warning of model.warnings) add($("warnings"),"li",warning);
if (model.warnings.length) $("warning").textContent = "　欠測の記録 " + model.warnings.length + " 件（末尾に詳細）";
$("warning").onclick = () => { $("method").open = true; };
for (const [key,name] of Object.entries(trends)) $("trend").add(new Option(name,key));
$("trend").onchange = () => { metric = $("trend").value; chart(); };
$("channel").add(new Option("全チャネル","all"));
for (const c of model.channels) $("channel").add(new Option(c,c));
for (const [key,label] of Object.entries(names)) {
  const btn = add($("metrics"),"button");
  btn.dataset.key = key;
  add(btn,"span",label); add(btn,"strong"); add(btn,"small");
  btn.onclick = () => { metric = key; chart(); };
}
for (const b of $("ranges").children) b.onclick = () => setRange(Number(b.dataset.count));
for (const id of ["channel","start","end"]) $(id).onchange = refresh;
$("past").checked = terms.every(t => t.end < model.asOf);
$("past").disabled = $("past").checked || terms.every(t => t.end >= model.asOf);
$("past").onchange = () => {
  if (!$("past").checked && selected.end < model.asOf) selectTerm(terms[0]);
  else drawProgress();
};
showBacktest();
selectTerm(selected);
new ResizeObserver(chart).observe($("chart"));
