<script setup>
import { formatPaperDate, paperTypes } from './form.js'
defineProps({ paper: { type: Object, required: true } })
</script>

<template>
  <article class="paper-detail" aria-label="论文详情">
    <h3>{{ paper.title_zh }}</h3><p>{{ paper.title_en }}</p>
    <p>论文编号：{{ paper.paper_number }} · {{ paperTypes[paper.paper_type] }}</p>
    <p>{{ paper.conference_name }} · 登记时间 {{ formatPaperDate(paper.created_at) }}</p>
    <p v-if="paper.withdrawn_at">已撤稿 · 原因：{{ paper.withdrawal_reason }}</p>
    <p v-else-if="paper.exited_at">已退出会议</p>
    <p v-else>送审资格：{{ { pending: '待正文截止后判定', eligible: '符合送审条件，进入待分配范围', ineligible: '不符合送审条件，材料未完整保存或正文不可用' }[paper.eligibility] }}</p>
    <h4>中文摘要</h4><p class="content">{{ paper.abstract_zh }}</p>
    <h4>英文摘要</h4><p class="content">{{ paper.abstract_en }}</p>
    <h4>关键词</h4><ul><li v-for="keyword in paper.keywords" :key="keyword.keyword_en">{{ keyword.keyword_zh }} / {{ keyword.keyword_en }}</li></ul>
    <h4>作者与单位</h4>
    <ol><li v-for="author in paper.authors" :key="author.id">
      <strong>{{ author.name }}</strong> · {{ author.pinyin }} · {{ author.email }}
      <span v-if="author.is_co_first"> · 共同第一作者</span><span v-if="author.corresponding_order"> · 第{{ author.corresponding_order }}通讯作者</span>
      <ul><li v-for="unit in paper.affiliations.filter(item => author.affiliation_ids.includes(item.id))" :key="unit.id">{{ unit.institution }} · {{ unit.department }} · 邮编 {{ unit.postal_code }}</li></ul>
    </li></ol>
    <h4>论文文件</h4>
    <p v-if="paper.body_file">{{ paper.body_file.original_name }} · <a :href="`/api/files/${paper.body_file.id}/content`" target="_blank" rel="noopener">预览正文</a> · <a :href="`/api/files/${paper.body_file.id}/content?disposition=attachment`" target="_blank" rel="noopener">下载正文</a></p>
    <p v-else class="form-hint">尚未上传正文，请在正文截止前补交。</p>
    <ul><li v-for="file in paper.attachments" :key="file.id">{{ file.original_name }} · <a v-if="['pdf','png','jpg','jpeg'].includes(file.file_type)" :href="`/api/files/${file.id}/content`" target="_blank" rel="noopener">预览</a> <a :href="`/api/files/${file.id}/content?disposition=attachment`" target="_blank" rel="noopener">下载</a></li></ul>
    <p class="form-hint">摘要截止：{{ formatPaperDate(paper.abstract_due_at) }}；正文截止：{{ formatPaperDate(paper.paper_due_at) }}（北京时间）。</p>
    <p class="form-hint">{{ paper.can_edit ? (paper.authors_locked ? '可修改原稿，作者名单、姓名和邮箱已锁定。' : '可修改原稿及作者名单。') : '当前原稿不可修改。' }}</p>
  </article>
</template>

<style scoped>
.paper-detail { overflow-wrap: anywhere; line-height: 1.7; }
.content { white-space: pre-wrap; }
li { margin: 8px 0; }
</style>
