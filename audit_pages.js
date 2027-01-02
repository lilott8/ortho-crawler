// Questions of the audit site: two names that may be one saint, accounts that disagree, and whom an entry means.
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
  // Also where there is no ruling (null): an earlier one on that fact goes.
  const rule = (ruling, said) => answer("dispute", id, Object.fromEntries(d.facts.map(f => { const e = { ...d.rest[f.id], ...ruling(f) }; return [f.decided ?? "fact:" + f.id, Object.keys(e).length ? e : { undo: true }]; })), said);
  // "0304" and "0304-05-01" can both be right, so picking one doesn't reject the other.
  const pick = right => rule(f => f.id === right.id ? { status: "accepted", note: `Checked: the right one of ${d.facts.length}` }
    : d.agree[right.id].includes(f.id) ? { status: "accepted", note: `Checked: agrees with ${told(right)}` }
    : d.still[right.id].includes(f.id) ? null : { status: "rejected", note: `Checked: ${told(right)} is right` }, told(right) + " is right");
  const list = (text, ids) => ids.length > 0 && h("p.small", {}, `${text}: ${d.facts.filter(x => ids.includes(x.id)).map(told).join("; ")}`);
  const along = f => [list("Accepted along with it, as it agrees", d.agree[f.id]), list("Asked again afterwards, as only one of them can be right", d.still[f.id])];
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
