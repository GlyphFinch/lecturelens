import { expect, test } from '@playwright/test';
import { randomUUID } from 'node:crypto';
import { readFile, writeFile } from 'node:fs/promises';
import { resolve } from 'node:path';

const noteText = '中点小于目标时，下一个范围从中点右侧开始。';

async function openMock(page, { newAccount = false } = {}) {
  const instance = process.env.LECTURELENS_DEMO_INSTANCE || 'default';
  if (!/^[a-z0-9-]{1,32}$/.test(instance)) throw new Error('Invalid Mock instance name');
  const stack = new URL(`../../../.demo/stack-${instance}/`, import.meta.url);
  const state = JSON.parse(await readFile(new URL('state.json', stack), 'utf8'));
  if (state.mode !== 'mock' || !state.task_id || !state.ready_seconds || !Number.isInteger(state.ports?.WEB_PORT)) {
    throw new Error('Start the isolated seeded Mock stack before running the browser test');
  }
  const base = `http://127.0.0.1:${state.ports.WEB_PORT}`;
  const { DEMO_PASSWORD: password } = JSON.parse(await readFile(new URL('secrets.json', stack), 'utf8'));
  const email = newAccount ? `phase3-${randomUUID()}@example.com` : 'demo@example.com';
  if (newAccount) {
    const registration = await page.request.post(`${base}/api/auth/register`, { data: { email, password } });
    expect(registration.status()).toBe(200);
  }
  const login = await page.request.post(`${base}/api/auth/login`, { data: { email, password } });
  expect(login.status()).toBe(200);
  const { data: { accessToken, refreshToken, user } } = await login.json();
  await page.addInitScript(({ origin, access, refresh, account }) => {
    if (location.origin !== origin || localStorage.getItem('courselingo.accessToken')) return;
    localStorage.setItem('courselingo.accessToken', access);
    localStorage.setItem('courselingo.refreshToken', refresh);
    localStorage.setItem('courselingo.userEmail', account);
  }, { origin: base, access: accessToken, refresh: refreshToken, account: email });
  return { base, taskId: state.task_id, userId: user.userId };
}

const publicPathParts = new Set([
  'api', 'artifacts', 'assets', 'auth', 'chapters', 'command', 'download', 'embedded-subtitles',
  'events', 'evidence', 'generate', 'image', 'index-status', 'keyframes', 'login', 'me', 'media',
  'model-usage', 'parts', 'playback-token', 'qa', 'register', 'results', 'sessions', 'settings',
  'status', 'study', 'tasks', 'turns', 'tutor', 'upload', 'uploads',
]);

function diagnosticUrl(rawUrl) {
  const url = new URL(rawUrl);
  const origin = /^https?:\/\/127\.0\.0\.1(?::\d+)?$/.test(url.origin) ? url.origin : '{origin}';
  if (url.protocol === 'blob:') return 'blob:' + origin + '/{object}';
  if (!/^https?:$/.test(url.protocol)) return '{redacted-url}';
  const path = url.pathname.split('/').map(part => part && (publicPathParts.has(part) ? part : '{redacted}')).join('/');
  return origin + path;
}

function monitor(page, retiredUploadSubtitle = () => undefined) {
  const counts = { pageErrors: 0, consoleErrors: 0, failedLocalRequests: [], externalRequests: 0, httpErrors: {} };
  page.on('pageerror', () => counts.pageErrors++);
  page.on('console', message => { if (message.type() === 'error') counts.consoleErrors++; });
  page.on('request', request => {
    if (/^https?:/.test(request.url()) && new URL(request.url()).hostname !== '127.0.0.1') counts.externalRequests++;
  });
  page.on('requestfailed', request => {
    const reason = request.failure()?.errorText;
    if (reason === 'net::ERR_ABORTED') return;
    // Chromium can finish requesting the upload preview's text track after navigation revokes its URL.
    if (reason === 'net::ERR_FILE_NOT_FOUND' && request.method() === 'GET'
        && request.resourceType() === 'texttrack' && request.url().startsWith('blob:')
        && request.url() === retiredUploadSubtitle()
        && /^\/tasks(?:\/[^/]+)?$/.test(new URL(page.url()).pathname)) return;
    counts.failedLocalRequests.push({
      method: request.method(),
      url: diagnosticUrl(request.url()),
      resourceType: request.resourceType(),
      reason: /^net::ERR_[A-Z0-9_]+$/.test(reason) ? reason : 'Unknown network error',
    });
  });
  page.on('response', response => {
    if (response.status() < 400) return;
    const path = new URL(response.url()).pathname.replace(/\/tasks\/[^/]+/, '/tasks/{course}');
    const key = `${response.status()} ${response.request().method()} ${path}`;
    counts.httpErrors[key] = (counts.httpErrors[key] ?? 0) + 1;
  });
  return counts;
}

const evidencePath = (page, name, extension) => {
  const dir = process.env.LECTURELENS_SCREENSHOT_DIR;
  return dir ? resolve(dir, `${page.viewportSize().width}-${name}.${extension}`) : undefined;
};

async function screenshot(page, name) {
  const path = evidencePath(page, name, 'png');
  if (path) await page.screenshot({ path, animations: 'disabled' });
}

async function record(page, name, counts) {
  const path = evidencePath(page, name, 'json');
  if (path) await writeFile(path, JSON.stringify(counts, null, 2) + '\n');
  expect(counts.pageErrors).toBe(0);
  expect(counts.failedLocalRequests).toEqual([]);
  expect(counts.externalRequests).toBe(0);
}

async function expectFit(page) {
  expect(await page.evaluate(() => document.documentElement.scrollWidth)).toBe(page.viewportSize().width);
}

test('keeps verified citation and playback notes across reload and returns focus from the source', async ({ page }) => {
  const { base, taskId, userId } = await openMock(page);
  const counts = monitor(page);
  await page.goto(`${base}/tasks/${taskId}?view=tutor&layout=continuous`);
  const nav = page.getByRole('navigation', { name: '课程内容导航' });
  const tutor = page.getByRole('region', { name: 'Tutor', exact: true });
  const composer = tutor.getByLabel('向课程 Tutor 提问');
  await expect(composer).toBeVisible();
  await expectFit(page);
  await screenshot(page, 'tutor-restore');
  await expect(tutor.getByText('正在恢复对话…')).toBeHidden();
  await tutor.getByRole('button', { name: '新对话' }).click();
  await composer.fill('为什么 low 大于 high 时循环就停止？');
  await tutor.getByRole('button', { name: '发送', exact: true }).click();
  const citation = tutor.getByRole('button', { name: /^定位出处/ }).first();
  await expect(citation).toBeVisible({ timeout: 45_000 });
  await screenshot(page, 'tutor-cited');
  const wide = page.viewportSize().width > 1024;
  if (wide) {
    const source = await page.getByRole('region', { name: '视频与课程材料' }).boundingBox();
    const learning = await page.getByRole('region', { name: '课程学习工作台' }).boundingBox();
    expect(source.width / (source.width + learning.width)).toBeCloseTo(0.56, 2);
  }
  await composer.fill('保留这条未发送的追问');
  await citation.focus();
  await page.keyboard.press('Enter');
  const highlighted = page.locator('.timeline-row[data-reference="true"]');
  await expect(highlighted).toBeFocused();
  await expectFit(page);
  await screenshot(page, 'verified-source');
  await page.getByRole('button', { name: '返回当前学习任务' }).click();
  await expect(citation).toBeFocused();
  await expect(composer).toHaveValue('保留这条未发送的追问');

  await citation.press('Enter');
  const write = page.getByRole('button', { name: /写笔记$/ });
  await expect(write).toBeVisible();
  await write.click();
  const textarea = page.getByRole('textbox', { name: '记录你的理解' });
  await expect(textarea).toBeFocused();
  await expect(page.getByText('当前证据', { exact: false })).toBeVisible();
  await textarea.fill(noteText);
  await page.getByRole('button', { name: '保存笔记' }).click();
  await expect(page.getByRole('status').filter({ hasText: '笔记已保存' })).toBeVisible();
  await screenshot(page, 'note-saved');

  await page.reload();
  await expect(page.getByText(noteText, { exact: true })).toBeVisible();
  const savedSource = page.getByRole('button', { name: /^定位出处/ });
  await savedSource.press('Enter');
  await expect(highlighted).toBeFocused();
  await page.getByRole('button', { name: '返回当前学习任务' }).click();
  await expect(savedSource).toBeFocused();
  await page.getByRole('button', { name: '删除笔记', exact: true }).click();
  await page.getByRole('button', { name: '确认删除' }).click();
  await expect(page.getByText(noteText, { exact: true })).toHaveCount(0);

  if (wide) await page.getByRole('navigation', { name: '课程内容视图' }).getByRole('button', { name: '章节' }).click();
  else {
    await nav.getByRole('button', { name: '课程材料' }).click();
    await page.getByRole('navigation', { name: '课程内容视图' }).getByRole('button', { name: '章节' }).click();
  }
  await expect(page.getByRole('region', { name: '课程章节' })).toBeVisible();
  const video = page.getByLabel('课程视频', { exact: true });
  await expect.poll(() => video.evaluate(element => element.readyState)).toBeGreaterThan(0);
  await nav.getByRole('button', { name: wide ? '个人笔记' : '返回 个人笔记', exact: true }).click();
  await expect(page.getByText(/播放位置$/, { exact: false })).toBeVisible();
  await textarea.fill('记住当前播放位置');
  await page.getByRole('button', { name: '保存笔记' }).click();
  await page.getByRole('button', { name: /^跳到播放位置/ }).click();
  await expect(video).toBeVisible();
  await page.getByRole('button', { name: '返回当前学习任务' }).click();
  await expect(page.getByRole('button', { name: /^跳到播放位置/ })).toBeFocused();

  const key = `lecturelens.courseNotes.v1:${userId}:${encodeURIComponent(taskId)}`;
  await page.evaluate(storageKey => localStorage.setItem(storageKey, '{"unexpected":true}'), key);
  await page.reload();
  await expect(page.getByRole('alert').filter({ hasText: '无法读取此课程的本地笔记' })).toBeVisible();
  await expect(page.getByText('记住当前播放位置', { exact: true })).toHaveCount(0);
  await screenshot(page, 'note-storage-error');
  await record(page, 'note-network-counts', counts);
  expect(counts.httpErrors).toEqual({});
});

test('uses an empty account, recovers a library read failure, and shows upload receipts', async ({ page }) => {
  const { base, taskId } = await openMock(page, { newAccount: true });
  let uploadSubtitle;
  const counts = monitor(page, () => uploadSubtitle);
  const taskList = url => url.pathname === '/api/tasks' && url.searchParams.has('page');
  let fail = true;
  let release;
  const firstRead = new Promise(resolve => { release = resolve; });
  await page.route(taskList, async route => {
    if (!fail) return route.continue();
    fail = false;
    await firstRead;
    return route.fulfill({ status: 503, json: { code: 'SERVICE_UNAVAILABLE' } });
  });
  try {
    await page.goto(`${base}/tasks`);
    const loading = page.getByRole('status').filter({ hasText: '正在加载课程' });
    await expect(loading).toBeVisible();
    await screenshot(page, 'library-loading');
  } finally {
    release();
  }
  await expect(page.getByRole('alert')).toBeVisible();
  await screenshot(page, 'library-recoverable-error');
  await page.getByRole('button', { name: '刷新', exact: true }).click();
  await expect(page.getByText('还没有课程视频', { exact: true })).toBeVisible();
  await expect(page.getByRole('main').getByRole('link', { name: '上传视频', exact: true })).toHaveCount(1);
  await page.getByRole('button', { name: '更多操作' }).click();
  await expect(page.getByRole('menuitem', { name: '模型管理' })).toBeVisible();
  await expect(page.getByRole('menuitem', { name: '批量管理' })).toHaveCount(0);
  await screenshot(page, 'library-empty');

  await page.goto(`${base}/tasks/${taskId}?view=notes&layout=continuous`);
  await expect(page.getByText('课程不可用或权限已变化')).toBeVisible();
  await expect(page.getByRole('textbox', { name: '记录你的理解' })).toHaveCount(0);
  expect(counts.httpErrors).toEqual({ '503 GET /api/tasks': 1, '404 GET /api/tasks/{course}': 1 });

  await page.goto(`${base}/upload`);
  await expectFit(page);
  await screenshot(page, 'upload-empty');
  const input = page.locator('input[type=file]');
  await input.setInputFiles({ name: 'invalid.txt', mimeType: 'text/plain', buffer: Buffer.from('synthetic invalid file') });
  await expect(page.getByRole('alert')).toContainText('仅支持');
  await screenshot(page, 'upload-invalid');
  await input.setInputFiles(new URL('../../../fixtures/demo/binary-search-demo.mp4', import.meta.url).pathname);
  await expect(page.getByRole('status').filter({ hasText: '文件类型已通过检查' })).toBeVisible();
  await screenshot(page, 'upload-picked');
  await page.getByRole('button', { name: '开始上传', exact: true }).click();
  await expect(page.getByRole('status').filter({ hasText: '服务器已接收视频' })).toBeVisible({ timeout: 45_000 });
  await expect(page.getByRole('progressbar', { name: '视频上传进度' })).toHaveAttribute('aria-valuenow', '100');
  const previewHelp = page.locator('.preview-note > summary');
  await expect(previewHelp.getByRole('button')).toHaveCount(0);
  await previewHelp.press('Enter');
  await expect(page.getByText(/播放刚上传的原始视频/)).toBeVisible();
  await expect.poll(() => page.locator('video').evaluate(element => element.readyState)).toBeGreaterThan(0);
  await expectFit(page);
  const processCourse = page.getByRole('button', { name: '开始处理', exact: true });
  if (page.viewportSize().width >= 1024) await expect(processCourse).toBeInViewport();
  await screenshot(page, 'upload-received');

  uploadSubtitle = await page.locator('.upload-confirmation video track[kind="subtitles"]').getAttribute('src');
  await processCourse.click();
  await expect(page).toHaveURL(/\/tasks\/[^/?]+/);
  await screenshot(page, 'course-processing');
  await page.getByRole('link', { name: '返回课程库', exact: true }).click();
  const courseCard = page.getByRole('article').filter({ has: page.getByRole('heading', { name: 'binary-search-demo', exact: true }) });
  await expect(courseCard.getByText('可以学习', { exact: true })).toBeVisible({ timeout: 90_000 });
  await expectFit(page);
  await screenshot(page, 'library-course');
  await record(page, 'upload-network-counts', counts);
});

test('keeps long course lists navigable across pages and batch mode', async ({ page }) => {
  const { base } = await openMock(page);
  await page.route(url => url.pathname === '/api/tasks' && url.searchParams.has('page'), route => {
    const current = Number(new URL(route.request().url()).searchParams.get('page'));
    const items = Array.from({ length: current === 1 ? 100 : 2 }, (_, index) => ({
      taskId: `fixture-course-${current}-${index}`,
      courseName: current === 1 && index === 0 ? '长名称'.repeat(50) : `测试课程 ${current}-${index + 1}`,
      status: 'SUCCEEDED',
      targetLanguage: 'zh-CN',
      currentStage: 'DONE',
    }));
    return route.fulfill({ json: { code: '0', data: { items, page: current, pageSize: 100, total: 102 } } });
  });
  await page.goto(`${base}/tasks`);
  await expect(page.getByRole('article')).toHaveCount(100);
  await expectFit(page);
  await screenshot(page, 'library-long-list');
  await page.getByRole('button', { name: '下一页' }).press('Enter');
  await expect(page.getByRole('article')).toHaveCount(2);
  await expect(page.getByRole('heading', { name: '测试课程 2-2' })).toBeVisible();

  await page.getByRole('button', { name: '更多操作' }).click();
  await page.getByRole('menuitem', { name: '批量管理' }).click();
  await page.getByRole('button', { name: '全选当前列表' }).click();
  await expect(page.getByText('已选择 2 项')).toBeVisible();
  await page.getByRole('button', { name: '上一页' }).click();
  await expect(page.getByRole('article')).toHaveCount(100);
  await expect(page.getByText('已选择 0 项')).toBeVisible();
  await expectFit(page);
});

test('turns a Tutor question into one exercise, saves, compares, revises and resumes', async ({ page }) => {
  const { base, taskId } = await openMock(page);
  const button = name => page.getByRole('button', { name, exact: true });
  const commands = [];
  page.on('request', request => {
    if (request.method() === 'POST' && /\/study\/(?:scoped-)?command$/.test(request.url())) {
      commands.push(request.postDataJSON().operation);
    }
  });
  await page.goto(`${base}/tasks/${taskId}?view=tutor`);
  const editor = page.getByRole('textbox', { name: '就本课提问' });
  const transcript = page.locator('.lesson-transcript');
  await expect(transcript).toContainText('原文 · 演示模式不翻译');
  await expect(transcript).toContainText(/binary search/i);
  await expect(transcript).not.toContainText('本地演示翻译');
  const question = '为什么要排除已经比较过的中点？';
  await expect(editor).toBeEnabled();
  await editor.fill(question);
  await button('发送').click();
  await expect(page.locator('.tutor--lesson .messages > li').last()).toContainText(question);
  await expect(page.locator('.tutor--lesson .messages > li').last().locator('button.citation').first()).toBeVisible();
  await page.locator('.tutor--lesson .messages > li').last().getByRole('button', { name: '做一道练习' }).click();
  await expect(page.getByRole('textbox', { name: '学习目标' })).toHaveValue(question);
  await expect(page.locator('.tutor-basis')).toContainText('段原文出题');
  expect(commands).not.toContain('START');
  // Hold delivery, not the job, so switching tabs races neither a fast Mock nor SSE.
  let resume;
  const held = new Promise(resolve => { resume = resolve; });
  await page.route('**/study/runs/*/events**', async route => {
    await held;
    await route.continue();
  });
  const readsBeforeStart = commands.filter(op => op === 'READ').length;
  const startRequest = page.waitForRequest(req => req.url().endsWith('/study/scoped-command') && req.postDataJSON().operation === 'START');
  await button('出一道题').click();
  const start = (await startRequest).postDataJSON();
  expect(start.practice_format).toBe('single');
  expect(start.learning_scope.kind).toBe('segments');
  expect(start.learning_scope.policy).toBe('strict');
  expect(start.learning_scope.evidence_ids.length).toBeGreaterThan(0);
  const nav = page.getByRole('navigation', { name: '课程学习导航' });
  try {
    await expect(page.locator('.run-progress')).toContainText('可以继续看课');
    await nav.getByRole('button', { name: '笔记' }).click();
    await expect(nav).toContainText('出题中');
  } finally { resume(); }
  await expect(nav).toContainText('练习就绪');
  await nav.getByRole('button', { name: '练习就绪' }).click();
  const answer = page.getByRole('textbox', { name: '第 1 题作答' });
  await expect(answer).toBeVisible();
  expect(commands.filter(op => op === 'READ')).toHaveLength(readsBeforeStart + 1);
  await expect(page.locator('.question-nav')).toHaveCount(0);
  const coach = page.locator('.single-feedback');
  await expect(coach).toHaveCount(0);
  await answer.fill('为了缩小范围。');
  await button('保存作答').click();
  await expect(page.getByText('已保存第 1 版', { exact: true })).toBeVisible();
  await button('检查我的思路').click();
  await expect(coach.locator('.learner-quote')).toHaveText('为了缩小范围。');
  await expect(button('检查我的思路')).toHaveCount(0);
  await expect(coach.locator('.next-step')).toContainText('哪一句原文');
  await coach.getByText(/查看课程证据/).click();
  await expect(coach.getByRole('button', { name: /回看这段课程证据/ })).toBeVisible();
  expect(commands).not.toContain('ANSWERS');
  await button('对照解题步骤').click();
  await expect(page.locator('.single-key li').first()).toBeVisible();
  const steps = page.getByRole('region', { name: '解题步骤' });
  await expect(steps).toBeFocused();
  const video = await page.locator('video').first().boundingBox();
  expect(video.y).toBeGreaterThanOrEqual(0);
  if (page.viewportSize().width <= 1024) expect((await steps.boundingBox()).y).toBeGreaterThan(video.y + video.height);
  await button('收起步骤，重新作答').click();
  await expect(answer).toBeFocused();
  const revised = '已经比较的中点不是目标。排除中点，才能保证搜索范围严格缩小。';
  await answer.fill(revised);
  await button('保存作答').click();
  await expect(page.getByText('已保存第 2 版', { exact: true })).toBeVisible();
  await expect(coach).toContainText('下面反馈仅对应旧版');
  await button('检查我的思路').click();
  await expect(coach.locator('.learner-quote')).toHaveText(revised);
  await page.reload();
  await expect(answer).toHaveValue(revised);
  await expect(page.locator('.tutor-basis')).toContainText(`仅用已保存的 ${start.learning_scope.evidence_ids.length} 段原文`);
  await expect(coach.locator('.learner-quote')).toHaveText(revised);
  const versions = coach.getByRole('combobox', { name: '第 1 题反馈记录' });
  await versions.selectOption({ index: 1 });
  await expect(coach.locator('.learner-quote')).toHaveText('为了缩小范围。');
  await expect(button('检查我的思路')).toHaveCount(0);
  await button('回到我的作答').click();
  await expect(answer).toBeFocused();
  await expect(answer).toHaveValue(revised);
  expect(commands.filter(operation => operation === 'START_FEEDBACK')).toHaveLength(2);
  await expect(page.locator('.single-key')).toHaveCount(0);
  await button('修改记录').click();
  await expect(page.locator('.answer-history article')).toHaveCount(2);
  expect(commands.filter(operation => operation === 'START')).toHaveLength(1);
  await expectFit(page);
});
