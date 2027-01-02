// The waiting list of answers on the audit pages. An answer is saved in the background while the next
// question is on screen; none may get lost. Plain script, loaded before the one in audit.html; no DOM here,
// so that tests/test_outbox.py can run it.
"use strict";

// The site looked at the answer and said no. Any other error: try again.
class Refused extends Error {}

// Whether `a` answers everything that `b` did, or something of it.
const covers = (a, b) => Object.keys(b.item.decisions).every(k => k in a.item.decisions);
const shares = (a, b) => Object.keys(b.item.decisions).some(k => k in a.item.decisions);

// post(decisions, again, undo) -> {before, saved}: what each key said before, and what it says now, in the site's words.
// Posting `before` takes the save back. `again`: an earlier try may have arrived without our hearing of it. Then `before` is
// null for a key that said the same already: what was before isn't known. `undo`, when taking back: {expect, items}; the site
// refuses if a key doesn't say what `expect` has, as it was answered again elsewhere then.
// An item is {kind, id, decisions, said, group}; those with one `group` are undone together, and share no key.
class Outbox {
  // {item, state: waiting, sending or saved, before, over: answers it replaced before they were saved,
  //  taken: being undone, stays: can't be undone, read: the page's data has it}, oldest first.
  #log = [];
  #batch = null;                        // what the next save takes, until it starts
  #turns = Promise.resolve();           // saves and undos, one after the other
  #again = null;                        // ends the pause before the next try
  #fails = new Set();                   // whoever waits in settled()
  #says = {};                           // key -> what it says since we last saved it
  problem = null;                       // why the last try failed, while answers wait for the next

  constructor(post, { changed, refused, saved, retry = 3000 }) {
    this.post = post; this.tell = { changed, refused, saved }; this.retry = retry;
  }

  // Two questions must share either all their keys or none, so that the answer to one never takes back half of another.
  // So a dispute is everything at odds about one event of one saint.
  add(item) {
    const now = { item, state: "waiting", before: {}, over: [] };
    const between = [];                 // share a key, but stay answers of their own
    for (const old of this.#log.filter(r => r.state !== "saved" && !r.taken && shares(now, r)).reverse()) {
      if (!covers(now, old) || between.some(r => shares(r, old))) { between.push(old); continue; }
      now.over.push(...old.over, old);
      if (old.state === "waiting") this.#drop([old]);       // the last answer counts
    }
    this.#log.push(now);
    this.#queue(now);
    this.#tell("changed");
  }

  // Something saved elsewhere on the page, so that undo doesn't pass over it.
  note(item, before, saved) { Object.assign(this.#says, saved); this.#log.push({ item, state: "saved", before, over: [], read: true }); this.#tell("changed"); }

  // After a join or a run: nothing before it can be undone. An undo under way goes on, as the site decides about it.
  forget() { for (const r of this.#log) if (!r.taken) r.stays = true; this.#tell("changed"); }

  // Takes back the last answer, or its whole group, and returns the items; null if there is none. `stand` of that list:
  // those that stand, and `why`. Throws Refused, with `stand`, if all of them stand for good; another error if the site
  // can't be reached (undo may be tried again).
  async undo() {
    const last = this.#last(); if (!last) return null;
    const { group } = last.item, mine = group == null ? [last] : this.#log.filter(r => !r.taken && !r.stays && r.item.group === group);
    const all = new Set(mine.flatMap(r => [...r.over, r]).filter(r => this.#log.includes(r) && !r.taken));
    const items = mine.map(r => r.item);
    for (const r of all) r.taken = true;
    if ([...all].every(r => r.state === "waiting")) { this.#drop(all); this.#tell("changed"); return items; }
    this.#batch = null;                 // what is answered from now on is saved after this
    this.#tell("changed");
    return this.#turn(async () => {
      // For each answer, what was before it and those it replaced: the earliest counts. The rest was refused, or never sent.
      const before = new Map(mine.map(r => [r, Object.assign({}, ...this.#log.filter(x => x.state === "saved" && (x === r || r.over.includes(x))).toReversed().map(x => x.before))]));
      const unknown = mine.filter(r => Object.values(before.get(r)).includes(null));
      this.#stand(unknown);
      let going = mine.filter(r => !r.stays), posted = false;
      const left = r => (this.#log.findLast(x => x === r || r.over.includes(x)) ?? r).item, no = [];
      // As with a refused save: in halves, until those that can't be taken back are alone.
      const takeBack = async some => {
        const back = Object.assign({}, ...some.toReversed().map(r => before.get(r))), keys = Object.keys(back);
        if (!keys.length) return;
        try {
          const { saved } = await this.post(back, false, { expect: Object.fromEntries(keys.map(k => [k, this.#says[k]])), items: some.map(r => r.item) });
          Object.assign(this.#says, saved); posted = true;
        } catch (e) {
          if (!(e instanceof Refused)) throw e;
          if (some.length < 2) return void no.push([some[0], e]);
          const half = some.length >> 1; await takeBack(some.slice(0, half)); await takeBack(some.slice(half));
        }
      };
      const lost = "the site went away while it was saved, so what was decided before isn't known";
      try {
        if (!going.length) throw new Refused(unknown.length ? lost : "a later answer to the same question stands");
        // The undo of a later answer didn't get through: this one would wipe it out.
        if (this.#log.some((y, i) => y.state === "saved" && !all.has(y) && this.#log.slice(0, i).some(x => all.has(x) && !x.stays && shares(x, y))))
          throw new Error("the undo before this one didn't get through");
        await takeBack(going);
        if (no.length === going.length) throw no[0][1];
      } catch (e) {
        if (e instanceof Refused) { this.#stand(mine); e.stand = mine.map(left); }
        else for (const r of unknown) r.stays = false;        // told when it is tried again
        this.#release(all);
        throw e;
      }
      this.#stand(no.map(([r]) => r));
      going = going.filter(r => !r.stays);
      const stand = mine.filter(r => r.stays).map(left), why = [...new Set([...unknown.length ? [lost] : [], ...no.map(([, e]) => e.message)])].join("; ");
      const done = new Set(going.flatMap(r => [...r.over, r]));
      this.#drop(done);
      this.#release([...all].filter(r => !done.has(r)));
      if (posted) await this.#read();
      return Object.assign(going.map(r => r.item), { stand, why });
    });
  }

  // Answers not saved yet, those being saved or undone included: closing the page now would lose something.
  get waiting() { return this.#log.filter(r => r.state !== "saved" || r.taken).length; }
  get canUndo() { return !!this.#last(); }

  // What was answered to a question, as long as the page's data doesn't show it.
  answerTo(kind, id) { return this.#log.findLast(r => !r.taken && !r.read && r.item.kind === kind && r.item.id === id)?.item; }
  // Whether an answer that stands is counted as `counted`.
  holds(counted) { return this.#log.some(r => !r.taken && r.item.counted === counted); }
  // "waiting" or "saved"; null if it was undone, refused or replaced.
  stateOf(item) { const r = this.#log.find(r => r.item === item && !r.taken); return !r ? null : r.state === "saved" ? "saved" : "waiting"; }

  // Resolves once nothing waits; rejects as soon as the site can't be reached.
  settled() {
    return new Promise((done, fail) => {
      const look = turns => turns.then(() => { if (turns !== this.#turns) return look(this.#turns); this.#fails.delete(fail); done(); });
      this.#fails.add(fail);
      look(this.#turns);
      this.#again?.();
    });
  }

  #last() { return this.#log.findLast(r => !r.taken && !r.stays); }
  #drop(some) { const gone = new Set(some); this.#log = this.#log.filter(r => !gone.has(r)); }
  // These stand for good, and so do earlier answers on the same keys: undoing those would wipe these out.
  #stand(some) {
    for (const r of some) r.stays = true;
    const standing = [...some];
    for (const r of this.#log.toReversed()) if (r.stays || standing.some(x => shares(x, r))) { r.stays = true; standing.push(r); }
  }
  // Not undone after all. What was still waiting is sent, unless a later answer replaced it.
  #release(some) {
    for (const r of some) {
      r.taken = false;
      if (r.state !== "waiting") continue;
      if (this.#log.slice(this.#log.indexOf(r) + 1).some(x => !x.taken && covers(x, r))) this.#drop([r]); else this.#queue(r);
    }
    this.#tell("changed");
  }
  // A page that fails to draw must not stop the saving.
  async #tell(what, ...args) { try { await this.tell[what](...args); return true; } catch (e) { console.error(e); return false; } }
  #turn(job) { const turn = this.#turns.then(job); this.#turns = turn.catch(() => {}); return turn; }

  #queue(answer) {
    if (!this.#batch) {
      const batch = this.#batch = [];
      this.#turn(async () => {
        if (this.#batch === batch) this.#batch = null;
        const now = this.#log.filter(r => batch.includes(r) && r.state === "waiting" && !r.taken);
        if (!now.length) return;
        for (const r of now) r.state = "sending";
        await this.#send(now);
        this.#tell("changed");
        await this.#read();
      });
    }
    this.#batch.push(answer);
  }

  // A refused save is split in halves until the bad answers are alone.
  async #send(some) {
    let before;
    try { const reply = await this.#reach(some); before = reply.before; Object.assign(this.#says, reply.saved); }
    catch (e) {
      if (some.length > 1) { const half = some.length >> 1; await this.#send(some.slice(0, half)); return this.#send(some.slice(half)); }
      const [bad] = some, later = this.#log.slice(this.#log.indexOf(bad) + 1);
      this.#drop(some);
      if (!bad.taken && !later.some(r => !r.taken && covers(r, bad))) this.#tell("refused", bad.item, e.message);
      return;
    }
    const said = {};                    // by an earlier answer of the same save
    for (const r of some) {
      r.state = "saved";
      r.before = Object.fromEntries(Object.keys(r.item.decisions).map(k => [k, said[k] ?? before[k]]));
      Object.assign(said, r.item.decisions);
    }
  }

  // Tries until the site answers. The same answers each time: nobody knows whether they arrived.
  async #reach(some) {
    for (;;) {
      try { const reply = await this.post(Object.assign({}, ...some.map(r => r.item.decisions)), some.some(r => r.unsure)); this.problem = null; return reply; }
      catch (e) {
        if (e instanceof Refused) { this.problem = null; throw e; }
        this.problem = e.message;
        for (const r of some) r.unsure = true;
        for (const fail of this.#fails) fail(e);
        this.#fails.clear();
        this.#tell("changed");
        await new Promise(go => { this.#again = go; setTimeout(go, this.retry); });
        this.#again = null;
      }
    }
  }

  async #read() {
    const saved = this.#log.filter(r => r.state === "saved");
    if (await this.#tell("saved")) for (const r of saved) r.read = true;
    this.#tell("changed");
  }
}

// ---- pace: how many answers today, and how long they take. Kept in this browser only. ----
// An extra that must never stop an answer: storage may be missing, full or damaged.
class Pace {
  #data = null;
  #unkept = false;                      // the last write failed, so what is in memory is newer

  // `store`: () -> localStorage, as even asking for it can throw. `today`: () -> the local day.
  constructor(store, today) { this.store = store; this.today = today; }

  // `n` answers of a kind, given in `seconds` together. A time counts as a minute at most: the page may have been left open.
  // Returns the day, to take an answer back from.
  count(kind, seconds, n = 1) {
    const d = this.#read(), day = this.today(), each = Math.min(60, Math.max(0, seconds / n) || 0);
    const times = { ...d.times, [kind]: [...d.times[kind] ?? [], ...Array(n).fill(each)].slice(-50) };
    this.#write({ day, count: (d.day === day ? d.count : 0) + n, times });
    return day;
  }
  // Counts an answer as it is given to `box`. Given anew before the data showed the last one, it is that one still.
  answered(box, item, seconds) { item.counted = box.answerTo(item.kind, item.id)?.counted ?? { day: this.count(item.kind, seconds) }; }
  // An answer that was refused or taken back stops counting, unless another that was one with it stands.
  gone(box, { counted }) { if (counted?.day && !box.holds(counted)) { this.uncount(counted.day); counted.day = null; } }
  uncount(day) { const d = this.#read(); if (d.day === day && d.count) this.#write({ ...d, count: d.count - 1 }); }
  get answers() { const d = this.#read(); return d.day === this.today() ? d.count : 0; }
  // About how many seconds `many` more take, from the median; null before 20 answers of the kind.
  left(kind, many) {
    const t = [...this.#read().times[kind] ?? []].sort((a, b) => a - b), half = t.length >> 1;
    return t.length < 20 ? null : many * (t.length % 2 ? t[half] : (t[half - 1] + t[half]) / 2);
  }

  #read() {
    if (!this.#unkept) try {             // read again each time: another tab counts too
      const d = JSON.parse(this.store().getItem("pace"));
      const times = Object.fromEntries(Object.entries(d.times).filter(([, t]) => Array.isArray(t)).map(([k, t]) => [k, t.filter(Number.isFinite).slice(-50)]));
      return this.#data = { day: d.day, count: Number.isInteger(d.count) && d.count > 0 ? d.count : 0, times };
    } catch {}                          // none yet, or it can't be read
    return this.#data ??= { day: "", count: 0, times: {} };
  }
  #write(d) {
    this.#data = d;
    try { this.store().setItem("pace", JSON.stringify(d)); this.#unkept = false; } catch { this.#unkept = true; }
  }
}
