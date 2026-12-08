<script setup>
import PaperTitle from './PaperTitle.vue'

// 作者详情与管理详情共用论文标题和正文入口。
defineProps({
  paper: { type: Object, required: true },
})
</script>

<template>
  <!-- 论文标题与正文 PDF 快捷入口 -->
  <header class="paper-heading">
    <PaperTitle :key="paper.id" :paper="paper" />
    <a
      v-if="paper.body_file"
      class="pdf-link"
      :href="`/api/files/${paper.body_file.id}/content`"
      target="_blank"
      rel="noopener"
      aria-label="预览正文 PDF"
    >
      PDF ↗
    </a>
  </header>
</template>

<style scoped>
.paper-heading { display: flex; align-items: flex-start; gap: 24px; justify-content: space-between; }
.pdf-link { flex-shrink: 0; border: 1px solid #3e6775; padding: 6px 10px; margin-top: 6px; font-weight: 600; }
@media(max-width:600px) { .paper-heading { gap: 12px; } }
.paper-heading { overflow-wrap: anywhere; }
.paper-heading > div { min-width: 0; }
</style>
