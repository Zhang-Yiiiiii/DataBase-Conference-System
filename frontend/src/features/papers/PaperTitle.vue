<script setup>
import { ref } from 'vue'

// 组件属性
defineProps({
  paper: { type: Object, required: true },
  tag: { type: String, default: 'h2' }, // 标题语义标签，默认为 h2
  showNumber: Boolean,
})

// 标题显示语言切换状态（默认显示中文）
const english = ref(false)
</script>

<template>
  <!-- 论文标题与中英文切换按钮 -->
  <div class="title-line">
    <component :is="tag" class="paper-title">
      <template v-if="showNumber">{{ paper.paper_number }} · </template><span :lang="english ? 'en' : 'zh-CN'">{{ english ? paper.title_en : paper.title_zh }}</span>
    </component>
    <button
      v-if="paper.title_en"
      type="button"
      class="text-button language"
      :aria-label="english ? '切换为中文标题' : '切换为英文标题'"
      @click="english = !english"
    >
      {{ english ? '中文' : 'English' }}
    </button>
  </div>
</template>

<style scoped>
.title-line { display: flex; flex-wrap: wrap; align-items: baseline; gap: 4px 12px; min-width: 0; overflow-wrap: anywhere; }
.paper-title { margin: 0; }
h2.paper-title { color: #2c3a4a; font-size: 30px; }
.language { font-size: 13px; font-weight: 400; }
@media(max-width:600px) { h2.paper-title { font-size: 24px; } }
</style>
