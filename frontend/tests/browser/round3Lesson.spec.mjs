import { expect, test } from '@playwright/test';
import { mkdir, writeFile } from 'node:fs/promises';
import { join } from 'node:path';

const port = process.env.LECTURELENS_ROUND3_PORT;
const evidence = process.env.LECTURELENS_SCREENSHOT_DIR;
const origin = `http://127.0.0.1:${port}`;
test.skip(!port, 'Requires the isolated Round 3 candidate');
test.skip(({ viewport }) => viewport?.width === 768, 'Round 3 review viewports are 1440 and 390');

const clock = page => page.locator('video').evaluate(video => Math.round(video.currentTime * 1000));
const send = page => page.getByRole('button', { name: '发送', exact: true });
const nav = page => page.getByRole('navigation', { name: '课程学习导航' });
const choose = (page, label) => nav(page).getByRole('button', { name: label, exact: true }).click();

async function capture(page, name) {
  if (evidence) {
    await mkdir(evidence, { recursive: true });
    await page.screenshot({ path: join(evidence, `${name}.png`), animations: 'disabled' });
  }
}

function trace(page) {
  let sample;
  page.on('request', request => {
    if (!sample) return;
    const url = new URL(request.url());
    if (url.origin !== origin || !url.pathname.startsWith('/api/')) return;
    const path = url.pathname.replace(/\/tasks\/[^/]+/, '/tasks/{course}')
      .replace(/\/tutor\/sessions\/[^/]+/, '/tutor/sessions/{session}')
      .replace(/\/media\/uploads\/[^/]+/, '/media/uploads/{upload}')
      .replace(/\/practice\/[^/]+/, '/practice/{artifact}');
    sample.set(request, { path, method: request.method(), startedMs: Date.now() - sample.started,
      ...(path.endsWith('/study/command') ? { operation: request.postDataJSON()?.operation } : {}) });
  });
  page.on('response', response => {
    const row = sample?.get(response.request());
    if (row) Object.assign(row, { status: response.status(), durationMs: Date.now() - sample.started - row.startedMs });
  });
  return { start() { sample = new Map(); sample.started = Date.now(); },
    stop() { const rows = [...sample.values()]; sample = null; return rows; } };
}

test('answers Round 3 comparison counts and replays the cited course segments', async ({ page, isMobile }) => {
  await page.goto(origin + '/tasks');
  await page.getByRole('button', { name: /继续学习 01:04/ }).click({ timeout: 60_000 });
  if (isMobile) await choose(page, '助手');
  const editor = page.getByRole('textbox', { name: '就本课提问' });
  const lastTurn = page.locator('.tutor--lesson .messages > li').last();
  const source = page.getByRole('region', { name: '课程出处', exact: true });

  for (const { question, answer, sources } of [
    {
      question: '用这个例子找 42 要比较几次',
      answer: /比较 2 次.*先比较 21.*再比较 42/s,
      sources: [['01:04', 64_000, /middle value is twenty-one/], ['01:14', 74_000, /next middle value is forty-two/]],
    },
    {
      question: '比顺序查找快多少',
      answer: /一百万个有序元素.*最多比较约 20 次.*要比较一百万次.*5 万倍/s,
      sources: [['01:36', 96_000, /million sorted items take at most twenty comparisons/]],
    },
  ]) {
    await page.getByRole('button', { name: '新对话', exact: true }).click();
    await editor.fill(question);
    await editor.press('Enter');
    await expect(lastTurn.locator('.learner')).toHaveText(question);
    await expect(lastTurn).toContainText(answer);
    for (const [time, milliseconds, excerpt] of sources) {
      await lastTurn.getByRole('button', { name: '课程出处 ' + time, exact: true }).click();
      await source.locator('summary').click();
      await expect(source.locator('blockquote')).toContainText(excerpt);
      if (evidence && (isMobile ? time === '01:04' : time === '01:36')) {
        await lastTurn.evaluate(turn => turn.scrollIntoView({ block: 'start' }));
        await capture(page, isMobile ? 'tutor-390' : 'tutor-1440');
      }
      await source.getByRole('button', { name: '回看 ' + time, exact: true }).click();
      await expect.poll(() => clock(page)).toBe(milliseconds);
    }
  }

  await editor.fill('用这个例子找42需要几次比较，为什么一百万项最多比较20次？');
  await editor.press('Enter');
  await expect(lastTurn).toContainText('找 42 需要比较 2 次');
  await expect(lastTurn).toContainText('一百万项最多 20 次');

  for (const question of ['在 [42] 中找42要比较几次？', '顺序查找10个元素，最坏要比较多少次？']) {
    await editor.fill(question);
    await editor.press('Enter');
    await expect(lastTurn.locator('.learner')).toHaveText(question);
    await expect(lastTurn).toContainText('检索到的片段不足以回答。');
  }
});

test('recognizes Round 3 boundary paraphrases', async ({ page, isMobile }) => {
  let externalRequests = 0;
  await page.route(url => /^https?:$/.test(url.protocol) && url.origin !== origin, route => {
    externalRequests++;
    return route.abort();
  });
  await page.goto(origin + '/tasks');
  await page.getByRole('button', { name: /继续学习 01:04/ }).click({ timeout: 60_000 });
  if (isMobile) await choose(page, '助手');
  const editor = page.getByRole('textbox', { name: '就本课提问' });
  const newChat = page.getByRole('button', { name: '新对话', exact: true });
  const lastTurn = page.locator('.tutor--lesson .messages > li').last();
  const source = page.getByRole('region', { name: '课程出处', exact: true });
  const submit = async question => {
    await editor.fill(question);
    await editor.press('Enter');
    await expect(lastTurn.locator('.learner')).toHaveText(question);
  };

  for (const [name, question, answer, time, excerpt] of [
    ['assignment', '为何在没命中时不能把 low 直接设为 mid？', '会反复比较 3', '02:12', /Setting low to mid would repeat/],
    ['equal-boundaries', '两头刚好碰在同一个格子，需要检查它吗？', '两端指向同一个下标时，要比较这一项。', '01:52', /Equal boundaries mean one candidate is left/],
  ]) {
    await newChat.click();
    await submit(question);
    await expect(lastTurn).toContainText(answer);
    const answerBlock = lastTurn.locator('.answer-block').filter({ hasText: answer });
    if (isMobile) {
      await lastTurn.evaluate(turn => window.scrollBy(0, turn.getBoundingClientRect().top - 309));
      await capture(page, 'qa-' + name + '-mobile');
    }
    await answerBlock.getByRole('button', { name: '课程出处 ' + time, exact: true }).click();
    await source.locator('summary').click();
    await expect(source.locator('blockquote')).toContainText(excerpt);
    await expect(source.getByRole('button', { name: '回看 ' + time, exact: true })).toBeEnabled();
    await source.scrollIntoViewIfNeeded();
    if (isMobile) await source.evaluate(card => window.scrollBy(0, card.getBoundingClientRect().top - 319));
    await capture(page, 'qa-' + name + '-source-' + (isMobile ? 'mobile' : 'desktop'));
  }

  await submit('把high更新成mid 合适吗？两端落在同一个下标呢？');
  await expect(lastTurn).toContainText('应更新为 high = mid − 1');
  await expect(lastTurn).toContainText('两端指向同一个下标时，要比较这一项。');
  await submit('low 等于 mid 行不行？');
  await expect(lastTurn).toContainText('会反复比较 3');
  await submit('二分查找的边界这块我有点不明白，该从哪儿看？');
  await expect(lastTurn).toContainText('你想先弄清怎么移动边界，还是怎么判断是否结束？');
  await expect(lastTurn.getByRole('button', { name: '课程出处 00:48' })).toBeVisible();
  await expect(lastTurn.getByRole('button', { name: '课程出处 01:52' })).toBeVisible();
  await submit('哈希表的装载因子怎么理解？');
  await expect(lastTurn).toContainText('检索到的片段不足以回答。');
  await expect(lastTurn.getByRole('button', { name: /课程出处/ })).toHaveCount(0);
  expect(externalRequests).toBe(0);
});

test('opens at 01:04 and works through authorized learning actions', async ({ page, browser, isMobile }) => {
  const formFactor = isMobile ? 'mobile' : 'desktop';
  const cdp = await page.context().newCDPSession(page);
  await cdp.send('Network.enable');
  await cdp.send('Network.setCacheDisabled', { cacheDisabled: true });

  const postActions = [];
  const pageErrors = [];
  const externalRequests = [];
  page.on('pageerror', error => pageErrors.push(error.name));
  page.on('request', request => {
    const url = new URL(request.url());
    if (url.protocol.startsWith('http') && url.origin !== origin) externalRequests.push(url.hostname);
    if (request.method() === 'POST' && /\/(study\/command|tutor\/sessions)(\/|$)/.test(url.pathname)) {
      postActions.push(url.pathname.endsWith('/study/command') ? request.postDataJSON()?.operation : 'TUTOR');
    }
  });
  const flight = trace(page);
  const measurements = [];
  const progress = page.getByText(/^播放位置 \d+%$/);
  for (const pass of ['cold', 'repeat']) {
    await page.goto(origin + '/tasks');
    const open = page.getByRole('button', { name: /继续学习 01:04/ });
    await expect(open).toBeVisible();
    await expect(progress).toHaveText('播放位置 42%');
    if (pass === 'cold') {
      await capture(page, 'library-' + formFactor);
      await expect(page.getByRole('radio')).toHaveCount(2);
      const menu = page.getByRole('button', { name: '更多操作' });
      await menu.focus();
      await page.keyboard.press('Enter');
      const models = page.getByRole('menuitem', { name: '模型管理' });
      await expect(models).toBeVisible();
      await expect(page.getByRole('link', { name: '模型管理' })).toHaveCount(0);
      await capture(page, 'library-menu-' + formFactor);
      await page.getByRole('menuitem', { name: '批量管理' }).click();
      await expect(page.getByText('已选择 0 项')).toBeVisible();
      await expect(page.getByRole('button', { name: '删除所选' })).toBeDisabled();
      await page.getByRole('button', { name: '全选当前列表' }).click();
      await expect(page.getByText('已选择 1 项')).toBeVisible();
      await page.getByRole('button', { name: '退出批量管理' }).click();
      await menu.click();
      await models.click();
      await expect(page.getByRole('heading', { name: '模型管理', exact: true })).toBeVisible();
      await page.goto(origin + '/tasks');
      await expect(open).toBeVisible();
    }

    flight.start();
    const start = Date.now();
    await open.click();
    const [subtitleMs, playerMs, tutorMs] = await Promise.all([
      page.locator('.lesson-transcript article[data-current=true]').getByText(/21 及其左边的数都可以排除/).waitFor().then(() => Date.now() - start),
      page.waitForFunction(() => {
        const video = document.querySelector('video');
        return video?.readyState >= 2 && video.videoWidth > 0 && video.currentTime === 64;
      }).then(() => Date.now() - start),
      isMobile ? null : page.getByText('比较过的中点也要移出区间').waitFor().then(() => Date.now() - start),
    ]);
    expect(subtitleMs).toBeLessThan(3000);
    expect(playerMs).toBeLessThan(3000);
    await expect(page.getByRole('button', { name: '视频字幕', exact: true })).toBeEnabled();
    await expect(progress).toBeVisible();
    const network = flight.stop();
    expect(network.filter(item => item.path.endsWith('/study/command'))).toHaveLength(0);
    expect(network.filter(item => item.path.endsWith('/tutor/sessions/{session}')).length).toBeLessThanOrEqual(1);
    expect(network.filter(item => item.path.endsWith('/results'))).toHaveLength(1);
    expect(network.filter(item => item.path === '/api/tasks/{course}')).toHaveLength(1);
    measurements.push({ pass, subtitleMs, playerMs, tutorMs, count: network.length, network });
    if (pass === 'cold') await capture(page, formFactor);
  }
  if (evidence) await writeFile(join(evidence, `load-${formFactor}.json`), JSON.stringify(measurements, null, 2) + '\n');
  expect(postActions).toEqual([]);
  expect(await page.evaluate(() => document.documentElement.scrollWidth)).toBe(isMobile ? 390 : 1440);

  await test.step('play, pause, change caption language and seek by chapter', async () => {
    await page.getByRole('button', { name: '视频字幕', exact: true }).click();
    // At exactly 01:04 Chromium can report both adjacent native cues. Only
    // the new example belongs on screen, clear of the custom controls.
    const overlay = page.locator('.video-card__subtitle-overlay');
    await expect(overlay).toContainText('The middle value is twenty-one');
    await expect(overlay).not.toContainText('After a comparison');
    await expect.poll(() => page.locator('video').evaluate(video => video.textTracks[0]?.mode)).toBe('hidden');
    const caption = await overlay.boundingBox();
    const controlBounds = await page.locator('.lesson-scrubber').boundingBox();
    expect(caption.y + caption.height).toBeLessThanOrEqual(controlBounds.y);
    await capture(page, 'caption-' + formFactor);
    await page.getByRole('button', { name: '视频字幕', exact: true }).click();
    await expect(overlay).toHaveCount(0);
    await page.getByRole('button', { name: '播放', exact: true }).click();
    await expect.poll(() => clock(page)).toBeGreaterThan(64000);
    await page.getByRole('button', { name: '暂停', exact: true }).click();
    await page.locator('.lesson-transcript').getByRole('button', { name: '原文', exact: true }).click();
    await expect(page.locator('.lesson-transcript article[data-current=true] p')).toHaveCount(1);
    await expect(page.locator('.lesson-transcript article[data-current=true]')).toContainText(/middle/i);
    await page.getByRole('button', { name: '双语', exact: true }).click();
    await expect(page.locator('.lesson-transcript article[data-current=true]')).toContainText(/middle/i);
    await page.getByRole('button', { name: '中文', exact: true }).click();
    await page.getByRole('button', { name: /查看全部章节/ }).click();
    await page.getByRole('button', { name: /为什么必须有序/ }).click();
    await expect.poll(() => clock(page)).toBe(0);
    await expect(progress).toHaveText('播放位置 0%');
    await page.getByRole('button', { name: /查看全部章节/ }).click();
    await page.getByRole('button', { name: /走一遍：找到 34/ }).click();
    await expect.poll(() => clock(page)).toBe(64000);
    const scrubber = page.locator('.lesson-scrubber');
    await scrubber.scrollIntoViewIfNeeded();
    const box = await scrubber.boundingBox();
    if (isMobile) await scrubber.tap({ position: { x: box.width * .98, y: box.height / 2 } });
    else {
      const y = box.y + box.height / 2;
      await page.mouse.move(box.x + box.width * (64 / 152), y);
      await page.mouse.down();
      await page.mouse.move(box.x + box.width * .98, y, { steps: 6 });
      await page.mouse.up();
    }
    await expect.poll(() => clock(page)).toBeGreaterThan(145000);
    await expect(progress).toBeVisible();
    await page.getByRole('button', { name: /查看全部章节/ }).click();
    await page.getByRole('button', { name: /走一遍：找到 34/ }).click();
    await expect.poll(() => clock(page)).toBe(64000);
  });

  await test.step('verify a source in the answer before replaying it', async () => {
    if (isMobile) {
      await page.getByRole('button', { name: /问这一段/ }).click();
      await expect(page.getByRole('textbox', { name: '就本课提问' })).toHaveValue(/01:04/);
      await expect(page.getByRole('button', { name: '播放', exact: true })).toBeVisible();
    }
    const source = page.getByRole('region', { name: '课程出处', exact: true });
    const first = page.getByRole('button', { name: '课程出处 00:00', exact: true }).first();
    await first.click();
    const replay = source.getByRole('button', { name: '回看 00:00', exact: true });
    await expect(replay).toBeEnabled();
    expect(await clock(page)).toBe(64000);
    await replay.click();
    await expect.poll(() => clock(page)).toBe(0);
    await expect(progress).toHaveText('播放位置 0%');
    await page.getByRole('button', { name: '课程出处 01:04', exact: true }).first().click();
    await expect(source.getByRole('button', { name: '回看 01:04', exact: true })).toBeEnabled();
    await source.getByRole('button', { name: '回看 01:04', exact: true }).click();
    await expect.poll(() => clock(page)).toBe(64000);
    await source.locator('summary').click();
    await expect(source.locator('blockquote')).toBeVisible();
    await expect(source.getByRole('button', { name: '用这段自测' })).toBeEnabled();
    await expect(page.getByText(/正在核对/)).toHaveCount(0);
    if (isMobile) {
      await source.evaluate(card => window.scrollBy(0, card.getBoundingClientRect().top - 319));
      const playerTop = await page.locator('video').evaluate(video => video.getBoundingClientRect().top);
      expect(playerTop).toBeGreaterThanOrEqual(49);
      await expect(source.getByRole('button', { name: '回看 01:04', exact: true })).toBeInViewport();
    }
    await capture(page, `source-${formFactor}`);
    await page.getByRole('button', { name: '课程出处 01:04', exact: true }).first().click();
  });

  if (!isMobile) {
    await test.step('prepare a recommended follow-up without making a request', async () => {
      const prompt = '如果目标比中点小，应该移动哪个边界？';
      const before = postActions.length;
      await page.getByRole('button', { name: prompt, exact: true }).click();
      await expect(page.getByRole('textbox', { name: '就本课提问' })).toHaveValue(prompt);
      await expect(send(page)).toBeEnabled();
      expect(postActions.length).toBe(before);
      await capture(page, 'followups-desktop');
      await page.getByRole('button', { name: '新对话', exact: true }).click();
      await expect(page.getByText(/可以问一个概念/)).toBeVisible();
      expect(postActions.length).toBe(before);
    });
  }

  const visitorQuestion = 'mid 为啥用整除来选左中点？';
  await test.step('answers differently worded and compound questions with verified sources', async () => {
    const select = page.getByRole('combobox', { name: '查看对话' });
    await expect(select.locator('option:not([hidden])')).toHaveText(['为什么可以排除 21？ · 草稿', '边界重合时怎么停？']);
    await page.getByText('更多常见问题', { exact: true }).click();
    await expect(page.locator('.followups__questions button')).toHaveCount(10);
    await page.getByRole('button', { name: '为什么 mid 要向下取整？' }).click();
    const editor = page.getByRole('textbox', { name: '就本课提问' });
    await expect(editor).toHaveValue('为什么 mid 要向下取整？');
    await page.getByRole('button', { name: '新对话' }).click();
    const savedTopics = select.locator('option:not([value=""])');
    await expect(savedTopics).toHaveText(['为什么可以排除 21？ · 草稿', '边界重合时怎么停？']);
    if (!isMobile) {
      await expect(select.locator('option[value=""]:checked')).toHaveText('新对话 · 草稿');
      await expect(editor).toHaveValue('为什么 mid 要向下取整？');
    }
    await editor.fill(visitorQuestion);
    const before = postActions.length;
    await cdp.send('Input.imeSetComposition', { text: '中', selectionStart: 1, selectionEnd: 1 });
    await editor.press('Enter');
    expect(postActions).toHaveLength(before);
    await cdp.send('Input.insertText', { text: '中文' });
    await editor.fill(visitorQuestion);
    await editor.press('Enter');
    const messages = page.locator('.tutor--lesson .messages > li');
    await expect(messages.last()).toContainText('偶数个候选时取左边的中点');
    await expect(messages.last()).toContainText('low = 4、high = 5');
    const citation = messages.last().getByRole('button', { name: '课程出处 00:34' });
    await citation.click();
    const source = page.getByRole('region', { name: '课程出处', exact: true });
    await source.locator('summary').click();
    await expect(source.locator('blockquote')).toContainText('rounding the distance down');
    await source.scrollIntoViewIfNeeded();
    if (isMobile) await source.evaluate(card => window.scrollBy(0, card.getBoundingClientRect().top - 319));
    await capture(page, 'new-answer-source-' + formFactor);

    const question1 = '左右边界越过去还要查吗？';
    const question2 = '数据乱序还能划掉半边吗？';
    await editor.fill(question1);
    await editor.press('End');
    const beforeNewline = postActions.length;
    const singleLineHeight = await editor.evaluate(node => node.clientHeight);
    await editor.press('Shift+Enter');
    await page.keyboard.insertText(question2);
    await expect(editor).toHaveValue(question1 + '\n' + question2);
    expect(postActions).toHaveLength(beforeNewline);
    expect(await editor.evaluate(node => node.clientHeight)).toBeGreaterThan(singleLineHeight);
    expect(await editor.evaluate(node => node.scrollHeight)).toBeLessThanOrEqual(await editor.evaluate(node => node.clientHeight + 1));
    await editor.press('Enter');
    await expect(messages.last()).toContainText('边界交叉时没有下标可查');
    await expect(messages.last()).toContainText('有序性给出了排除一侧的理由');
    for (const [question, answer] of [
      ['算 mid 时直接把两个下标相加会怎样？', '先算距离，避免整数相加溢出'],
      ['一堆相同的数里，找到的会是最左边？', '普通查找返回本轮命中的下标'],
      ['能换个数组给我演练一下吗？', '在 [1, 5, 9, 14, 20, 27] 中找 20'],
      ['只剩一个数还要比吗？堆排序怎么实现？', '其余部分在本课中没有找到足够的依据'],
      ['能讲讲图论里的最短路径吗？', '检索到的片段不足以回答。'],
    ]) {
      await editor.fill(question);
      await editor.press('Enter');
      await expect(messages.last()).toContainText(answer);
    }
  });

  const note = '闭区间边界更新后，中点已经排除。';
  await test.step('save a local note and submit a real practice attempt', async () => {
    await choose(page, '笔记');
    await expect(page.getByText(/中点也要划掉/)).toBeVisible();
    await page.getByRole('textbox', { name: '记录你的理解' }).fill(note);
    await page.getByRole('button', { name: '保存笔记', exact: true }).click();
    await expect(page.getByText(note, { exact: true })).toBeVisible();
    await choose(page, '练习');
    await page.getByRole('button', { name: '下一题', exact: true }).click();
    await expect(page.getByRole('heading', { name: /在 \[2, 7, 11, 18, 29\]/ })).toBeVisible();
    const choices = page.getByRole('radio');
    await expect(page.getByRole('radio', { checked: true })).toHaveCount(0);
    await expect(page.getByRole('article', { name: '选择题判分结果' })).toHaveCount(0);
    await expect(page.getByRole('button', { name: '提交答案', exact: true })).toBeDisabled();
    await page.evaluate(() => window.scrollTo(0, 0));
    await capture(page, 'practice-clean-' + formFactor);
    await choices.nth(0).check();
    await expect(page.getByRole('button', { name: '提交答案', exact: true })).toBeEnabled();
    if (isMobile) {
      await page.evaluate(() => window.scrollTo(0, 0));
      await capture(page, 'practice-mobile');
      await page.getByRole('button', { name: '提交答案', exact: true }).click();
      const feedback = page.getByRole('article', { name: '选择题判分结果' });
      await expect(feedback.getByText(/把 low 移到 3 后，18 和 29 都还是候选/)).toBeVisible();
      expect(postActions).toContain('SAVE_ATTEMPT');
      await capture(page, 'practice-feedback-mobile');
      await expect(feedback.getByText(/把 low 移到 3 后，18 和 29 都还是候选/)).toBeInViewport({ ratio: 1 });
      await expect(feedback.getByRole('button', { name: /^课程出处 / }).first()).toBeInViewport({ ratio: 1 });
      await expect.poll(() => feedback.evaluate(el => el.getBoundingClientRect().top >=
        document.querySelector('.lesson-nav').getBoundingClientRect().bottom)).toBe(true);
      const prior = await choices.nth(0).isChecked();
      await page.reload();
      await expect(page.locator('.practice-question.is-current')).toContainText('第 2 题');
      expect(await choices.nth(0).isChecked()).toBe(prior);
      await expect(feedback).toBeVisible();
      await choose(page, '助手');
      const history = page.getByRole('combobox', { name: '查看对话' });
      await expect(history.locator('option:not([hidden])')).toContainText([visitorQuestion]);
      await history.selectOption({ label: '为什么可以排除 21？ · 草稿' });
      await expect(page.getByText('比较过的中点也要移出区间')).toBeVisible();
      await expect(page.getByRole('textbox', { name: '就本课提问' })).toHaveValue('为什么 mid 要向下取整？');
      await history.selectOption({ label: visitorQuestion });
      await expect(page.getByText('偶数个候选时取左边的中点')).toBeVisible();
      await choose(page, '笔记');
      await expect(page.getByText(note, { exact: true })).toBeVisible();
    }
  });

  if (isMobile) await test.step('isolates a fresh browser B from visitor A', async () => {
    const courseA = new URL(page.url()).pathname.split('/')[2];
    const contextB = await browser.newContext({ viewport: page.viewportSize(), locale: 'zh-CN', isMobile: true, hasTouch: true });
    try {
      const fresh = await contextB.newPage();
      await fresh.goto(origin + '/tasks', { timeout: 90_000 });
      await fresh.getByRole('button', { name: /继续学习 01:04/ }).click({ timeout: 90_000 });
      expect(new URL(fresh.url()).pathname.split('/')[2]).not.toBe(courseA);
      const crossAccess = await fresh.evaluate(async course => {
        const token = localStorage.getItem('lecturelens.round3.accessToken');
        const result = await fetch('/api/tasks/' + course + '/evidence/index-status', {
          headers: { Authorization: 'Bearer ' + token },
        });
        return result.status === 200 && String((await result.json()).code) === '0';
      }, courseA);
      expect(crossAccess).toBe(false);
      await choose(fresh, '助手');
      const dropdown = fresh.getByRole('combobox', { name: '查看对话' });
      await expect(dropdown.locator('option:not([hidden])')).toHaveText(['为什么可以排除 21？', '边界重合时怎么停？']);
      await expect(fresh.getByText(visitorQuestion, { exact: true })).toHaveCount(0);
      await expect(dropdown).not.toContainText(visitorQuestion);
      await expect(fresh.getByText('比较过的中点也要移出区间')).toBeVisible();
      await choose(fresh, '笔记');
      await expect(fresh.getByText(/中点也要划掉/)).toBeVisible();
      await expect(fresh.getByText(note, { exact: true })).toHaveCount(0);
      await choose(fresh, '练习');
      await fresh.getByRole('button', { name: '下一题', exact: true }).click();
      await expect(fresh.getByRole('radio', { checked: true })).toHaveCount(0);
      await expect(fresh.getByRole('article', { name: '选择题判分结果' })).toHaveCount(0);
      await expect(fresh.getByRole('button', { name: '提交答案', exact: true })).toBeDisabled();
      await fresh.evaluate(() => window.scrollTo(0, 0));
      await capture(fresh, 'visitor-b-practice-clean-mobile');
    } finally {
      await contextB.close();
    }
  });

  await test.step('shows the same learning progress on the course card after seeking', async () => {
    await page.locator('.lesson-scrubber').press('Home');
    await expect.poll(() => clock(page)).toBe(0);
    await page.getByRole('link', { name: '返回课程库' }).click();
    await expect(progress).toBeVisible();
    await expect(page.getByRole('button', { name: /继续学习 00:00/ })).toBeVisible();
  });

  expect(pageErrors).toEqual([]);
  expect(externalRequests).toEqual([]);
});

test('turns a verified source into a local recall question without moving playback or calling a model', async ({ page, isMobile }) => {
  const form = isMobile ? 'mobile' : 'desktop';
  const writes = [];
  page.on('request', request => {
    if (request.method() === 'POST' && /\/(study\/command|tutor\/sessions)(\/|$)/.test(new URL(request.url()).pathname)) {
      writes.push(request.method());
    }
  });
  await page.goto(origin);
  await page.locator('.hero').getByRole('link', { name: '体验二分查找课' }).click();
  await page.getByRole('button', { name: /继续学习 01:04/ }).click({ timeout: 60_000 });
  if (isMobile) await choose(page, '助手');
  await expect.poll(() => clock(page)).toBe(64000);
  const turn = page.locator('.tutor--lesson .messages > li').first();
  const question = await turn.locator('.learner').innerText();
  await turn.getByRole('button', { name: '课程出处 00:00' }).first().click();
  const source = page.getByRole('region', { name: '课程出处', exact: true });
  await source.getByRole('button', { name: '用这段自测' }).click();
  await expect(page.getByRole('textbox', { name: /自测问题/ })).toHaveValue(question);
  await expect(page.getByText('00:00:00 · 当前证据')).toBeVisible();
  expect(await clock(page)).toBe(64000);
  const answer = '先确认有序，才可以排除整个左半边。';
  const editor = page.getByRole('textbox', { name: '记录你的理解' });
  await expect(editor).toBeFocused();
  if (isMobile) {
    const prompt = await page.locator('#recall-question').boundingBox();
    const bar = await nav(page).boundingBox();
    expect(prompt.y).toBeGreaterThanOrEqual(bar.y + bar.height);
  }
  await editor.fill(answer);
  await capture(page, 'compose-' + form);
  await page.getByRole('button', { name: '保存自测' }).click();
  await expect(page.getByText('待复习 · 1')).toBeVisible();
  await page.reload();
  await page.getByRole('button', { name: '待复习 · 1' }).click();
  const item = page.locator('.note-list li');
  await expect(item).toHaveCount(1);
  await expect(item.getByText(question, { exact: true })).toBeVisible();
  await expect(item.getByText(answer)).toBeHidden();
  await item.locator('summary').press('Enter');
  await expect(item.getByText(answer)).toBeVisible();
  await item.getByRole('button', { name: '定位出处 00:00:00' }).click();
  await expect.poll(() => clock(page)).toBe(0);
  await item.evaluate(el => el.scrollIntoView({ block: 'center' }));
  await capture(page, 'recall-' + form);
  await item.getByRole('button', { name: '想起来了' }).click();
  await expect(page.getByText('暂无待复习的问题。')).toBeVisible();
  await page.reload();
  await expect(page.getByText('自评 · 已想起')).toBeVisible();
  expect(writes).toEqual([]);
});

test('reconciles the third submission by receipt and keeps each saved version', async ({ page, isMobile }) => {
  const button = name => page.getByRole('button', { name, exact: true });
  await page.goto(origin + '/tasks');
  await page.getByRole('button', { name: /继续学习 01:04/ }).click({ timeout: 60000 });
  await button('问这一段 01:04').click();
  const prompt = page.getByRole('textbox', { name: '就本课提问' });
  await expect(page.locator('.focus-context summary')).toContainText('twenty-one');
  await prompt.fill('为什么排除 21？如果不排除它，下一轮的左边界会怎样？');
  await send(page).click();
  const turn = page.locator('.tutor--lesson .messages > li').last();
  await expect(turn).toContainText('左边界会停在下标 3');
  await turn.getByRole('button', { name: '直接回看 00:48' }).first().click();
  await expect.poll(() => clock(page)).toBe(48000);
  await choose(page, '练习');
  const choices = page.getByRole('radio');
  const active = page.locator('.practice-question.is-current');
  const writes = [];
  await page.route('**/study/command', async route => {
    const c = route.request().postDataJSON();
    if (c.operation !== 'SAVE_ATTEMPT') return route.continue();
    const res = await route.fetch();
    const row = (await res.json()).data?.attempt;
    writes.push([res.status(), row?.question_index, row?.version]);
    if (writes.length === 3) return route.abort('failed');
    await route.fulfill({ response: res });
  });
  for (const [index, answer] of [0, 1, 1].entries()) {
    if (index) await button('下一题').click();
    await choices.nth(answer).check();
    if (index === 2) {
      await page.reload();
      await expect(active).toContainText('第 3 题');
      await expect(choices.nth(answer)).toBeChecked();
    }
    await button('提交答案').click();
    await expect(active).toContainText('答案已保存');
  }
  await page.reload();
  await expect(active).toContainText('第 3 题');
  await expect(choices.nth(1)).toBeChecked();
  await expect(active.locator('.choice-result')).toBeVisible();
  await choices.nth(0).check();
  await button('提交答案').click();
  await expect(active).toContainText('答案已保存');
  await button('作答记录').click();
  await expect(active.locator('.answer-history article')).toHaveCount(2);
  await button('查看练习结果').click();
  await expect(page.locator('.practice-guidance')).toContainText('已保存 3/3 题');
  await expect(page.locator('.result-question')).toHaveCount(3);
  await expect(page.locator('.result-question').last()).toContainText('首次');
  expect(writes).toEqual([[200, 0, 1], [200, 1, 1], [200, 2, 1], [200, 2, 2]]);
  await capture(page, isMobile ? 'third-mobile' : 'third-desktop');
});

test('scopes the summary, restores bilingual reading and turns a wrong choice into one due card', async ({ page, isMobile }) => {
  const form = isMobile ? 'mobile' : 'desktop';
  const button = name => page.getByRole('button', { name, exact: true });
  const library = () => page.getByRole('link', { name: '返回课程库' }).click();
  await page.goto(origin + '/tasks');
  await page.getByRole('button', { name: /继续学习 01:04/ }).click({ timeout: 60000 });
  const lang = page.getByRole('group', { name: '字幕语言' });
  await lang.getByText('双语').click();
  await page.reload();
  await expect(lang.getByText('双语')).toHaveAttribute('aria-pressed', 'true');
  if (!isMobile) await button('等宽分栏').click();
  const passage = page.getByRole('region', { name: '本段摘要' });
  const requests = [];
  page.on('request', r => { if (r.url().endsWith('/qa/scoped')) requests.push(r.postDataJSON().learning_scope); });
  await button('总结这一段 01:04').click();
  await passage.getByRole('button', { name: '只总结选中的 1 句' }).click();
  await expect(passage).toContainText('利用有序数据缩小搜索区间');
  await capture(page, 'summary-' + form);
  await button('关闭').click();
  await button('总结这一段 01:04').click();
  await expect(passage).toContainText('利用有序数据缩小搜索区间');
  expect(requests).toHaveLength(1);
  expect(requests[0].policy).toBe('strict');
  expect(requests[0].evidence_ids).toHaveLength(1);
  await button('关闭').click();
  await choose(page, '练习');
  await button('下一题').click();
  await page.getByRole('radio').first().check();
  await button('提交答案').click();
  const grade = page.getByRole('article', { name: '选择题判分结果' });
  const gradePosition = await clock(page);
  await grade.getByRole('button', { name: /^课程出处 / }).first().click();
  const gradeSource = grade.getByRole('region', { name: '课程出处' });
  await expect(gradeSource.getByRole('button', { name: /^回看 / })).toBeEnabled();
  expect(await clock(page)).toBe(gradePosition);
  await capture(page, 'grade-source-' + form);
  await grade.getByRole('button', { name: /^课程出处 / }).first().click();
  await button('错题制卡').click();
  await expect(button('已加入 · 打开闪卡')).toBeVisible();
  await library();
  const wrong = page.getByRole('button', { name: /错题\s*1/ });
  const due = page.getByRole('button', { name: /到期闪卡\s*1/ });
  await expect(due).toBeVisible();
  await expect(wrong).toBeVisible();
  await capture(page, 'return-' + form);
  await wrong.click();
  const mistakes = page.getByRole('region', { name: '答错待回看' });
  await expect(mistakes.getByText('打开原题与作答')).toBeVisible();
  await mistakes.getByRole('button', { name: '错题制卡' }).click();
  await mistakes.getByRole('button', { name: '已加入 · 打开闪卡' }).click();
  await expect(page.getByText('今日待复习 1', { exact: true })).toBeVisible();
  await button('翻面 · 显示答案').click();
  const deck = page.getByRole('region', { name: '闪卡复习' });
  await expect(nav(page).getByRole('button', { name: '闪卡', exact: true })).toHaveAttribute('aria-pressed', 'true');
  await expect(deck.getByRole('button', { name: /Good/ })).toBeInViewport();
  await capture(page, 'card-' + form);
  const position = await clock(page);
  const chip = deck.getByRole('button', { name: /^课程出处 / }).first();
  await chip.click();
  const preview = deck.getByRole('region', { name: '课程出处' });
  await expect(preview.locator('.course-source__excerpt')).toBeVisible();
  await preview.locator('summary').click();
  await expect(preview.locator('blockquote')).toBeVisible();
  expect(await clock(page)).toBe(position);
  await capture(page, 'card-source-' + form);
  await chip.click();
  const replay = deck.getByRole('button', { name: /^直接回看 / }).first();
  const [minute, second] = (await replay.getAttribute('aria-label')).split(' ').at(-1).split(':').map(Number);
  await replay.click();
  await expect.poll(() => clock(page)).toBe((minute * 60 + second) * 1000);
  await expect(deck.getByRole('group', { name: '回忆难度自评' })).toBeVisible();
  if (isMobile) {
    await button('返回阅读').click();
    await expect(replay).toBeFocused();
  }
  await library();
  await due.click();
  await expect(button('翻面 · 显示答案')).toBeVisible();
  await button('翻面 · 显示答案').click();
  const writes = [], reads = [];
  await page.route('**/study/command', async route => {
    const command = route.request().postDataJSON();
    if (command.operation === 'READ_CARD') reads.push(command.card_id);
    if (command.operation !== 'REVIEW_CARD') return route.continue();
    const response = await route.fetch();
    const review = (await response.json()).data?.review;
    writes.push([response.status(), review?.card_id, review?.rating, review?.expected_version]);
    await route.abort('failed');
  });
  await deck.getByRole('button', { name: /Good/ }).click();
  await expect(deck).toContainText('已同步进度');
  await expect(deck).toContainText('今日已复习 1 张');
  expect(writes).toEqual([[200, expect.any(String), 'Good', 0]]);
  expect(reads).toEqual([writes[0][1]]);
  await page.reload();
  await expect(deck).toContainText('今日已复习 1 张');
  await expect(deck).toContainText('今日待复习 0');
  await expect(button('重试上次评分')).toHaveCount(0);
  expect(writes).toHaveLength(1);
  await capture(page, 'review-verified-' + form);
});

test('keeps an undelivered answer out of results and reopens it for a read-only check', async ({ page }) => {
  const button = name => page.getByRole('button', { name, exact: true });
  await page.goto(origin + '/tasks');
  await page.getByRole('button', { name: /继续学习 01:04/ }).click({ timeout: 60000 });
  await choose(page, '练习');
  await button('下一题').click();
  await button('下一题').click();
  const writes = [];
  let offline = true;
  await page.route('**/study/command', async route => {
    const c = route.request().postDataJSON();
    if (c.operation === 'SAVE_ATTEMPT') writes.push(c.request_key);
    if (offline && ['SAVE_ATTEMPT', 'ATTEMPT_HISTORY'].includes(c.operation)) return route.abort('failed');
    await route.continue();
  });
  await page.getByRole('radio').nth(1).check();
  await button('提交答案').click();
  await expect(button('核对提交状态')).toBeEnabled();
  await expect(button('重试提交')).toBeDisabled();
  await button('查看练习结果').click();
  await expect(page.locator('.practice-guidance')).toContainText('已保存 0/3 题');
  await expect(page.locator('.practice-guidance')).toContainText('1 次提交待确认');
  await expect(page.locator('.result-question').last()).toContainText('提交待确认');
  await expect(page.locator('.result-question').last()).not.toContainText('未作答');
  await expect(page.locator('.result-question').first()).toContainText('未作答');
  await page.getByRole('link', { name: '返回课程库' }).click();
  offline = false;
  await button('核对第 3 题').click();
  await expect(page.getByRole('radio').nth(1)).toBeChecked();
  await expect(button('重试提交')).toBeEnabled();
  expect(writes).toHaveLength(1);
  await button('重试提交').click();
  await expect(page.locator('.practice-question.is-current')).toContainText('答案已保存');
  expect(writes).toHaveLength(2);
  expect(writes[0]).toBe(writes[1]);
  await page.getByRole('link', { name: '返回课程库' }).click();
  await expect(page.getByText('正在读取复习进度…')).toHaveCount(0);
  await expect(button('核对第 3 题')).toHaveCount(0);
});

test('a lost receipt survives a different choice, result review and reload', async ({ page, isMobile }) => {
  const button = name => page.getByRole('button', { name, exact: true });
  await page.goto(origin + '/tasks');
  await page.getByRole('button', { name: /继续学习 01:04/ }).click({ timeout: 60000 });
  await choose(page, '练习');
  const choices = page.getByRole('radio');
  const active = page.locator('.practice-question.is-current');
  const writes = [], checks = [];
  let offline = true;
  await page.route('**/study/command', async route => {
    const command = route.request().postDataJSON();
    if (command.operation === 'SAVE_ATTEMPT') {
      const response = await route.fetch();
      const saved = (await response.json()).data?.attempt;
      writes.push({ key: command.request_key, option: saved?.selected_option_id, version: saved?.version });
      return offline ? route.abort('failed') : route.fulfill({ response });
    }
    if (command.operation === 'ATTEMPT_HISTORY' && command.request_key) {
      checks.push(command.request_key);
      if (offline) return route.abort('failed');
    }
    await route.continue();
  });
  await choices.nth(0).check();
  await button('提交答案').click();
  await expect(button('核对提交状态')).toBeEnabled();
  await choices.nth(1).check();
  await expect(active).toContainText('已提交 A');
  await expect(active).toContainText('当前选择 B 尚未提交');
  await expect(button('提交答案')).toBeDisabled();
  await capture(page, isMobile ? 'pending-revision-mobile' : 'pending-revision-desktop');
  await button('查看练习结果').click();
  const result = page.locator('.result-question').first();
  await expect(result).toContainText('已保存第 1 版');
  await expect(result).toContainText('提交待确认');
  await result.getByRole('button', { name: '返回本题核对' }).click();
  await expect(choices.nth(1)).toBeChecked();
  offline = false;
  await page.reload();
  await expect(active).toContainText('当前修改还未提交');
  await expect(choices.nth(1)).toBeChecked();
  await expect(active.locator('.choice-result')).toBeVisible();
  expect(writes).toHaveLength(1);
  expect(checks).toEqual([writes[0].key, writes[0].key]);
  await button('提交答案').click();
  await expect(active).toContainText('答案已保存');
  expect(writes.map(w => w.version)).toEqual([1, 2]);
  expect(writes[0].option).not.toBe(writes[1].option);
  expect(writes[0].key).not.toBe(writes[1].key);
});

test('submission races keep one version per answer and isolate another visitor in the same tab', async ({ page }) => {
  const button = name => page.getByRole('button', { name, exact: true });
  const active = page.locator('.practice-question.is-current');
  const radio = page.getByRole('radio');
  const open = async () => {
    await page.goto(origin + '/tasks');
    await page.getByRole('button', { name: /继续学习 01:04/ }).click({ timeout: 60_000 });
    await choose(page, '练习');
    await expect(active).toContainText('第 1 题');
  };
  await open();
  const courseA = new URL(page.url()).pathname;
  const writes = [], rows = [], reads = [];
  let release;
  const held = new Promise(resolve => { release = resolve; });
  await page.route('**/study/command', async route => {
    const command = route.request().postDataJSON();
    const index = command.question_index;
    if (command.operation === 'ATTEMPT_HISTORY' && command.request_key) {
      reads.push(command.request_key);
      if (index === 2 && reads.filter(key => key === command.request_key).length === 1) return route.abort('failed');
    }
    if (command.operation !== 'SAVE_ATTEMPT') return route.continue();
    writes.push({ index, key: command.request_key });
    // Q1 returns after leaving the question. Q2 never reaches Java on the
    // first attempt. Q3 commits but both delivery and the first read fail.
    if (index === 1 && writes.filter(row => row.index === 1).length === 1) return route.abort('failed');
    const response = await route.fetch();
    const saved = (await response.json()).data?.attempt;
    rows.push([response.status(), saved?.question_index, saved?.version]);
    if (index === 0) await held;
    if (index === 2) return route.abort('failed');
    await route.fulfill({ response });
  });
  await radio.nth(0).check();
  const submit = button('提交答案');
  await submit.scrollIntoViewIfNeeded();
  const box = await submit.boundingBox();
  try {
    await page.mouse.dblclick(box.x + box.width / 2, box.y + box.height / 2);
    await expect(button('正在保存…')).toBeDisabled();
    await expect.poll(() => rows.length).toBe(1);
    await button('下一题').click();
    await expect(active).toContainText('第 2 题');
  } finally { release(); }
  await expect(page.locator('.practice-question').first()).toContainText('答案已保存');
  await expect(active).toContainText('第 2 题');
  await expect(active.locator('.choice-result')).toHaveCount(0);
  await expect(radio.nth(0)).not.toBeChecked();
  await radio.nth(1).check();
  await button('提交答案').click();
  await expect(button('重试提交')).toBeEnabled();
  expect(writes.map(row => row.index)).toEqual([0, 1]);
  await button('重试提交').click();
  await expect(active).toContainText('答案已保存');
  expect(writes[1].key).toBe(writes[2].key);
  await button('下一题').click();
  await radio.nth(1).check();
  await button('提交答案').click();
  await expect(button('核对提交状态')).toBeVisible();
  await page.reload();
  await expect(active).toContainText('第 3 题');
  await expect(active).toContainText('答案已保存');
  await expect(radio.nth(1)).toBeChecked();
  await button('查看练习结果').click();
  await expect(page.locator('.practice-guidance')).toContainText('已保存 3/3 题');
  await expect(page.locator('.result-question .result-status strong')).toHaveText(Array(3).fill('已保存第 1 版'));
  await button('返回当前题').click();
  await radio.nth(0).check();
  await expect(active).toContainText('当前选项尚未提交');
  // Only clear credentials of this synthetic visitor. Keep session storage
  // so the next user genuinely shares the same tab with the old draft.
  await page.addInitScript(() => {
    if (location.pathname !== '/tasks') return;
    for (const field of ['userEmail', 'refreshToken', 'accessToken']) localStorage.removeItem('lecturelens.round3.' + field);
  });
  await open();
  expect(new URL(page.url()).pathname).not.toBe(courseA);
  for (let i = 0; i < 3; i++) {
    if (i) await button('下一题').click();
    await expect(active).toContainText('第 ' + (i + 1) + ' 题');
    await expect(page.getByRole('radio', { checked: true })).toHaveCount(0);
    await expect(active.locator('.choice-result')).toHaveCount(0);
  }
  expect(rows).toEqual([[200, 0, 1], [200, 1, 1], [200, 2, 1]]);
  expect(writes.map(row => row.index)).toEqual([0, 1, 1, 2]);
  expect(reads).toEqual([writes[1].key, writes[3].key, writes[3].key]);
});

test('note drafts survive reload and conflicts in two tabs preserve both copies and the verified time', async ({ page, isMobile }) => {
  await page.goto(origin + '/tasks');
  await page.getByRole('button', { name: /继续学习 01:04/ }).click({ timeout: 60000 });
  if (isMobile) await choose(page, '助手');
  const turn = page.locator('.tutor--lesson .messages > li').first();
  await turn.getByRole('button', { name: '课程出处 00:00' }).first().click();
  await page.getByRole('button', { name: '用这段自测' }).click();
  const question = '为什么排除右半区？';
  const find = tab => tab.locator('.note-list li').filter({ hasText: question });
  const answer = tab => tab.getByRole('textbox', { name: '记录你的理解' });
  const form = isMobile ? 'mobile' : 'desktop';
  await page.locator('#recall-question').fill(question);
  await answer(page).fill('目标比中点小。');
  await expect(page.getByText('本页草稿')).toBeVisible();
  await page.reload();
  await expect(answer(page)).toHaveValue('目标比中点小。');
  await expect(page.locator('#recall-question')).toHaveValue(question);
  await expect(page.getByText('00:00:00 · 当前证据')).toBeVisible();
  await expect.poll(() => clock(page)).toBe(64000);
  await page.getByRole('button', { name: '保存自测' }).click();
  await expect(find(page)).toHaveCount(1);
  const other = await page.context().newPage();
  try {
    await other.goto(page.url());
    await expect(find(other)).toHaveCount(1);
    await expect(answer(other)).toHaveValue('');
    await find(page).getByRole('button', { name: '编辑笔记' }).click();
    await find(other).getByRole('button', { name: '编辑笔记' }).click();
    const mine = '先确认数据是有序的。';
    const theirs = '中点和右侧的值都比目标大。';
    await answer(page).fill(mine);
    await answer(other).fill(theirs);
    await other.getByRole('button', { name: '保存修改' }).click();
    await expect(answer(other)).toHaveValue('');
    await page.bringToFront();
    await expect(page.getByRole('alert')).toContainText('其他窗口');
    await expect(answer(page)).toHaveValue(mine);
    await capture(page, 'note-conflict-' + form);
    await page.reload();
    await expect(answer(page)).toHaveValue(mine);
    await page.getByRole('button', { name: '另存为新笔记' }).click();
    for (const tab of [page, other]) {
      await expect(find(tab)).toHaveCount(2);
      await expect(find(tab).locator('.quick-replay')).toHaveCount(2);
      await expect(find(tab).locator('.citation')).toHaveText(['00:00', '00:00']);
      await expect(find(tab).locator('details[open]')).toHaveCount(0);
    }
    await answer(page).fill('不应导出未保存的草稿');
    const downloaded = page.waitForEvent('download');
    await page.getByRole('button', { name: '导出本课笔记和自测答案为 TXT' }).click();
    const file = await downloaded;
    expect(file.suggestedFilename()).toBe('LectureLens-学习笔记.txt');
    const chunks = [];
    for await (const chunk of await file.createReadStream()) chunks.push(chunk);
    const text = Buffer.concat(chunks).toString('utf-8');
    expect(text).toContain(mine);
    expect(text).toContain(theirs);
    expect(text.split(question)).toHaveLength(3);
    expect(text.split('00:00:00  课程出处')).toHaveLength(3);
    expect(text).not.toMatch(/不应导出未保存|https?:\/\/|evidence_id|accessToken|refreshToken/i);
    // Concurrent independent inserts should merge even when neither tab has received the storage event.
    await answer(page).fill('第一次比较用中点。');
    await answer(other).fill('保留一半区间。');
    await Promise.all([page, other].map(tab => tab.getByRole('button', { name: '保存笔记', exact: true }).click()));
    for (const tab of [page, other]) {
      await expect(tab.locator('.note-list')).toContainText('保留一半区间。');
      await expect(tab.locator('.note-list')).toContainText('第一次比较用中点。');
    }
    await expect.poll(() => clock(page)).toBe(64000);
    await page.goto(origin + '/tasks');
    const recall = count => page.getByRole('button', { name: '本机自测 待复习 · ' + count, exact: true });
    await expect(recall(2)).toBeVisible();
    const tested = find(other).first();
    await tested.locator('summary').click();
    await tested.getByRole('button', { name: '想起来了' }).click();
    await expect(recall(1)).toBeVisible();
    await expect(recall(2)).toHaveCount(0);
  } finally { await other.close(); }
});
