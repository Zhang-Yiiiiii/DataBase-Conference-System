<script setup>
// 作者详情与管理详情共用论文标题和正文入口。
defineProps({ paper: { type: Object, required: true } })
</script>

<template>
    <header class="paper-heading">
      <div><h2>{{ paper.title_zh }}</h2><p class="english-title">{{ paper.title_en }}</p></div>
      <a v-if="paper.body_file" class="pdf-link" :href="`/api/files/${paper.body_file.id}/content`" target="_blank" rel="noopener" aria-label="预览正文 PDF">PDF ↗</a>
    </header>
</template>

<style scoped>
.paper-heading { display: flex; align-items: flex-start; gap: 24px; justify-content: space-between; }
h2 { color: #2c3a4a; font-size: 30px; margin: 0 0 8px; }
.english-title { margin: 0; color: #73787b; font-size: 18px; }
.pdf-link { flex-shrink: 0; border: 1px solid #3e6775; padding: 6px 10px; margin-top: 6px; font-weight: 600; }
@media(max-width:600px) { h2 { font-size: 24px; }.paper-heading { gap: 12px; }.english-title { font-size: 16px; } }
.paper-heading { overflow-wrap: anywhere; }
.paper-heading > div { min-width: 0; }
</style>
