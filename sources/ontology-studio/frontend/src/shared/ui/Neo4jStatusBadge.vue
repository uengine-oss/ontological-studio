<template>
  <div
    class="neo4j-status"
    :class="connected ? 'connected' : 'disconnected'"
    :title="connected ? `${store} 연결됨` : `${store} 연결 안됨`"
  >
    <span class="status-dot"></span>
    <span>{{ store }}</span>
  </div>
</template>

<script setup>
/**
 * 어느 그래프 저장소에 붙어 있는지 이름으로 말한다.
 *
 * 배지가 항상 "Neo4j" 라고 적혀 있으면, ontological-db 로 빌드한 변형에서 화면이
 * 사실과 다른 말을 하게 된다. 저장소 선택은 빌드 시점 결정이므로(AppShell 의
 * `VITE_GRAPH_CONSOLE` 참고) 여기서도 같은 플래그를 읽는다.
 */
defineProps({
  connected: {
    type: Boolean,
    required: true,
  },
})

const store = import.meta.env.VITE_GRAPH_CONSOLE === 'ontological' ? 'Ontological' : 'Neo4j'
</script>
