<template>
  <!--
    업로드 파일의 역할 전환 — 적재 대상 / 참고 자료 (lite/file-roles.js).
    파일 행 전체가 클릭(보기·업로드 창 열기)을 받는 곳에 놓이므로 클릭을 위로 올려 보내지 않는다.
  -->
  <span
    class="file-role-toggle"
    :class="{ compact, busy }"
    role="radiogroup"
    aria-label="파일 역할"
    @click.stop
  >
    <button
      v-for="opt in OPTIONS"
      :key="opt.value"
      type="button"
      role="radio"
      class="file-role-opt"
      :class="[opt.value, { on: current === opt.value }]"
      :aria-checked="current === opt.value"
      :disabled="disabled || busy"
      :title="opt.title"
      :data-role="opt.value"
      @click.stop="choose(opt.value)"
    >{{ compact ? opt.short : opt.label }}</button>
  </span>
</template>

<script setup>
import { computed } from 'vue'
import { fileRole } from './file-roles.js'

const props = defineProps({
  file: { type: Object, required: true },
  /** 좁은 자리(사이드바 파일 목록)에서는 두 글자로 줄인다. 뜻은 title 로 남긴다. */
  compact: { type: Boolean, default: false },
  disabled: { type: Boolean, default: false },
  busy: { type: Boolean, default: false },
})
const emit = defineEmits(['change'])

const OPTIONS = [
  {
    value: 'source',
    label: '적재 대상',
    short: '적재',
    title: '적재 대상 — 내용을 파싱해 인스턴스로 적재합니다',
  },
  {
    value: 'reference',
    label: '참고 자료',
    short: '참고',
    title: '참고 자료 — 표준·메타모델 문서로, 클래스와 관계의 이름·구조를 정할 때 참고하며 인스턴스로 적재하지 않습니다',
  },
  {
    value: 'standard',
    label: '기준 온톨로지',
    short: '기준',
    title: '기준 온톨로지 — 구축이 지켜야 하는 OWL(앵커 클래스·네임스페이스). 대상 스키마에 걸리고 발행 때 검사됩니다',
  },
]

const current = computed(() => fileRole(props.file))

function choose(value) {
  if (value !== current.value) emit('change', value)
}
</script>

<style scoped>
.file-role-toggle {
  display: inline-flex;
  flex-shrink: 0;
  border: 1px solid var(--border);
  border-radius: 6px;
  overflow: hidden;
  background: var(--bg);
  vertical-align: middle;
}
.file-role-toggle.busy {
  opacity: 0.6;
}
.file-role-opt {
  border: none;
  background: transparent;
  color: var(--text-muted);
  font: inherit;
  font-size: 0.7rem;
  line-height: 1.5;
  padding: 1px 8px;
  cursor: pointer;
  white-space: nowrap;
}
.compact .file-role-opt {
  font-size: 10px;
  padding: 0 5px;
}
.file-role-opt + .file-role-opt {
  border-left: 1px solid var(--border);
}
.file-role-opt:not(.on):not(:disabled):hover {
  color: var(--text);
  background: var(--bg-hover);
}
.file-role-opt.on.source {
  background: var(--accent-soft);
  color: var(--accent);
  font-weight: 600;
}
.file-role-opt.on.reference {
  background: color-mix(in srgb, var(--og-purple, var(--purple)) 14%, transparent);
  color: var(--og-purple, var(--purple));
  font-weight: 600;
}
.file-role-opt.on.standard {
  background: color-mix(in srgb, var(--warning, #d97706) 16%, transparent);
  color: var(--warning, #b45309);
  font-weight: 600;
}
.file-role-opt:disabled {
  cursor: default;
}
.file-role-opt:focus-visible {
  outline: 2px solid var(--accent-line, var(--accent));
  outline-offset: -2px;
}
</style>
