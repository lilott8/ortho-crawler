#!/usr/bin/env python3
"""Offline checks of the audit pages' waiting list (audit_queue.js), run in node."""

import os
import shutil
import subprocess

HERE = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "ortho", "review")

CHECKS = r"""
const assert = require("node:assert/strict");
const NONE = { undo: true }, tick = (ms = 0) => new Promise(go => setTimeout(go, ms));

// A site like ours: refuses a whole save for one bad answer, and replies what each key said before.
// While `hold` is set, a save waits for `go()`.
function make({ bad = {}, hold = false, had = {} } = {}) {
  const t = { file: { ...had }, posts: [], undos: [], told: [], reads: 0, hold, down: 0, after: 0, error: null, bad };
  let open = [];
  t.go = async () => { open.splice(0).forEach(go => go()); await tick(); };
  const post = async (decisions, again, undo) => {
    t.posts.push(decisions); t.undos.push(undo);
    if (t.hold) await new Promise(go => open.push(go));
    if (t.error) throw new Error(t.error);
    if (t.down) { t.down--; throw new Error("can't be reached"); }
    for (const k of Object.keys(decisions)) if (t.bad[k] && !(t.bad[k] === "undo" && !decisions[k].undo)) throw new Refused("bad " + k);
    const says = k => JSON.stringify(t.file[k] ?? NONE);
    for (const [k, was] of Object.entries(undo?.expect ?? {})) if (says(k) !== JSON.stringify(was) && says(k) !== JSON.stringify(decisions[k])) throw new Refused("answered again elsewhere");
    const before = Object.fromEntries(Object.keys(decisions).map(k => {
      const was = t.file[k] ?? NONE;       // as Site.save: null when a repeated save may have been the first to say it
      return [k, again && JSON.stringify(was) === JSON.stringify(decisions[k]) ? null : was];
    }));
    // As Site.save, which adds the day of a sign-off.
    const saved = Object.fromEntries(Object.entries(decisions).map(([k, d]) => [k, t.day && !d.undo && !d.on ? { ...d, on: t.day } : d]));
    for (const [k, d] of Object.entries(saved)) if (d.undo) delete t.file[k]; else t.file[k] = d;
    if (t.after) { t.after--; throw new Error("gone before it replied"); }
    return { before, saved };
  };
  t.box = new Outbox(post, { changed() {}, refused: (item, why) => t.told.push([item.id, why]), saved: async () => { t.reads++; }, retry: 5 });
  t.add = (k, v = "yes", more) => t.box.add({ kind: "tie", id: k, decisions: { [k]: { v } }, said: v, ...more });
  return t;
}
const ids = items => items.map(i => i.id);

const checks = {
  async "answers given during a save go out together in the next one"() {
    const t = make({ hold: true });
    t.add("a"); await tick();
    t.add("b"); t.add("c"); t.add("d");
    assert.equal(t.box.waiting, 4);
    await t.go();
    assert.deepEqual(t.posts.map(p => Object.keys(p)), [["a"], ["b", "c", "d"]]);
    assert.equal(t.box.waiting, 3);
    await t.go(); await t.box.settled();
    assert.equal(t.box.waiting, 0); assert.equal(t.reads, 2);
  },
  async "one bad answer of eight is found, the others are saved"() {
    const t = make({ bad: { k5: true } });
    for (let i = 1; i <= 8; i++) t.add("k" + i);
    await t.box.settled();
    assert.deepEqual(Object.keys(t.file).sort(), ["k1", "k2", "k3", "k4", "k6", "k7", "k8"]);
    assert.deepEqual(t.told, [["k5", "bad k5"]]);
    assert.equal(t.box.waiting, 0);
    assert.deepEqual(ids(await t.box.undo()), ["k8"]);
  },
  async "undo of a waiting answer posts nothing"() {
    const t = make({ hold: true });
    t.add("a"); await tick(); t.add("b");
    assert.deepEqual(ids(await t.box.undo()), ["b"]);
    await t.go(); await t.box.settled();
    assert.equal(t.posts.length, 1); assert.deepEqual(t.file, { a: { v: "yes" } });
  },
  async "undo during its save waits, then posts what was before"() {
    const t = make({ hold: true, had: { a: { v: "old" } } });
    t.add("a"); await tick();
    const undone = t.box.undo(); await tick();
    assert.equal(t.posts.length, 1);
    assert.equal(t.box.waiting, 1, "closing the page now would leave the answer standing");
    await t.go(); await t.go();
    assert.deepEqual(ids(await undone), ["a"]);
    assert.deepEqual(t.posts[1], { a: { v: "old" } }); assert.equal(t.box.waiting, 0);
  },
  async "undo after the save posts what was before, one answer at a time"() {
    const t = make({ had: { b: { v: "old" } } });
    t.add("a"); await t.box.settled(); t.add("b"); await t.box.settled();
    await t.box.undo(); assert.deepEqual(t.file, { a: { v: "yes" }, b: { v: "old" } });
    await t.box.undo(); assert.deepEqual(t.posts.at(-1), { a: NONE });
    assert.equal(await t.box.undo(), null);
  },
  async "answered twice while waiting: the last one is sent, undo goes back before both"() {
    const t = make({ hold: true, had: { a: { v: "old" } } });
    t.add("x"); await tick(); t.add("a", "first"); t.add("a", "second");
    assert.equal(t.box.waiting, 2);
    t.hold = false; await t.go(); await t.box.settled();
    assert.deepEqual(t.posts.slice(1), [{ a: { v: "second" } }]);
    await t.box.undo(); assert.deepEqual(t.file.a, { v: "old" });
    assert.deepEqual(ids(await t.box.undo()), ["x"]);
  },
  async "answered again during the first save: undo goes back before both"() {
    for (const early of [true, false]) {         // undone before, or after, the second one is saved
      const t = make({ hold: true, had: { a: { v: "old" } } });
      t.add("a", "first"); await tick(); t.add("a", "second");
      t.hold = false;
      const undone = early && t.box.undo();
      await t.go(); await t.box.settled();
      if (!early) assert.deepEqual(t.file.a, { v: "second" });
      assert.deepEqual(ids(await (undone || t.box.undo())), ["a"]);
      assert.deepEqual(t.file.a, { v: "old" }); assert.equal(await t.box.undo(), null);
    }
  },
  async "a second answer that is refused leaves the first one, which can be undone"() {
    const w = make({ hold: true }); w.add("a", "first"); await tick(); w.add("a", "second");
    await w.go(); w.bad.a = true; w.hold = false; await w.go(); await w.box.settled();
    assert.deepEqual(w.file.a, { v: "first" }); assert.deepEqual(w.told, [["a", "bad a"]]);
    w.bad = {}; await w.box.undo(); assert.deepEqual(w.file, {});
  },
  async "a refused answer that was replaced meanwhile isn't told"() {
    const t = make({ hold: true, bad: { a: true } });
    t.add("a", "first"); await tick(); t.add("a", "second");
    await t.go(); t.bad = {}; t.hold = false; await t.go(); await t.box.settled();
    assert.deepEqual(t.told, []);
  },
  async "answered again after undo: the new answer is saved last"() {
    const t = make({ hold: true });
    t.add("a", "first"); await tick(); t.add("b");
    t.box.undo(); const undone = t.box.undo(); t.add("a", "second");
    t.hold = false; await t.go(); await undone; await t.box.settled();
    assert.deepEqual(t.file, { a: { v: "second" } });
    await t.box.undo(); assert.deepEqual(t.file, {});
  },
  async "nothing is lost while the site can't be reached"() {
    const t = make(); t.down = 2;
    t.add("a"); await tick(1); t.add("b");
    assert.equal(t.box.waiting, 2); assert.ok(t.box.problem);
    await assert.rejects(t.box.settled(), /reached/);
    assert.equal(t.box.waiting, 2);
    await tick(30);
    assert.equal(t.box.waiting, 0); assert.equal(t.box.problem, null);
    assert.deepEqual(Object.keys(t.file), ["a", "b"]); assert.deepEqual(t.told, []);
  },
  async "a damaged file is no refusal: everything waits, and the reason shows"() {
    const t = make(); t.error = "line 7 is damaged";
    t.add("a"); t.add("b"); await tick(15);
    assert.equal(t.box.waiting, 2); assert.equal(t.box.problem, "line 7 is damaged"); assert.deepEqual(t.told, []);
    t.error = null; await t.box.settled().catch(() => tick(20));
    assert.deepEqual(Object.keys(t.file), ["a", "b"]);
  },
  async "saved, but the site went away before it said so: undo doesn't claim to have worked"() {
    const t = make(); t.after = 1;
    t.add("a"); await tick(30);
    assert.equal(t.box.waiting, 0); assert.deepEqual(t.file, { a: { v: "yes" } });
    await assert.rejects(t.box.undo(), /isn't known/);
  },
  async "a lost reply, and the question answered again meanwhile: the last answer stands, and undo says so"() {
    for (const early of [true, false]) {
      const t = make({ hold: true, had: { a: { v: "old" } } }); t.after = 1;
      t.add("a", "first"); await tick(); t.add("a", "second");
      const undone = early && t.box.undo(); if (undone) undone.catch(() => {});
      t.hold = false; await t.go(); await tick(20); await t.box.settled();
      await assert.rejects(undone || t.box.undo(), e => e instanceof Refused && /isn't known/.test(e.message) && e.stand[0].said === "second");
      await t.box.settled(); assert.deepEqual(t.file.a, { v: "second" });
      assert.equal(await t.box.undo(), null);
    }
  },
  async "a lost reply in a group: only that answer stands, and undo names it"() {
    const t = make(); t.after = 1;
    t.add("a", "yes", { group: 1 }); await tick(1); t.add("b", "yes", { group: 1 });
    await tick(30); await t.box.settled();
    const items = await t.box.undo();
    assert.deepEqual([ids(items), ids(items.stand)], [["b"], ["a"]]);
    assert.deepEqual(Object.keys(t.file), ["a"]); assert.equal(await t.box.undo(), null);
  },
  async "never reached the site at first: what was before is known"() {
    const t = make({ had: { a: { v: "old" } } }); t.down = 2;
    t.add("a"); await tick(40); await t.box.undo(); assert.deepEqual(t.file.a, { v: "old" });
  },
  async "answers that share some keys are undone one by one"() {
    for (const late of [false, true]) {          // saved together, or the second one added during the first save
      const t = make({ hold: true, had: { a: { v: "old" }, b: { v: "old" } } });
      const two = { kind: "x", id: "1", said: "two", decisions: { a: { v: 1 }, b: { v: 1 } } }, one = { kind: "x", id: "2", said: "one", decisions: { a: { v: 2 } } };
      t.box.add(two); if (late) await tick();
      t.box.add(one); t.hold = false; await tick(); await t.go(); await t.box.settled();
      assert.deepEqual(t.file, { a: { v: 2 }, b: { v: 1 } });
      assert.equal((await t.box.undo())[0].said, "one"); assert.deepEqual(t.file, { a: { v: 1 }, b: { v: 1 } });
      await t.box.undo(); assert.deepEqual(t.file, { a: { v: "old" }, b: { v: "old" } });
    }
    // Small, both, small again: the last one goes back to what the middle one said, not to before the first.
    const t = make({ hold: true }), say = (v, ...keys) => t.box.add({ kind: "x", id: v, said: v, decisions: Object.fromEntries(keys.map(k => [k, { v }])) });
    say("1", "a"); await tick(); say("2", "a", "b"); say("3", "a");
    t.hold = false; await t.go(); await t.box.settled();
    await t.box.undo(); assert.deepEqual(t.file, { a: { v: "2" }, b: { v: "2" } });
    await t.box.undo(); assert.deepEqual(t.file, {}); assert.equal(await t.box.undo(), null);
  },
  async "undo takes back a whole group, saved or not"() {
    const t = make({ hold: true });
    t.add("z"); await tick(); await t.go();
    t.add("a", "yes", { group: 1 }); await tick(); t.add("b", "yes", { group: 1 }); t.add("c", "yes", { group: 1 });
    const undone = t.box.undo(); t.hold = false; await t.go();
    assert.deepEqual(ids(await undone), ["a", "b", "c"]);
    assert.deepEqual(Object.keys(t.file), ["z"]);
    assert.ok(t.posts.every(p => !("b" in p)));
    assert.deepEqual(ids(await t.box.undo()), ["z"]);
  },
  async "a refused undo is thrown, the answer stands, and the one before can still be undone"() {
    const t = make();
    t.add("a"); t.add("b"); await t.box.settled();
    t.bad.b = "undo";
    await assert.rejects(t.box.undo(), e => e instanceof Refused && e.message === "bad b");
    assert.ok(t.file.b); assert.equal(t.box.waiting, 0);
    assert.deepEqual(ids(await t.box.undo()), ["a"]);
  },
  async "a refused undo keeps the earlier answers to the same question too"() {
    for (const quick of [false, true]) {         // U twice in a row, or only after the refusal
      const t = make({ had: { a: { v: "old" } } });
      t.add("z"); await t.box.settled(); t.add("a", "first"); await t.box.settled(); t.add("a", "second"); await t.box.settled();
      const real = t.box.post; t.box.post = (d, ...more) => d.a ? Promise.reject(new Refused("no")) : real(d, ...more);
      const undone = t.box.undo(), next = quick && t.box.undo(); if (next) next.catch(() => {});
      await assert.rejects(undone, Refused);
      if (quick) await assert.rejects(next, Refused);
      t.box.post = real;
      assert.deepEqual(ids(await t.box.undo()), ["z"]); assert.deepEqual(t.file, { a: { v: "second" } });
    }
  },
  async "an undo that failed isn't passed over by the next one"() {
    const t = make();
    t.add("a", "first"); await t.box.settled(); t.add("a", "second"); await t.box.settled(); t.down = 1;
    const both = [t.box.undo(), t.box.undo()];
    for (const r of await Promise.allSettled(both)) assert.ok(r.reason && !(r.reason instanceof Refused));
    assert.deepEqual(t.file.a, { v: "second" });
    await t.box.undo(); assert.deepEqual(t.file.a, { v: "first" });
  },
  async "an undo that can't reach the site can be tried again"() {
    const t = make();
    t.add("a"); await t.box.settled(); t.down = 1;
    await assert.rejects(t.box.undo(), /reached/); assert.ok(t.file.a);
    await t.box.undo(); assert.deepEqual(t.file, {});
    // The second of two answers was still waiting: it stands too, and so is sent after all.
    const u = make({ hold: true });
    u.add("a", "first"); await tick(); u.add("a", "second");
    const undone = u.box.undo(); undone.catch(() => {});
    await u.go(); u.down = 1; u.hold = false; await u.go();
    await assert.rejects(undone, /reached/); await u.box.settled();
    assert.deepEqual(u.file.a, { v: "second" });
  },
  async "what was answered is known until the data is read again"() {
    const t = make({ hold: true });
    t.add("a", "first"); await tick();
    const item = t.box.answerTo("tie", "a");
    assert.equal(item.said, "first"); assert.equal(t.box.stateOf(item), "waiting"); assert.equal(t.box.answerTo("read", "a"), undefined);
    await t.go(); await t.box.settled();
    assert.equal(t.box.answerTo("tie", "a"), undefined); assert.equal(t.box.stateOf(item), "saved");
  },
  async "other saves: undone in turn, or nothing before them is"() {
    const t = make();
    t.add("a"); await t.box.settled();
    t.file.a = { v: "by hand" }; t.box.note({ said: "Rejected" }, { a: { v: "yes" } }, { a: { v: "by hand" } });
    assert.equal((await t.box.undo())[0].said, "Rejected"); assert.deepEqual(t.file.a, { v: "yes" });
    t.box.forget(); assert.equal(await t.box.undo(), null); assert.ok(t.file.a);
  },
  async "an undo under way when a run ends is still carried out, and says so"() {
    const t = make(); t.add("a"); t.add("b"); await t.box.settled();
    const undone = t.box.undo(); t.box.forget();
    assert.deepEqual(ids(await undone), ["b"]); assert.deepEqual(Object.keys(t.file), ["a"]);
    assert.equal(await t.box.undo(), null);
  },
  async "answered again elsewhere since: undo leaves that answer, and goes on to the one before"() {
    const t = make({ had: { a: { v: "old" } } });
    t.add("z"); t.add("a"); await t.box.settled(); t.file.a = { v: "elsewhere" };
    await assert.rejects(t.box.undo(), e => e instanceof Refused && /elsewhere/.test(e.message));
    assert.deepEqual(t.file.a, { v: "elsewhere" });
    assert.deepEqual(ids(await t.box.undo()), ["z"]);
  },
  async "undo expects what the site made of the answer, not what was sent"() {
    const t = make(); t.day = "2027-01-01";
    t.add("a", "first"); await t.box.settled(); t.add("a", "second"); await t.box.settled();
    await t.box.undo(); assert.deepEqual(t.undos.at(-1).expect, { a: { v: "second", on: t.day } });
    assert.deepEqual(t.file.a, { v: "first", on: t.day });
    await t.box.undo(); assert.deepEqual(t.file, {});
    // Two in one save that share a key: after the first undo the file says what was never saved before.
    const say = (v, ...keys) => t.box.add({ kind: "x", id: v, said: v, decisions: Object.fromEntries(keys.map(k => [k, { v }])) });
    t.hold = true; t.add("y"); await tick(); say("both", "a", "b"); say("one", "a"); t.hold = false; await t.go(); await t.box.settled();
    await t.box.undo(); await t.box.undo(); assert.deepEqual(Object.keys(t.file), ["y"]);
  },
  async "an undo that got through but lost its reply: trying again is no refusal"() {
    const t = make(); t.add("a"); await t.box.settled(); t.after = 1;
    await assert.rejects(t.box.undo(), e => !(e instanceof Refused)); assert.deepEqual(t.file, {});
    assert.deepEqual(ids(await t.box.undo()), ["a"]);
  },
  async "one of a list answered again elsewhere: the others are taken back, and undo names it"() {
    const t = make();
    for (const k of ["a", "b", "c", "d", "e"]) t.add(k, "yes", { group: 1 });
    await t.box.settled(); t.file.c = { v: "elsewhere" };
    const items = await t.box.undo();
    assert.deepEqual([ids(items), ids(items.stand)], [["a", "b", "d", "e"], ["c"]]); assert.match(items.why, /elsewhere/);
    assert.deepEqual(t.file, { c: { v: "elsewhere" } }); assert.equal(await t.box.undo(), null); assert.equal(t.box.waiting, 0);
  },
  async "pace: today's count, and the time left from 20 answers of a kind on"() {
    const kept = {}, store = { getItem: k => kept[k] ?? null, setItem: (k, v) => { kept[k] = v; } };
    let day = "2027-01-01";
    const pace = new Pace(() => store, () => day);
    for (let i = 0; i < 19; i++) pace.count("pair", i < 10 ? 4 : 500);
    assert.equal(pace.answers, 19); assert.equal(pace.left("pair", 100), null);
    assert.equal(pace.count("pair", 4), day);
    assert.equal(pace.left("pair", 100), 400, "the median: time left open doesn't pull it up");
    for (let i = 0; i < 50; i++) pace.count("pair", 500);
    assert.equal(pace.left("pair", 2), 120, "the last 50, each 60 seconds at most");
    pace.count("short", 200, 20);
    assert.equal(pace.left("short", 30), 300, "a list of 20 is 20 answers, each a twentieth of its time");
    assert.equal(pace.answers, 90);
    pace.uncount(day); assert.equal(pace.answers, 89);
    assert.equal(new Pace(() => store, () => day).answers, 89, "after a reload");
    const yesterday = day; day = "2027-01-02";
    assert.equal(pace.answers, 0); pace.count("tie", 3);
    pace.uncount(yesterday); assert.equal(pace.answers, 1, "yesterday's, taken back now");
    assert.equal(pace.left("pair", 2), 120, "times are kept over days");
  },
  async "pace: storage that is missing, full or damaged breaks nothing"() {
    const missing = () => { throw new Error("SecurityError"); };
    const full = () => ({ getItem: () => null, setItem() { throw new Error("QuotaExceededError"); } });
    const damaged = text => () => ({ getItem: () => text, setItem() {} });
    for (const store of [missing, full, ...["{", "null", "7", '{"times":null}', '{"day":"d","count":"x","times":{"pair":"no"}}',
                                            '{"day":"d","count":-3,"times":{"pair":[null,"a"]}}'].map(damaged)]) {
      const pace = new Pace(store, () => "d");
      assert.equal(pace.left("pair", 1), null);
      pace.count("pair", 5); pace.uncount("d");
      assert.ok(Number.isInteger(pace.answers) && pace.answers >= 0);
    }
    const pace = new Pace(full, () => "d");
    pace.count("pair", 5); pace.count("pair", 5);
    assert.equal(pace.answers, 2, "kept while the page is open");
  },
  async "today: an answer counts once, and for as long as one of it stands"() {
    const kept = {}, store = { getItem: k => kept[k] ?? null, setItem: (k, v) => { kept[k] = v; } };
    const start = () => {
      for (const k in kept) delete kept[k];
      const t = make({ hold: true }), pace = new Pace(() => store, () => "d");
      t.box.tell.refused = item => pace.gone(t.box, item);
      t.answer = (k, v) => { const item = { kind: "tie", id: k, decisions: { [k]: { v } }, said: v }; pace.answered(t.box, item, 1); t.box.add(item); };
      t.undo = async () => { t.hold = false; await t.go(); for (const i of await t.box.undo() ?? []) pace.gone(t.box, i); return pace.answers; };
      return [t, pace];
    };
    // Saved, not read again yet, then answered differently and refused: the first stands.
    let [t, pace] = start();
    t.answer("a", "first"); await tick(); t.answer("a", "second");
    assert.equal(pace.answers, 1);
    await t.go(); t.bad.a = true; await t.go(); await t.box.settled();
    assert.deepEqual(t.file, { a: { v: "first" } }); assert.equal(pace.answers, 1);
    t.bad = {}; t.answer("b", "yes"); await tick(); await t.go(); await t.box.settled();
    assert.equal(await t.undo(), 1); assert.equal(await t.undo(), 0, "the first, taken back");

    // Replaced before it was sent, and the one that counts is refused: nothing stands.
    [t, pace] = start();
    t.answer("b", "yes"); await tick(); t.answer("a", "first"); t.answer("a", "second");
    assert.equal(pace.answers, 2); t.bad.a = true;
    await t.go(); await t.go(); await t.box.settled();
    assert.equal(pace.answers, 1);

    // Both given before the first save ended: one U takes both back, and the one count.
    [t, pace] = start();
    t.answer("a", "first"); await tick(); t.answer("a", "second"); await t.go(); await t.go(); await t.box.settled();
    assert.equal(await t.undo(), 0);

    // The second given after the save, the data not read again (that failed): taken back one at a time.
    [t, pace] = start();
    const quiet = console.error; console.error = () => {};
    t.box.tell.saved = async () => { throw new Error("no data"); };
    t.answer("a", "first"); await tick(); await t.go(); await t.box.settled();
    t.answer("a", "second"); await tick(); await t.go(); await t.box.settled();
    assert.equal(pace.answers, 1);
    assert.equal(await t.undo(), 1, "the first stands"); assert.equal(await t.undo(), 0);
    console.error = quiet;

    // Replaced while waiting, taken back at once: the other answer's count stays.
    [t, pace] = start();
    t.answer("b", "yes"); await tick(); t.answer("a", "first"); t.answer("a", "second");
    for (const i of await t.box.undo()) pace.gone(t.box, i);
    assert.equal(pace.answers, 1);
  },
  async "a page that fails to draw doesn't stop the saving"() {
    const t = make({ bad: { a: true } }), quiet = console.error; console.error = () => {};
    t.box.tell.refused = () => { throw new Error("oops"); };
    t.add("a"); t.add("b"); await t.box.settled(); console.error = quiet;
    assert.deepEqual(Object.keys(t.file), ["b"]); assert.equal(t.box.waiting, 0);
  },
};
(async () => {
  for (const [name, check] of Object.entries(checks)) {
    const late = setTimeout(() => { console.error("never ended: " + name); process.exit(1); }, 5000);
    try { await check(); } catch (e) { console.error(name); throw e; }
    clearTimeout(late);
  }
})().catch(e => { console.error(e); process.exit(1); });
"""


def test_outbox():
    with open(os.path.join(HERE, "audit_queue.js"), encoding="utf-8") as fh:
        script = fh.read()
    done = subprocess.run([shutil.which("node"), "-"], input=script + CHECKS, text=True, capture_output=True, timeout=60)
    assert done.returncode == 0 and not done.stderr, done.stderr


if __name__ == "__main__":
    if shutil.which("node"):
        test_outbox()
        print("ok")
    else:
        print("skipped: no node")
