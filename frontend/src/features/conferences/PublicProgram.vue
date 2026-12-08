<script setup>
import { onMounted, ref } from 'vue'
import { listProgram } from '../../api/program.js'

// 组件属性与状态
const props = defineProps({ conferenceId: { type: String, required: true } })

const topics = ref([])
const talks = ref([])
const error = ref('')
const loading = ref(false)

// 并行加载公开的专题与主题报告列表
async function load() {
  loading.value = true
  error.value = ''
  try {
    ;[topics.value, talks.value] = await Promise.all([
      listProgram(props.conferenceId, 'topics', false),
      listProgram(props.conferenceId, 'talks', false),
    ])
  } catch (failure) {
    error.value = failure.message
  } finally {
    loading.value = false
  }
}

onMounted(load)
</script>

<template>
  <section aria-label="专题与主题报告" :aria-busy="loading">
    <h2>专题与报告</h2>

    <!-- 加载、错误与空状态 -->
    <p v-if="error" class="form-error" role="alert">
      {{ error }} <button class="secondary" @click="load">重试</button>
    </p>
    <p v-else-if="loading">正在读取报告…</p>
    <p v-else-if="!topics.length">专题与报告尚未发布。</p>

    <!-- 按专题分组展示主题报告 -->
    <article v-for="topic in topics" :key="topic.id" class="topic">
      <header>
        <h3><span>专题</span>{{ topic.name }}</h3>
        <p v-if="topic.description" class="content">{{ topic.description }}</p>
      </header>

      <section v-for="talk in talks.filter(item => item.topic_id === topic.id)" :key="talk.id" class="talk">
        <h4>{{ talk.title }}</h4>
        <p class="speaker">
          报告人 <strong>{{ talk.speaker_name || '待公布' }}</strong>
          <span v-if="talk.institution || talk.department">
            {{ [talk.institution, talk.department].filter(Boolean).join(' · ') }}
          </span>
        </p>
        <p v-if="talk.description" class="content">{{ talk.description }}</p>

        <!-- 报告人个人简介折叠区 -->
        <details v-if="talk.biography || talk.photo_file_id || talk.homepage">
          <summary>报告人简介</summary>
          <img
            v-if="talk.photo_file_id"
            :src="`/api/files/${talk.photo_file_id}/content`"
            :alt="talk.speaker_name || '报告嘉宾'"
          >
          <p v-if="talk.biography" class="content">{{ talk.biography }}</p>
          <a v-if="talk.homepage" :href="talk.homepage" target="_blank" rel="noopener noreferrer">
            嘉宾个人主页
          </a>
        </details>

        <!-- 公开讲稿下载与 PDF 预览 -->
        <p v-if="talk.slides_file_id">
          <a :href="`/api/files/${talk.slides_file_id}/content?disposition=attachment`">
            下载讲稿：{{ talk.slides_name }}
          </a>
          <a
            v-if="talk.slides_name?.toLowerCase().endsWith('.pdf')"
            :href="`/api/files/${talk.slides_file_id}/content`"
            target="_blank"
            rel="noopener noreferrer"
          >
            预览PDF
          </a>
        </p>
      </section>
    </article>
  </section>
</template>

<style scoped>
.topic { margin: 24px 0; overflow-wrap: anywhere; }
.topic header { padding: 4px 14px; border-left: 3px solid #8c1b13; }
h3, h4 { margin: 0; line-height: 1.5; }
h3 { font-size: 21px; }
h3 span { margin-right: 10px; font-size: 14px; color: #8c1b13; }
h4 { font-size: 17px; }
.talk { margin-left: 17px; padding: 16px 0; }
.talk + .talk { border-top: 1px solid #e3e3e3; }
.content { margin: 7px 0; white-space: pre-wrap; }
.speaker { display: flex; align-items: baseline; flex-wrap: wrap; gap: 4px 10px; margin: 4px 0 8px; font-size: 14px; color: #58656b; }
.speaker strong { color: #2e4049; }
summary { width: fit-content; color: #3e6775; cursor: pointer; font-size: 14px; }
img { display: block; width: 80px; height: 100px; margin-top: 8px; object-fit: cover; }
a { margin-right: 16px; }
</style>
