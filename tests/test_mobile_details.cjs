// Run with Playwright, Node 24+, and a Python interpreter containing Streamlit.
const assert = require('node:assert/strict');
const fs = require('node:fs');
const os = require('node:os');
const path = require('node:path');
const net = require('node:net');
const { spawn, execFileSync } = require('node:child_process');
const { DatabaseSync } = require('node:sqlite');
const { chromium } = require('playwright');

async function test() {
  const root = path.resolve(__dirname, '..');
  const out = path.resolve(process.argv[2]);
  fs.mkdirSync(out, { recursive: false });
  const temp = fs.mkdtempSync(path.join(os.tmpdir(), 'schedule-mobile-'));
  const dbPath = path.join(temp, 'fixture.sqlite');
  const python = process.env.SCHEDULE_TEST_PYTHON || 'python';
  const env = { ...process.env, TODO_AGENT_DB_PATH: dbPath, TODO_AGENT_DEBUG: '0', AI_SCHEDULE_NO_LOGIN: '1' };
  execFileSync(python, ['-c', 'from database.connection import db; db.close()'], { cwd: root, env });
  const db = new DatabaseSync(dbPath);
  const day = new Intl.DateTimeFormat('sv-SE', { timeZone: 'Asia/Seoul' }).format(new Date());
  const longTitle = '매우 긴 프로젝트 제출 제목과 모바일 일정 조회 '.repeat(5).trim();
  const longNote = '줄바꿈과 긴 메모를 확인합니다.\n' + '아주긴단어'.repeat(24);
  const seed = db.prepare("INSERT INTO todo(id,title,domain,progress,subtasks,notes) VALUES(?,?,'Careers','미진행',?,?)");
  seed.run(17, '프로젝트 제출', '[]', '');
  seed.run(51, longTitle, JSON.stringify([{ title: '길이가 긴 세부 항목 '.repeat(5), progress: '미진행' }]), longNote);
  const session = db.prepare('INSERT INTO work_sessions(id,todo_id,work_date,start_time,minutes) VALUES(?,?,?,?,?)');
  session.run(64, 17, day, '09:00', 60);
  session.run(82, 51, day, '11:00', 30);
  const snapshot = () => JSON.stringify(['todo','work_sessions','travel_times','selected_pattern_dates']
    .map(table => db.prepare('SELECT * FROM ' + table + ' ORDER BY rowid').all()));
  const todo = () => db.prepare('SELECT * FROM todo WHERE id=17').get();
  const probe = net.createServer();
  await new Promise(resolve => probe.listen(0, '127.0.0.1', resolve));
  const port = probe.address().port;
  await new Promise(resolve => probe.close(resolve));
  const url = 'http://127.0.0.1:' + port;
  const log = fs.openSync(path.join(out, 'server.log'), 'wx');
  const server = spawn(python, ['-m', 'streamlit', 'run', 'app.py', '--server.headless=true',
    '--global.developmentMode=false', '--server.address=127.0.0.1', '--server.port=' + port, '--server.fileWatcherType=none',
    '--browser.gatherUsageStats=false'], { cwd: root, env, windowsHide: true, stdio: ['ignore', log, log] });
  const report = { viewport: { width: 390, height: 844 }, checks: [] };
  let browser;
  let page;
  function check(label, condition) {
    assert.ok(condition, label);
    report.checks.push(label);
  }
  try {
    let ready = false;
    for (let i = 0; i < 120 && !ready; i++) {
      if (server.exitCode !== null) throw new Error('Streamlit exited ' + server.exitCode);
      try { ready = (await fetch(url + '/_stcore/health')).ok; } catch {}
      if (!ready) await new Promise(resolve => setTimeout(resolve, 250));
    }
    check('Streamlit loopback server healthy', ready);
    browser = await chromium.launch({ executablePath: process.env.SCHEDULE_TEST_CHROMIUM, headless: true });
    const context = await browser.newContext({ viewport: report.viewport, hasTouch: true, locale: 'ko-KR', timezoneId: 'Asia/Seoul' });
    await context.route('**/*', route => new URL(route.request().url()).origin === url
      ? route.continue() : route.abort());
    page = await context.newPage();
    page.setDefaultTimeout(20000);
    await page.goto(url);
    const send = async text => {
      const input = page.locator('[data-testid="stChatInputTextArea"]');
      await input.fill(text);
      await input.press('Enter');
    };
    const approve = page.getByRole('button', { name: '승인', exact: true });
    const cancel = page.getByRole('button', { name: '취소', exact: true });
    const before = snapshot();
    const byDay = page.getByRole('button', { name: '날짜에서 선택', exact: true });
    const allTodos = page.getByRole('button', { name: '전체 TODO에서 선택', exact: true });
    await page.locator('[data-testid="stChatInputTextArea"]').waitFor();
    check('idle chat hides all edit entry buttons', await byDay.count() === 0 && await allTodos.count() === 0
      && await page.getByRole('button', { name: '날짜로 TODO 수정', exact: true }).count() === 0);
    const futureDay = new Intl.DateTimeFormat('sv-SE', { timeZone: 'Asia/Seoul' })
      .format(new Date(Date.now() + 7 * 86400000));
    await send(futureDay + ' 오후 6시에 동아리 회의 60분 일정 추가해줘');
    const revise = page.getByRole('button', { name: '정정', exact: true });
    await revise.waitFor();
    await cancel.waitFor();
    const actions = page.locator('.st-key-create_proposal_actions button');
    const boxes = await actions.evaluateAll(nodes => nodes.map(el => el.getBoundingClientRect().toJSON()));
    check('three creation actions fit one mobile row', boxes.length === 3 && boxes.every((box, i) =>
      box.left >= 0 && box.right <= 391 && box.width >= 44 && Math.abs(box.y - boxes[0].y) < 2
      && (!i || boxes[i - 1].right <= box.left + 1)));
    await revise.tap();
    async function selectOption(label, option) {
      await page.getByRole('combobox', { name: label, exact: true }).tap();
      await page.getByRole('option', { name: option, exact: true }).tap();
    }
    await selectOption('정정할 항목', '분류');
    await selectOption('분류', 'Careers');
    await page.getByRole('button', { name: '초안에 반영' }).tap();
    await revise.waitFor();
    await page.getByText('분류 · Lifestyle → Careers', { exact: true }).waitFor();
    check('category revision returns to approval and keeps DB untouched', snapshot() === before);
    await revise.scrollIntoViewIfNeeded();
    await page.screenshot({ path: path.join(out, 'creation-revised-390.png') });
    await revise.tap();
    await selectOption('정정할 항목', '장소');
    await page.getByRole('textbox', { name: '장소', exact: true }).fill('스터디룸');
    await page.getByRole('button', { name: '초안에 반영' }).tap();
    await revise.waitFor();
    await cancel.tap();
    await cancel.waitFor({ state: 'hidden' });
    check('cancelling twice-revised creation saves no TODO or session', snapshot() === before);
    await send('TODO 수정');
    await allTodos.waitFor();
    check('edit request offers both choices in chat without a write', await byDay.isVisible()
      && await page.getByRole('heading', { name: 'AI Agent', exact: true }).isVisible() && snapshot() === before);
    await page.screenshot({ path: path.join(out, 'edit-choice-390.png') });
    await byDay.tap();
    await page.getByRole('heading', { name: '캘린더', exact: true }).waitFor();
    const dayButton = n => page.getByRole('button', { name: String(n), exact: true });
    const pick = page.getByRole('button', { name: /프로젝트 제출 .*TODO ID 17$/ });
    const longPick = page.getByRole('button', { name: /TODO ID 51$/ });
    // Streamlit streams the date buttons separately. Measure after the list below them has mounted.
    await longPick.waitFor();
    const firstWeekday = new Date(day.slice(0, 7) + '-01T12:00:00Z').getUTCDay();
    const firstMonday = 1 + (8 - firstWeekday) % 7;
    const week = await Promise.all(Array.from({ length: 7 }, (_, i) => dayButton(firstMonday + i).boundingBox()));
    report.week = week;
    check('month grid retains seven touchable columns at 390px', week.every((box, i) =>
      box && box.width >= 36 && box.height >= 42 && box.x >= 0 && box.x + box.width <= 391
      && Math.abs(box.y - week[0].y) < 2 && (!i || week[i - 1].x + week[i - 1].width <= box.x + 1)));
    const todayNumber = Number(day.slice(-2));
    await dayButton(todayNumber === 1 ? 2 : todayNumber - 1).tap();
    await page.getByText('이 날짜에 해당하는 TODO가 없어.', { exact: true }).waitFor();
    check('day tap immediately filters the list without a write', snapshot() === before);
    await dayButton(todayNumber).tap();
    await longPick.waitFor();
    check('long TODO choice fits mobile width', await longPick.evaluate(el => {
      const box = el.getBoundingClientRect();
      return box.left >= 0 && box.right <= 391 && el.scrollWidth <= el.clientWidth + 1;
    }));
    await pick.scrollIntoViewIfNeeded();
    await page.screenshot({ path: path.join(out, 'calendar-390.png'), fullPage: true });
    await pick.tap();
    await page.getByRole('button', { name: 'TODO 정보 수정', exact: true }).tap();
    await page.getByRole('textbox', { name: '제목', exact: true }).fill('프로젝트 발표');
    await page.getByRole('button', { name: '변경 제안 보기', exact: true }).tap();
    await approve.waitFor();
    check('touch-selected edit awaits approval', snapshot() === before);
    await cancel.tap();
    await cancel.waitFor({ state: 'hidden' });
    check('cancelling the touch-selected edit preserves the fixture', snapshot() === before);
    await page.getByRole('button', { name: '채팅으로 돌아가기' }).tap();
    await send('투두 수정해줘');
    await allTodos.tap();
    await page.getByRole('heading', { name: '전체 TODO 목록', exact: true }).waitFor();
    await page.getByRole('combobox', { name: 'TODO 검색 및 선택' }).waitFor();
    check('all-TODO choice opens searchable list without a date or a write',
      await dayButton(todayNumber).count() === 0 && snapshot() === before);
    await page.getByRole('button', { name: '채팅으로 돌아가기' }).tap();
    await send('프로젝트 제출에 기획, 개발, 테스트, 보고서 작성 추가해줘');
    await approve.waitFor();
    check('add proposal visible before any DB change', snapshot() === before);
    await cancel.waitFor();
    await cancel.scrollIntoViewIfNeeded();
    // Measure both buttons in the same frame as Streamlit scrolls a long conversation.
    const [ab, cb] = await page.getByRole('button', { name: /^(승인|취소)$/ }).evaluateAll(buttons =>
      ['승인', '취소'].map(label => buttons.find(el => el.innerText.trim() === label)?.getBoundingClientRect().toJSON()));
    const inside = box => box && box.width > 0 && box.x >= 0 && box.x + box.width <= 390;
    check('both action buttons fit and do not overlap', inside(ab) && inside(cb)
      && (ab.x + ab.width <= cb.x + 1 || ab.y + ab.height <= cb.y + 1));
    report.buttons = { approve: ab, cancel: cb };
    await page.screenshot({ path: path.join(out, 'agent-390.png') });
    await approve.click();
    await approve.waitFor({ state: 'hidden' });
    check('approval adds four unchecked items', JSON.parse(todo().subtasks).length === 4);
    const added = snapshot();
    await send('그중 기획이랑 개발 완료해줘');
    await approve.waitFor();
    check('completion proposal preserves the DB', snapshot() === added);
    await approve.click();
    await approve.waitFor({ state: 'hidden' });
    check('two named items completed', JSON.parse(todo().subtasks).filter(i => i.progress === '완료')
      .map(i => i.title).join(',') === '기획,개발');
    await send('프로젝트 제출 노트: 발표 전에 자료 확인');
    await approve.waitFor();
    check('new note is still pending', todo().notes === '');
    await approve.click();
    await approve.waitFor({ state: 'hidden' });
    const saved = snapshot();
    await send('프로젝트 제출 노트: 폐기할 변경');
    await cancel.click();
    await cancel.waitFor({ state: 'hidden' });
    await send('응');
    await page.getByText('승인할 변경 제안이 없어.', { exact: true }).last().waitFor();
    check('cancel and duplicate approval preserve saved note', snapshot() === saved);
    // Reconnect as a fresh Streamlit session, then use its real navigation.
    await page.reload();
    const quest = page.getByText('🎯 Quest Log', { exact: true });
    if (!(await quest.isVisible()) || (await quest.boundingBox()).x < 0) {
      await page.locator('[data-testid="stExpandSidebarButton"], [data-testid="stSidebarCollapsedControl"] button').first().click();
    }
    await quest.click();
    const card = page.locator('.quest-card').filter({ has: page.getByRole('heading', { name: '프로젝트 제출', exact: true }) });
    await card.waitFor();
    const sidebar = page.locator('[data-testid="stSidebar"]');
    const close = sidebar.locator('[data-testid="stSidebarCollapseButton"] button, button[aria-label*="Close"], button[aria-label*="Collapse"]').first();
    if (await close.isVisible()) {
      await close.click();
      await page.waitForFunction(() => {
        const side = document.querySelector('[data-testid="stSidebar"]');
        return !side || side.getBoundingClientRect().right <= 1 || getComputedStyle(side).visibility === 'hidden';
      });
    }
    await card.scrollIntoViewIfNeeded();
    check('Quest card is visibly in front of mobile navigation', await card.evaluate(el => {
      const box = el.getBoundingClientRect();
      return el.contains(document.elementFromPoint(box.left + 30, box.top + 35));
    }));
    check('fresh session shows saved note, four items and 2/4 · 50%', (await card.innerText()).includes('2/4 · 50%')
      && (await card.innerText()).includes('발표 전에 자료 확인') && await card.locator('li').count() === 4);
    const geometry = await page.locator('.quest-card').evaluateAll(cards => cards.map(c => ({
      left: c.getBoundingClientRect().left, right: c.getBoundingClientRect().right,
      contentWidth: c.scrollWidth, clientWidth: c.clientWidth, titleHeight: c.querySelector('h3').clientHeight
    })));
    const long = page.locator('.quest-card').filter({hasText: longTitle});
    check('long title and note retained in mobile card', (await long.innerText()).includes(longNote));
    check('cards and long content fit 390 CSS pixels', geometry.length === 2
      && geometry.every(g => g.left >= 0 && g.right <= 391 && g.contentWidth <= g.clientWidth + 1)
      && geometry[1].titleHeight > geometry[0].titleHeight);
    report.cards = geometry;
    await page.screenshot({ path: path.join(out, 'quest-390.png'), fullPage: true });
    const longNoteElement = long.locator('.quest-note');
    await longNoteElement.scrollIntoViewIfNeeded();
    check('long note is readable after scrolling in the Quest Log', await longNoteElement.evaluate(el => {
      const box = el.getBoundingClientRect();
      return el.contains(document.elementFromPoint(box.left + 12, box.top + box.height / 2))
        && el.scrollWidth <= el.clientWidth + 1;
    }));
    await page.screenshot({ path: path.join(out, 'quest-note-390.png') });
    check('Quest navigation was read only', snapshot() === saved);
    await page.reload();
    await page.getByRole('heading', { name: 'AI Agent', exact: true }).waitFor();
    const followingDay = new Date(Date.parse(futureDay + 'T12:00:00Z') + 86400000).toISOString().slice(0, 10);
    session.run(96, 17, futureDay, '20:00', 60);
    session.run(97, 17, followingDay, '20:00', 60);
    const conflictBefore = snapshot();
    await send(futureDay + ' 동아리 회식 일정 추가');
    await page.getByText(/몇 시에 시작할까/).last().waitFor();
    await send('오후 8시');
    await page.getByText(/얼마나 할 예정이야/).last().waitFor();
    await send('2시간');
    const moveOnly = page.getByRole('button', { name: '‘프로젝트 제출’ ' + futureDay + ' 회차만 옮기기', exact: true });
    const changeDinner = page.getByRole('button', { name: '‘동아리 회식’ 시간 바꾸기', exact: true });
    await moveOnly.waitFor();
    check('collision offers new time, occurrence move and cancel on touch screen',
      await changeDinner.isVisible() && await cancel.isVisible() && await approve.count() === 0);
    await cancel.scrollIntoViewIfNeeded();
    await page.screenshot({ path: path.join(out, 'conflict-choices-390.png') });
    await moveOnly.tap();
    await page.getByRole('button', { name: '22:00', exact: true }).tap();
    await approve.waitFor();
    check('combined preview identifies the occurrence and has made no writes',
      await page.getByText(/회차 ID 96만 이동/).isVisible() && snapshot() === conflictBefore);
    const interval = page.getByText('20:00–21:00 → 22:00–23:00', { exact: true });
    check('mobile preview displays both intervals as ordinary text',
      await interval.isVisible() && await interval.locator('del,s').count() === 0);
    await approve.scrollIntoViewIfNeeded();
    await page.screenshot({ path: path.join(out, 'combined-approval-390.png') });
    await approve.tap();
    await approve.waitFor({ state: 'hidden' });
    const beforeTables = JSON.parse(conflictBefore), afterTables = JSON.parse(snapshot());
    const newTodo = afterTables[0].at(-1), newSession = afterTables[1].at(-1);
    const expectedSessions = beforeTables[1].map(s => s.id === 96 ? { ...s, start_time: '22:00' } : s);
    check('single approval moves exactly one occurrence and inserts the requested dinner',
      JSON.stringify(afterTables[0].slice(0, -1)) === JSON.stringify(beforeTables[0])
      && JSON.stringify(afterTables[1].slice(0, -1)) === JSON.stringify(expectedSessions)
      && JSON.stringify(afterTables.slice(2)) === JSON.stringify(beforeTables.slice(2))
      && newTodo.title === '동아리 회식' && newSession.todo_id === newTodo.id
      && newSession.work_date === futureDay && newSession.start_time === '20:00' && newSession.minutes === 120);
    await page.reload();
    await page.getByRole('heading', { name: 'AI Agent', exact: true }).waitFor();
    const listTab = page.getByText('📋 TODO 목록', { exact: true });
    if (!(await listTab.isVisible()) || (await listTab.boundingBox()).x < 0) {
      await page.locator('[data-testid="stExpandSidebarButton"], [data-testid="stSidebarCollapsedControl"] button').first().tap();
    }
    await listTab.tap();
    await page.getByRole('heading', { name: 'TODO 목록', exact: true }).waitFor();
    if (await close.isVisible()) await close.tap();
    const summary = page.locator('summary').filter({ hasText: '프로젝트 제출 · TODO ID:17' });
    await summary.tap();
    const listItem = page.locator('details').filter({ has: summary });
    await listItem.getByText('수행 일정', { exact: true }).tap();
    const picker = listItem.getByRole('combobox', { name: '수정할 수행 회차' });
    await picker.waitFor();
    check('list requires an explicit choice among multiple occurrences', await listItem.getByText('회차 장소', { exact: true }).count() === 0);
    await picker.tap();
    await page.getByRole('option').filter({ hasText: '회차 ID 96' }).tap();
    const location = listItem.getByRole('textbox', { name: '회차 장소', exact: true });
    await location.fill('스터디실');
    const propose = listItem.getByRole('button', { name: '회차 변경 제안', exact: true });
    await propose.scrollIntoViewIfNeeded();
    check('list edit button fits the 390px viewport', await propose.evaluate(el => {
      const b = el.getBoundingClientRect();
      return b.left >= 0 && b.right <= innerWidth + 1;
    }));
    await page.screenshot({ path: path.join(out, 'todo-attributes-390.png') });
    await propose.tap();
    await listItem.getByRole('button', { name: '승인', exact: true }).waitFor();
    check('list proposal identifies location and retains the original DB', (await listItem.innerText()).includes('스터디실')
      && JSON.stringify(afterTables) === snapshot());
    await listItem.getByRole('button', { name: '승인', exact: true }).tap();
    await page.getByText(/회차의 장소를 스터디실/).waitFor();
    const expectedTables = structuredClone(afterTables);
    expectedTables[1].find(row => row.id === 96).location = '스터디실';
    check('touch approval changes only the selected occurrence location', JSON.stringify(expectedTables) === snapshot());
    if (!(await listItem.evaluate(el => el.open))) await summary.tap();
    await listItem.getByRole('tab', { name: '추가 속성' }).tap();
    await listItem.getByRole('textbox', { name: '프로젝트', exact: true }).fill('졸업 전시');
    await listItem.getByRole('button', { name: '저장', exact: true }).tap();
    const cancelEdit = listItem.getByRole('button', { name: '취소', exact: true });
    await cancelEdit.waitFor();
    check('extra attributes tab previews the selected project without writing', (await listItem.innerText()).includes('졸업 전시')
      && JSON.stringify(expectedTables) === snapshot());
    await cancelEdit.tap();
    await cancelEdit.waitFor({ state: 'hidden' });
    check('cancelling the mobile attribute edit keeps the saved data', JSON.stringify(expectedTables) === snapshot());
    seed.run(170, '전시 준비', '[]', '');
    session.run(171, 170, futureDay, '09:00', 30);
    session.run(172, 170, followingDay, '09:00', 60);
    const beforeQuestLookup = snapshot();
    await page.reload();
    await page.getByRole('heading', { name: 'AI Agent', exact: true }).waitFor();
    if (!(await quest.isVisible()) || (await quest.boundingBox()).x < 0) {
      await page.locator('[data-testid="stExpandSidebarButton"], [data-testid="stSidebarCollapsedControl"] button').first().tap();
    }
    await quest.tap();
    const otherTodo = page.getByRole('combobox', { name: '다른 TODO 확인' });
    await otherTodo.waitFor();
    if (await close.isVisible()) await close.tap();
    await otherTodo.tap();
    const period = futureDay + ' ~ ' + followingDay;
    const oneDayOption = page.getByRole('option', { name: futureDay + ' · 동아리 회식 · TODO ID:' + newTodo.id, exact: true });
    const rangeOption = page.getByRole('option', { name: period + ' · 전시 준비 · TODO ID:170', exact: true });
    await rangeOption.waitFor();
    check('other TODO dropdown shows one date or the full period before selection', await oneDayOption.isVisible());
    await rangeOption.tap();
    const selectedPeriod = page.locator('.quest-dates');
    await selectedPeriod.filter({ hasText: period }).waitFor();
    check('selected TODO period fits on a 390px screen', await selectedPeriod.innerText() === period
      && await selectedPeriod.evaluate(el => el.scrollWidth <= el.clientWidth + 1));
    await selectedPeriod.scrollIntoViewIfNeeded();
    await page.screenshot({ path: path.join(out, 'other-todo-period-390.png') });
    await otherTodo.tap();
    await oneDayOption.tap();
    await page.getByText(futureDay, { exact: true }).and(selectedPeriod).waitFor();
    check('switching to a single day shows one date and leaves the database untouched', snapshot() === beforeQuestLookup);
    report.verdict = 'PASS';
  } catch (error) {
    report.verdict = 'FAIL';
    report.error = String(error);
    if (page) await page.screenshot({ path: path.join(out, 'failure.png') }).catch(() => {});
    throw error;
  } finally {
    fs.writeFileSync(path.join(out, 'results.json'), JSON.stringify(report, null, 2));
    if (browser) await browser.close();
    if (server.exitCode === null && server.signalCode === null) {
      const exited = new Promise(resolve => server.once('exit', resolve));
      if (process.platform === 'win32') {
        // The Windows venv launcher can own a second Python process holding SQLite open.
        execFileSync('taskkill', ['/PID', String(server.pid), '/T', '/F'], { windowsHide: true, stdio: 'ignore' });
      } else {
        server.kill();
      }
      await exited;
    }
    fs.closeSync(log);
    db.close();
    for (const suffix of ['', '-wal', '-shm', '-journal']) fs.rmSync(dbPath + suffix, { force: true });
    fs.rmdirSync(temp);
  }
}
test().catch(error => { console.error(error); process.exitCode = 1; });
