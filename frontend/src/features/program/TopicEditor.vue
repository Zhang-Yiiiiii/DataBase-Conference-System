<script setup>
const topic = defineModel({ type: Object, required: true })
</script>

<template>
  <label>
    专题名称
    <input v-model="topic.name" required maxlength="200">
  </label>
  <label>
    专题简介
    <textarea v-model="topic.description" maxlength="50000" />
  </label>
  <label>
    计划报告数量
    <input v-model.number="topic.planned_talk_count" required type="number" min="0" max="2147483647">
  </label>
  <label class="check">
    <input v-model="topic.is_published" type="checkbox">发布专题
  </label>
</template>
