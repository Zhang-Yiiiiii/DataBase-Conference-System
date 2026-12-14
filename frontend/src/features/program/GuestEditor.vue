<script setup>
const guest = defineModel({ type: Object, required: true })
defineProps({ uploadKey: Number })
const emit = defineEmits(['photo'])

const guestFields = [
  ['name', '姓名', 100],
  ['institution', '单位', 200],
  ['department', '二级单位', 200],
  ['address', '通讯地址', 500],
  ['postal_code', '邮编', 20],
  ['homepage', '个人主页', 2048],
]
</script>

<template>
  <p class="form-hint">新账号将收到初始密码邮件。已有账号的资料请在添加后编辑。</p>
  <label>
    邮箱
    <input v-model="guest.email" type="email" required maxlength="254">
  </label>
  <label v-for="[key, label, maximum] in guestFields" :key="key">
    {{ label }}
    <input
      v-model="guest[key]"
      :required="key === 'name'"
      :type="key === 'homepage' ? 'url' : 'text'"
      :maxlength="maximum"
    >
  </label>
  <label>
    性别
    <select v-model="guest.gender">
      <option value="">未填写</option>
      <option value="male">男</option>
      <option value="female">女</option>
      <option value="other">其他</option>
    </select>
  </label>
  <label>
    个人简介
    <textarea v-model="guest.biography" maxlength="5000" />
  </label>
  <label>
    新账号照片（JPEG、PNG，最多2MB）
    <input
      :key="uploadKey"
      type="file"
      accept=".jpg,.jpeg,.png"
      @change="emit('photo', $event.target.files[0])"
    >
  </label>
  <div v-if="guest.photo_file_id">
    <img :src="`/api/files/${guest.photo_file_id}/content`" alt="待保存的嘉宾照片" width="80" height="80">
    <button type="button" class="secondary" @click="guest.photo_file_id = null">移除照片</button>
  </div>
</template>
