<script setup>
const talk = defineModel({ type: Object, required: true })
defineProps({ topics: Array, guests: Array, uploadKey: Number, filename: String })
const emit = defineEmits(['upload', 'remove'])
</script>

<template>
  <label>
    所属专题
    <select v-model="talk.topic_id" required>
      <option value="" disabled>请选择</option>
      <option v-for="item in topics" :key="item.id" :value="item.id">
        {{ item.name }}{{ item.is_published ? '' : '（未发布）' }}
      </option>
    </select>
  </label>
  <label>
    报告嘉宾
    <select v-model="talk.speaker_id" required>
      <option value="" disabled>请选择</option>
      <option v-for="item in guests" :key="item.user_id" :value="item.user_id">
        {{ item.name || item.email }} · {{ item.institution }}
      </option>
    </select>
  </label>
  <label>
    报告名称
    <input v-model="talk.title" required maxlength="500">
  </label>
  <label>
    内容简介
    <textarea v-model="talk.description" maxlength="50000" />
  </label>
  <label>
    讲稿（PPT、PPTX、PDF，不超过10MB）
    <input :key="uploadKey" type="file" accept=".ppt,.pptx,.pdf" @change="emit('upload', $event)">
  </label>
  <p v-if="talk.slides_file_id">
    {{ filename || '已有讲稿' }}
    <button
      type="button"
      class="secondary"
      @click="emit('remove')"
    >
      移除讲稿
    </button>
  </p>
  <label class="check">
    <input v-model="talk.slides_public" type="checkbox" :disabled="!talk.slides_file_id">公开讲稿下载
  </label>
  <label class="check">
    <input v-model="talk.is_published" type="checkbox">发布报告
  </label>
</template>
