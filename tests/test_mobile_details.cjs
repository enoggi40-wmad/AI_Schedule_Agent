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
  const env = { ...process.env, TODO_AGENT_DB_PATH: dbPath, TODO_AGENT_DEBUG: '0' };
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
    const context = await browser.newContext({ viewport: report.viewport, locale: 'ko-KR', timezoneId: 'Asia/Seoul' });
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
    await send('프로젝트 제출에 기획, 개발, 테스트, 보고서 작성 추가해줘');
    await approve.waitFor();
    check('add proposal visible before any DB change', snapshot() === before);
    const ab = await approve.boundingBox(), cb = await cancel.boundingBox();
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
    report.verdict = 'PASS';
  } catch (error) {
    report.verdict = 'FAIL';
    report.error = String(error);
    if (page) await page.screenshot({ path: path.join(out, 'failure.png') }).catch(() => {});
    throw error;
  } finally {
    fs.writeFileSync(path.join(out, 'results.json'), JSON.stringify(report, null, 2));
    if (browser) await browser.close();
    const exited = server.exitCode !== null ? Promise.resolve() : new Promise(resolve => server.once('exit', resolve));
    server.kill();
    await exited;
    fs.closeSync(log);
    db.close();
    for (const suffix of ['', '-wal', '-shm', '-journal']) fs.rmSync(dbPath + suffix, { force: true });
    fs.rmdirSync(temp);
  }
}
test().catch(error => { console.error(error); process.exitCode = 1; });
