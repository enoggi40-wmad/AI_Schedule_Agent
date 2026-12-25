const { enter, tab } = require('./enter.js'); const { chromium } = require('playwright-core');
const out = process.argv[2] + '/chat'; require('fs').mkdirSync(out, { recursive: true });
let ok = 0; const bad = []; const check = (n, v, x = '') => { console.log(v ? 'PASS' : 'FAIL', n, v ? '' : JSON.stringify(x)); v ? ok++ : bad.push(n); };
(async () => { const b = await chromium.launch({ channel: 'chrome' });
 const make = async (w, h, touch = true, init) => { const c = await b.newContext({ viewport: { width: w, height: h }, deviceScaleFactor: 2, hasTouch: touch, isMobile: touch, locale: 'ko-KR', timezoneId: 'Asia/Seoul' }); const p = await c.newPage(); p.setDefaultTimeout(15000);
   await p.addInitScript(() => localStorage.setItem('guide-seen', '1')); if (init) await p.addInitScript(init);
   p.on('pageerror', (e) => { bad.push('pageerror'); console.log('pageerror', e.message); }); return p; };
 const kit = (p) => { const box = p.getByPlaceholder('하루에게 말해 보세요'); const wait = p.locator('.log .say[role=status]');
   const settle = async () => { await p.waitForTimeout(150); await wait.waitFor({ state: 'detached', timeout: 60000 }); };
   const say = async (t) => { await box.fill(t); await p.getByRole('button', { name: '보내기', exact: true }).click(); await settle(); return (await p.locator('.log .say:not(.me)').last().innerText()); };
   const press = async (n) => { await p.locator('.chips').getByRole('button', { name: n, exact: true }).first().click(); await settle(); return p.locator('.log .say:not(.me)').last().innerText(); };
   const open = async () => { await p.getByRole('button', { name: /하루랑 대화하기/ }).first().click(); await p.locator('.chat').waitFor(); await p.waitForTimeout(350); };
   return { box, wait, settle, say, press, open }; };
 const p = await make(390, 844);
 try { const k = kit(p); await enter(p); await k.open();
  const chips = p.locator('.chips button'); await chips.first().waitFor();
  check('3 examples when empty', await chips.count() === 3, await chips.allTextContents());
  check('keyboard not opened by itself', await p.evaluate(() => document.activeElement.tagName !== 'TEXTAREA'));
  await p.screenshot({ path: out + '/empty.png' });
  await chips.nth(2).click(); check('add example only fills the box', await k.box.inputValue() === '내일 3시에 면담 1시간' && await p.locator('.say.me').count() === 0);
  let a = await k.say('내일 3시에 면담 1시간'); check('add', /면담.*추가했어요/s.test(a), a); check('short answer', !/되돌려줘|필요 없으면/.test(a), a);
  check('examples gone', !(await p.locator('.chips').innerText()).includes('뭐부터'));
  await p.screenshot({ path: out + '/added.png' });
  a = await k.say('아니 4시로'); check('follow-up without a name', /16:00/.test(a), a);
  a = await k.press('되돌리기'); check('undo chip', /되돌렸어요/.test(a), a);
  a = await k.say('그거 지워줘'); check('delete asks first', /저장 전/.test(a), a);
  const yes = p.locator('.chips').getByRole('button', { name: '승인', exact: true }), no = p.locator('.chips').getByRole('button', { name: '취소', exact: true });
  const looks = async (l) => l.evaluate((e) => { const c = getComputedStyle(e), r = e.getBoundingClientRect(), t = getComputedStyle(e, '::after'); return { bg: c.backgroundColor, h: r.height, tap: r.height - parseFloat(t.top) - parseFloat(t.bottom), size: parseFloat(c.fontSize) }; });
  const y = await looks(yes), n = await looks(no); check('approve and cancel look different', y.bg !== n.bg, [y, n]); check('chips 32-36px, touch 44', y.h >= 32 && y.h <= 36 && y.tap >= 43.5, y);
  await p.screenshot({ path: out + '/approve.png' });
  a = await k.press('취소'); check('cancel keeps it', /그대로/.test(a), a); check('used buttons are gone', await yes.count() === 0);
  a = await k.say('그거 지워줘'); a = await k.press('승인'); check('approve deletes', /지웠어요/.test(a), a);
  a = await k.say('내일 저녁에 친구랑 밥 먹기로 했어'); check('times as chips', await chips.count() >= 3, await chips.allTextContents()); await p.screenshot({ path: out + '/times.png' });
  a = await k.press((await chips.first().innerText())); check('time chip works', /추가했어요|얼마나/.test(a), a);
  a = await k.say('오늘 너무 힘들다'); check('warm', !/일정|못/.test(a), a); a = await k.say('택시 불러줘'); check('honest', /못 해요/.test(a), a); await p.screenshot({ path: out + '/talk.png' });
  const size = await p.evaluate(() => { const f = (s) => parseFloat(getComputedStyle(document.querySelector(s)).fontSize); return { say: f('.say'), input: f('.compose textarea'), bar: document.querySelector('.chat .bar').getBoundingClientRect().height, compose: document.querySelector('.compose').getBoundingClientRect().height, log: document.querySelector('.log').getBoundingClientRect().height, wide: document.documentElement.scrollWidth <= innerWidth }; });
  console.log('  sizes', JSON.stringify(size)); check('text 15+, input 16', size.say >= 15 && size.input >= 16 && size.wide, size);
  // double send, own message at once
  let posts = 0; p.on('request', (r) => { if (r.method() === 'POST' && r.url().endsWith('/api/chat')) posts++; });
  await k.box.fill('모레 오전 10시에 산책 30분 추가해줘'); await p.evaluate(() => { const f = document.querySelector('.compose'); f.requestSubmit(); f.requestSubmit(); });
  await p.locator('.say.me', { hasText: '산책' }).waitFor({ timeout: 400 }).then(() => check('own message at once', true), () => check('own message at once', false)); await k.settle(); check('two quick sends are one', posts === 1, posts);
  // failure and retry; the lost answer is not done twice
  await p.route('**/api/chat', async (r) => { if (r.request().method() !== 'POST') return r.continue(); await r.fetch(); await r.abort(); }); // the server did it, the answer got lost
  await k.box.fill('모레 오후 2시에 청소 30분 추가해줘'); await p.getByRole('button', { name: '보내기', exact: true }).click(); await p.getByRole('button', { name: '다시 보내기' }).waitFor(); await p.screenshot({ path: out + '/failed.png' });
  check('failed sentence stays', await p.locator('.say.failed', { hasText: '청소' }).count() === 1); await p.unroute('**/api/chat'); a = await k.press('다시 보내기'); check('retry', /청소.*추가했어요/s.test(a), a);
  const count = await p.evaluate(() => fetch('/api/todos').then((r) => r.json()).then((j) => JSON.stringify(j).split('"청소"').length - 1)).catch(() => -1); console.log('  청소 count', count);
  const day = new Date(Date.now() + 57 * 3600e3).toISOString().slice(0, 10); const cards = await p.evaluate((d) => fetch('/api/calendar/' + d).then((r) => r.json()).then((j) => j.cards.map((c) => c.todo.title)), day); check('not saved twice', cards.filter((t) => t === '청소').length === 1, cards);
  // stop
  await k.box.fill('나 좀 천천히 쉬고 싶어'); await p.getByRole('button', { name: '보내기', exact: true }).click(); await p.getByRole('button', { name: '멈추기' }).click(); const t0 = Date.now(); await k.settle(); a = await p.locator('.log .say:not(.me)').last().innerText(); check('stop', /멈췄어요/.test(a) && Date.now() - t0 < 3000, a);
  a = await k.box.fill('고장 난 기분이야').then(() => p.getByRole('button', { name: '보내기', exact: true }).click()); await p.getByRole('button', { name: '고쳐 쓰기' }).waitFor(); check('AI down: said plainly', (await p.locator('.log [role=alert]').innerText()).includes('AI가 지금'), ''); await p.getByRole('button', { name: '고쳐 쓰기' }).click(); check('sentence back in the box', await k.box.inputValue() === '고장 난 기분이야');
  // long text grows, long words wrap
  await k.box.fill('가'.repeat(400)); const grown = await k.box.evaluate((e) => e.getBoundingClientRect().height); check('box grows, then scrolls', grown > 90 && grown <= 124, grown); await k.box.fill('');
  // reading older messages
  await p.locator('.log').evaluate((e) => { e.scrollTop = 0; }); await p.waitForTimeout(100); const top = () => p.locator('.log').evaluate((e) => e.scrollTop);
  await k.box.fill('나 좀 천천히 걷고 싶어'); await p.evaluate(() => { document.querySelector('.compose').requestSubmit(); }); await p.waitForTimeout(300); await p.locator('.log').evaluate((e) => { e.scrollTop = 0; }); await k.settle(); await p.waitForTimeout(200); 
  check('no jump while reading', await top() < 5, await top()); if (await p.locator('.below').count()) { await p.locator('.below').click(); await p.waitForTimeout(100); check('to the newest', await top() > 50, await top()); } else console.log('  (answer came before scrolling up)');
  // kept
  const lines = await p.locator('.log .say').count(); await p.getByRole('button', { name: '닫기', exact: true }).click(); await p.waitForTimeout(200); await k.open(); await p.locator('.say').first().waitFor(); check('kept when reopened', await p.locator('.log .say').count() === lines); await p.reload(); await k.open(); await p.locator('.say').nth(3).waitFor(); check('kept after refresh', await p.locator('.log .say').count() === lines, [lines, await p.locator('.log .say').count()]);
  // Korean composition
  await k.box.fill('안녕'); await k.box.evaluate((e) => { e.dispatchEvent(new KeyboardEvent('keydown', { key: 'Enter', isComposing: true, bubbles: true, cancelable: true })); e.dispatchEvent(new KeyboardEvent('keydown', { key: 'Enter', keyCode: 229, bubbles: true, cancelable: true })); }); await p.waitForTimeout(150); check('composition does not send', await k.box.inputValue() === '안녕' );
  await k.box.press('Shift+Enter'); check('Shift+Enter is a new line', (await k.box.inputValue()).includes('\n')); await k.box.press('Enter'); await k.settle(); check('Enter sends', await k.box.inputValue() === '');
  // keyboard: Android (page gets shorter) and iPhone (page keeps its size, only the visible part shrinks)
  const inside = async (q, h, t = 0) => q.evaluate(([h, t]) => { const c = document.querySelector('.compose').getBoundingClientRect(), b = document.querySelector('.chat .bar').getBoundingClientRect(); return { ok: c.bottom <= t + h + 1 && b.top >= t - 1, c: c.bottom, b: b.top, log: document.querySelector('.log').getBoundingClientRect().height }; }, [h, t]);
  await k.box.focus(); await p.setViewportSize({ width: 390, height: 460 }); await p.waitForTimeout(250); let r = await inside(p, 460); check('keyboard open, Android', r.ok && r.log > 200, r); await p.setViewportSize({ width: 390, height: 844 });
  const q = await make(390, 844, true, () => { const v = new EventTarget(); Object.assign(v, { height: innerHeight, width: 390, scale: 1, offsetTop: 0, offsetLeft: 0 }); Object.defineProperty(window, 'visualViewport', { value: v }); });
  const j = kit(q); await enter(q); await j.open(); await j.box.focus(); await q.evaluate(() => { visualViewport.height = 450; visualViewport.offsetTop = 40; visualViewport.dispatchEvent(new Event('resize')); }); await q.waitForTimeout(150); r = await inside(q, 450, 40); check('keyboard open, iPhone', r.ok && r.log > 200, r); await q.screenshot({ path: out + '/keyboard.png' });
  await q.evaluate(() => { visualViewport.height = 844; visualViewport.offsetTop = 0; visualViewport.dispatchEvent(new Event('resize')); }); await q.waitForTimeout(100); check('back to normal', !(await q.locator('.chat').getAttribute('class')).includes('typing'));
  for (const [w, h] of [[320, 568], [390, 664], [402, 874]]) { await p.setViewportSize({ width: w, height: h }); await p.waitForTimeout(200); r = await inside(p, h); const wide = await p.evaluate(() => document.documentElement.scrollWidth <= innerWidth && document.querySelector('.log').scrollWidth <= document.querySelector('.log').clientWidth); check(`fits ${w}x${h}`, r.ok && wide, [r, wide]); }
  const pc = await make(1280, 800, false); const c = kit(pc); await enter(pc); await c.open(); check('PC: ready to type', await pc.evaluate(() => document.activeElement.tagName === 'TEXTAREA')); await c.say('내일 뭐 있어?'); await pc.screenshot({ path: out + '/pc.png' });
 } catch (e) { bad.push('stopped'); console.log('STOPPED', e.message.split('\n').slice(0, 5).join(' | ')); await p.screenshot({ path: out + '/stopped.png' }); }
 await b.close(); console.log(ok, 'passed; problems:', bad.join(', ') || 'none'); })();
