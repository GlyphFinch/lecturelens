<script setup lang="ts">
import { computed } from "vue";

const props = defineProps<{ text: string }>();
const symbols: Record<string, string> = {
  log: "log", ln: "ln", ldots: "…", cdots: "⋯", Omega: "Ω", Theta: "Θ", theta: "θ",
  times: "×", cdot: "·", leq: "≤", geq: "≥", to: "→", infty: "∞", pi: "π", sqrt: "√",
};

// Render only simple notation as text. Preserve unknown expressions and code literally.
// Evidence buttons are resolved separately against the server's verified citation list.
function notation(text: string) {
  return text.replace(/\\\(([^\n]*?)\\\)/g, (raw, body: string) => {
    if (/[{}^_]/.test(body)) return raw;
    const value = body.replace(/\\([A-Za-z]+)/g, (cmd, key: string) =>
      Object.hasOwn(symbols, key) ? (key === "log" || key === "ln" ? " " : "") + symbols[key] : cmd);
    return value.includes("\\") ? raw : value.replace(/ +/g, " ").trim();
  });
}
const parts = computed(() => props.text.split(/(`[^`\n]+`|\*\*[^*\n]+\*\*)/g).map((text, i) => {
  if (i % 2 === 0) return { kind: "plain", text: notation(text) };
  if (text.startsWith("`")) return { kind: "code", text: text.slice(1, -1) };
  return { kind: "bold", text: notation(text.slice(2, -2)) };
}));
</script>

<template>
  <template v-for="(part, i) of parts" :key="i">
    <strong v-if="part.kind === 'bold'">{{ part.text }}</strong>
    <code v-else-if="part.kind === 'code'">{{ part.text }}</code>
    <template v-else>{{ part.text }}</template>
  </template>
</template>
