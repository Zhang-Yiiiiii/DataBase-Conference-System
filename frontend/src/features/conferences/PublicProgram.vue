<script setup>
import { onMounted, ref } from 'vue'
import { listProgram } from '../../api/program.js'
const props = defineProps({ conferenceId: { type: String, required: true } })
const topics = ref([]), talks = ref([]), error = ref(''), loading = ref(false)
async function load() {
  loading.value = true; error.value = ''
  try { [topics.value, talks.value] = await Promise.all([listProgram(props.conferenceId, 'topics', false), listProgram(props.conferenceId, 'talks', false)]) }
  catch (failure) { error.value = failure.message }
  finally { loading.value = false }
}
onMounted(load)
</script>
<template>
  <section aria-label="专题与主题报告" :aria-busy="loading">
    <h4>专题与主题报告</h4>
    <p v-if="error" class="form-error" role="alert">{{ error }} <button class="secondary" @click="load">重试</button></p>
    <p v-else-if="loading">正在读取报告…</p>
    <p v-else-if="!topics.length">专题与报告尚未发布。</p>
    <article v-for="topic in topics" :key="topic.id">
      <h4>{{ topic.name }}</h4><p class="content">{{ topic.description }}</p>
      <section v-for="talk in talks.filter(item => item.topic_id === topic.id)" :key="talk.id" class="talk">
        <h5>{{ talk.title }}</h5><p class="content">{{ talk.description }}</p>
        <img v-if="talk.photo_file_id" :src="`/api/files/${talk.photo_file_id}/content`" :alt="talk.speaker_name || '报告嘉宾'">
        <p><strong>{{ talk.speaker_name || '报告嘉宾' }}</strong> · {{ talk.institution }} {{ talk.department }}</p>
        <p class="content">{{ talk.biography }}</p>
        <a v-if="talk.homepage" :href="talk.homepage" target="_blank" rel="noopener noreferrer">嘉宾个人主页</a>
        <p v-if="talk.slides_file_id"><a :href="`/api/files/${talk.slides_file_id}/content?disposition=attachment`">下载讲稿：{{ talk.slides_name }}</a>
          <a v-if="talk.slides_name?.toLowerCase().endsWith('.pdf')" :href="`/api/files/${talk.slides_file_id}/content`" target="_blank" rel="noopener noreferrer">预览PDF</a></p>
      </section>
    </article>
  </section>
</template>
<style scoped>
article { border-top:1px solid #dce3dc; margin-top:16px; padding-top:10px; }
.talk { padding:14px; margin:12px 0; background:#f5f8f5; border-radius:10px; overflow-wrap:anywhere; }
h5 { font-size:16px; margin:0 0 12px; } .content { white-space:pre-wrap; } img { width:80px; height:100px; object-fit:cover; border-radius:6px; } a { margin-right:16px; }
</style>
