<script setup lang="ts">
import { entry } from "../entry";

const github = "https://github.com/a27497/lecturelens";
const steps = [
  { title: "跟着字幕看课", text: "切换原文和译文。没跟上时，点字幕旁的时间，回到老师讲解的那一秒。" },
  { title: "顺着引用找答案", text: "问一句「为什么能排除左半边？」打开回答里的时间标记，对照原话，看看依据是否充分。" },
  { title: "合上答案再试一次", text: "从出处选择「用这段自测」，写下自己的解释。下次先回想，再打开笔记或回看视频。" },
];
</script>

<template>
  <main class="page-container">
    <section class="hero" aria-labelledby="home-title">
      <div>
        <p class="eyebrow">LectureLens　/　视频学习助手</p>
        <h1 id="home-title">听到没懂的地方，<br /><span>停下来问。</span></h1>
        <p class="intro">边看课，边提问。沿着回答里的时间标记回到原讲解，再用自己的话把这段课讲清楚。</p>
        <div class="actions">
          <RouterLink class="primary" :to="entry.to">{{ entry.label }}</RouterLink>
          <a href="#product">看看怎么学</a>
        </div>
        <p class="hint" v-if="entry.to === '/tasks'">合成示例课使用预设回答，无需注册或配置模型。</p>
        <p class="hint" v-else-if="entry.to === '/demo'">公开课使用共享账号，请勿输入个人信息。</p>
        <p class="hint" v-else>已有账号？<RouterLink to="/login">登录继续学习</RouterLink></p>
      </div>
      <figure>
        <a href="/images/lesson-source.png" target="_blank" rel="noopener noreferrer">
          <img src="/images/lesson-source.png" width="1440" height="900"
            alt="放大课程工作区截图。左边是二分查找视频和双语字幕，右边是回答与课程出处。" />
        </a>
        <figcaption>二分查找 · 合成示例课　/　01:04 为什么能排除 21？</figcaption>
      </figure>
    </section>
    <section id="product" aria-label="学习方式">
      <article v-for="(step, index) in steps" :key="step.title">
        <span class="eyebrow">0{{ index + 1 }}</span>
        <h2>{{ step.title }}</h2>
        <p>{{ step.text }}</p>
      </article>
    </section>
    <section id="engineering" aria-labelledby="engineering-title">
      <h2 id="engineering-title">学习助手如何核对出处？</h2>
      <p>检索服务找到候选片段后，课程服务会复查访问权、资料版本和删除状态。引用能带你找到原文，仍需你判断原文能否支持解释。</p>
      <p>多步练习由实验性的 Study Agent 执行。它可以补读资料、提交练习并根据复核结果修订。练习与反馈取决于部署配置。个人笔记和自测只保存在此浏览器。</p>
      <div class="actions">
        <a :href="github + '/blob/main/docs/ARCHITECTURE.md'">系统架构</a>
        <a :href="github + '/tree/main/eval/l4-benchmark'">真实模型评测</a>
        <a :href="github + '/blob/main/HUMAN_ACCEPTANCE_REPORT.md#job-search-freeze'">历史验收记录</a>
      </div>
    </section>
  </main>
</template>

<style scoped>
section { scroll-margin-top: var(--header-height); }
.hero { display: grid; grid-template-columns: 2fr 3fr; align-items: center; gap: 5%; padding-block: clamp(48px, 6vw, 96px); }
h1 { font-size: clamp(34px, 3.6vw, 54px); line-height: 1.3; letter-spacing: -.04em; margin: 18px 0; }
h1 span, a { color: var(--color-brand); }
p { color: var(--color-ink-soft); line-height: 1.8; max-width: 48em; margin: 0; }
.intro { font-size: 18px; max-width: 24em; }
.actions { display: flex; gap: 24px; margin-top: 26px; flex-wrap: wrap; align-items: center; }
a { font-weight: 650; text-underline-offset: 4px; }
.primary { text-decoration: none; background: var(--color-brand); color: white; padding: 14px 26px; border-radius: var(--radius-md); }
.primary:hover { background: var(--color-brand-strong); }
.hint, figcaption { margin-top: 16px; color: var(--color-ink-muted); font-size: 14px; }
figure { margin: 0; }
figure a { display: block; }
img { display: block; width: 100%; height: auto; border-radius: var(--radius-lg); border: 1px solid var(--color-border); box-shadow: 0 12px 40px #28115312; }
figcaption { text-align: center; }
#product, #engineering { border-top: 1px solid var(--color-border-strong); padding: 46px 0; }
#product { display: grid; grid-template-columns: repeat(3, 1fr); gap: 6%; }
h2 { margin: 8px 0 12px; font-size: 23px; }
#engineering p + p { margin-top: 10px; }
@media (max-width: 940px) {
  .hero, #product { grid-template-columns: 1fr; gap: 32px; }
  .hero { padding-block: 36px; }
  h1 { font-size: clamp(30px, 8.9vw, 48px); }
  .intro { font-size: 16px; }
  figcaption { font-size: 12px; }
  #product, #engineering { padding-block: 32px; }
  .actions { gap: 16px; }
}
</style>
