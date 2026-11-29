// 出し直しの計算・引き継ぎ・4択・範囲の見出し・読み込み・記録の入れ物が投げるとき を確かめる
import { readFileSync } from 'node:fs';
import vm from 'node:vm';
const html = readFileSync(process.argv[2], 'utf8');
const core = html.match(/<script id="core">([\s\S]*?)<\/script>/)[1];
const data = JSON.parse(html.match(/<script type="application\/json" id="terms">([\s\S]*?)<\/script>/)[1]);
const ctx = {}; vm.createContext(ctx); vm.runInContext(core + '\n;this.C = TangoCore;', ctx);
const C = ctx.C;
let pass = 0, fail = 0;
const eq = (name, got, want) => { const g = JSON.stringify(got), w = JSON.stringify(want); if (g === w) pass++; else { fail++; console.log('NG', name, 'got', g, 'want', w); } };

// 日の番号: 地方時の日付で変わる
eq('dayNumber 同じ日', C.dayNumber(new Date(2026, 10, 27, 0, 1)), C.dayNumber(new Date(2026, 10, 27, 23, 59)));
eq('dayNumber 翌日', C.dayNumber(new Date(2026, 10, 28, 0, 0)) - C.dayNumber(new Date(2026, 10, 27, 23, 59)), 1);
eq('dayNumber 月末', C.dayNumber(new Date(2026, 11, 1)) - C.dayNumber(new Date(2026, 10, 30)), 1);

// 覚えた を続けると 箱 1..5 と 1,2,4,8,16 日後。箱 5 で止まる
const D0 = 20000;
let r = null, day = D0; const seq = [];
for (let k = 0; k < 7; k++) { r = C.grade(r, 2, day); seq.push([r.b, r.d - day]); day = r.d; }
eq('覚えた の連続', seq, [[1, 1], [2, 2], [3, 4], [4, 8], [5, 16], [5, 16], [5, 16]]);
eq('覚えた 数', [r.n, r.c, r.w, r.g], [7, 7, 0, 2]);
// あやしい: 箱そのまま（最低 1）・翌日
let a = C.grade(null, 1, D0); eq('新しい語に あやしい', [a.b, a.d - D0, a.g], [1, 1, 1]);
let b = C.grade({ b: 4, d: D0, n: 3, c: 3, w: 0, t: D0 - 8 }, 1, D0); eq('箱 4 で あやしい', [b.b, b.d - D0, b.g], [4, 1, 1]);
// まだ: 箱 0・今日
let c = C.grade({ b: 4, d: D0, n: 3, c: 3, w: 0, t: D0 - 8 }, 0, D0); eq('箱 4 で まだ', [c.b, c.d - D0, c.w, c.g], [0, 0, 1, 0]);
// まだ のあと 覚えた → 箱 1・翌日
eq('まだ→覚えた', [C.grade(c, 2, D0).b, C.grade(c, 2, D0).d - D0], [1, 1]);
// 状態
eq('status', [C.status(null), C.status(c), C.status(b), C.status(r), C.status({ b: 3, d: 0 }), C.status({ b: 1, d: 0 }), C.status({ b: 0, d: 0 })], [3, 0, 1, 2, 2, 1, 0]);
// テスト: 誤りは箱 0、正解は箱を変えない・記録がなければ作らない
eq('テスト誤り', (({ b, d, g }) => [b, d - D0, g])(C.testResult({ b: 3, d: D0 + 4, n: 1, c: 1, w: 0, t: D0, g: 2 }, false, D0)), [0, 0, 0]);
eq('テスト正解', (({ b, d, c }) => [b, d - D0, c])(C.testResult({ b: 3, d: D0 + 4, n: 1, c: 1, w: 0, t: D0, g: 2 }, true, D0)), [3, 4, 2]);
eq('テスト正解 記録なし', C.testResult(null, true, D0), null);

// 今日の復習: 出し直しの日が来た語（日の古い順）＋ 新しい語を上限まで
const rec = { 1: { b: 2, d: D0 - 2 }, 2: { b: 1, d: D0 }, 3: { b: 3, d: D0 + 1 }, 4: { b: 0, d: D0 - 2 } };
const ids = [1, 2, 3, 4, 5, 6, 7, 8];
let q = C.todayQueue(ids, rec, D0, 3, 1);
eq('今日の復習 due', q.due, [4, 1, 2]);
eq('今日の復習 new', q.fresh, [5, 6]);
eq('今日の復習 翌日', C.todayQueue(ids, rec, D0 + 1, 20, 0).due, [4, 1, 2, 3]);
eq('新しい語 上限に達した', C.todayQueue(ids, rec, D0, 20, 25).fresh, []);

// まだ → 5 枚あと
let qq = [10, 11, 12, 13, 14, 15, 16, 17, 18];
C.requeue(qq, 0, 10, 5); eq('requeue 5 枚あと', qq, [10, 11, 12, 13, 14, 15, 10, 16, 17, 18]);
qq = [10, 11, 12]; C.requeue(qq, 1, 11, 5); eq('requeue 末尾', qq, [10, 11, 12, 11]);
qq = [10]; C.requeue(qq, 0, 10, 5); eq('requeue 1 枚', qq, [10, 10]);

// 引き継ぎ: 旧い id を legacy_ids で直し、箱 3・4 日後
const rec2 = {};
const added = C.migrate([1, 2, '3', 999], data.terms, rec2, D0);
const want = data.terms.filter(t => t.legacy_ids.some(x => [1, 2, 3].includes(x))).map(t => t.id);
eq('引き継ぎ id', added.slice().sort((x, y) => x - y), want.sort((x, y) => x - y));
eq('引き継ぎ 箱と日', Object.values(rec2).map(o => [o.b, o.d - D0, o.g]), want.map(() => [3, 4, 2]));
const rec3 = { [want[0]]: { b: 1, d: D0 } }; C.migrate([1, 2, 3], data.terms, rec3, D0);
eq('引き継ぎ 既にある記録は触らない', rec3[want[0]].b, 1);

// 4 択: 4 つ・重ならない・正解が入る・confuse が先
const T = {}; data.terms.forEach(t => T[t.id] = t); const all = data.terms.map(t => t.id);
let bad = 0, giveN = 0;
for (const t of data.terms) for (let s = 1; s <= 20; s++) {
  for (const f of ['term', 'def']) {
    const ch = C.pickChoices(T, all, t.id, f, C.makeRng(s * 97 + t.id));
    const texts = ch.map(x => C.norm(T[x][f]));
    if (ch.length !== 4 || !ch.includes(t.id) || new Set(texts).size !== 4) bad++;
    // 語→説明 では、答えの語か別名（2 字以上）が説明に出てくる誤答は読めば外せる
    const forms = [t.term, ...(t.alt || [])].map(C.norm).filter(x => x.length >= 2);
    const giveaway = x => f === 'def' && forms.some(a => C.norm(T[x].def).includes(a));
    const conf = (t.confuse || []).filter(x => C.norm(T[x][f]) !== C.norm(t[f]) && !C.norm(t.q).includes(C.norm(T[x].term)) && !giveaway(x));
    for (const x of ch) if (x !== t.id) {
      const k = C.norm(T[x].term);
      if (C.norm(t.q).includes(k) || (C.norm(t.term).includes(k) && !(t.confuse || []).includes(x))) bad++;
      if (giveaway(x)) { bad++; giveN++; }
    }
    const need = Math.min(3, new Set(conf.map(x => C.norm(T[x][f]))).size);
    if (ch.filter(x => conf.includes(x)).length < need) bad++;
  }
}
eq('4 択の形', bad, 0);
eq('4 択 語→説明 で答えの語が説明に出る誤答', giveN, 0);

// 並び
eq('並び 番号', C.sortIds([3, 1, 2], T, 'no', 1), [1, 2, 3]);
const r1 = C.sortIds(all, T, 'rand', 7), r2 = C.sortIds(all, T, 'rand', 7), r3 = C.sortIds(all, T, 'rand', 8);
eq('ランダム 同じ種は同じ', r1, r2); eq('ランダム 種が違えば違う', JSON.stringify(r1) !== JSON.stringify(r3), true);
const fr = C.sortIds(all, T, 'freq', 1).map(id => C.freqScore(T[id]));
eq('頻出順 降順', fr.every((v, i) => i === 0 || fr[i - 1] >= v), true);
const kn = C.sortIds(all, T, 'kana', 1).map(id => C.kanaRowIndex(T[id]));
eq('五十音 行の順', kn.every((v, i) => i === 0 || kn[i - 1] <= v), true);
eq('行', [C.kanaRow({ yomi: 'がそ' }), C.kanaRow({ yomi: 'ぷろとこる' }), C.kanaRow({ yomi: 'デジタル' }), C.kanaRow({ yomi: '', term: 'IP' })], ['か行', 'は行', 'た行', '英数']);

// 範囲
eq('範囲 章', C.filterIds(all, T, { ch: [3], pt: [], imp: [], st: [] }, {}).every(id => T[id].chapter === 3), true);
eq('範囲 番号', C.filterIds(all, T, { ch: [], pt: [], from: 10, to: 12, imp: [], st: [] }, {}), [10, 11, 12]);
eq('範囲 未見', C.filterIds([1, 2, 3], T, { ch: [], pt: [], imp: [], st: [3] }, { 1: { b: 3, d: 0, g: 2 } }), [2, 3]);

// 範囲で POINT を選んだときの見出し: 2 つの POINT に入る語は選んだ POINT の下に出る
const hp = (t, sc) => (typeof C.headPoint === 'function' ? C.headPoint(t, sc) : t.point);
const multi = data.terms.filter(t => t.points.length > 1);
eq('見出し 後の POINT を選ぶ', multi.map(t => hp(t, { ch: [], pt: [t.points[1]], imp: [], st: [] })), multi.map(t => t.points[1]));
eq('見出し POINT を選ばない', multi.map(t => hp(t, { ch: [], pt: [], imp: [], st: [] })), multi.map(t => t.point));
const p8 = C.filterIds(all, T, { ch: [], pt: [8], imp: [], st: [] }, {});
eq('POINT 8 の見出しの語数と POINT 8 の語数', p8.filter(id => hp(T[id], { pt: [8] }) === 8).length, data.terms.filter(t => t.points.includes(8)).length);
eq('章と POINT を選ぶ: 2 つの章の POINT に入る語を落とさない', C.filterIds(all, T, { ch: [2], pt: [8], imp: [], st: [] }, {}).length, data.terms.filter(t => t.points.includes(8)).length);

// 読み込み: 語の記録が無い物を貼っても今の記録は残る。減るときは確かめる
const imp = (...a) => (typeof C.importRec === 'function' ? C.importRec(...a) : { rec: {}, changed: true, msg: '' });
const cur = { 1: { b: 2, d: D0, n: 2, c: 2, w: 0, t: D0 }, 2: { b: 1, d: D0, n: 1, c: 0, w: 1, t: D0 }, 3: { b: 3, d: D0, n: 3, c: 3, w: 0, t: D0 } };
for (const raw of ['{}', '{"rec":{}}', '{"app":"joho1-tango","v":1}', '{"foo":1}', '{"app":"joho1-tango","v":1,"rec":{"999999":{"b":1}}}']) {
  const r = imp(cur, raw, T, () => true);
  eq('読み込み ' + raw + ' で記録が残る', [r.changed, r.rec === cur], [false, true]);
}
eq('読み込み 壊れた文字', imp(cur, 'hello', T, () => true).changed, false);
let asked = null;
const fewer = imp(cur, JSON.stringify({ rec: { 1: { b: 5, d: D0 } } }), T, (a, b) => { asked = [a, b]; return false; });
eq('読み込み 減るときは確かめる', asked, [3, 1]);
eq('読み込み 確かめでやめると記録が残る', [fewer.changed, fewer.rec === cur], [false, true]);
const ok3 = imp(cur, JSON.stringify({ rec: { 1: { b: 5, d: D0 } } }), T, () => true);
eq('読み込み 確かめて置き換える', [ok3.changed, Object.keys(ok3.rec)], [true, ['1']]);
asked = null; const more = imp(cur, JSON.stringify({ rec: { 1: { b: 1, d: D0 }, 2: { b: 1, d: D0 }, 3: { b: 1, d: D0 }, 4: { b: 1, d: D0 } } }), T, (a, b) => { asked = [a, b]; return false; });
eq('読み込み 増えるときは確かめない', [more.changed, asked], [true, null]);

// 記録の入れ物が投げる
const throwing = C.makeStore(() => { throw new Error('SecurityError'); });
eq('投げる: ok', throwing.ok(), false); eq('投げる: get', throwing.get('x'), null); eq('投げる: set', throwing.set('x', '1'), false);
const quota = C.makeStore(() => ({ getItem: () => '[1]', setItem: () => { throw new Error('QuotaExceeded'); }, removeItem() {} }));
eq('満杯: ok', quota.ok(), false); eq('満杯: 旧いキーは読める', quota.get('k'), '[1]'); eq('満杯: set', quota.set('k', 'v'), false);
const mem = {}; const good = C.makeStore(() => ({ getItem: k => (k in mem ? mem[k] : null), setItem: (k, v) => { mem[k] = String(v); }, removeItem: k => { delete mem[k]; } }));
eq('使える: ok', good.ok(), true); good.set('a', 'b'); eq('使える: get', good.get('a'), 'b');

console.log(`通った ${pass} 件・落ちた ${fail} 件`);
process.exit(fail ? 1 : 0);
