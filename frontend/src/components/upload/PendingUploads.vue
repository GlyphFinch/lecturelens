<script setup lang="ts">
import { onBeforeUnmount, onMounted, ref } from "vue";
import { getPendingUploads } from "../../api/upload";
import type { PendingUpload } from "../../types/upload";
import { formatFileSize } from "../../utils/fileSize";

defineEmits<{ resume: [upload: PendingUpload] }>();
const items = ref<PendingUpload[]>([]);
const hasMore = ref(false);
const page = ref(1);
const busy = ref(false);
const failed = ref(false);
const controller = new AbortController();

async function load(next: number) {
  if (busy.value) return;
  busy.value = true;
  failed.value = false;
  try {
    const result = await getPendingUploads(next, controller.signal);
    if (controller.signal.aborted) return;
    items.value = result.items;
    hasMore.value = result.hasMore;
    page.value = next;
  } catch {
    if (!controller.signal.aborted) failed.value = true;
  } finally {
    busy.value = false;
  }
}

onMounted(() => load(1));
onBeforeUnmount(() => controller.abort());
</script>

<template>
  <section v-if="items.length || page > 1 || failed" class="pending" aria-label="已上传，待确认" :aria-busy="busy">
    <h3>已上传，待确认</h3>
    <div v-if="failed" role="status">
      暂时无法读取已上传的视频
      <el-button text @click="load(page)">重试</el-button>
    </div>
    <p v-else-if="!items.length">本页视频已处理。</p>
    <div v-for="file in items" :key="file.uploadId" class="draft">
      <div>
        <strong>{{ file.filename }}</strong>
        <span>{{ formatFileSize(file.sizeBytes) }} · {{ file.uploadedAt.slice(0, 16).replace("T", " ") }}</span>
      </div>
      <el-button :disabled="busy" @click="$emit('resume', file)">继续确认</el-button>
    </div>
    <div v-if="page > 1 || hasMore">
      <el-button text :disabled="busy || page === 1" @click="load(page - 1)">上一页</el-button>
      <el-button text :disabled="busy || !hasMore" @click="load(page + 1)">下一页</el-button>
    </div>
  </section>
</template>

<style scoped>
.pending { background: var(--color-surface-subtle); padding: 16px; border-radius: var(--radius-md); }
.pending h3 { margin: 0; font-size: 15px; }
.draft { display: flex; align-items: center; gap: 8px; justify-content: space-between; margin-top: 12px; }
.draft > div { min-width: 0; overflow-wrap: anywhere; font-size: 14px; }
.draft span { display: block; margin-top: 4px; font-size: 13px; color: var(--color-ink-soft); }
.draft :deep(button) { min-height: 40px; }
</style>
