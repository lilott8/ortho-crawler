// The waiting list of answers on the audit pages. An answer is saved in the background while the next
// question is on screen; none may get lost. Plain script, loaded before the one in audit.html; no DOM here,
// so that test_outbox.py can run it.
"use strict";

// The site looked at the answer and said no. Any other error: try again.
class Refused extends Error {}

// Whether `a` answers everything that `b` did.
const covers = (a, b) => Object.keys(b.item.decisions).every(k => k in a.item.decisions);

// post(decisions) -> what each key said before; posting that takes the save back.
// An item is {kind, id, decisions, said, group}; those with one `group` are undone together.
class Outbox {
  // {item, state: waiting, sending or saved, before, over: answers it replaced before they were saved,
  //  taken: being undone, stays: can't be undone, read: the page's data has it}, oldest first.
  #log = [];
  #batch = null;                        // what the next save takes, until it starts
  #turns = Promise.resolve();           // saves and undos, one after the other
  #again = null;                        // ends the pause before the next try
  #fails = new Set();                   // whoever waits in settled()
  problem = null;                       // why the last try failed, while answers wait for the next

  constructor(post, { changed, refused, saved, retry = 3000 }) {
    this.post = post; this.tell = { changed, refused, saved }; this.retry = retry;
  }

  add(item) {
    const now = { item, state: "waiting", before: {}, over: [] };
    for (const old of this.#log.filter(r => r.state !== "saved" && !r.taken && covers(now, r))) {
      now.over.push(...old.over, old);
      if (old.state === "waiting") this.#drop([old]);       // the last answer counts
    }
    this.#log.push(now);
    this.#queue(now);
    this.#tell("changed");
  }

  // Something saved elsewhere on the page, so that undo doesn't pass over it.
  note(item, before) { this.#log.push({ item, state: "saved", before, over: [], read: true }); this.#tell("changed"); }

  // After a join: nothing before it can be undone.
  forget() { for (const r of this.#log) r.stays = true; this.#tell("changed"); }

  // Takes back the last answer, or its whole group, and returns the items; null if there is none.
  // Throws if the site refuses (the answer stands for good) or can't be reached (undo may be tried again).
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
      const saved = this.#log.filter(r => all.has(r) && r.state === "saved");     // the rest was refused, or never sent
      const back = Object.assign({}, ...saved.toReversed().map(r => r.before));   // the earliest counts
      try {
        if (saved.length) {
          const was = await this.post(back);
          if (saved.some(r => r.unsure) && JSON.stringify(was) === JSON.stringify(back))
            throw new Refused("the site went away while it was saved, so what was decided before isn't known. Answer it again instead");
        }
      } catch (e) {
        for (const r of all) {
          r.taken = false; r.stays = e instanceof Refused;
          if (r.state === "waiting") this.#log.slice(this.#log.indexOf(r) + 1).some(x => !x.taken && covers(x, r)) ? this.#drop([r]) : this.#queue(r);
        }
        this.#tell("changed");
        throw e;
      }
      this.#drop(all);
      this.#tell("changed");
      if (saved.length) await this.#read();
      return items;
    });
  }

  // Answers not saved yet, those being saved or undone included: closing the page now would lose something.
  get waiting() { return this.#log.filter(r => r.state !== "saved" || r.taken).length; }
  get canUndo() { return !!this.#last(); }

  // What was answered to a question, as long as the page's data doesn't show it.
  answerTo(kind, id) { return this.#log.findLast(r => !r.taken && !r.read && r.item.kind === kind && r.item.id === id)?.item; }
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
    try { before = await this.#reach(some); }
    catch (e) {
      if (some.length > 1) { const half = some.length >> 1; await this.#send(some.slice(0, half)); return this.#send(some.slice(half)); }
      const [bad] = some, later = this.#log.slice(this.#log.indexOf(bad) + 1);
      this.#drop(some);
      if (!bad.taken && !later.some(r => !r.taken && covers(r, bad))) this.#tell("refused", bad.item, e.message);
      return;
    }
    for (const r of some) {
      r.state = "saved";
      r.before = Object.fromEntries(Object.keys(r.item.decisions).map(k => [k, before[k]]));
    }
  }

  // Tries until the site answers. The same answers each time: nobody knows whether they arrived.
  async #reach(some) {
    for (;;) {
      try { const before = await this.post(Object.assign({}, ...some.map(r => r.item.decisions))); this.problem = null; return before; }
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
