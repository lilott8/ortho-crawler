// Questions of the audit site: two names that may be one saint, accounts that disagree, whom an entry means,
// and short saints signed off a list at a time. Also what the data says as a whole.
// Plain script, loaded before the one in audit.html, whose helpers and data it uses once a page is drawn.
"use strict";
let PAIR = {}, DISPUTE = {};

// ---- are these two one saint? ----
const pairText = p => p ? p.sides.map(s => s.name).join(" = ") : "";
function pairPage(id) {
  const p = PAIR[id];
  if (!p) return gone("pair", id, "This pair isn't asked any more. ", h("a", { href: "/approve#pair" }, "Pairs already decided"));
  const [main, other] = p.sides, set = (status, said) => answer("pair", id, { [id]: { status, name: `${other.name} = ${main.name}`, pair: p.pair } }, said);
  const line = (label, value) => value.length > 0 && h("tr", {}, h("th", {}, label), h("td", {}, value));
  const side = s => h("section.card", {}, h("h2", {}, s.id ? h("a", { href: "#/saint/" + s.id }, s.name) : s.name),
    h("p.soft.small", {}, [S[s.id]?.sainthood ? words(S[s.id].sainthood) : "not in the data set under this name", s.id].filter(Boolean).join(" · "), s.qid && [" · ", out("https://www.wikidata.org/wiki/" + s.qid, s.qid)]),
    h("table", {}, h("tbody", {}, line("Feast days", s.days.map(day).join(", ") || "None known"), line("Kept by", s.churches.map(cap).join(", ") || "No church known"), line("Dates", s.dates.map(d => h("div", {}, cap(d)))),
      line("Also called", s.names.slice(0, 12).join("; ") + (s.names.length > 12 ? ` and ${n(s.names.length - 12)} more` : "")))),
    s.text && h("p", {}, s.text + (s.text.length >= 600 ? "…" : "")));
  return h("div.stack", {}, h("a", { href: "#/todo/pairs" }, "← To do"), h("h1", {}, "One saint or two?"), h("p", {}, "Why this is asked: " + p.why),
    h("div.grid", {}, p.sides.map(side)),
    h("p.soft.small", {}, `If they are one, “${main.name}” becomes the main one: it ${main.qid ? "has a Wikidata id" : "has been in the database longest"}. The database changes when you press “${JOIN}”.`),
    foot("pair", id, key("s", "The same saint", () => set("same", "The same")), key("d", "Two saints", () => set("different", "Two saints"))));
}

// What was decided about pairs, carried out in the database. `dedupe` does it, which also joins what is clearly one saint.
const JOIN = "Join or separate them now";
function joinCard() {
  const waits = D.overview.joins;
  return h("section.card", { id: "joins", hidden: !waits && !joinNow.said }, joinNow.said && h("p", { role: "status" }, joinNow.said),
    waits > 0 && h("div.row", {}, h("span", {}, `${n(waits)} ${waits === 1 ? "name waits" : "names wait"} to be joined or separated in the database, as you decided.`), h("button.main", { onclick: joinNow }, JOIN)),
    waits > 0 && h("p.soft.small", {}, "This also joins names that are clearly one saint. “Separate” on a saint's page takes a join back; U doesn't."));
}
addEventListener("hashchange", () => { joinNow.said = null; });      // told once; before the next page is drawn
async function joinNow() {
  if (busy) return;
  busy = true; document.body.style.cursor = "progress"; joinNow.said = null;
  const refused = sendBack.count;
  let sent = false;
  try {
    toast("Working on the database…");
    await outbox.settled();
    if (sendBack.count !== refused) return toast("Nothing was joined: an answer came back and needs another look. The “refused” link at the top leads to it. Then press this again.", true);
    sent = true;
    const { message } = await call("/apply", {});
    joinNow.said = message; outbox.forget();
    await readAgain().then(() => toast(message), () => {});
  } catch (e) {
    if (sent && !(e.status < 500)) outbox.forget();         // some of it may be done
    toast(e.status === 409 ? "A run is writing saints, so nothing was joined yet. Nothing is lost: your answers are saved. Press it again when the run is done."
      : `${sent ? "Not finished" : "Not started"}: ${e.message}. Your answers are kept; press it again.`, true);
  } finally { busy = false; document.body.style.cursor = ""; }
}

// ---- which of these is right? ----
const disputeText = d => d ? `${S[d.saint]?.name ?? d.saint}: ${words(d.kind)}` : "";
function disputePage(id) {
  const d = DISPUTE[id], sid = id.split(":")[0];
  if (!d) return gone("dispute", id, "This isn't asked any more. ", h("a", { href: "#/saint/" + sid }, "Everything about " + nameOf("saint", sid)));
  const s = S[d.saint], told = f => words(f.says.split(" · ").slice(1).join(" · ")) || words(f.kind);
  // The whole question in one answer. What a decision says besides the ruling stays in it: of a fact added by hand, the fact.
  // Where there is no ruling (null) an earlier one on that fact goes, so that it is asked again.
  const rule = (ruling, said) => answer("dispute", id, Object.fromEntries(d.facts.map(f => { const e = { ...d.rest[f.id], ...ruling(f) }; return [f.decided ?? "fact:" + f.id, Object.keys(e).length ? e : { undo: true }]; })), said);
  // "0304" and "0304-05-01" can both be right, so picking one doesn't reject the other.
  const pick = right => rule(f => f.id === right.id ? { status: "accepted", note: `Checked: the right one of ${d.facts.length}` }
    : d.agree[right.id].includes(f.id) ? { status: "accepted", note: `Checked: agrees with ${told(right)}` }
    : d.still[right.id].includes(f.id) ? null : d.stays[right.id].includes(f.id) ? d.earlier[f.id] : { status: "rejected", note: `Checked: ${told(right)} is right` }, told(right) + " is right");
  const list = (text, ids, more = () => "") => ids.length > 0 && h("p.small", {}, `${text}: ${d.facts.filter(x => ids.includes(x.id)).map(x => told(x) + more(x)).join("; ")}`);
  const along = f => [list("Accepted along with it, as it agrees", d.agree[f.id]), list("Asked again afterwards, as only one of them can be right", d.still[f.id]),
    list("Added by hand and left as they are, though only one of them can be right", d.stays[f.id], x => ` (${x.status})`)];
  return h("div.stack", {}, h("a", { href: "#/todo/disputed" }, "← To do"), h("h1", {}, `${s?.name ?? d.saint}: which ${words(d.kind)} is right?`),
    h("p", {}, h("a", { href: "#/saint/" + d.saint }, "Everything about them"), h("span.soft", {}, [s?.days.length > 0 && " · feast " + s.days.map(day).join(", "), s?.qid && " · " + s.qid])),
    h("section.card", {}, h("div", {}, d.facts.map((f, i) => h("div.fact", {}, h("div", {}, h("div.says", {}, told(f), f.as_written && ` · “${f.as_written}”`, f.calendar && ` (${f.calendar})`), along(f), about(f), evidence(f)),
      h("div.row", {}, f.status === "accepted" && chip("accepted", "accepted before"), key(i < 9 ? String(i + 1) : null, "This one", () => pick(f))))))),
    h("p.soft.small", {}, "Those that contradict the one you pick are rejected, with a note that says which one is right. “~” means about, “X” an unknown digit."),
    foot("dispute", id, key("l", "Leave it disputed", () => rule(() => ({ status: "disputed", note: "Checked: left as disputed" }), "Left as disputed"))));
}

// ---- whom an entry may mean ----
// One key only where the entry names one person.
function likelySaints(e, keep) {
  if (!e.leads.length || e.several) return null;
  return h("section.card", {}, h("h2", {}, "May be"), h("div", {}, e.leads.map((id, i) => { const s = S[id]; return h("div.fact", {}, h("div", {}, h("div.says", {}, h("a", { href: "#/saint/" + id }, nameOf("saint", id)), " ", s && chip(s.sainthood)),
    h("p.soft.small", {}, [s?.days.length ? "feast " + s.days.map(day).join(", ") : "no feast linked yet", s?.churches.map(cap).join(", "), s?.qid, id].filter(Boolean).join(" · "))), key(String(i + 1), "This one", () => keep([id]))); })));
}

// ---- a fact in words, as its section of a saint's page and a list to sign off show it ----
function factSays(f, s) {
  const who = id => id === s.id ? s.name : h("a", { href: "#/saint/" + id }, S[id]?.name ?? id), join = (...x) => x.filter(Boolean).join(" · ");
  switch (f.record) {
    case "commemoration_saint": return h("a", { href: "#/entry/" + f.commemoration }, f.entry_title);
    case "observance": return join(day(f.day), cap(f.church), cap(f.occasion));
    case "life_event": return join(cap(f.kind), f.date, f.calendar && `(${f.calendar})`, D.places.find(p => p.id === f.place)?.name, f.manner, f.as_written && `“${f.as_written}”`);
    case "veneration": return join(cap(f.church), words(f.veneration), words(f.title), f.glorified);
    case "classification": return cap(f.type);
    case "gender": return cap(f.value);
    case "role": return join(cap(f.role), f.office, (f.since || f.until) && `${f.since ?? "?"} to ${f.until ?? "?"}`);
    case "name": return join(f.text, f.kind !== "variant" && f.kind, f.language);
    case "link": return [who(f.person), ` ${tie(f.kind)} `, who(f.other_person)];
    case "authorship": return [h("a", { href: "#/work/" + f.work }, W[f.work]?.title ?? f.work), f.role !== "author" && ` · ${words(f.role)}`];
    default: return f.says;
  }
}

// ---- short saints, signed off a list at a time ----
// Kept while the page is open: boxes unticked, who was left out of a signed list, and the lists signed.
const SHORT = { off: new Set(), passed: new Set(), signed: [], group: 0 };

async function shortPage() {
  // A list that was taken back, or refused as a whole, is to do again, with the same ticks.
  SHORT.signed = SHORT.signed.filter(l => {
    if (!l.items.length || l.items.some(i => outbox.stateOf(i))) return true;
    for (const id of l.left) SHORT.passed.delete(id);
    return false;
  });
  // Not the ones signed a moment ago, which the data doesn't show yet.
  const open = (D.queues.find(q => q.id === "short")?.items ?? []).filter(id => !SHORT.passed.has(id) && !outbox.answerTo("saint", id));
  const saints = open.length ? await call("/saints/" + open.slice(0, 20).join(",")) : [];
  const left = [...SHORT.passed].filter(id => S[id] && S[id].state !== "checked" && !outbox.answerTo("saint", id));
  const look = left.length > 0 && h("button", { onclick: () => go("Left out of a list", "saint", left, 0) }, `Look at the ${n(left.length)} you left out`);
  const head = [h("a", { href: "#/todo" }, "← To do"), h("h1", {}, "Sign off short saints")];
  if (!saints.length) return h("div.stack", {}, head, h("p", {}, "No short saints are left to sign off here. ", h("a", { href: "#/todo" }, "Back to To do")), look && h("div", {}, look), foot("short", ""));

  const ticked = () => saints.filter(s => !SHORT.off.has(s.id));
  const label = () => ticked().length ? `Sign off ${n(ticked().length)} ticked` : "Sign off none, show the next";
  const button = key("a", label(), () => {
    if (show.at !== location.hash) return;                // the next list isn't drawn yet
    if (busy) return toast("Still saving the last change; then press again.");
    const group = ++SHORT.group, out = saints.filter(s => SHORT.off.has(s.id)).map(s => s.id);
    // One answer each, so that a saint that changed meanwhile is refused alone.
    const items = ticked().map(s => ({ kind: "saint", id: s.id, decisions: { [`checked:${s.id}`]: { facts: s.check } }, said: "Signed off", name: s.name, at: location.hash, group }));
    SHORT.signed.push({ items, left: out });
    for (const id of out) SHORT.passed.add(id);
    const day = items.length > 0 && pace.count("short", took(), items.length);
    for (const item of items) { item.counted = { day }; refusals.delete(`saint ${item.id}`); outbox.add(item); }
    toast(`Signed off ${n(items.length)}` + (out.length ? `, left out ${n(out.length)}` : ""));
    show.at = null; show();                               // from the top, and no key answers this list again
  }, true);
  // Every fact a sign-off says was seen, and nothing else: none rejected or only suggested.
  const card = s => {
    const tick = h("input", { type: "checkbox" }), refused = refusals.get(`saint ${s.id}`);
    tick.checked = !SHORT.off.has(s.id);
    tick.addEventListener("change", () => { SHORT.off[tick.checked ? "delete" : "add"](s.id); button.textContent = `${label()} (A)`; });
    if (refused) refused.seen = true;
    return h("section.card", {}, h("div.row", {}, h("label.row.tick", {}, tick, h("h2", {}, s.name)), h("span.soft.small", {}, `${s.kind} · ${s.id}`), s.state === "changed" && chip("changed"), h("a.small.push", { href: "#/saint/" + s.id }, "Their page")),
      refused && h("p.small", { role: "alert", style: "color:var(--critical)" }, `Your sign-off wasn’t saved: ${refused.reason}. This is how they are now.`),
      s.sainthood_note && h("p.small", {}, "Why: " + s.sainthood_note),
      h("div", {}, s.facts.filter(f => f.id in s.check).map(f => h("div.fact", {}, h("div", {},
        h("div.says", {}, h("span.soft", {}, `${KIND[f.record] ?? cap(f.record)}: `), factSays(f, s), f.record === "observance" && ` · ${f.entry_title}`),
        f.body && [h("p.life", {}, f.body), h("p.soft.small", {}, `${f.license} · ${f.attribution}`)], about(f), evidence(f)), chip(f.status, f.status === "accepted" ? "checked" : null)))));
  };
  return h("div.stack", {}, head, h("p.soft", {}, `${n(open.length)} to go. Untick what looks wrong: it stays unchecked, for a closer look afterwards.`),
    h("div.grid", {}, saints.map(card)), foot("short", "", button, look));
}

// ---- the front page: what to do next ----
const GROUP_TITLES = ["Blocks the release", "Who is who", "May be wrong", "Sign-off", "Books and topics", "The app", "Gaps"];
const LEVEL = { critical: "blocks or breaks", serious: "look soon", warning: "to decide", info: "to fill in" };
// The queues where one key's answer takes the item out. Only these say how long they take, and drop what is
// answered before the data shows it: elsewhere a sign-off would claim work that it doesn't do.
const ONE_KEY = /^(pairs|likely|unlinked|pages|people|disputed|changed|unchecked|short|ties:.*|topics|work_topics|read|works|works:.*|icons-changed|icons-unchecked|icons-undecided)$/;
const left = q => ONE_KEY.test(q.id) ? q.items.filter(id => !outbox.answerTo(q.kind, id)) : q.items;
const todayText = () => `Today: ${n(pace.answers)} ${pace.answers === 1 ? "answer" : "answers"}.`;
function queueRow(q) {
  const many = left(q).length;
  const time = ONE_KEY.test(q.id) ? pace.left(q.id === "short" ? "short" : q.kind, many) : null;     // a saint in a list takes less than on their page
  return h("a.queue", { href: queueLink(q) }, h("b", {}, n(many)), h("div", {}, h("h2", {}, q.title), h("p.soft.small", {}, q.why)),
    h("span", {}, chip(q.level, LEVEL[q.level]), time != null && h("span.soft.small", {}, `about ${span(time)} left`)));
}
// `fold`: groups 5 to 7 closed. Names that wait to be joined are part of "Who is who", whether or not pairs are left to answer.
function queueGroups(fold) {
  const never = D.overview.never_imported, rows = D.queues.filter(q => left(q).length);
  const cards = { 1: never.length > 0 && neverCard(never), 2: joinCard() }, shows = { 1: never.length > 0, 2: D.overview.joins > 0 || !!joinNow.said };
  const groups = GROUP_TITLES.map((title, i) => {
    const mine = rows.filter(q => q.group === i + 1), card = cards[i + 1];
    if (!mine.length && !shows[i + 1]) return card;                  // the join card, hidden until something waits
    const body = h("div.tight", {}, card, mine.map(queueRow));
    return fold && i > 3 ? h("details", {}, h("summary", {}, h("h2", {}, title)), body) : h("section.tight", {}, h("h2", {}, title), body);
  });
  return h("div.stack", {}, rows.length || shows[1] || shows[2] ? null : h("p", {}, "Nothing. Well done."), groups);
}
const neverCard = never => h("section.card.banner", { c: "var(--warning)" }, h("p", {}, h("b", {}, `${cap(never.join(" and "))} were never imported. `),
  "Importing after you sign off can undo sign-offs, so do it first: ", h("a", { href: "#/runners" }, "go to Runners"), "."));
// The short saints are read in lists, so that is where "next" leads while there are any.
const carryOn = q => pageOf[q.kind] && q.id !== "short" ? start(q.id) : void (location.hash = queueLink(q));
function checkNext() {
  const short = D.queues.find(q => q.id === "short" && left(q).length);
  if (short) carryOn(short); else start("unchecked");
}
function nextUp() {
  const next = D.queues.find(q => left(q).length);
  return h("div.stack", {}, banner(),
    next && h("div.row", {}, h("button.main", { onclick: () => carryOn(next) }, "Continue"), h("span", {}, `${next.title}: ${n(left(next).length)} to go`)),
    h("p.soft", {}, todayText()), queueGroups(true));
}
function banner() {
  const o = D.overview, r = o.release, lost = D.queues.find(q => q.id === "lost"), flagged = D.queues.find(q => q.id === "licenses");
  const blocked = D.error || lost || flagged;
  return h("section.card.banner", { c: blocked ? "var(--critical)" : "var(--good)" },
    h("div.row", {}, h("h2", {}, blocked ? "✕ The next release is blocked" : "✓ The next release would pass its checks"),
      h("a.push", { href: "#/release" }, "What would change")),
    D.error && h("p", {}, D.error.split("\n")[0]),
    o.books.damaged && h("p", {}, "The questions can't be read, which stops no release: " + o.books.damaged),
    lost && h("p", {}, `${n(lost.items.length)} saints of the last release would disappear. `, h("a", { href: "#/todo/lost" }, "See who")),
    flagged && h("p", {}, `Nobody knows the license of ${flagged.items.join(" and ")}. `, h("a", { href: "#/sources" }, "Choose to show or hold them")),
    h("p.soft.small", {}, `Last release ${n(r.last)} saints, next ${n(r.next)}.`));
}
function checkedCard() {
  const o = D.overview, all = o.sainthood.confirmed ?? 0, checked = o.state.checked ?? 0;
  const confirmed = more => url("saints", { sainthood: "confirmed", ...more });
  return h("section.card", {}, h("h2", {}, "Checked by you"), h("div.hero", {}, n(checked)), h("p.soft", {}, `of ${n(all)} confirmed saints, ${pct(checked, all)}`),
    segments([["Checked", checked, "var(--good)", confirmed({ state: "checked" })], ["Changed since", o.state.changed ?? 0, "var(--warning)", confirmed({ state: "changed" })],
      ["Not checked", o.state.unchecked ?? 0, "var(--edge)", confirmed({ state: "unchecked" })]]),
    h("div.row", {}, h("button.main", { onclick: checkNext }, "Check the next one"), h("button", { onclick: () => start("unchecked", true) }, "Surprise me")));
}
function needsCard() {
  return h("section.card", {}, h("div.row", {}, h("h2", {}, "Needs you most"), h("a.push", { href: "#/todo" }, "All of it")),
    h("div", {}, D.queues.filter(q => left(q).length).slice(0, 6).map(q => h("div.row", { style: "padding:5px 0" }, chip(q.level, n(left(q).length)), h("a", { href: queueLink(q) }, q.title)))));
}

// ---- insights: what matters, what lacks, what to trust; then the charts ----
// Asked for when the page is opened and something was saved since, not after every save: read() forgets the request.
let INSIGHTS, insightsAsked = null;
async function readInsights() {
  for (;;) {
    const asked = insightsAsked ??= call("/insights");       // whoever comes back meanwhile waits for the same one
    try { const got = await asked; if (asked === insightsAsked) return got; }
    catch (e) { if (asked === insightsAsked) insightsAsked = null; if (!insightsAsked) throw e; }
  }                                                          // the data changed meanwhile: ask again
}
async function insightsPage(id) {
  INSIGHTS = await readInsights();
  if (id) return todo(id, INSIGHTS.findings);
  const o = D.overview, all = o.sainthood.confirmed ?? 0;
  const confirmed = more => url("saints", { sainthood: "confirmed", ...more });
  const card = (title, sub, ...body) => h("section.card", {}, h("div", {}, h("h2", {}, title), sub && h("p.soft.small", {}, sub)), ...body);
  return h("div.stack", {}, h("h1", {}, "Insights"),
    h("div.tight", {}, INSIGHTS.findings.map(f => h("a.queue", { href: "#/insights/" + f.id }, h("b", {}, n(f.items.length)), h("div", {}, h("h2", {}, f.title), h("p.soft.small", {}, f.why))))),
    h("div.grid", {}, checkedCard(), needsCard()),
    h("div.grid", {}, centuryCard(card), trustCard(card)),
    h("div.tiles", {}, [["Confirmed saints", all, confirmed()], ["Candidates", o.sainthood.candidate, url("saints", { sainthood: "candidate" })],
      ["Not saints", o.sainthood.not_a_saint, url("saints", { sainthood: "not_a_saint" })], ["Calendar entries", D.entries.length, "#/entries"],
      ["Facts", o.facts, "#/facts"], ["Icons", D.icons.length, "#/icons"]].map(([t, v, href]) => h("a.tile", { href }, h("b", {}, n(v)), h("span", {}, t)))),
    h("div.grid", {},
      card("How complete confirmed saints are", "Click one to see who lacks it.", bars(o.fields.map(f => [f.title, f.have, confirmed({ missing: f.id }),
        `${f.title}: ${n(f.have)} have it, ${n(all - f.have)} don't`]), all)),
      card("Facts by kind", `${n(o.facts)} facts, ${n(o.status.accepted)} checked, ${n(o.status.disputed)} disputed, ${n(o.status.rejected)} rejected.`,
        h("div.scroll", {}, h("table", {}, h("thead", {}, h("tr", {}, ["Kind", "Not checked", "Checked", "Disputed", "Rejected"].map((t, i) => h(i ? "th.n" : "th", {}, t)))),
          h("tbody", {}, Object.entries(o.kinds).map(([k, c]) => h("tr", {}, h("td", {}, h("a", { href: url("facts", { kind: k }) }, KIND[k] ?? cap(k))),
            ["imported", "accepted", "disputed", "rejected"].map(s => h("td.n", {}, n(c[s])))))))))),
    h("div.grid", {}, calendar(),
      card("Kept by which tradition", "Confirmed saints; orthocal names a tradition, not a church.", segments([["Both", o.traditions.both, "var(--s1)"],
        ["Slavic only", o.traditions.slavic, "var(--s2)"], ["Greek only", o.traditions.greek, "var(--s3)"], ["Neither named", o.traditions.neither, "var(--edge)"]]),
        h("h3", {}, "Saints per church"), bars(o.churches.map(([c, v]) => [cap(c), v, confirmed({ church: c })]))),
      card("Where facts come from", "Citations per source.", bars(o.sources.map(([s, v]) => [s, v, url("facts", { source: s })])),
        h("h3", {}, "Sources behind each fact"), segments([["One", o.evidence[1] ?? 0, "var(--h1)"], ["Two", o.evidence[2] ?? 0, "var(--h2)"], ["Three or more", o.evidence[3] ?? 0, "var(--h4)"]])),
      card("Women and men", "By Wikidata; angels and groups are left out.", ["saints", "others"].map(k => { const g = o.gender[k]; return [h("h3", {}, k === "saints" ? "Confirmed saints" : "Everybody else"),
        segments([["Women", g.female ?? 0, "var(--s1)"], ["Men", g.male ?? 0, "var(--s2)"], ["Unknown", g.unknown ?? 0, "var(--edge)"]])]; })),
      o.ties.length > 0 && card("Ties between people", "A source is good enough when 95% of those checked are right.", h("table", {}, h("thead", {}, h("tr", {}, ["Source", "Ties", "Checked", "Right"].map((t, i) => h(i ? "th.n" : "th", {}, t)))),
        h("tbody", {}, o.ties.map(t => h("tr", {}, h("td", {}, t.checked < t.sample ? h("a", { href: "#/todo/ties:" + t.source }, t.source) : t.source), h("td.n", {}, n(t.all)), h("td.n", {}, `${t.checked} of ${t.sample}`), h("td.n", {}, t.checked ? pct(t.right, t.checked) : "–")))))),
      bookCard(card, o.books), questionCard(card, o.books),
      card("What is commemorated", "Entries by occasion; unspecified ones only name somebody.", bars(o.occasions.map(([k, v]) => [cap(k), v, url("entries", { occasion: k })]))),
      card("Icons", "Not in the data set yet; approved ones go to the app.", bars(Object.entries(o.icons).map(([k, v]) => [cap(LABEL[k] ?? k), v, url("icons", { state: k })])),
        h("h3", {}, "Licenses"), bars(o.licenses.map(([k, v]) => [k, v, url("icons", { license: k })]))),
      card("When each source was last read", "From the database as it was when this site started or a runner ended; restart it after an import from a terminal.",
        h("table", {}, h("tbody", {}, Object.entries(o.read).sort((a, b) => a[1] < b[1] ? -1 : 1).map(([s, d]) => h("tr", {}, h("td", {}, s), h("td.n", {}, d))))))));
}
function centuryCard(card) {
  const them = INSIGHTS.centuries, at = Object.fromEntries(them.map(c => [c.century, c])), last = Math.max(0, ...them.map(c => c.century));
  const th = c => c + (c > 3 && c < 21 ? "th" : ["th", "st", "nd", "rd"][c % 10] ?? "th"), count = (list, who) => list.reduce((a, c) => a + c[who], 0);
  // Every century, as an empty one says something too.
  const chart = who => bars([["Before Christ", count(them.filter(c => c.century < 0), who)], ...Array.from({ length: last }, (_, i) => [th(i + 1), at[i + 1]?.[who] ?? 0])]);
  return card("People per century", `By birth, or else by repose. Only ${n(count(them, "saints") + count(them, "others"))} of ${n(D.saints.length)} have a date that says which century.`,
    h("h3", {}, "Confirmed saints"), chart("saints"), h("h3", {}, "Everybody else"), chart("others"));
}
function trustCard(card) {
  const rows = INSIGHTS.reliability, judged = r => r.accepted + r.rejected;
  return card("How reliable each source is", "Facts you accepted or rejected, one by one or by signing off, and those still disputed. A fact with two sources counts for both. Rewordings and facts moved to somebody else don't count as wrong.",
    !rows.some(judged) && h("p", {}, "You haven't judged any fact yet."),
    rows.length > 0 && h("table", {}, h("thead", {}, h("tr", {}, ["Source", "Accepted", "Rejected", "Disputed", "Right"].map((t, i) => h(i ? "th.n" : "th", {}, t)))),
      h("tbody", {}, rows.map(r => h("tr", {}, h("td", {}, h("a", { href: url("facts", { source: r.source }) }, r.source)), ["accepted", "rejected", "disputed"].map(k => h("td.n", {}, n(r[k]))), h("td.n", {}, judged(r) < 20 ? "–" : pct(r.accepted, judged(r))))))),
    h("p.soft.small", {}, "A percentage only from 20 judged facts on."));
}
function bookCard(card, b) {
  return b.works > 0 && card("Books", `${n(b.works)} books by ${n(b.writers)} people; ${n(b.about)} have a topic, ${n(b.read)} can be read for free.`, h("h3", {}, "Books per author"), bars(b.authors.map(([id, v]) => [S[id]?.name ?? id, v, "#/saint/" + id])),
    h("h3", {}, "Women and men among the authors"), segments([["Women", b.gender.female ?? 0, "var(--s1)"], ["Men", b.gender.male ?? 0, "var(--s2)"], ["Unknown", b.gender.unknown ?? 0, "var(--edge)"]]),
    b.samples.length > 0 && h("table", {}, h("thead", {}, h("tr", {}, ["Source", "Books", "Checked", "Right"].map((t, i) => h(i ? "th.n" : "th", {}, t)))),
      h("tbody", {}, b.samples.map(t => h("tr", {}, h("td", {}, t.checked < t.sample ? h("a", { href: "#/todo/works:" + t.source }, t.source) : t.source), h("td.n", {}, n(t.all)), h("td.n", {}, `${t.checked} of ${t.sample}`), h("td.n", {}, t.checked ? pct(t.right, t.checked) : "–"))))));
}
function questionCard(card, b) {
  const s = b.score;
  if (b.damaged) return card("Questions the books answer", "", h("p", {}, chip("critical", "can't be read"), " " + b.damaged));
  return card("Questions the books answer", "Only topics you approved and facts nobody doubts count.", h("div.hero", {}, `${n(s.passed)} of ${n(s.of)}`),
    s.approved < s.of && h("p", {}, chip("warning", "provisional"), ` ${n(s.of - s.approved)} of the ${n(s.of)} questions aren't approved by you yet (dataset/questions.jsonl).`),
    h("p.soft.small", {}, b.held_out.of ? `Held out: ${n(b.held_out.passed)} of ${n(b.held_out.of)}.` : "No held-out questions yet: ten are for you to write, without showing them to whoever drafts topics."),
    h("details", {}, h("summary", {}, "Each question"), s.rows.map(r => h("p.small", {}, r.passed ? "✓ " : "✕ ", r.question, h("span.soft", {}, ` ${r.found.join(", ") || "no topic found"}${r.book ? `; book in place ${r.book}` : "; no expected book"}`)))),
    b.without.length > 0 && h("details", {}, h("summary", {}, `Topics without books: ${n(b.without.length)}`), h("p.small", {}, b.without.map((t, i) => [i ? ", " : "", h("a", { href: "#/topic/" + t }, TOPIC[t]?.name ?? t)]))));
}
