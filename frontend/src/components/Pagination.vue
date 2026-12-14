<script setup>
import { computed } from 'vue'

const props = defineProps({
  page: { type: Number, required: true },
  total: { type: Number, required: true },
  size: { type: Number, default: 10 },
  disabled: Boolean,
})
const emit = defineEmits(['change'])
const pages = computed(() => Math.max(1, Math.ceil(props.total / props.size)))
</script>

<template>
  <div v-if="total > size" class="actions">
    <button type="button" class="secondary" :disabled="disabled || page <= 1" @click="emit('change', page - 1)">上一页</button>
    <span>第 {{ page }} / {{ pages }} 页 · 共 {{ total }} 条</span>
    <button type="button" class="secondary" :disabled="disabled || page >= pages" @click="emit('change', page + 1)">下一页</button>
  </div>
</template>
