// Run after npm run build. Chromium decodes the checked-in sample. Responses
// are isolated fixtures, including the answer and source, never model calls.
import { chromium, expect } from '@playwright/test';
import { mkdir, readFile } from 'node:fs/promises';
import { resolve } from 'node:path';
import { parseArgs } from 'node:util';
import { createB1Fixture } from './b1Fixture.mjs';
import { checkLessonSources } from './lessonSources.mjs';

const { values } = parseArgs({ options: {
  sources: { type: 'boolean' },
  chromium: { type: 'string' }, output: { type: 'string' }, dist: { type: 'string', default: 'dist' },
} });
const assets = resolve('../fixtures/demo/round3/assets');
const seconds = stamp => stamp.split(':').reduce((n, part) => n * 60 + Number(part), 0);
async function captions(language) {
  const vtt = await readFile(resolve(assets, 'binary-search.' + language + '.vtt'), 'utf8');
  return Array.from(vtt.matchAll(/([\d:.]+) --> ([\d:.]+)\r?\n([^\r\n]+)/g), ([, from, to, text], segmentIndex) => ({
    segmentIndex, startMillis: seconds(from) * 1000, endMillis: seconds(to) * 1000, text,
  }));
}
const subtitles = (await captions('en')).map(({ text, ...line }) => ({ ...line, sourceText: text, language: 'en' }));
const translations = (await captions('zh-CN')).map(({ text, ...line }) => ({ ...line, translatedText: text }));
const task = { taskId: 'synthetic', courseName: '二分查找：每次排除一半', status: 'SUCCEEDED', targetLanguage: 'zh-CN' };
const session = { session_id: 'history', revision: 1, status: 'active', model_calls: 0, max_calls: 8, first_question: '为什么可以排除 21？' };
const citation = { evidence_id: 'mid', start_ms: 64000, end_ms: 74000, source_type: 'SUBTITLE' };
const turn = { turn_id: 'example', learner_text: session.first_question, status: 'completed', outcome: 'answered',
  answer: '数组从小到大排列，中间值 21 比目标 34 小。左边的值都不会超过 21。 [mid]\n\n21 本身也已经比较过了，所以下一轮从它右边的 34 开始，候选只剩 34、42 和 57。', citations: [citation] };
const evidence = { revision: 1, retrievable: true, startMs: 64000, endMs: 74000 };
const longSession = { ...session, session_id: 'long',
  first_question: '老师说排除中间值之后可以只考虑右半边，如果中间的值和旁边几个数相同，下一步还能和原来一样处理吗？' };
const commands = new Map([
  ['/api/tasks/synthetic/study/command LIST', { sessions: [{ session_id: 'practice', revision: 1 }], mode: 'mock' }],
  ['/api/tasks/synthetic/study/command READ', {
    run: { session_id: 'practice', run_id: 'single', goal: '练习缩小搜索区间', status: 'succeeded', model_mode: 'mock', practice_format: 'single' },
    artifact: { artifact_id: 'p', revision: 1, citations: [{ ...citation, text: subtitles[4].sourceText }],
      questions: [{ question: '在升序数组 [3, 8, 15, 21, 34, 42, 57] 中查找 42。第一次比较 21 后，应该保留哪些数？为什么？' }] },
    attempts: [], practice_results: [{ question_index: 0 }], feedback_enabled: true,
  }],
  ['/api/agent/models/command LIST', { environment: { mode: 'mock', available: true, model: 'local-demo' },
    connections: [], bindings: { decision: {}, review: {} } }],
]);
const responses = new Map([
  ['/api/uploads/sessions/pending', { items: [], hasMore: false }],
  ['/api/tasks/synthetic/study/review-summary', { revision: 1, wrong_count: 0, due_count: 0 }],
  ['/api/public/runtime-configuration', { demoMode: false }],
  ['/api/tasks', { items: [task], total: 1, page: 1, pageSize: 100 }],
  ['/api/tasks/synthetic', task],
  ['/api/tasks/synthetic/results', { taskId: task.taskId, subtitles, translations }],
  ['/api/tasks/synthetic/chapters', ['为什么必须有序', '缩小搜索区间', '走一遍：找到 34', '比较次数与复杂度'].map((title, i) => ({
    chapterIndex: i, title, startTimeMillis: [0, 16000, 64000, 96000][i], endTimeMillis: [16000, 64000, 96000, 152000][i],
  }))],
  ['/api/tasks/synthetic/tutor/sessions', { sessions: [session, longSession], revision: 1, provider_mode: 'mock-http', supports_focus: true, supports_passage: true }],
  ['/api/tasks/synthetic/tutor/sessions/history', { session, turns: [turn] }],
  ['/api/tasks/synthetic/tutor/sessions/long', { session: longSession, turns: Array.from({ length: 6 }, (_, i) => ({
    ...turn, turn_id: 'q' + i, learner_text: i === 0 ? longSession.first_question : '第 ' + (i + 1) + ' 次追问',
  })) }],
  ['/api/tasks/synthetic/evidence', { learningScopeVersion: 1, revision: 1, items: [
    { ...evidence, evidenceId: 'mid', sourceType: 'SUBTITLE', normalizedText: subtitles[4].sourceText },
    { ...evidence, evidenceId: 'zh', sourceType: 'SUBTITLE_TRANSLATION', normalizedText: translations[4].translatedText },
  ] }],
]);
if (values.output) await mkdir(values.output, { recursive: true });
const browser = await chromium.launch({ executablePath: values.chromium });
try {
  const fixture = await createB1Fixture({ dist: values.dist, media: resolve(assets, 'binary-search.mp4') });
  try {
    for (const width of [1707, 1440, 1366, 1025, 768, 390, 320]) {
      if (values.sources) {
        if (width === 1440 || width === 390) {
          await checkLessonSources({ browser, width, fixture, subtitles, translations, responses, commands, session, output: values.output });
        }
        continue;
      }
      const mobile = width <= 1024;
      const height = width === 1707 ? 769 : width === 1366 ? 768 : width === 768 ? 1024 : mobile ? 844 : 900;
      const page = await browser.newPage({ viewport: { width, height }, isMobile: mobile, hasTouch: mobile, locale: 'zh-CN' });
      page.setDefaultTimeout(6000);
      const errors = [];
      const attempts = [], checked = [];
      let loginCount = 0;
      page.on('pageerror', error => errors.push(error.name));
      page.on('response', response => { if (response.status() >= 400) errors.push(response.status()); });
      await page.route('**/*', route => {
        const req = route.request();
        const { origin, pathname } = new URL(req.url());
        if (origin === fixture.origin && req.method() === 'POST' && pathname === '/api/learning/agenda') {
          expect(req.postDataJSON()).toEqual({ taskIds: ['synthetic'] });
          return route.fulfill({ json: { code: '0', data: [] } });
        }
        if (origin === fixture.origin && req.method() === 'POST' && pathname.endsWith('/command')) {
          const cmd = req.postDataJSON();
          const key = pathname + ' ' + cmd.operation;
          const reply = data => route.fulfill({ json: { code: '0', data } });
          const attempt = attempts.at(-1);
          if (key === '/api/tasks/synthetic/study/command SAVE_ATTEMPT') {
            expect(cmd.expected_version).toBe(attempts.length);
            attempts.push({ attempt_id: 'answer-' + attempts.length, version: attempts.length + 1, answer_text: cmd.answer_text,
              artifact_id: 'p', question_index: 0, created_at: '2026-12-01T08:30:00Z' });
            return reply({ attempt: attempts.at(-1) });
          }
          if (key === '/api/tasks/synthetic/study/command START_FEEDBACK' && attempt) {
            checked.push(cmd.attempt_id);
            const feedback = { feedback_id: 'guide', attempt_id: cmd.attempt_id, answer_version: attempt.version,
              question_index: 0, answer_text: attempt.answer_text, content: { kind: 'guidance', mode: 'mock',
                citations: [citation], observations: [{ learner_quote: attempt.answer_text, evidence_id: 'mid',
                  observation: '你已经指出下一轮要检查的范围。', next_step: '为什么连 21 自己也能排除？', evidence_quote: subtitles[4].sourceText }] } };
            return reply({ run: { run_id: 'guide', status: 'succeeded' }, feedback });
          }
          const data = commands.get(key);
          if (key === '/api/tasks/synthetic/study/command READ' && attempt) return reply({ ...data, attempts: [attempt] });
          if (data) return route.fulfill({ json: { code: '0', data } });
        }
        if (pathname === '/api/auth/login' && req.method() === 'POST') loginCount++;
        const localPost = req.method() === 'POST' && ['/api/auth/login', '/api/tasks/synthetic/playback-token'].includes(pathname);
        if (origin !== fixture.origin || (req.method() !== 'GET' && !localPost)) {
          errors.push(req.method() + ' ' + pathname);
          return route.abort();
        }
        if (responses.has(pathname)) return route.fulfill({ json: { code: '0', data: responses.get(pathname) } });
        return route.continue();
      });
      const button = name => page.getByRole('button', { name, exact: true });
      const returnToLibrary = async () => {
        const backToLibrary = page.getByRole('link', { name: '返回课程库' });
        const hit = await backToLibrary.boundingBox();
        expect(Math.min(hit.width, hit.height)).toBeGreaterThanOrEqual(44);
        if (mobile) await backToLibrary.tap();
        else await backToLibrary.click();
      };
      const capture = async label => {
        expect(await page.evaluate(() => document.documentElement.scrollWidth), label).toBe(width);
        if (values.output) await page.screenshot({ path: resolve(values.output, label + '-' + width + '.png'), animations: 'disabled' });
      };
      await page.goto(fixture.origin);
      await expect(page.locator('.slide')).toBeVisible();
      await capture('home');
      if (mobile) {
        await button('打开导航').click();
        await page.keyboard.press('Escape');
        await expect(button('打开导航')).toBeFocused();
        await button('打开导航').click();
      }
      await page.getByRole('link', { name: '互动示例' }).click();
      await expect.poll(() => page.evaluate(() => window.scrollY)).toBeGreaterThan(0);
      await button('播放示例').click();
      await button('暂停动画').click();
      await button('切换到英文字幕').click();
      await expect(page.locator('.slide')).toContainText('sorted array');
      await button('问这句').click();
      await expect(page.locator('.question')).toHaveText('为什么数组必须有序？');
      await page.getByRole('button', { name: /回看出处/ }).click();
      await expect(button('暂停动画')).toBeVisible();
      await button('做一道自测').click();
      await button('3、8、15').click();
      await expect(page.getByRole('status')).toContainText('答对了');
      await page.locator('.hero a').first().click();
      await expect(page).toHaveURL(fixture.origin + '/register');
      await capture('register');
      await button('创建账号').click();
      await expect(page.getByText('请输入邮箱')).toBeVisible();
      await capture('register-error');
      await page.locator('.auth-panel__footer a[href="/login"]').click();
      const password = page.getByPlaceholder('请输入密码');
      await expect(password).toBeVisible();
      await capture('login');
      await button('登录').click();
      await expect(page.getByText('请输入邮箱')).toBeVisible();
      expect(loginCount).toBe(0);
      await capture('login-error');
      await page.getByPlaceholder('you@example.com').click();
      await page.getByPlaceholder('you@example.com').fill('synthetic@example.invalid');
      await password.click();
      await password.fill('Local-test-123');
      await password.press('Enter');
      await page.getByRole('link', { name: '上传视频' }).click();
      expect(loginCount).toBe(1);
      const picker = page.locator('input[type=file]');
      await picker.waitFor({ state: 'attached' });
      await expect(page.locator('.login-success-message')).toBeHidden();
      await capture('upload');
      await picker.setInputFiles({ name: 'notes.txt', mimeType: 'text/plain', buffer: Buffer.from('notes') });
      await expect(page.getByText('仅支持 mp4、mov、mkv、webm 文件')).toBeVisible();
      await expect(button('开始上传')).toBeDisabled();
      await capture('upload-error');
      await button('重新选择').click();
      await picker.setInputFiles(resolve(assets, 'binary-search.mp4'));
      await expect(page.getByText('仅支持 mp4、mov、mkv、webm 文件')).toHaveCount(0);
      await expect(button('开始上传')).toBeEnabled();
      await button('重新选择').click();
      await page.getByRole('link', { name: '返回我的课程' }).click();
      const search = page.getByLabel('搜索本页课程');
      await search.fill('物理');
      await expect(page.locator('.course-item')).toHaveCount(0);
      await search.fill('二分');
      await expect(page.locator('.course-item')).toHaveCount(1);
      await search.clear();
      await search.blur();
      await capture('library');
      await button('进入学习').click();
      await expect(button('导学')).toHaveAttribute('aria-pressed', 'true');
      if (mobile) await button('课程').click();
      await page.locator('video').waitFor();
      await page.locator('.lesson-scrubber').press('End');
      await button('双语').click();
      await expect(page.locator('.transcript-original').first()).toBeVisible();
      const subtitlesInput = page.getByLabel('搜索字幕');
      await subtitlesInput.fill('[low, high]');
      await expect(page.locator('.lesson-transcript mark').first()).toHaveText('[low, high]');
      await subtitlesInput.fill('middle');
      await expect(page.locator('.lesson-transcript mark').first()).toHaveText(/middle/i);
      await subtitlesInput.clear();
      const transcript = page.locator('.lesson-transcript__list');
      await transcript.press('ArrowUp');
      await expect(button('回到当前句')).toBeVisible();
      await transcript.evaluate(el => { el.scrollTop = 86; });
      await expect.poll(() => transcript.evaluate(el => el.scrollTop)).toBe(86);
      await button('笔记').click();
      await button(mobile ? '课程' : '对话').click();
      await expect.poll(() => transcript.evaluate(el => el.scrollTop)).toBe(86);
      await page.getByLabel('播放速度').selectOption('1.5');
      await button('静音').click();
      await button('视频字幕').click();
      await page.reload();
      const video = page.locator('video');
      await expect.poll(() => video.evaluate(v => [v.playbackRate, v.muted, v.paused])).toEqual([1.5, true, true]);
      await expect(button('视频字幕')).toHaveAttribute('aria-pressed', 'true');
      await expect(button('双语')).toHaveAttribute('aria-pressed', 'true');
      await expect.poll(() => transcript.evaluate(el => el.scrollTop)).toBe(86);
      await button('回到当前句').click();
      await button('中文').click();
      await subtitlesInput.fill('logarithmic');
      await button('查看全部章节').click();
      await capture('chapters');
      await page.locator('.chapter-rail').getByRole('button', { name: /走一遍/ }).click();
      await expect.poll(() => video.evaluate(v => v.currentTime)).toBe(64);
      const overlay = page.locator('.video-card__subtitle-overlay');
      await expect(overlay).toContainText(translations[4].translatedText.slice(0, 4));
      if (width <= 600) {
        const frame = await video.boundingBox();
        const caption = await overlay.boundingBox();
        const track = await page.locator('.lesson-scrubber').boundingBox();
        expect(frame.y + frame.height).toBeLessThanOrEqual(caption.y + 1);
        expect(caption.y + caption.height).toBeLessThanOrEqual(track.y);
        const mounted = await video.elementHandle();
        await page.setViewportSize({ width: width === 320 ? 568 : height, height: width });
        await page.evaluate(() => window.scrollTo(0, 0));
        await expect(page.locator('.lesson-controls')).toBeInViewport({ ratio: 1 });
        const picture = await video.boundingBox();
        expect((await overlay.boundingBox()).x).toBeGreaterThanOrEqual(picture.x + picture.width - 1);
        await page.setViewportSize({ width, height });
        expect(await mounted.evaluate(v => v === document.querySelector('video'))).toBe(true);
        expect(await video.evaluate(v => [v.currentTime, v.playbackRate, v.muted])).toEqual([64, 1.5, true]);
      }
      await button('取消静音').click();
      await button('视频字幕').click();
      await expect(page.locator('.video-card__subtitle-overlay')).toHaveCount(0);
      await expect(subtitlesInput).toHaveValue('logarithmic');
      await button('清除筛选并定位').click();
      await expect(subtitlesInput).toHaveValue('');
      await page.getByLabel('播放速度').selectOption('1.5');
      await expect.poll(() => video.evaluate(v => v.playbackRate)).toBe(1.5);
      await button('播放').click();
      await expect.poll(() => video.evaluate(v => v.currentTime)).toBeGreaterThan(64);
      await button('暂停').click();
      if (!mobile) {
        const split = page.getByRole('separator', { name: '调整视频与助手宽度' });
        const originalPlayer = await video.elementHandle();
        const time = await video.evaluate(v => v.currentTime);
        await expect(split).toHaveAttribute('aria-valuenow', '60');
        const grip = await split.boundingBox();
        await page.mouse.move(grip.x + grip.width / 2, grip.y + grip.height / 2);
        await page.mouse.down();
        await page.mouse.move(grip.x - 90, grip.y + grip.height / 2, { steps: 4 });
        await page.mouse.up();
        expect(Number(await split.getAttribute('aria-valuenow'))).toBeLessThan(60);
        await split.press('Home');
        await expect(split).toHaveAttribute('aria-valuenow', '38');
        await split.press('ArrowRight');
        await expect(split).toHaveAttribute('aria-valuenow', '39');
        await button('等宽分栏').click();
        await expect(split).toHaveAttribute('aria-valuenow', '50');
        await expect(page.locator('.lesson-controls')).toBeInViewport({ ratio: 1 });
        await expect(page.locator('.lesson-transcript__list')).toBeInViewport();
        await capture('split');
        await split.dblclick();
        await expect(split).toHaveAttribute('aria-valuenow', '60');
        expect(await originalPlayer.evaluate(v => v === document.querySelector('video'))).toBe(true);
        expect(await video.evaluate(v => [v.currentTime, v.playbackRate])).toEqual([time, 1.5]);
        await button('专注看课').click();
        await expect(split).toHaveCount(0);
        const line = page.locator('.lesson-transcript [data-current=true]');
        await expect.poll(() => line.evaluate(el => {
          const viewport = el.parentElement.getBoundingClientRect();
          const row = el.getBoundingClientRect();
          return row.top >= viewport.top - 1 && row.bottom <= viewport.bottom + 1;
        })).toBe(true);
        await capture('theater');
        await expect(page.locator('.tutor')).toBeHidden();
      }
      const player = await video.elementHandle();
      await button('问这一段 01:04').click();
      const editor = page.getByLabel('就本课提问');
      await expect(editor).toBeFocused();
      const localOnly = page.getByLabel('只看本段');
      await expect(localOnly).toBeChecked();
      await localOnly.uncheck();
      await expect(page.getByText('参考整课和对话历史')).toBeVisible();
      await editor.fill('保留追问');
      if (mobile) {
        await button('课程').click();
        await button('收起视频').click();
        await expect(video).toBeHidden();
        await button('展开视频').click();
        await expect(video).toBeVisible();
        await button('收起视频').click();
      }
      const stoppedAt = await video.evaluate(v => v.currentTime);
      if (width === 390) {
        await page.setViewportSize({ width: height, height: width });
        await expect(button('展开视频')).toBeInViewport();
        await expect(video).toBeHidden();
        await page.setViewportSize({ width, height });
        await expect(button('展开视频')).toBeInViewport();
      }
      await subtitlesInput.fill('forty-two');
      await page.locator('.sentence').click();
      await button('问这一段 01:14').click();
      await expect(page.locator('.focus-context summary')).toContainText('forty-two');
      await expect(localOnly).toBeChecked();
      await expect(editor).toHaveValue('保留追问');
      await expect(video.evaluate(v => v.currentTime)).resolves.toBe(stoppedAt);
      await expect(video.evaluate(v => v.playbackRate)).resolves.toBe(1.5);
      expect(await player.evaluate(v => v === document.querySelector('video'))).toBe(true);
      await capture('selected');
      if (mobile) await button('课程').click();
      await subtitlesInput.clear();
      await button('回到当前句').click();
      await button('问这一段 01:04').click();
      await expect(editor).toHaveValue('保留追问');
      const desktopScroll = () => page.evaluate(() => window.scrollY);
      const beforeSource = await desktopScroll();
      await button('课程出处 01:04').click();
      const source = page.getByRole('region', { name: '课程出处', exact: true });
      const replay = source.getByRole('button', { name: '回看 01:04' });
      await expect(replay).toBeVisible();
      if (!mobile) expect(await desktopScroll()).toBe(beforeSource);
      await capture('source');
      const bounds = await replay.boundingBox();
      const compose = await page.locator('.lesson-compose').boundingBox();
      expect(bounds.y + bounds.height).toBeLessThanOrEqual(compose.y + 1);
      await replay.click();
      await expect(video).toBeVisible();
      await expect.poll(() => video.evaluate(v => v.currentTime)).toBe(64);

      await capture('lesson');
      if (width === 1440 || width === 390) {
        // A slow initial evidence lookup used to win even after a deliberate scrub.
        let received = false, release;
        const held = new Promise(resolve => { release = resolve; });
        await page.route(url => url.pathname === '/api/tasks/synthetic/evidence', async route => {
          received = true;
          await held;
          await route.fallback();
        }, { times: 1 });
        await button('直接回看 01:04').click();
        try {
          await expect.poll(() => received).toBe(true);
          await page.locator('.lesson-scrubber').press('Home');
          await expect.poll(() => video.evaluate(v => v.currentTime)).toBe(0);
        } finally { release(); }
        await expect(replay).toBeVisible();
        await expect.poll(() => video.evaluate(v => v.currentTime)).toBe(0);
        await replay.click();
        await expect.poll(() => video.evaluate(v => v.currentTime)).toBe(64);
        await expect(source).toBeHidden();
        await button('课程出处 01:04').click();
        await expect(replay).toBeVisible();
      }
      if (mobile) {
        await button('返回阅读').click();
        await expect(video).toBeHidden();
        await button('展开视频').click();
      }
      await source.getByRole('button', { name: '用这段自测' }).click();
      const note = page.getByLabel('记录你的理解');
      await expect(note).toBeFocused();
      await note.fill('中点已经被排除。');
      await button('保存自测').click();
      await expect(page.getByText('待复习 · 1')).toBeVisible();
      await button(mobile ? '助手' : '对话').click();
      await expect(editor).toHaveValue('保留追问');
      await button('笔记').click();
      await page.reload();
      await button('待复习 · 1').click();
      await page.locator('.note-list summary').click();
      await expect(page.getByText('中点已经被排除。')).toBeVisible();
      await capture('notes');
      const chat = button(mobile ? '助手' : '对话');
      await chat.click();
      await expect(editor).toHaveValue('保留追问');
      await expect(button('移除提问位置')).toContainText('01:04');
      await expect(localOnly).toBeChecked();
      const history = page.getByLabel('查看对话');
      await history.selectOption('long');
      await expect(page.locator('.messages > li')).toHaveCount(6);
      const newest = page.locator('.messages > li').last();
      await expect(newest).toBeInViewport();
      await capture('conversation');
      await button('跳到最新一条').press('Enter');
      await expect(newest).toBeFocused();
      await expect(newest).toBeInViewport();
      if (mobile) {
        const stickyBottom = await page.locator('.lesson-video--sticky').evaluate(el => el.getBoundingClientRect().bottom);
        expect((await newest.boundingBox()).y).toBeGreaterThanOrEqual(stickyBottom - 1);
      }
      await expect(editor).toHaveValue('');
      await expect(button('移除提问位置')).toHaveCount(0);
      await expect(localOnly).toHaveCount(0);
      await editor.fill('第二段对话');
      await history.selectOption('history');
      await expect(editor).toHaveValue('保留追问');
      await expect(localOnly).toBeChecked();
      await button('新对话').click();
      await expect(editor).toHaveValue('');
      await editor.fill('尚未发送的新对话');
      await history.selectOption('long');
      await expect(editor).toHaveValue('第二段对话');
      await history.selectOption('');
      await expect(editor).toHaveValue('尚未发送的新对话');
      await history.selectOption('long');
      await expect(page.locator('.messages > li')).toHaveCount(6);
      await expect(editor).toHaveValue('第二段对话');
      const log = page.locator('.conversation-log');
      await editor.fill('继续追问');
      if (!mobile) {
        expect(await log.evaluate(el => el.scrollTop)).toBeGreaterThan(80);
        await log.evaluate(el => { el.scrollTop = 80; });
      } else {
        await page.evaluate(() => window.scrollTo(0, 480));
      }
      const position = () => mobile ? page.evaluate(() => window.scrollY) : log.evaluate(el => el.scrollTop);
      const initialPosition = mobile ? 480 : 80;
      await expect.poll(position).toBe(initialPosition);
      await button('笔记').click();
      await chat.click();
      await expect(editor).toHaveValue('继续追问');
      await expect.poll(position).toBe(initialPosition);
      await button('练习').click();
      const answer = page.getByLabel('第 1 题作答');
      await answer.fill('保留右侧三个数。');
      await capture('practice');
      await chat.click();
      await button('练习').click();
      await expect(answer).toHaveValue('保留右侧三个数。');
      await button('保存作答').click();
      await expect(page.getByText('检查第 1 版', { exact: true })).toBeVisible();
      expect(checked).toEqual([]);
      const beforeFeedback = await desktopScroll();
      await button('检查我的思路').click();
      await expect(page.locator('.learner-quote')).toHaveText('保留右侧三个数。');
      expect(checked).toEqual(['answer-0']);
      if (mobile) await button('收起视频').click();
      const review = button('回看原句 01:04');
      if (mobile) await review.evaluate(el => el.scrollIntoView({ block: 'center' }));
      else {
        const tabs = page.locator('.lesson-assistant-header');
        await expect(tabs).toBeInViewport({ ratio: 1 });
        await expect(page.locator('.practice-feedback')).toBeInViewport();
        expect(await desktopScroll()).toBe(beforeFeedback);
        const panelTop = () => page.locator('.lesson-pages--scroll').evaluate(el => el.scrollTop);
        const inPractice = await panelTop();
        expect(inPractice).toBeGreaterThan(0);
        await button('笔记').click();
        await button('练习').click();
        await expect.poll(panelTop).toBe(inPractice);
      }
      await capture('feedback');
      await review.click();
      await expect(video).toBeVisible();
      if (mobile) {
        await button('返回作答').click();
        await expect(review).toBeFocused();
      }
      await button('回到我的作答').click();
      await expect(answer).toBeFocused();
      await answer.fill('21 小于目标，左侧和中点都不可能是 42。');
      await button('保存作答').click();
      await expect(page.getByText('检查第 2 版', { exact: true })).toBeVisible();
      await expect(page.getByText(/下面反馈仅对应旧版/)).toBeVisible();
      expect(checked).toEqual(['answer-0']);
      await returnToLibrary();
      await expect(button('继续学习')).toBeVisible();
      await expect(page.locator('.course-item__resume')).toContainText('00:01:04');
      await capture('resume');
      await button('本机自测 待复习 · 1').click();
      await expect(button('查看全部')).toHaveAttribute('aria-pressed', 'true');
      await expect(page.locator('.note-list summary')).toBeVisible();
      await expect(page.getByText('中点已经被排除。')).toBeHidden();
      await expect.poll(() => video.evaluate(v => v.currentTime)).toBe(64);
      await expect.poll(() => video.evaluate(v => v.readyState)).toBeGreaterThan(1);
      if (mobile) await expect(video).toBeHidden();
      await capture('review');
      const savedPreview = page.locator('.note-source .citation');
      await savedPreview.click();
      await expect(page.locator('.note-source .course-source__excerpt')).toContainText(translations[4].translatedText);
      await expect(page.locator('.note-source blockquote')).toContainText(subtitles[4].sourceText);
      await expect(page.getByText('中点已经被排除。')).toBeHidden();
      if (mobile) await expect(video).toBeHidden();
      await capture('review-source');
      await savedPreview.click();
      if (mobile) {
        const locate = button('定位出处 00:01:04');
        await locate.click();
        await expect(video).toBeVisible();
        await button('返回阅读').click();
        await expect(locate).toBeFocused();
      }
      await page.locator('.note-list summary').click();
      await button('想起来了').click();
      await expect(page.getByText('暂无待复习的问题。')).toBeVisible();
      await returnToLibrary();
      await expect(button('继续学习')).toBeVisible();
      await expect(button('本机自测 待复习 · 1')).toHaveCount(0);
      await page.goto(fixture.origin + '/settings/models');
      await expect(button('保存模型用途')).toBeVisible();
      await capture('models');
      expect(errors).toEqual([]);
      await page.close();
      console.log(width, 'home, login, upload picker, search, playback, tutor source, recall, drafts, versioned feedback, review and settings passed');
    }
  } finally { await fixture.close(); }
} finally { await browser.close(); }
