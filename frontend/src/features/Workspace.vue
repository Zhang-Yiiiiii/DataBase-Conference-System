<script setup>
import { ref } from 'vue'
import Inbox from './notifications/Inbox.vue'
import MyPapers from './papers/MyPapers.vue'
import MyRegistrations from './registrations/MyRegistrations.vue'
import PlatformConferences from './conferences/PlatformConferences.vue'
import ConferenceCreator from './conferences/ConferenceCreator.vue'
import ManagedConferenceList from './conferences/ManagedConferenceList.vue'
import MyGuestConferences from './program/MyGuestConferences.vue'
import MyReviewerConferences from './reviewers/MyReviewerConferences.vue'
import ReviewWorkspace from './reviews/ReviewWorkspace.vue'

defineProps({
  page: String,
  conferenceId: String,
  session: Object,
  profile: Object,
  disabled: Boolean,
})
const emit = defineEmits(['session-expired', 'busy', 'unread', 'permission-denied'])
const conferenceRefreshKey = ref(0)

// 各业务页面共用登录过期和请求状态两个事件。
const events = {
  'session-expired': () => emit('session-expired'),
  busy: value => emit('busy', value),
}
</script>

<template>
  <!-- 投稿、参会报名、审稿与消息工作区 -->
  <MyPapers
    v-if="profile && page === 'papers'"
    :conference-id="conferenceId"
    :profile="profile"
    :disabled="disabled"
    v-on="events"
  />
  <MyRegistrations
    v-if="profile && page === 'registrations'"
    :conference-id="conferenceId"
    :profile="profile"
    :disabled="disabled"
    v-on="events"
  />
  <p v-if="page === 'reviews'" class="workspace-links">
    <a href="#reviewer-profile">修改审稿容量与关键词</a> · <a href="#guest">嘉宾会议</a>
  </p>
  <ReviewWorkspace
    v-if="page === 'reviews'"
    :conference-id="conferenceId"
    :disabled="disabled"
    v-on="events"
  />
  <Inbox
    v-if="page === 'messages'"
    :disabled="disabled"
    v-on="events"
    @unread="emit('unread', $event)"
  />
  <MyGuestConferences
    v-if="['guest', 'profile'].includes(page)"
    :conference-id="page === 'guest' ? conferenceId : ''"
    :disabled="disabled"
    v-on="events"
  />
  <MyReviewerConferences
    v-if="page === 'reviewer-profile'"
    :disabled="disabled"
    v-on="events"
  />

  <!-- 平台管理与会议管理入口 -->
  <PlatformConferences
    v-if="session.is_platform_admin && page === 'platform'"
    :disabled="disabled"
    v-on="events"
    @permission-denied="emit('permission-denied')"
    :refresh-key="conferenceRefreshKey"
  />
  <ConferenceCreator
    v-if="session.is_platform_admin && page === 'platform'"
    :disabled="disabled"
    v-on="events"
    @permission-denied="emit('permission-denied')"
    @created="conferenceRefreshKey++"
  />
  <ManagedConferenceList
    v-if="page === 'manage'"
    :conference-id="conferenceId"
    :disabled="disabled"
    v-on="events"
  />
</template>
