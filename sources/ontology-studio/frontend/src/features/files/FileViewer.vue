<template>
  <!-- 파일 패널에서 누른 파일을 보여 준다. 마크다운은 렌더링, 그 밖의 텍스트는 그대로. -->
  <div v-if="file" class="fv-backdrop" @click.self="$emit('close')">
    <div class="fv-dialog" role="dialog" :aria-label="file.name">
      <header class="fv-head">
        <span class="fv-name" :title="file.name">{{ file.name }}</span>
        <a class="fv-btn" :href="downloadHref" download>다운로드</a>
        <button class="fv-btn fv-close" title="닫기" @click="$emit('close')">&times;</button>
      </header>
      <div v-if="loading" class="fv-state">불러오는 중…</div>
      <div v-else-if="error" class="fv-state fv-error">{{ error }}</div>
      <!-- eslint-disable-next-line vue/no-v-html -->
      <article v-else-if="isMarkdown" class="fv-md" v-html="html"></article>
      <pre v-else class="fv-pre">{{ text }}</pre>
    </div>
  </div>
</template>

<script setup>
import { computed, ref, watch } from 'vue'
import { marked } from 'marked'

const props = defineProps({
  /** { name, url, downloadUrl } — null 이면 닫힘 */
  file: { type: Object, default: null },
})
defineEmits(['close'])

const text = ref('')
const loading = ref(false)
const error = ref('')

const isMarkdown = computed(() => /\.(md|markdown)$/i.test(props.file?.name || ''))
const downloadHref = computed(() => props.file?.downloadUrl || props.file?.url || '#')

/** 렌더 전에 원문 HTML 을 지운다 — 올린 문서 안의 스크립트·이벤트 속성이 실행되지 않게 */
function sanitize(html) {
  const doc = new DOMParser().parseFromString(html, 'text/html')
  doc.querySelectorAll('script, iframe, object, embed, style, link, meta').forEach((n) => n.remove())
  doc.querySelectorAll('*').forEach((n) => {
    for (const a of [...n.attributes]) {
      if (/^on/i.test(a.name) || (/^(href|src)$/i.test(a.name) && /^\s*javascript:/i.test(a.value))) {
        n.removeAttribute(a.name)
      }
    }
  })
  return doc.body.innerHTML
}
const html = computed(() => sanitize(marked.parse(text.value || '')))

watch(
  () => props.file,
  async (f) => {
    text.value = ''
    error.value = ''
    if (!f) return
    loading.value = true
    try {
      const res = await fetch(f.url)
      const body = await res.text()
      if (!res.ok || body.startsWith('{"error"')) {
        error.value = `파일을 열 수 없습니다 (${res.status})`
      } else {
        text.value = body
      }
    } catch (e) {
      error.value = `파일을 열 수 없습니다: ${e?.message || e}`
    } finally {
      loading.value = false
    }
  },
  { immediate: true },
)
</script>

<style scoped>
.fv-backdrop { position: fixed; inset: 0; background: rgba(4, 8, 16, 0.6); display: grid; place-items: center; z-index: 2000; }
.fv-dialog { width: min(980px, 92vw); height: min(86vh, 900px); background: var(--bg-panel, #111827); color: var(--text-primary, #e5e7eb); border: 1px solid var(--border, #2b3445); border-radius: 12px; display: flex; flex-direction: column; overflow: hidden; }
.fv-head { display: flex; align-items: center; gap: 10px; padding: 12px 16px; border-bottom: 1px solid var(--border, #2b3445); }
.fv-name { flex: 1; font-weight: 700; overflow: hidden; text-overflow: ellipsis; white-space: nowrap; }
.fv-btn { background: transparent; color: inherit; border: 1px solid var(--border, #2b3445); border-radius: 6px; padding: 4px 10px; font-size: 13px; cursor: pointer; text-decoration: none; }
.fv-close { font-size: 18px; line-height: 1; padding: 2px 9px; }
.fv-state { padding: 24px; color: var(--text-secondary, #9ca3af); }
.fv-error { color: #f87171; }
.fv-md, .fv-pre { flex: 1; overflow: auto; padding: 20px 28px; margin: 0; }
.fv-pre { white-space: pre-wrap; word-break: break-all; font-family: Menlo, monospace; font-size: 13px; }
.fv-md :deep(table) { border-collapse: collapse; margin: 10px 0; font-size: 13px; }
.fv-md :deep(th), .fv-md :deep(td) { border: 1px solid var(--border, #2b3445); padding: 6px 8px; text-align: left; }
.fv-md :deep(code) { background: rgba(127, 127, 127, 0.15); padding: 1px 4px; border-radius: 4px; }
.fv-md :deep(pre) { background: rgba(127, 127, 127, 0.12); padding: 10px; border-radius: 6px; overflow: auto; }
.fv-md :deep(h1), .fv-md :deep(h2), .fv-md :deep(h3) { margin-top: 1.2em; }
.fv-md :deep(blockquote) { border-left: 3px solid var(--border, #2b3445); margin: 8px 0; padding-left: 12px; color: var(--text-secondary, #9ca3af); }
</style>
