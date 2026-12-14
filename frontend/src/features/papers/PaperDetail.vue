<script setup>
import { formatDateTime } from '../../utils/datetime.js'
import { ref, watch } from 'vue'
import PaperHeading from './PaperHeading.vue'
import { paperTypes } from './form.js'

// 组件属性
const props = defineProps({
  paper: { type: Object, required: true },
  showHeading: { type: Boolean, default: true },
})

// 摘要显示语言，切换论文时重置为中文
const language = ref('zh')

watch(
  () => props.paper.id,
  () => {
    language.value = 'zh'
  },
)

// 单位序号与下方列表一致，一位作者可以对应多个上标。
function affiliationNumbers(author) {
  return props.paper.affiliations
    .map((unit, index) => (author.affiliation_ids.includes(unit.id) ? index + 1 : null))
    .filter(Boolean)
    .join(', ')
}
</script>

<template>
  <article class="paper-detail" aria-label="论文详情">
    <!-- 论文标题与署名单位 -->
    <PaperHeading v-if="showHeading" :paper="paper" />
    <p class="authors">
      <span v-for="author in paper.authors" :key="author.id">{{ author.name }}<sup>{{ affiliationNumbers(author) }}</sup></span>
    </p>
    <div class="affiliations">
      <p v-for="(unit, index) in paper.affiliations" :key="unit.id">
        <sup>{{ index + 1 }}</sup> {{ unit.institution }} · {{ unit.department }}
      </p>
    </div>

    <!-- 基本元数据与送审状态 -->
    <p class="metadata">
      {{ paper.paper_number }} · {{ paperTypes[paper.paper_type] }} · {{ paper.conference_name }}<br>
      登记 {{ formatDateTime(paper.created_at) }} · 更新 {{ formatDateTime(paper.updated_at) }}
    </p>
    <p v-if="paper.withdrawn_at" class="state">已撤稿 · 原因：{{ paper.withdrawal_reason }}</p>
    <p v-else-if="paper.exited_at" class="state">已退出会议</p>
    <p v-else class="metadata">
      送审资格：{{ { pending: '待正文截止后判定', eligible: '符合送审条件', ineligible: '不符合送审条件，材料未完整保存或正文不可用' }[paper.eligibility] }}
    </p>

    <!-- 论文进度时间线 -->
    <section v-if="paper.timeline?.length" class="progress-track" aria-label="论文进度时间线">
      <h3>论文进度</h3>
      <ol>
        <li
          v-for="(event, index) in paper.timeline"
          :key="event.label"
          :aria-current="index === paper.timeline.length - 1 ? 'step' : undefined"
        >
          <strong>{{ event.label }}</strong>
          <time :datetime="event.occurred_at">{{ formatDateTime(event.occurred_at) }}</time>
        </li>
      </ol>
    </section>

    <!-- 关键词与中英文摘要 -->
    <p class="keywords">
      <strong>关键词：</strong>
      <span v-for="(keyword, index) in paper.keywords" :key="keyword.keyword_en">{{ index ? '；' : '' }}{{ keyword.keyword_zh }} / {{ keyword.keyword_en }}</span>
    </p>

    <div class="abstract-heading">
      <h3>摘要</h3>
      <div aria-label="摘要语言">
        <button class="text-button" :aria-pressed="language === 'zh'" @click="language = 'zh'">中文</button>
        <span> / </span>
        <button class="text-button" :aria-pressed="language === 'en'" @click="language = 'en'">English</button>
      </div>
    </div>
    <p class="content" :lang="language === 'zh' ? 'zh-CN' : 'en'">
      {{ language === 'zh' ? paper.abstract_zh : paper.abstract_en }}
    </p>

    <!-- 正文文件入口 -->
    <p v-if="paper.body_file" class="file-links">
      <a :title="paper.body_file.original_name" :href="`/api/files/${paper.body_file.id}/content`" target="_blank" rel="noopener">预览正文</a>
      ·
      <a :href="`/api/files/${paper.body_file.id}/content?disposition=attachment`" target="_blank" rel="noopener">下载正文</a>
    </p>
    <p v-else class="form-hint">尚未上传正文，请在正文截止前补交。</p>

    <!-- 折叠展示作者详细信息与补充材料 -->
    <details>
      <summary>作者详细信息</summary>
      <ol>
        <li v-for="author in paper.authors" :key="author.id">
          <strong>{{ author.name }}</strong> · {{ author.pinyin }} · {{ author.email }}
          <span v-if="author.is_co_first"> · 共同第一作者</span>
          <span v-if="author.corresponding_order"> · 第{{ author.corresponding_order }}通讯作者</span>
          <ul>
            <li
              v-for="unit in paper.affiliations.filter(item => author.affiliation_ids.includes(item.id))"
              :key="unit.id"
            >
              {{ unit.institution }} · {{ unit.department }} · 邮编 {{ unit.postal_code }}
            </li>
          </ul>
        </li>
      </ol>
    </details>

    <details v-if="paper.attachments.length">
      <summary>补充材料（{{ paper.attachments.length }}）</summary>
      <ul>
        <li v-for="file in paper.attachments" :key="file.id">
          {{ file.original_name }} ·
          <a v-if="['pdf', 'png', 'jpg', 'jpeg'].includes(file.file_type)" :href="`/api/files/${file.id}/content`" target="_blank" rel="noopener">预览</a>
          <a :href="`/api/files/${file.id}/content?disposition=attachment`" target="_blank" rel="noopener">下载</a>
        </li>
      </ul>
    </details>

    <!-- 截止时间与可编辑说明 -->
    <div class="deadlines">
      <p>摘要截止：{{ formatDateTime(paper.abstract_due_at) }} · 正文截止：{{ formatDateTime(paper.paper_due_at) }}（北京时间）</p>
      <p>{{ paper.can_edit ? (paper.authors_locked ? '可修改原稿，作者名单、姓名和邮箱已锁定。' : '可修改原稿及作者名单。') : '当前原稿不可修改。' }}</p>
    </div>
  </article>
</template>

<style scoped>
.paper-detail { overflow-wrap: anywhere; line-height: 1.7; }
.authors { display: flex; flex-wrap: wrap; gap: 8px 22px; font-size: 19px; margin: 18px 0 6px; }
sup { font-size: 11px; margin-left: 3px; }
.affiliations { color: #73787b; font-size: 14px; }
.affiliations p { margin: 2px 0; }
.metadata { font-size: 13px; color: #73787b; margin: 12px 0; }
.progress-track { margin: 18px 0; }
.progress-track h3 { margin: 0 0 10px; font-size: 16px; }
.progress-track ol { display: flex; flex-wrap: wrap; padding: 0; list-style: none; gap: 8px 0; }
.progress-track li { position: relative; padding: 10px 18px 0 0; margin: 0; border-top: 2px solid #bdcbd0; }
.progress-track li::before { content: ''; position: absolute; top: -5px; left: 0; width: 8px; height: 8px; border-radius: 50%; background: #547681; }
.progress-track li[aria-current] { color: #8c1b13; border-color: #8c1b13; }
.progress-track li[aria-current]::before { background: #8c1b13; }
.progress-track strong, .progress-track time { display: block; font-size: 14px; }
.progress-track time { font-size: 12px; color: #636c72; }
.keywords { font-size: 14px; margin: 18px 0 10px; }
.keywords strong, .state { color: #8c1b13; }
.abstract-heading { display: flex; align-items: center; gap: 24px; }
.abstract-heading h3 { font-size: 16px; margin: 0; color: #8c1b13; }
.abstract-heading div { font-size: 13px; color: #9a9fa2; }
[aria-pressed=true] { font-weight: 700; text-decoration: underline; }
.content { white-space: pre-wrap; margin: 8px 0 18px; }
.file-links { font-size: 14px; }
details { border-top: 1px solid #e3e3e3; padding: 10px 0; font-size: 14px; }
summary { color: #3e6775; cursor: pointer; }
li { margin: 5px 0; }
.deadlines { border-top: 1px solid #e3e3e3; color: #73787b; font-size: 13px; margin-top: 6px; padding-top: 10px; }
.deadlines p { margin: 4px 0; }
</style>
