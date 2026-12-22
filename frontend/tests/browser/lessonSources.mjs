// Four learners' entry points, the same ten decoded video intervals. Only the
// course UI and player are real here. Every API, including ratings, is local.
import { expect } from '@playwright/test';
import { writeFile } from 'node:fs/promises';
import { resolve } from 'node:path';

export async function checkLessonSources({ browser, width, fixture, subtitles, translations, responses, commands, session, output }) {
  const mobile = width === 390;
  const page = await browser.newPage({ viewport: { width, height: mobile ? 844 : 900 }, isMobile: mobile, hasTouch: mobile, locale: 'zh-CN' });
  page.setDefaultTimeout(6000);
  const base = '/api/tasks/synthetic';
  const rows = subtitles.map(({ startMillis, endMillis, sourceText }, i) => {
    const common = { startMs: startMillis, endMs: endMillis, retrievable: true, revision: 1 };
    const original = { ...common, sourceType: 'SUBTITLE', evidenceId: 'en-' + i, normalizedText: sourceText };
    const translated = { ...common, sourceType: 'SUBTITLE_TRANSLATION', evidenceId: 'zh-' + i, normalizedText: translations[i].translatedText };
    return i % 2 ? [translated, original] : [original, translated];
  });
  const citations = rows.map(([record]) => ({ evidence_id: record.evidenceId, source_type: record.sourceType,
    start_ms: record.startMs, end_ms: record.endMs, text: record.normalizedText }));
  const ids = citations.map(c => c.evidence_id);
  const clock = ms => new Date(ms).toISOString().slice(14, 19);
  const notes = citations.map((c, i) => ({ id: 'note-' + i, text: '学习笔记 ' + (i + 1), anchor: {
    kind: 'evidence', milliseconds: c.start_ms, evidenceId: c.evidence_id, revision: 1,
  } }));
  const invalid = [{ revision: 0 }, { evidenceId: 'other-course' }, { milliseconds: 100 }];
  notes.push(...invalid.map((bad, i) => ({ id: 'old-' + i, text: '待核对 ' + i, anchor: { ...notes[0].anchor, ...bad } })));
  notes.push({ id: 'plain', text: '无来源笔记', anchor: null });
  const turns = citations.map((citation, i) => ({ turn_id: 'turn-' + i, learner_text: '请解释第 ' + (i + 1) + ' 句',
    status: 'completed', outcome: 'answered', answer: translations[i].translatedText + ' [' + citation.evidence_id + ']', citations: [citation] }));
  const cards = citations.map((citation, i) => ({ card_id: 'card-' + i, version: 0, revision: 1,
    front: '回忆第 ' + (i + 1) + ' 句', back: translations[i].translatedText, citations: [citation] }));
  const sourceLabels = Object.fromEntries(ids.map((id, i) => [id, 's' + (i + 1)]));
  const practice = commands.get(base + '/study/command READ');
  const result = { ...practice, artifact: { ...practice.artifact, citations, evidence_ids: ids,
    // The exercise has been edited. Its number is not a course version.
    revision: 7, source_labels: sourceLabels } };
  const answers = { questions: [{ ...practice.artifact.questions[0], evidence_ids: ids, solution_evidence_ids: ids,
    answer_points: translations.map((line, i) => line.translatedText + ' (s' + (i + 1) + ')') }] };
  const errors = [], samples = [];
  const video = page.locator('video');
  const position = () => video.evaluate(v => Math.round(v.currentTime * 1000));
  const button = name => page.getByRole('button', { name, exact: true });
  const save = label => output && page.screenshot({ path: resolve(output, 'source-' + label + '-' + width + '.png'), animations: 'disabled' });
  page.on('pageerror', err => errors.push(err.name));
  page.on('response', r => { if (r.status() >= 400) errors.push(r.status()); });
  await page.route('**/*', route => {
    const request = route.request();
    const { origin, pathname, searchParams } = new URL(request.url());
    if (origin !== fixture.origin) { errors.push('external'); return route.abort(); }
    const reply = data => route.fulfill({ json: { code: '0', data } });
    if (pathname === base + '/evidence') {
      const id = searchParams.get('ids');
      const items = id ? (rows.find(pair => pair.some(r => r.evidenceId === id)) ?? []) : rows.flat();
      return reply({ revision: 1, learningScopeVersion: 1, nextCursor: null, stale: searchParams.get('revision') === '0', items });
    }
    if (pathname === base + '/tutor/sessions/history') return reply({ session, turns });
    if (pathname === base + '/study/command') {
      const cmd = request.postDataJSON();
      if (cmd.operation === 'READ') return reply(result);
      if (cmd.operation === 'ANSWERS') return reply(answers);
      if (cmd.operation === 'DUE_CARDS') return reply({ cards, due_count: cards.length, reviewed_today: citations.length - cards.length,
        total_count: citations.length, next_due_at: null, generation: null });
      if (cmd.operation === 'REVIEW_CARD' && cmd.card_id === cards[0]?.card_id && cmd.expected_version === 0) {
        cards.shift();
        return reply({ review: cmd });
      }
      const response = commands.get(pathname + ' ' + cmd.operation);
      if (response) return reply(response);
      if (['RUNS', 'EVENTS', 'ATTEMPT_HISTORY', 'CHOICE_REVIEW'].includes(cmd.operation)) return route.continue();
      errors.push(cmd.operation); return route.abort();
    }
    if (request.method() !== 'GET' && pathname !== base + '/playback-token') { errors.push(pathname); return route.abort(); }
    if (responses.has(pathname)) return reply(responses.get(pathname));
    return route.continue();
  });
  async function verify(kind, i, container) {
    const before = await position();
    const { start_ms, end_ms } = citations[i];
    const chip = container.locator('.inline-source .citation');
    await expect(chip).toHaveText(clock(start_ms));
    await chip.click();
    const card = container.locator('.course-source');
    await expect(card.locator('.course-source__excerpt')).toHaveText(translations[i].translatedText);
    await expect(card.locator('time')).toHaveText(clock(start_ms) + '–' + clock(end_ms));
    if (i % 2) await card.locator('summary').press('Enter');
    else await card.locator('summary').click();
    await expect(card.locator('blockquote')).toHaveText(subtitles[i].sourceText);
    const previewChangeMs = (await position()) - before;
    expect(previewChangeMs).toBe(0);
    // The whole replay action must be clear of sticky navigation and the composer
    // before a Playwright click has a chance to scroll the page.
    await expect.poll(() => card.locator('.course-source__actions button').first().evaluate(b => {
      const box = b.getBoundingClientRect();
      return [box.top + 2, box.bottom - 2].every(y => b.contains(document.elementFromPoint(box.left + box.width / 2, y)));
    }), { message: kind + ' ' + i + ' visible replay after expanding original' }).toBe(true);
    if (i === 4) await save(kind);
    await container.locator('.inline-source .quick-replay').click();
    await expect.poll(position).toBe(start_ms);
    await expect(card).toHaveCount(0);
    samples.push({ kind, index: i, previewChangeMs, offsetMs: (await position()) - start_ms });
    if (mobile) await button(kind === 'solution' ? '返回作答' : '返回阅读').click();
  }
  try {
    await page.goto(fixture.origin + '/__preview');
    await page.evaluate(notes => {
      localStorage.setItem('courselingo.accessToken', 'offline-fixture-token');
      localStorage.setItem('lecturelens.courseNotes.v1:1:synthetic', JSON.stringify(notes));
    }, notes);
    await page.goto(fixture.origin + '/tasks/synthetic?view=tutor&at=2000');
    await expect.poll(position).toBe(2000);
    if (mobile) await button('视频字幕').click();
    for (const i of citations.keys()) await verify('tutor', i, page.locator('.tutor--lesson .messages > li').nth(i));
    await button('笔记').click();
    const list = page.locator('.note-list li');
    for (const i of citations.keys()) await verify('notes', i, list.nth(i));
    for (const i of invalid.keys()) {
      const item = list.nth(citations.length + i);
      await item.locator('.quick-replay').click();
      await expect(item.locator('.course-source')).toContainText(/暂不可用|暂不能定位/);
      await expect(item.locator('.course-source button')).toHaveCount(0);
      expect(await position()).toBe(citations.at(-1).start_ms);
    }
    await expect(list.last().locator('.inline-source')).toHaveCount(0);
    await button('练习').click();
    await button('先看参考解答').click();
    for (const i of citations.keys()) await verify('solution', i, page.locator('.single-key li').nth(i));
    await button('闪卡').click();
    for (const i of citations.keys()) {
      await button('翻面 · 显示答案').click();
      await verify('flashcards', i, page.locator('.flashcards .card'));
      await page.locator('.rating-Good').click();
    }
    await expect(page.getByText('当前复习已完成。')).toBeVisible();
    expect(samples).toHaveLength(4 * citations.length);
    expect(errors).toEqual([]);
    expect(samples.every(s => s.offsetMs === 0)).toBe(true);
    console.log(width, samples.length, 'bilingual verified previews and replays, no unexpected seeks on stale, foreign, moved or absent references');
  } catch (err) {
    console.error('Last completed check', samples.at(-1), 'errors', errors);
    await save('failure');
    throw err;
  } finally {
    if (output) await writeFile(resolve(output, 'checks-' + width + '.json'), JSON.stringify(samples));
    await page.close();
  }
}
