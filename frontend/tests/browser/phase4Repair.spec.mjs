import { expect, test } from '@playwright/test';
import { readFile, writeFile } from 'node:fs/promises';
import { fileURLToPath } from 'node:url';
import { createB1Fixture } from './b1Fixture.mjs';

const path = relative => fileURLToPath(new URL(relative, import.meta.url));
const course = '/tasks/synthetic';
const email = 'synthetic@example.invalid';
const draftText = '保留这条未发送的追问';
const vtt = await readFile(path('../../../fixtures/demo/binary-search.en.vtt'), 'utf8');
const longPassage = vtt.trim().split(/\r?\n\r?\n/).slice(1, 9).map(cue => cue.split(/\r?\n/).slice(1).join(' ')).join(' ');
const rows = [
  { segmentIndex: 1, startMillis: 0, endMillis: 64_000, language: 'en', sourceText: longPassage },
  { segmentIndex: 2, startMillis: 64_000, endMillis: 80_000, language: 'en', sourceText: 'Trace the example in the sorted array.' },
];

let fixture;
test.beforeAll(async () => {
  const instance = process.env.LECTURELENS_DEMO_INSTANCE;
  if (instance && !/^[a-z0-9-]{1,32}$/.test(instance)) throw new Error('Invalid Mock instance name');
  const dist = process.env.LECTURELENS_DIST_DIR || (instance ? path(`../../../.demo/stack-${instance}/dist`) : path('../../dist'));
  await readFile(`${dist}/index.html`);
  fixture = await createB1Fixture({ dist, media: path('../../../fixtures/demo/binary-search-demo.mp4') });
});
test.afterAll(async () => { await fixture?.close(); });

async function signIn(page, target) {
  await page.route('**/*', route =>
    new URL(route.request().url()).origin === fixture.origin ? route.fallback() : route.abort());
  await page.goto(`${fixture.origin}/login?redirect=${encodeURIComponent(target)}`);
  await page.getByPlaceholder('you@example.com').click();
  await page.getByPlaceholder('you@example.com').fill(email);
  await page.getByPlaceholder('请输入密码').click();
  await page.getByPlaceholder('请输入密码').fill('synthetic-local-password');
  await page.getByRole('button', { name: '登录', exact: true }).click();
  await expect(page).toHaveURL(url => url.pathname + url.search === target);
}
const openCourse = (page, view) => signIn(page, `${course}?view=${view}&layout=continuous`);
const screenshot = (page, testInfo, name) => page.screenshot({
  path: testInfo.outputPath(`${name}.png`), animations: 'disabled',
  mask: [page.getByText(email, { exact: true })], maskColor: '#fffdf8',
});

for (const due of [0, 4]) {
  test(`the learning button stays under the pointer while review counts arrive (${due} due)`, async ({ page }) => {
    let release;
    const gate = new Promise(done => { release = done; });
    const task = { taskId: 'synthetic', courseName: '一次只看一个关键步骤', status: 'SUCCEEDED', targetLanguage: 'zh-CN' };
    await page.route('**/api/tasks?*', route => route.fulfill({
      json: { code: '0', data: { items: [task], total: 1, page: 1, pageSize: 100 } },
    }));
    await page.route('**/api/tasks/synthetic/study/review-summary', async route => {
      await gate;
      await route.fulfill({ json: { code: '0', data: { revision: 1, wrong_count: due, due_count: due } } });
    });
    await signIn(page, '/tasks');
    const waiting = page.getByText('正在读取复习进度…');
    const enter = page.getByRole('button', { name: '进入学习', exact: true });
    let before;
    try {
      await expect(waiting).toBeVisible();
      await enter.scrollIntoViewIfNeeded();
      before = await enter.boundingBox();
      await page.mouse.move(before.x + before.width / 2, before.y + before.height / 2);
      await page.mouse.down();
      // Hold the press through any transition. A fast response otherwise
      // samples only the first frame of a moving hit target.
      await enter.evaluate(async button => {
        await Promise.allSettled(button.getAnimations().map(animation => animation.finished));
      });
    } finally { release(); }
    await expect(waiting).toHaveCount(0);
    if (due) await expect(page.getByRole('button', { name: /到期闪卡/ })).toBeVisible();
    const after = await enter.boundingBox();
    await page.mouse.up();
    expect(after.y).toBeCloseTo(before.y, 0);
    expect(after.x).toBeCloseTo(before.x, 0);
    await expect(page).toHaveURL(url => url.pathname === course);
  });
}

async function tutorFixture(page, citationStart = rows[0].startMillis) {
  const citation = {
    evidence_id: 'course:synthetic:subtitle:1:r1', start_ms: citationStart, end_ms: rows[0].endMillis,
    source_type: 'SUBTITLE', text: longPassage,
  };
  const session = { session_id: 'citation-session', revision: 1, status: 'active', model_calls: 1, max_calls: 40 };
  const turn = {
    turn_id: 'citation-turn', client_turn_id: 'fixture-turn', ordinal: 1, status: 'completed',
    learner_text: '为什么 low 大于 high 时循环就停止？', outcome: 'answered',
    answer: `可以核对这段课程原文 [${citation.evidence_id}]`, citations: [citation], socratic: false,
  };
  const state = { revisionReads: 0, revision: 1, sourceReads: 0, sourceMissing: false, denied: false, videoUnavailable: false, posts: 0 };
  const reply = (route, data, status = 200) => route.fulfill({ status, json: { code: '0', data } });
  await page.route('**/api/**', async route => {
    const { pathname } = new URL(route.request().url());
    const base = `/api${course}`;
    if (route.request().method() === 'POST' && /\/tutor\/|\/study\//.test(pathname)) state.posts++;
    if (pathname === `${base}/tutor/sessions`) return reply(route, { sessions: [session], revision: 1 });
    if (pathname === `${base}/tutor/sessions/${session.session_id}`) return reply(route, { session, turns: [turn] });
    if (pathname === `${base}/evidence/index-status`) {
      state.revisionReads++;
      return reply(route, { revision: state.revision, status: 'READY' }, state.denied ? 404 : 200);
    }
    if (state.denied && pathname === base) return reply(route, null, 404);
    if (state.videoUnavailable && pathname === `${base}/playback-token`) return reply(route, null, 409);
    if (pathname === `${base}/results`) {
      state.sourceReads++;
      const response = await route.fetch();
      const { data } = await response.json();
      return reply(route, { ...data, subtitles: state.sourceMissing ? rows.slice(1) : rows, translationStatus: 'SKIPPED', translatedFullText: '' });
    }
    return route.fallback();
  });
  return { citation, state };
}

async function openCitation(page) {
  const tutor = page.getByRole('region', { name: 'Tutor', exact: true });
  const draft = tutor.getByLabel('向课程 Tutor 提问');
  const trigger = tutor.getByRole('button', { name: /^定位出处/ }).first();
  await draft.fill(draftText);
  await trigger.focus();
  await page.keyboard.press('Enter');
  const reference = page.locator('.timeline-row[data-reference=true]');
  await expect(reference).toBeFocused();
  return { draft, trigger, reference };
}

const header = page => page.locator('.evidence-reading__return');
const jump = page => header(page).getByRole('button', { name: '跳到视频', exact: true });
const back = page => header(page).getByRole('button', { name: '返回当前学习任务' });
const writeNote = page => header(page).getByRole('button', { name: /写笔记$/ });
const video = page => page.getByLabel('课程视频', { exact: true });

async function controlGeometry(control) {
  return control.evaluate(el => {
    const { left, top, right, bottom, width, height } = el.getBoundingClientRect();
    return {
      top, bottom, width, height,
      fullyInView: left >= 0 && top >= 0 && right <= innerWidth && bottom <= innerHeight && width > 0 && height > 0,
      centerHitTest: el.contains(document.elementFromPoint(left + width / 2, top + height / 2)),
    };
  });
}

test('long Tutor citation exposes a keyboard video jump before scrolling', async ({ page, isMobile }, testInfo) => {
  const { citation, state } = await tutorFixture(page);
  await openCourse(page, 'tutor');
  await expect(page.locator('.login-success-message')).toBeHidden();
  const { draft, trigger, reference } = await openCitation(page);
  await expect(reference).toContainText('00:00:00 - 00:01:04');
  const controls = await Promise.all([jump(page), back(page), writeNote(page)].map(controlGeometry));
  for (const box of controls) {
    expect(box).toMatchObject({ fullyInView: true, centerHitTest: true });
    if (isMobile) expect(box.height).toBeGreaterThanOrEqual(44);
  }
  expect(await page.evaluate(() => document.documentElement.scrollWidth)).toBe(page.viewportSize().width);
  await expect(reference.getByRole('button')).toHaveCount(0);
  await screenshot(page, testInfo, 'first-view');
  if (isMobile) await expect(video(page)).toBeHidden();

  const before = { revisions: state.revisionReads, source: state.sourceReads };
  await jump(page).focus();
  await page.keyboard.press('Enter');
  await expect(video(page)).toBeInViewport();
  await expect.poll(() => video(page).evaluate(el => el.readyState)).toBeGreaterThan(0);
  await expect.poll(() => video(page).evaluate(el => Math.round(el.currentTime * 1000))).toBe(citation.start_ms);
  await expect(video(page)).toHaveJSProperty('paused', true);
  await expect(jump(page)).toBeFocused();
  expect(state.revisionReads - before.revisions).toBe(2);
  expect(state.sourceReads - before.source).toBe(1);
  await screenshot(page, testInfo, 'paused-video');

  await back(page).press('Enter');
  await expect(trigger).toBeFocused();
  await expect(draft).toHaveValue(draftText);
  await screenshot(page, testInfo, 'tutor-return');

  await trigger.press('Enter');
  await writeNote(page).press('Enter');
  await expect(page.getByRole('textbox', { name: '记录你的理解' })).toBeFocused();
  await expect(page.getByText('当前证据', { exact: false })).toBeVisible();
  await screenshot(page, testInfo, 'citation-note');
  expect(state.posts).toBe(0);
  await writeFile(testInfo.outputPath('geometry.json'), JSON.stringify({
    viewport: page.viewportSize(), controls, citationMs: citation.start_ms, paused: true, revisionReads: 2, sourceReads: 1, runWrites: state.posts,
  }, null, 2));
});

test('uses the exact citation time and keeps other transcript seeks active', async ({ page }) => {
  const { citation } = await tutorFixture(page, 2_250);
  await openCourse(page, 'tutor');
  await openCitation(page);
  await jump(page).press('Enter');
  await expect(video(page)).toBeVisible();
  await expect.poll(() => video(page).evaluate(el => Math.round(el.currentTime * 1000))).toBe(citation.start_ms);
  await page.locator('.timeline-row[data-segment="2"]').getByRole('button', { name: /片段 2$/ }).press('Enter');
  await expect.poll(() => video(page).evaluate(el => Math.round(el.currentTime * 1000))).toBe(rows[1].startMillis);
  await expect(jump(page)).toHaveCount(0);
});

for (const failure of ['revision', 'permission', 'source', 'video']) {
  test(`citation header honors ${failure} eligibility`, async ({ page }) => {
    const { state } = await tutorFixture(page);
    state.videoUnavailable = failure === 'video';
    await openCourse(page, 'tutor');
    const { draft, reference } = await openCitation(page);
    if (state.videoUnavailable) {
      await expect(jump(page)).toHaveCount(0);
      await expect(reference.getByRole('button', { name: '跳到视频', exact: true })).toBeVisible();
      await expect(video(page)).toHaveCount(0);
      return;
    }
    state.revision = failure === 'revision' ? 2 : 1;
    state.sourceMissing = failure === 'source';
    state.denied = failure === 'permission';
    await jump(page).press('Enter');
    await expect(jump(page)).toHaveCount(0);
    await expect(reference).toHaveCount(0);
    if (state.denied) await expect(page.getByText('课程不可用或权限已变化')).toBeVisible();
    else {
      await expect(page.locator('.evidence-navigation-error')).toContainText(state.sourceMissing ? '课程原文不可定位' : '课程资料已更新');
      await expect(draft).toHaveValue(draftText);
    }
    expect(state.posts).toBe(0);
  });
}

test('login feedback and practice controls use readable, usable targets', async ({ page }, testInfo) => {
  await openCourse(page, 'agent');
  const toast = page.locator('.login-success-message');
  await expect(toast).toBeVisible();
  await expect(toast).toHaveCSS('background-color', 'rgb(230, 241, 233)');
  await expect(toast.locator('.el-message__content')).toHaveCSS('color', 'rgb(35, 92, 69)');
  await screenshot(page, testInfo, 'login-success');
  await expect(toast).toBeHidden();

  const format = page.getByRole('combobox', { name: '练习形式', exact: true });
  const approval = page.getByRole('checkbox', { name: '发布前由我审批', exact: true });
  const newGoal = page.locator('.new-study-goal > summary');
  if (!await format.isVisible()) await newGoal.press('Enter');
  await expect(format).toBeVisible();
  const formatBox = await format.boundingBox();
  const approvalBox = await approval.boundingBox();
  expect(formatBox.height).toBeGreaterThanOrEqual(44);
  expect(approvalBox.height).toBeGreaterThanOrEqual(24);
  expect(approvalBox.width).toBeGreaterThanOrEqual(24);
  await approval.press('Space');
  await expect(approval).toBeChecked();
  await format.selectOption('choice');
  await expect(approval).toBeDisabled();
  await format.selectOption('open');
  await expect(approval).toBeEnabled();
  await screenshot(page, testInfo, 'practice-controls');
});

test('upload receipt names progress and Study waits for the course readiness event', async ({ page }, testInfo) => {
  const media = path('../../../fixtures/demo/binary-search-demo.mp4');
  const sizeBytes = (await readFile(media)).length;
  const uploadId = 'fixture-upload';
  const session = { uploadId, status: 'UPLOADING' };
  const sessions = '/api/uploads/sessions';
  const taskApi = `/api${course}`;
  let studyReads = 0, created = 0, ready = false;
  let publishReady;
  const waitForReady = new Promise(resolve => { publishReady = resolve; });
  const replies = new Map([
    [sessions, session],
    [`${sessions}/${uploadId}/missing-chunks`, { ...session, totalChunks: 1, uploadedChunks: [], missingChunks: [0], allUploaded: false }],
    [`${sessions}/${uploadId}/chunks/0`, { ...session, chunkIndex: 0, uploaded: true }],
    [`${sessions}/${uploadId}/complete`, { uploadId, status: 'COMPLETED', sizeBytes }],
    [`/api/uploads/${uploadId}/playback-token`, { playbackUrl: '/synthetic.mp4', expiresAt: '2099-01-01T00:00:00Z' }],
    [`/api/uploads/${uploadId}/embedded-subtitles`, { status: 'NOT_FOUND', tracks: [], selectedStreamIndex: null }],
  ]);
  const reply = (route, data) => route.fulfill({ json: { code: '0', data } });
  await page.route('**/api/**', async route => {
    const { pathname } = new URL(route.request().url());
    if (replies.has(pathname)) return reply(route, replies.get(pathname));
    if (pathname === '/api/tasks' && route.request().method() === 'POST') {
      created++;
      return reply(route, { taskId: 'synthetic' });
    }
    if (pathname === taskApi) {
      const response = await route.fetch();
      const { data } = await response.json();
      return reply(route, { ...data, status: 'RUNNING', currentStage: 'TRANSCRIBE', learningReady: ready });
    }
    if (pathname === `${taskApi}/events`) {
      await waitForReady;
      return route.fulfill({
        contentType: 'text/event-stream',
        body: `event: snapshot\ndata: ${JSON.stringify({ taskId: 'synthetic', status: 'RUNNING', progressPercent: 75, currentStage: 'TRANSLATE', learningReady: true })}\n\n`,
      });
    }
    if (pathname === `${taskApi}/study/status`) studyReads++;
    return route.fallback();
  });
  try {
    await signIn(page, '/upload');
    await page.locator('input[type=file]').setInputFiles(media);
    await page.getByRole('button', { name: '开始上传', exact: true }).click();
    await expect(page.getByRole('status').filter({ hasText: '服务器已接收视频' })).toBeVisible();
    await expect(page.getByRole('progressbar', { name: '视频上传进度' })).toHaveAttribute('aria-valuenow', '100');
    const preview = page.locator('.preview-note > summary');
    await expect(preview.getByRole('button')).toHaveCount(0);
    await preview.press('Enter');
    await expect(page.getByText(/播放刚上传的原始视频/)).toBeVisible();
    const help = page.getByRole('button', { name: '课程处理说明' });
    const target = await help.boundingBox();
    expect(target.width).toBeGreaterThanOrEqual(24);
    expect(target.height).toBeGreaterThanOrEqual(24);
    await help.press('Enter');
    await expect(page.getByText('系统会在后台生成字幕、翻译和学习笔记。')).toBeVisible();
    await expect.poll(() => page.getByLabel('原视频预览').evaluate(el => el.readyState)).toBeGreaterThan(0);
    await screenshot(page, testInfo, 'upload-received');

    await page.getByRole('button', { name: '开始处理', exact: true }).click();
    await expect(page).toHaveURL(url => url.pathname === course);
    await page.getByRole('navigation', { name: '课程学习导航' }).getByRole('button', { name: '练习', exact: true }).click();
    await expect(page.getByText(/课程内容尚未处理完成/)).toBeVisible();
    expect(studyReads).toBe(0);
    ready = true;
    publishReady();
    await expect.poll(() => studyReads).toBe(1);
    expect(created).toBe(1);
  } finally {
    publishReady();
  }
});

test('the standard home leads to a usable account entry without demo credentials', async ({ page }) => {
  await page.goto(fixture.origin);
  await expect(page.locator('h1')).toBeVisible();
  await expect(page.getByRole('group', { name: '二分查找动画' })).toBeVisible();
  await expect(page.getByRole('button', { name: '播放示例' })).toBeEnabled();
  if (process.env.LECTURELENS_SCREENSHOT_DIR) {
    await page.screenshot({ path: process.env.LECTURELENS_SCREENSHOT_DIR + '/home-' + page.viewportSize().width + '.png' });
  }
  await expect(page.locator('.hero a').first()).toHaveAttribute('href', '/register', { timeout: 1500 });
  await expect(page.locator('a[href="/demo"]')).toHaveCount(0);
  expect(await page.evaluate(() => document.documentElement.scrollWidth)).toBe(page.viewportSize().width);
  await page.locator('.hero a').first().click();
  await expect(page).toHaveURL(/\/register$/);
  await expect(page.locator('form')).toBeVisible();
});

test('a trip to notes never broadens the next Study scope', async ({ page }) => {
  await signIn(page, course + '?view=agent');
  const scope = page.getByRole('region', { name: '学习范围' });
  const next = scope.locator('.scope-options');
  await expect(next.locator('summary')).toContainText('整节课程');
  await next.locator('summary').click();
  await next.getByLabel('选择课程片段').check();
  await next.getByRole('checkbox').first().check();
  const tabs = page.getByRole('navigation', { name: '课程学习导航' });
  await tabs.getByRole('button', { name: '笔记' }).click();
  await expect(page.getByRole('textbox', { name: '记录你的理解' })).toBeVisible();
  await tabs.getByRole('button', { name: '练习' }).click();
  await expect(next.locator('summary')).toContainText('仅限选中范围', { timeout: 2000 });
  await expect(next.getByRole('checkbox').first()).toBeChecked();
});

test('a rejected study draft can be revised without starting another run', async ({ page }, testInfo) => {
  const goal = '解释查找范围的更新条件';
  let starts = 0;
  await page.route('**/study/*command', async route => {
    const request = route.request().postDataJSON();
    if (request.operation === 'START') starts++;
    if (request.operation !== 'READ') return route.fallback();
    return route.fulfill({ json: { code: '0', data: {
      run: { run_id: 'failed-run', session_id: 'session', goal, status: 'failed',
        model_mode: 'real', model_calls: 9, tool_calls: 6, error_code: 'QUALITY_REPAIR_EXHAUSTED' },
    } } });
  });
  await openCourse(page, 'agent');
  await expect(page.getByText(/草稿仍未通过复核/)).toBeVisible();
  const edit = page.getByRole('button', { name: '编辑学习目标' });
  expect((await edit.boundingBox()).height).toBeGreaterThanOrEqual(44);
  await expect(page.locator('.login-success-message')).toBeHidden();
  await screenshot(page, testInfo, 'rejected-draft');
  await edit.press('Enter');
  const input = page.getByRole('textbox', { name: '学习目标' });
  await expect(input).toBeFocused();
  await expect(input).toHaveValue(goal);
  await expect(input).toBeInViewport();
  await input.fill('解释什么时候停止查找');
  await screenshot(page, testInfo, 'revise-goal');
  await expect(page.locator('.study-artifact')).toHaveCount(0);
  expect(starts).toBe(0);
});

test('paired trial checks the next exercise before sending and keeps a draft after stop', async ({ page }, testInfo) => {
  let status = { calls_left: 3, practice_calls: 2, feedback_calls: 1 };
  const commands = [];
  await page.route('**/study/*command', async route => {
    const { operation } = route.request().postDataJSON();
    commands.push(operation);
    if (operation !== 'LIST') return route.fallback();
    return route.fulfill({ json: { code: '0', data: { mode: 'real', sessions: [], study_trial: status } } });
  });
  await openCourse(page, 'agent');
  await expect(page.getByText(/练习模型还可调用 3 次/)).toBeVisible();
  const input = page.getByRole('textbox', { name: '学习目标' });
  const start = page.getByRole('button', { name: '出一道题', exact: true });
  await input.fill('请让我自己判断循环何时结束');
  await expect(start).toBeEnabled();
  status = { calls_left: 1, practice_calls: 2, feedback_calls: 1 };
  await page.getByRole('button', { name: '刷新次数' }).click();
  await expect(start).toBeDisabled();
  await expect(page.getByText('剩余次数可用于检查思路。')).toBeVisible();
  status = { blocked: 'MODEL_TRIAL_CLOSED' };
  await page.getByRole('button', { name: '刷新次数' }).click();
  await expect(page.getByText(/本次试学已结束/)).toBeVisible();
  await expect(input).toHaveValue('请让我自己判断循环何时结束');
  await expect(start).toBeDisabled();
  expect(commands.filter(op => ['START', 'START_FEEDBACK', 'CREATE_SESSION'].includes(op))).toEqual([]);
  expect(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth)).toBeTruthy();
  await screenshot(page, testInfo, 'trial-stopped');
});

test('searching a translation prepares only the checked original lines while the index is down', async ({ page }, testInfo) => {
  const starts = [];
  const subtitles = Array.from({ length: 1001 }, (_, i) => ({
    segmentIndex: i, startMillis: i * 1000, endMillis: (i + 1) * 1000,
    language: 'en', sourceText: i === 999 ? 'Discard the left half.' : 'Step ' + i,
  }));
  const translations = subtitles.map((row, i) => ({ ...row, translatedText: i === 999 ? '舍弃左半边。' : '步骤 ' + i }));
  const sources = subtitles.slice(-3).map(row => ({
    evidence_id: 'line-' + row.segmentIndex, text: row.sourceText, start_ms: row.startMillis, end_ms: row.endMillis,
  }));
  let stale = true;
  await page.route('**/api/**', async route => {
    const url = new URL(route.request().url());
    const reply = data => route.fulfill({ json: { code: '0', data } });
    if (url.pathname.endsWith('/runtime-configuration')) return reply({ demoMode: false });
    if (url.pathname.endsWith('/results')) {
      const response = await (await route.fetch()).json();
      return reply({ ...response.data, subtitles, translations });
    }
    if (url.pathname.endsWith('/study/passage')) {
      expect(url.searchParams.get('startMs')).toBe('999000');
      expect(url.searchParams.get('endMs')).toBe('1000000');
      return reply({ revision: 1, sources: stale ? sources.map(row => ({ ...row, text: 'Different lecture.' })) : sources });
    }
    if (url.pathname.endsWith('/study/status')) return reply({ enabled: true, directPractice: true, revision: 1 });
    if (url.pathname.endsWith('/evidence/index-status')) return reply({ status: 'FAILED', revision: 1 });
    if (url.pathname.endsWith('command')) {
      const command = route.request().postDataJSON();
      if (command.operation === 'LIST') return reply({ sessions: [], mode: 'mock' });
      if (command.operation === 'START') {
        starts.push(command);
        expect(url.pathname).toMatch(/scoped-command$/);
        return reply({ run: { ...command, run_id: 'direct', status: 'cancelled', model_mode: 'mock' } });
      }
    }
    return route.fallback();
  });
  await signIn(page, course + '?view=content');
  const search = page.getByRole('searchbox', { name: '搜索字幕' });
  await expect(search).toBeVisible();
  await search.fill('不存在的关键词');
  await expect(page.getByText('未找到匹配字幕')).toBeVisible();
  await search.fill('舍弃');
  const line = page.locator('.lesson-transcript article');
  await expect(line).toHaveCount(1);
  await expect(line).toContainText('Discard the left half.');
  await screenshot(page, testInfo, 'subtitle-search');
  await line.getByText('练这一段').click();
  await expect(page.getByText(/这句原文已变化/)).toBeVisible();
  stale = false;
  await line.getByText('练这一段').click();
  const preview = page.locator('fieldset.passage');
  await expect(preview).toBeVisible();
  if (testInfo.project.use.isMobile) {
    const tabs = await page.locator('.lesson-nav--mobile').boundingBox();
    await expect.poll(async () => (await preview.boundingBox()).y).toBeGreaterThanOrEqual(tabs.y + tabs.height);
  }
  await expect(preview.getByLabel(/Discard the left half/)).toBeDisabled();
  await preview.getByLabel(/Step 998/).uncheck();
  await expect(preview).toContainText('勾选的 2 段原文');
  await expect(page.locator('.login-success-message')).toBeHidden();
  await screenshot(page, testInfo, 'subtitle-preview');
  const goal = page.getByRole('textbox', { name: '学习目标' });
  await goal.fill('练习判断舍弃哪一半');
  const start = page.getByRole('button', { name: '出一道题', exact: true });
  await start.scrollIntoViewIfNeeded();
  await screenshot(page, testInfo, 'subtitle-practice');
  expect(await page.evaluate(() => document.documentElement.scrollWidth)).toBe(page.viewportSize().width);
  expect(starts).toHaveLength(0);
  await start.click();
  await expect.poll(() => starts.length).toBe(1);
  expect(starts[0]).toMatchObject({ goal: '练习判断舍弃哪一半', practice_format: 'single',
    learning_scope: { version: 1, revision: 1, policy: 'strict', kind: 'segments', evidence_ids: ['line-1000', 'line-999'] } });
  expect(JSON.stringify(starts[0])).not.toContain('Discard');
});

test('after insufficient evidence a learner can review the original and deliberately add one neighbor', async ({ page }, testInfo) => {
  const { citation } = await tutorFixture(page);
  const next = { evidence_id: 'next-original', start_ms: rows[1].startMillis, end_ms: rows[1].endMillis, text: rows[1].sourceText };
  const starts = [];
  let reads = 0;
  const reply = (route, data) => route.fulfill({ json: { code: '0', data } });
  await page.route('**/study/passage?*', route => {
    reads++;
    return reply(route, { revision: 1, sources: [citation, next] });
  });
  await page.route('**/study/*command', async route => {
    const command = route.request().postDataJSON();
    if (command.operation === 'LIST') return reply(route, { sessions: [], mode: 'mock' });
    if (command.operation === 'CREATE_SESSION') return reply(route, { session_id: 'test-selection', revision: 1 });
    if (command.operation !== 'START') return route.fallback();
    starts.push(command);
    return reply(route, {
      run: { ...command, run_id: 'practice-' + starts.length, status: 'succeeded', model_mode: 'mock' },
      artifact: { kind: 'insufficient_evidence', title: '课程证据不足', questions: [], citations: [],
        explanation: '请补充讲解关键步骤的原文。', revision: 1, artifact_id: 'insufficient' },
    });
  });
  await signIn(page, course + '?view=tutor');
  await page.getByRole('button', { name: '做一道练习', exact: true }).click();
  const submit = page.getByRole('button', { name: '出一道题', exact: true });
  const goal = page.getByRole('textbox', { name: '学习目标' });
  await expect(goal).toHaveValue('为什么 low 大于 high 时循环就停止？');
  await goal.fill('练习判断检索边界');
  await submit.click();
  const adjust = page.getByRole('button', { name: '调整练习范围' });
  await expect(adjust).toBeVisible();
  await expect(page.getByText(/课程证据不足/)).toHaveCount(1);
  expect(starts[0].learning_scope.evidence_ids).toEqual([citation.evidence_id]);
  expect(reads).toBe(0);
  await screenshot(page, testInfo, 'insufficient-recovery');
  await adjust.click();
  await expect(page.locator('.practice-sources summary')).toBeFocused();
  await expect(page.locator('.practice-sources summary')).toBeInViewport();
  await expect(page.locator('.source-line .source-text')).toHaveText(longPassage);
  await page.getByRole('button', { name: /查看 00:00 的相邻原文/ }).click();
  const box = page.getByRole('checkbox', { name: /Trace the example/ });
  await expect(box).toBeFocused();
  await expect(box).toBeInViewport();
  await expect(box).not.toBeChecked();
  expect(reads).toBe(1);
  await box.check();
  await expect(page.locator('.practice-sources summary')).toContainText('仅用这 2 段原文出题');
  await expect(goal).toHaveValue('练习判断检索边界');
  await screenshot(page, testInfo, 'neighbor-selected');
  expect(starts).toHaveLength(1);
  expect(await page.evaluate(() => document.documentElement.scrollWidth)).toBe(page.viewportSize().width);
  await submit.click();
  await expect.poll(() => starts.length).toBe(2);
  expect(starts[1].learning_scope).toEqual({ version: 1, kind: 'segments', policy: 'strict', revision: 1,
    evidence_ids: [citation.evidence_id, next.evidence_id].sort() });
  expect(JSON.stringify(starts[1])).not.toContain(next.text);
});
