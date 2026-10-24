<template>
  <!--
    추출 품질 화면 (spec 013). 문서에서 뽑은 지식 요소는 바로 그래프에 가지 않는다.
    복합 신뢰도 S_c 로 자동 적재 · 검수 · DLQ 로 갈리고, 여기서 사람이 검수 큐를 판단하고
    DLQ 를 재처리한다. 승인·기각은 에이전트에게 주지 않은 권한이라 이 화면이 유일한 길이다.
  -->
  <div class="quality-root" data-testid="quality-expert-panel">
    <header class="quality-bar">
      <h2 class="quality-title">추출 품질 검수</h2>
      <select v-model="schemaId" class="quality-select" data-testid="quality-schema">
        <option value="" disabled>온톨로지 선택</option>
        <option v-for="s in schemas" :key="s.id" :value="s.id">{{ s.name }}</option>
      </select>
      <div class="quality-tabs" role="tablist">
        <button v-for="t in TABS" :key="t.key" class="quality-tab" role="tab"
                :class="{ active: tab === t.key }" :data-testid="`quality-tab-${t.key}`"
                @click="tab = t.key">
          {{ t.label }}<span v-if="badge(t.key)" class="quality-count">{{ badge(t.key) }}</span>
        </button>
      </div>
      <div class="spacer"></div>
      <button class="ds-btn" :disabled="!schemaId || busy" @click="reload">새로고침</button>
    </header>

    <p v-if="message" class="ds-message" :class="{ error: isError }" data-testid="quality-message">
      {{ message }}
    </p>

    <div v-if="!schemaId" class="quality-empty">왼쪽 위에서 온톨로지를 고르세요.</div>

    <!-- ── 추출 실행 ─────────────────────────────────────────── -->
    <section v-else-if="tab === 'extract'" class="quality-section">
      <p class="brief-step-note">
        문서를 청크로 나눠 스키마가 허용하는 엔터티·관계·속성만 추출합니다. 같은 청크를
        {{ policy.samples }}번 추출해 일관성을 보고, 원문 근거·스키마 정합성·기존 그래프 지지도와
        합쳐 S_c 를 계산합니다. S_c ≥ {{ policy.auto_threshold }} 는 자동 적재,
        {{ policy.review_threshold }} 이상은 검수 큐, 그 미만과 스키마 위반은 DLQ 로 갑니다.
      </p>
      <div class="quality-form">
        <label>업로드 파일
          <select v-model="extractFile" class="quality-select" data-testid="quality-file">
            <option value="">(직접 입력)</option>
            <option v-for="f in uploads" :key="f.name" :value="f.name">{{ f.name }}</option>
          </select>
        </label>
        <label v-if="!extractFile">문서 이름
          <input v-model="extractDoc" class="quality-input" placeholder="예: 계약서-2026.txt" />
        </label>
      </div>
      <textarea v-if="!extractFile" v-model="extractText" class="quality-textarea" rows="10"
                data-testid="quality-text" placeholder="추출할 문서 텍스트를 붙여 넣으세요"></textarea>
      <div class="quality-actions">
        <button class="ds-btn primary" data-testid="quality-run"
                :disabled="busy || (!extractFile && !extractText.trim())" @click="runExtract">
          {{ busy ? '추출 중…' : '추출 실행' }}
        </button>
      </div>
      <div v-if="lastRun" class="quality-run-stats" data-testid="quality-run-stats">
        청크 {{ lastRun.chunks }} · 후보 {{ lastRun.total }} ·
        <b class="ok">자동 적재 {{ lastRun.auto_ingested }}</b> ·
        <b class="warn">검수 {{ lastRun.pending }}</b> ·
        <b class="bad">DLQ {{ lastRun.dlq }}</b>
        <span v-if="lastRun.preserved"> · 기존 판정 보존 {{ lastRun.preserved }}</span>
      </div>
      <h4 class="quality-subtitle">최근 실행</h4>
      <table v-if="summary.runs?.length" class="ds-table">
        <thead><tr><th>시각</th><th>종류</th><th>원천</th><th>자동</th><th>검수</th><th>DLQ</th></tr></thead>
        <tbody>
          <tr v-for="r in summary.runs" :key="r.run_id">
            <td>{{ fmtTime(r.started_at) }}</td><td>{{ r.source_kind }}</td>
            <td class="ds-col-name">{{ r.source_ref }}</td>
            <td>{{ r.stats.auto_ingested ?? '-' }}</td><td>{{ r.stats.pending ?? '-' }}</td>
            <td>{{ r.stats.dlq ?? '-' }}</td>
          </tr>
        </tbody>
      </table>
    </section>

    <!-- ── 검수 큐 / 자동 적재 / 판정 이력 ─────────────────────── -->
    <section v-else-if="tab === 'review' || tab === 'done'" class="quality-review">
      <aside class="quality-list">
        <div class="quality-list-head">
          <select v-model="kindFilter" class="quality-select">
            <option value="">전체 종류</option>
            <option v-for="k in KINDS" :key="k.key" :value="k.key">{{ k.label }}</option>
          </select>
          <button v-if="tab === 'review'" class="ds-btn" :disabled="busy || !checked.length"
                  data-testid="quality-bulk-approve" @click="bulk('approve')">
            선택 승인 ({{ checked.length }})
          </button>
          <button v-if="tab === 'review'" class="ds-btn" :disabled="busy || !checked.length"
                  @click="bulk('reject')">선택 기각</button>
        </div>
        <div v-if="!candidates.length" class="quality-empty small">
          {{ tab === 'review' ? '검수 대기 중인 후보가 없습니다.' : '처리된 후보가 없습니다.' }}
        </div>
        <ul class="quality-items">
          <li v-for="c in candidates" :key="c.id" class="quality-item"
              :class="{ active: selected?.id === c.id }" :data-testid="`quality-item-${c.id}`"
              @click="select(c)">
            <input v-if="tab === 'review'" type="checkbox" :value="c.id" v-model="checked" @click.stop />
            <span class="kind-chip" :class="c.kind">{{ kindLabel(c.kind) }}</span>
            <span class="quality-item-text">{{ tripleText(c) }}</span>
            <span class="score-chip" :class="band(c.s_c)">{{ fmt(c.s_c) }}</span>
            <span v-if="tab === 'done'" class="status-chip">{{ statusLabel(c.status) }}</span>
          </li>
        </ul>
      </aside>

      <article v-if="selected" class="quality-detail" data-testid="quality-detail">
        <h3 class="quality-detail-title">
          <span class="kind-chip" :class="selected.kind">{{ kindLabel(selected.kind) }}</span>
          {{ tripleText(selected) }}
        </h3>
        <div v-if="selected.reasons?.length" class="quality-reasons">
          <span v-for="r in selected.reasons" :key="r" class="reason-chip" :title="codeDesc(r)">
            {{ r }} · {{ codeDesc(r) }}
          </span>
        </div>
        <ul v-if="selected.scores?.notes?.length" class="quality-notes">
          <li v-for="n in selected.scores.notes" :key="n">{{ n }}</li>
        </ul>

        <h4 class="quality-subtitle">점수 분해 — S_c = G × m × ({{ selected.scores?.policy?.combine || 'linear' }})</h4>
        <div class="score-bars">
          <div v-for="b in scoreBars(selected)" :key="b.key" class="score-row">
            <span class="score-label">{{ b.label }}</span>
            <span class="score-track"><span class="score-fill" :class="b.cls"
                  :style="{ width: `${Math.round((b.value ?? 0) * 100)}%` }"></span></span>
            <span class="score-value">{{ b.value == null ? '—' : fmt(b.value) }}</span>
            <span class="score-hint">{{ b.hint }}</span>
          </div>
        </div>

        <h4 class="quality-subtitle">원문 근거 ({{ selected.evidence?.length || 0 }})</h4>
        <div v-for="(ev, i) in (selected.evidence || []).slice(0, 3)" :key="i" class="evidence-box"
             data-testid="quality-evidence">
          <div class="evidence-ref">{{ ev.doc }} {{ ev.chunk_id ? `· ${ev.chunk_id}` : '' }}</div>
          <p class="evidence-text">
            <template v-for="(part, j) in highlight(ev)" :key="j">
              <mark v-if="part.hit">{{ part.text }}</mark><span v-else>{{ part.text }}</span>
            </template>
          </p>
          <div v-if="ev.quote && ev.start == null" class="evidence-unmatched">
            모델이 낸 인용이 원문에서 그대로 발견되지 않았습니다: “{{ ev.quote }}”
          </div>
        </div>

        <h4 v-if="selected.kind !== 'tbox'" class="quality-subtitle">
          연결 대상의 인접 서브그래프
          <span class="muted">({{ neighborhood.nodes.length }}개 노드)</span>
        </h4>
        <div v-if="selected.kind !== 'tbox'" ref="graphEl" class="quality-graph"
             data-testid="quality-graph"></div>
        <p v-if="neighborhood.error" class="muted">{{ neighborhood.error }}</p>

        <template v-if="tab === 'review'">
          <h4 class="quality-subtitle">수정</h4>
          <div v-if="selected.kind === 'relation'" class="quality-form">
            <label>주어 <input v-model="edit.subjectName" class="quality-input" /></label>
            <label>술어
              <select v-model="edit.predicate" class="quality-select">
                <option v-for="p in predicates" :key="p" :value="p">{{ p }}</option>
              </select>
            </label>
            <label>목적어 <input v-model="edit.objectName" class="quality-input" /></label>
          </div>
          <div v-else-if="selected.kind === 'property'" class="quality-form">
            <label>값 <input v-model="edit.value" class="quality-input" /></label>
          </div>
          <div v-else-if="selected.kind === 'entity'" class="quality-form">
            <label>이름 <input v-model="edit.subjectName" class="quality-input" /></label>
            <label>클래스
              <select v-model="edit.subjectClass" class="quality-select">
                <option v-for="c in classNames" :key="c" :value="c">{{ c }}</option>
              </select>
            </label>
          </div>
          <div v-else class="quality-form">
            <label>이름 <input v-model="edit.tboxName" class="quality-input" /></label>
            <label>설명 <input v-model="edit.tboxDescription" class="quality-input" /></label>
          </div>
          <div class="quality-actions">
            <button class="ds-btn primary" data-testid="quality-approve" :disabled="busy"
                    @click="decide('approve')">승인</button>
            <button class="ds-btn" data-testid="quality-edit" :disabled="busy || !edited"
                    @click="decide('edit')">수정 후 승인</button>
            <button class="ds-btn" data-testid="quality-reject" :disabled="busy"
                    @click="decide('reject')">기각</button>
          </div>
          <p class="muted">승인·수정은 스키마 게이트를 다시 거친 뒤 그래프에 쓰이고, 판정은
            다음 추출의 검수 예시로 쓰입니다. 기각한 사실은 재추출해도 되살아나지 않습니다.</p>
        </template>
      </article>
      <div v-else class="quality-empty">왼쪽에서 후보를 고르세요.</div>
    </section>

    <!-- ── DLQ ───────────────────────────────────────────────── -->
    <section v-else-if="tab === 'dlq'" class="quality-section">
      <p class="brief-step-note">
        검증을 통과하지 못한 항목입니다. 원인(스키마·매핑·원천 데이터)을 고친 뒤 재처리하면
        <b>현재</b> 스키마와 정책으로 다시 판단해 증분 적재합니다. 같은 사실은 MERGE 되므로
        여러 번 재처리해도 중복되지 않습니다.
      </p>
      <div class="dlq-codes">
        <button class="reason-chip" :class="{ active: !dlqCode }" @click="dlqCode = ''">
          전체 {{ summary.dlq_open_total || 0 }}
        </button>
        <button v-for="(n, code) in summary.dlq_open || {}" :key="code" class="reason-chip"
                :class="{ active: dlqCode === code }" :title="codeDesc(code)"
                @click="dlqCode = code">{{ code }} {{ n }}</button>
      </div>
      <div class="quality-actions">
        <button class="ds-btn primary" data-testid="quality-redrive"
                :disabled="busy || !dlqItems.length" @click="redrive()">
          {{ dlqChecked.length ? `선택 재처리 (${dlqChecked.length})` : `표시된 항목 재처리 (${dlqItems.length})` }}
        </button>
      </div>
      <table v-if="dlqItems.length" class="ds-table" data-testid="quality-dlq-table">
        <thead><tr><th></th><th>원인</th><th>단계</th><th>내용</th><th>시도</th><th>상세</th><th></th></tr></thead>
        <tbody>
          <tr v-for="d in dlqItems" :key="d.id">
            <td><input type="checkbox" :value="d.id" v-model="dlqChecked" /></td>
            <td><span class="reason-chip" :title="d.reason_description">{{ d.reason_code }}</span></td>
            <td>{{ d.stage }}</td>
            <td class="ds-col-name">{{ payloadText(d.payload) }}</td>
            <td>{{ d.attempts }}<span v-if="d.attempts >= 3" class="evidence-unmatched"> (한도)</span></td>
            <td class="muted">{{ d.detail || d.reason_description }}</td>
            <td><button class="ds-btn" :disabled="busy" @click="discard(d)">폐기</button></td>
          </tr>
        </tbody>
      </table>
      <div v-else class="quality-empty small">열린 DLQ 항목이 없습니다.</div>
    </section>

    <!-- ── 검증 (2단계: 원천 · 형상 · 린팅) ─────────────────────── -->
    <section v-else-if="tab === 'validate'" class="quality-section" data-testid="quality-validate">
      <h4 class="quality-subtitle">① 원천 정형 데이터 검증 → 적재</h4>
      <p class="brief-step-note">
        그래프로 승격하기 전에 원천 테이블부터 봅니다. 결측 비율·값 범위·고유성·허용 목록·외래 키를
        검사하고, <b>row</b> 규칙은 실패한 행만 격리, <b>block</b> 규칙은 테이블 전체 적재를 멈춥니다.
        통과한 행은 같은 신뢰도 게이트를 거쳐 <code>원천시스템:원천키</code> 로 적재됩니다.
      </p>
      <div class="quality-form">
        <label>정형 파일 (CSV)
          <select v-model="srcFile" class="quality-select" data-testid="quality-src-file">
            <option value="" disabled>파일 선택</option>
            <option v-for="f in csvUploads" :key="f.name" :value="f.name">{{ f.name }}</option>
          </select>
        </label>
        <label>업로드
          <input type="file" accept=".csv" class="quality-input" data-testid="quality-src-upload"
                 @change="uploadSource" />
        </label>
      </div>
      <div v-if="srcPreview" class="muted">컬럼 {{ srcPreview.columns.join(', ') }} · {{ srcPreview.row_count }}행</div>
      <textarea v-model="srcMapping" class="quality-textarea mono" rows="12"
                data-testid="quality-src-mapping" spellcheck="false"></textarea>
      <div class="quality-actions">
        <button class="ds-btn" :disabled="busy || !srcFile" @click="runSource(true)">검증만</button>
        <button class="ds-btn primary" data-testid="quality-src-ingest" :disabled="busy || !srcFile"
                @click="runSource(false)">검증 후 적재</button>
      </div>
      <div v-if="srcResult" data-testid="quality-src-result">
        <div v-if="srcResult.blocked" class="banner bad">차단 규칙 위반 — 테이블 전체 적재를 멈췄습니다 (SRC_TABLE_BLOCKED)</div>
        <table class="ds-table">
          <thead><tr><th>컬럼</th><th>규칙</th><th>방식</th><th>관측</th><th>기준</th><th>결과</th></tr></thead>
          <tbody>
            <tr v-for="(r, i) in srcResult.report.rules" :key="i">
              <td class="ds-col-name">{{ r.column }}</td><td>{{ r.type }}</td><td>{{ r.severity }}</td>
              <td>{{ r.observed }}</td><td class="muted">{{ Array.isArray(r.threshold) ? r.threshold.join(', ') : r.threshold }}</td>
              <td><span :class="r.passed ? 'ok' : 'bad'">{{ r.passed ? '통과' : `실패 ${r.failing_count}행 · ${r.code}` }}</span></td>
            </tr>
          </tbody>
        </table>
        <div v-if="srcResult.stats" class="quality-run-stats">
          {{ srcResult.report.rows }}행 중 <b class="ok">적재 {{ srcResult.stats.rows_loaded }}</b> ·
          <b class="bad">격리 {{ srcResult.stats.rows_quarantined }}</b> ·
          후보 {{ srcResult.stats.total }} (자동 {{ srcResult.stats.auto_ingested }} · 검수 {{ srcResult.stats.pending }} · DLQ {{ srcResult.stats.dlq }})
        </div>
      </div>

      <h4 class="quality-subtitle">② 그래프 형상 검증 (SHACL 부분집합)</h4>
      <p class="brief-step-note">스키마의 필수 속성·타입에서 Shape 를 자동 생성하고, 사용자 규칙(최대·최소 연결, 배타 클래스)을 더해 읽기 전용 Cypher 로 검사합니다.</p>
      <div class="quality-actions">
        <button class="ds-btn primary" data-testid="quality-shapes-run" :disabled="busy" @click="runShapes">형상 검증 실행</button>
        <button class="ds-btn" :disabled="busy" @click="runLint">고립 노드 린팅</button>
      </div>
      <table v-if="shapeList.length" class="ds-table" data-testid="quality-shapes">
        <thead><tr><th>Shape</th><th>출처</th><th>위반</th><th>예시</th></tr></thead>
        <tbody>
          <tr v-for="sh in shapeList" :key="sh.id">
            <td class="ds-col-name">{{ sh.description }}</td><td>{{ sh.origin === 'schema' ? '스키마' : '규칙' }}</td>
            <td><span v-if="shapeViolations[sh.id] != null" :class="shapeViolations[sh.id] ? 'bad' : 'ok'">{{ shapeViolations[sh.id] }}</span><span v-else class="muted">—</span></td>
            <td class="muted">{{ (shapeSamples[sh.id] || []).map((x) => x.name || x.key).join(', ') }}</td>
          </tr>
        </tbody>
      </table>
      <div v-if="lintResult" class="quality-run-stats" data-testid="quality-lint-result">
        고립 노드 <b :class="lintResult.orphans ? 'bad' : 'ok'">{{ lintResult.orphans }}</b>건
        <span v-if="lintResult.samples?.length" class="muted"> — {{ lintResult.samples.map((x) => `${x.class} '${x.name}'`).join(', ') }}</span>
        <span v-if="lintResult.resolved"> · 해소 {{ lintResult.resolved }}</span>
      </div>
    </section>

    <!-- ── 식별자 (3단계: SAME_AS · 충돌 · 결측 보정) ─────────────── -->
    <section v-else-if="tab === 'identity'" class="quality-section" data-testid="quality-identity">
      <p class="brief-step-note">
        여러 원천의 같은 개체를 하나로 덮어쓰지 않습니다. 각 노드는 자기 원천 키와 값을 그대로
        갖고, 같은 개체라는 판단만 <code>SAME_AS</code> 로 잇습니다. 값이 다르면 충돌로 격리하고,
        사람이 고른 대표 값만 기록합니다(원천 값은 그대로).
      </p>
      <div class="quality-actions">
        <button class="ds-btn primary" data-testid="quality-identity-run" :disabled="busy" @click="runIdentity">식별자 해소 실행</button>
        <button class="ds-btn" data-testid="quality-impute-run" :disabled="busy" @click="runImpute">결측 보정 제안 만들기</button>
      </div>
      <div v-if="identityReport" class="quality-run-stats" data-testid="quality-identity-report">
        자동 연결 <b class="ok">{{ identityReport.auto_linked }}</b> · 검수 제안 <b class="warn">{{ identityReport.proposals }}</b> ·
        값 충돌 <b class="bad">{{ identityReport.conflicts }}</b>
      </div>
      <div v-if="imputeReport" class="quality-run-stats" data-testid="quality-impute-report">
        보정 제안 — 기본값 {{ imputeReport.class_default }} · 이웃 패턴 {{ imputeReport.neighbor_pattern }} ·
        KGE 링크 {{ imputeReport.kge_links }} → <b class="warn">검수 큐 {{ imputeReport.pending }}</b>
      </div>
      <div v-for="cl in clusters" :key="cl.cluster_key" class="cluster-card" data-testid="quality-cluster">
        <div class="cluster-head">
          <span class="kind-chip">동일 개체</span>
          <span v-for="m in cl.members" :key="m.key" class="member-chip">
            <b>{{ m.source_system }}</b> {{ m.name }} <span class="muted">{{ m.key }}</span>
          </span>
        </div>
        <table class="ds-table">
          <thead><tr><th>속성</th><th>원천별 값</th><th>대표 값</th></tr></thead>
          <tbody>
            <tr v-for="(info, prop) in cl.properties" :key="prop" :class="{ conflict: info.conflict && !info.preferred }">
              <td class="ds-col-name">{{ prop }}</td>
              <td>
                <span v-for="(v, i) in info.values" :key="i" class="value-chip">
                  {{ v.source }}: <b>{{ v.value }}</b>
                  <button v-if="info.conflict && !info.preferred && conflictItem(cl.cluster_key, prop)"
                          class="ds-btn mini" :data-testid="`quality-pick-${prop}-${i}`" :disabled="busy"
                          @click="pickValue(cl.cluster_key, prop, v)">대표로</button>
                </span>
              </td>
              <td>
                <span v-if="info.preferred" class="ok">{{ info.preferred.value }} <span class="muted">({{ info.preferred.source }} 선택)</span></span>
                <span v-else-if="info.conflict" class="bad">충돌 — 선택 필요</span>
                <span v-else>{{ info.canonical }}</span>
              </td>
            </tr>
          </tbody>
        </table>
      </div>
      <div v-if="!clusters.length" class="quality-empty small">아직 이어진 동일 개체가 없습니다.</div>
    </section>

    <!-- ── KGE (4단계) ───────────────────────────────────────── -->
    <section v-else-if="tab === 'kge'" class="quality-section" data-testid="quality-kge">
      <p class="brief-step-note">
        그래프의 관계로 TransE 임베딩(h + r ≈ t)을 학습합니다. 학습된 모델은 두 곳에 쓰입니다 —
        후보 관계의 그래프 지지도 S_graph 를 보강하고(정책의 KGE 비중), 관계가 비어 있는 노드에
        링크 예측 후보를 냅니다. 예측은 원문 근거가 없으므로 항상 검수 큐로 갑니다.
      </p>
      <div class="quality-actions">
        <button class="ds-btn primary" data-testid="quality-kge-train" :disabled="busy" @click="trainKge">학습</button>
        <button class="ds-btn" data-testid="quality-kge-predict" :disabled="busy || !kgeStatus.trained" @click="runPredict">링크 예측 후보 만들기</button>
        <a class="ds-btn" :href="`${apiBase}/api/quality/export/feedback.jsonl?schema_id=${schemaId}`" target="_blank">검수 판정 내보내기 (JSONL)</a>
        <a class="ds-btn" :href="`${apiBase}/api/quality/export/kge-triples.tsv?schema_id=${schemaId}`" target="_blank">학습 삼중주 (TSV)</a>
      </div>
      <div v-if="kgeStatus.trained" class="kge-grid" data-testid="quality-kge-status">
        <div class="kge-stat"><span>삼중주</span><b>{{ kgeStatus.triples }}</b></div>
        <div class="kge-stat"><span>엔터티 · 관계</span><b>{{ kgeStatus.entities }} · {{ kgeStatus.relations }}</b></div>
        <div class="kge-stat"><span>손실</span><b>{{ kgeStatus.first_loss }} → {{ kgeStatus.final_loss }}</b></div>
        <div class="kge-stat"><span>MRR · Hits@3</span><b>{{ kgeStatus.mrr }} · {{ kgeStatus.hits_at_3 }}</b></div>
        <div class="kge-stat"><span>거리 (양성 · 음성)</span><b>{{ kgeStatus.mu_pos }} · {{ kgeStatus.mu_neg }}</b></div>
        <div class="kge-stat"><span>학습 시각</span><b>{{ fmtTime(kgeStatus.trained_at) }}</b></div>
      </div>
      <div v-else class="quality-empty small">아직 학습된 모델이 없습니다.</div>
      <template v-if="kgeStatus.trained">
        <h4 class="quality-subtitle">관계 점수 확인 — h + r ≈ t ?</h4>
        <div class="quality-form">
          <label>주어
            <select v-model="kgeQuery.h" class="quality-select" data-testid="quality-kge-h">
              <option v-for="k in kgeStatus.entity_keys" :key="k" :value="k">{{ k }}</option>
            </select>
          </label>
          <label>관계
            <select v-model="kgeQuery.r" class="quality-select" data-testid="quality-kge-r">
              <option v-for="k in kgeStatus.relation_names" :key="k" :value="k">{{ k }}</option>
            </select>
          </label>
          <label>목적어
            <select v-model="kgeQuery.t" class="quality-select" data-testid="quality-kge-t">
              <option v-for="k in kgeStatus.entity_keys" :key="k" :value="k">{{ k }}</option>
            </select>
          </label>
          <button class="ds-btn" data-testid="quality-kge-score" :disabled="busy || !kgeQuery.h || !kgeQuery.r || !kgeQuery.t"
                  style="align-self: flex-end" @click="scoreKge">점수</button>
        </div>
        <div v-for="(sc, i) in kgeScores" :key="i" class="kge-score-row" data-testid="quality-kge-score-row">
          <span class="ds-col-name">({{ sc.h }}, {{ sc.r }}, {{ sc.t }})</span>
          <span class="score-track"><span class="score-fill" :class="band(sc.probability)" :style="{ width: `${Math.round(sc.probability * 100)}%` }"></span></span>
          <b>{{ fmt(sc.probability) }}</b>
          <span class="muted">상위 후보: {{ sc.top_tails.map((x) => `${x.t} ${fmt(x.probability)}`).join(' · ') }}</span>
        </div>
      </template>
      <div v-if="kgePredict" class="quality-run-stats">
        링크 예측 <b class="warn">{{ kgePredict.kge_links }}</b>건을 검수 큐로 보냈습니다
        <span class="muted">(확률 0.7 이상만 — 그래프가 작으면 함부로 제안하지 않습니다)</span>
      </div>
    </section>

    <!-- ── 정책 ──────────────────────────────────────────────── -->
    <section v-else-if="tab === 'policy'" class="quality-section">
      <p class="brief-step-note">
        S_c = G_onto × m_vocab × (w₁·S_llm + w₂·S_ground + w₃·S_graph). 미션 크리티컬 도메인은
        가중 조화평균으로 바꾸면 한 지표라도 낮을 때 점수가 강하게 억제됩니다.
      </p>
      <div class="quality-form policy-grid">
        <label>w₁ LLM 일관성 <input v-model.number="policyDraft.w_llm" type="number" step="0.05" min="0" max="1" class="quality-input" /></label>
        <label>w₂ 원문 근거 <input v-model.number="policyDraft.w_ground" type="number" step="0.05" min="0" max="1" class="quality-input" /></label>
        <label>w₃ 그래프 지지 <input v-model.number="policyDraft.w_graph" type="number" step="0.05" min="0" max="1" class="quality-input" /></label>
        <label>결합 방식
          <select v-model="policyDraft.combine" class="quality-select">
            <option value="linear">가중 선형</option>
            <option value="harmonic">가중 조화평균</option>
          </select>
        </label>
        <label>자동 적재 하한 <input v-model.number="policyDraft.auto_threshold" type="number" step="0.01" class="quality-input" /></label>
        <label>검수 하한 <input v-model.number="policyDraft.review_threshold" type="number" step="0.01" class="quality-input" /></label>
        <label>샘플 수 M <input v-model.number="policyDraft.samples" type="number" min="1" max="10" class="quality-input" /></label>
        <label>거리 감쇠 λ <input v-model.number="policyDraft.decay_lambda" type="number" step="0.005" class="quality-input" /></label>
        <label>logprob 비중 α <input v-model.number="policyDraft.alpha" type="number" step="0.05" class="quality-input" /></label>
        <label>그래프 prior <input v-model.number="policyDraft.graph_prior" type="number" step="0.05" class="quality-input" /></label>
      </div>
      <p class="muted">가중치 합: {{ fmt((policyDraft.w_llm || 0) + (policyDraft.w_ground || 0) + (policyDraft.w_graph || 0)) }}</p>
      <div class="quality-actions">
        <button class="ds-btn primary" :disabled="busy" @click="savePolicy">저장</button>
      </div>
    </section>
  </div>
</template>

<script setup>
import cytoscape from 'cytoscape'
import { computed, nextTick, onBeforeUnmount, onMounted, reactive, ref, watch } from 'vue'

const props = defineProps({
  apiBase: { type: String, default: '' },
  schemas: { type: Array, default: () => [] },
  initialSchemaId: { type: String, default: '' },
  sessionId: { type: String, default: '' },
})

const TABS = [
  { key: 'review', label: '검수 큐' },
  { key: 'dlq', label: 'DLQ' },
  { key: 'validate', label: '검증' },
  { key: 'identity', label: '식별자' },
  { key: 'kge', label: 'KGE' },
  { key: 'done', label: '판정 이력' },
  { key: 'extract', label: '추출 실행' },
  { key: 'policy', label: '정책' },
]
const KINDS = [
  { key: 'relation', label: '관계' },
  { key: 'entity', label: '엔터티' },
  { key: 'property', label: '속성' },
  { key: 'tbox', label: '스키마 제안' },
  { key: 'identity', label: '동일 개체' },
]
const STATUS = {
  auto_ingested: '자동 적재', approved: '승인', edited: '수정 승인', rejected: '기각', dlq: 'DLQ',
  pending: '검수 대기',
}

const schemaId = ref(props.initialSchemaId || '')
const tab = ref('review')
const busy = ref(false)
const message = ref('')
const isError = ref(false)
const summary = ref({})
const policy = ref({})
const policyDraft = reactive({})
const codes = ref({})
const candidates = ref([])
const selected = ref(null)
const checked = ref([])
const kindFilter = ref('')
const neighborhood = ref({ nodes: [], edges: [] })
const graphEl = ref(null)
let cy = null
const dlqItems = ref([])
const dlqChecked = ref([])
const dlqCode = ref('')
const uploads = ref([])
const extractFile = ref('')
const extractText = ref('')
const extractDoc = ref('')
const lastRun = ref(null)
const schemaDetail = ref(null)
const edit = reactive({})

const predicates = computed(() =>
  [...new Set((schemaDetail.value?.relationships || []).map((r) => r.name))])
const classNames = computed(() => (schemaDetail.value?.classes || []).map((c) => c.class_name))
const edited = computed(() => {
  const s = selected.value
  if (!s) return false
  if (s.kind === 'relation') {
    return edit.subjectName !== s.subject?.name || edit.objectName !== s.object?.name ||
      edit.predicate !== s.predicate
  }
  if (s.kind === 'property') return String(edit.value) !== String(s.value)
  if (s.kind === 'entity') return edit.subjectName !== s.subject?.name || edit.subjectClass !== s.subject?.class
  return edit.tboxName !== s.object?.name || edit.tboxDescription !== (s.object?.description || '')
})

function say(text, error = false) {
  message.value = text
  isError.value = error
}

async function api(path, options = {}) {
  const res = await fetch(`${props.apiBase}${path}`, {
    headers: { 'Content-Type': 'application/json' },
    ...options,
  })
  const data = await res.json().catch(() => ({}))
  if (!res.ok) throw new Error(data.detail || `HTTP ${res.status}`)
  return data
}

const fmt = (v) => (v == null || Number.isNaN(v) ? '—' : Number(v).toFixed(2))
const fmtTime = (t) => (t ? new Date(t * 1000).toLocaleString() : '')
const kindLabel = (k) => KINDS.find((x) => x.key === k)?.label || k
const statusLabel = (s) => STATUS[s] || s
const codeDesc = (c) => codes.value[c] || c

function band(score) {
  if (score >= (policy.value.auto_threshold ?? 0.85)) return 'high'
  if (score >= (policy.value.review_threshold ?? 0.6)) return 'mid'
  return 'low'
}

function tripleText(c) {
  const s = c.subject || {}
  if (c.kind === 'relation') return `${s.name} —${c.predicate}→ ${c.object?.name}`
  if (c.kind === 'property') return `${s.name}.${c.predicate} = ${c.value}`
  if (c.kind === 'entity') return `${s.name} : ${s.class}`
  if (c.kind === 'identity') return `${s.name} ≡ ${c.object?.name} (${s.class})`
  const t = c.object || {}
  return t.kind === 'relationship'
    ? `관계 ${t.name} (${t.from_class} → ${t.to_class})`
    : `클래스 ${t.name}`
}

function payloadText(p) {
  if (!p) return ''
  if (p.kind) return tripleText({ ...p, object: p.object || p.tbox })
  if (p.source === 'tabular' && p.row) return `${p.filename} ${p.row_index + 2}행 · ${Object.values(p.row).slice(0, 3).join(' / ')}`
  if (p.source === 'tabular') return `${p.filename} — 테이블 전체`
  if (p.source === 'shape') return `${p.node?.name || p.node?.key} · ${p.shape?.kind}`
  if (p.source === 'lint') return `고립 ${p.node?.class} '${p.node?.name}'`
  if (p.source === 'identity') return `${p.members?.map((m) => m.name).join(' ≡ ')} · ${p.property}`
  if (p.node) return `노드 ${p.node.class || '?'} #${p.node.id || '(id 없음)'}`
  if (p.relationship) return `관계 ${p.relationship.from_id} -${p.relationship.type}→ ${p.relationship.to_id}`
  if (p.chunk_id) return `청크 ${p.chunk_id}`
  return JSON.stringify(p).slice(0, 80)
}

function scoreBars(c) {
  const sc = c.scores || {}
  const w = sc.policy?.w || []
  return [
    { key: 'llm', label: 'S_llm 일관성', value: sc.s_llm, cls: 'llm',
      hint: `w=${w[0] ?? '-'} · 빈도 ${fmt(sc.freq)}${sc.logprob != null ? ` · logprob ${fmt(sc.logprob)}` : ''}` },
    { key: 'ground', label: 'S_ground 근거', value: sc.s_ground, cls: 'ground',
      hint: `w=${w[1] ?? '-'} · 어휘 ${fmt(sc.lexical)} · cos ${fmt(sc.cos)}${sc.distance != null ? ` · 거리 ${sc.distance}단어` : ''}` },
    { key: 'graph', label: 'S_graph 지지', value: sc.s_graph, cls: 'graph',
      hint: `w=${w[2] ?? '-'} · ${sc.graph_direct ? '이미 있는 관계' : `우회경로 ${sc.graph_paths ?? 0}`}${sc.kge != null ? ` · KGE ${fmt(sc.kge)}` : ''}` },
    { key: 'onto', label: 'G_onto × m', value: (sc.g_onto ?? 1) * (sc.m_vocab ?? 1), cls: 'onto',
      hint: sc.m_vocab < 1 ? `유사어 매핑 ${fmt(sc.m_vocab)}` : '스키마 정합' },
    { key: 'sc', label: 'S_c', value: sc.s_c ?? c.s_c, cls: band(c.s_c), hint: '' },
  ]
}

function highlight(ev) {
  const text = ev.text || ''
  const base = ev.chunk_start || 0
  if (ev.start == null || ev.end == null) return [{ text, hit: false }]
  const a = Math.max(0, ev.start - base)
  const b = Math.min(text.length, ev.end - base)
  if (a >= b) return [{ text, hit: false }]
  return [
    { text: text.slice(0, a), hit: false },
    { text: text.slice(a, b), hit: true },
    { text: text.slice(b), hit: false },
  ]
}

function badge(key) {
  const t = summary.value.totals || {}
  if (key === 'review') return t.pending || 0
  if (key === 'dlq') return summary.value.dlq_open_total || 0
  return 0
}

async function loadSummary() {
  if (!schemaId.value) return
  summary.value = await api(`/api/quality/summary?schema_id=${encodeURIComponent(schemaId.value)}`)
  policy.value = summary.value.policy || {}
  Object.assign(policyDraft, policy.value)
}

async function loadCandidates() {
  const status = tab.value === 'review' ? 'pending' : 'auto_ingested,approved,edited,rejected'
  const q = new URLSearchParams({ schema_id: schemaId.value, status, kind: kindFilter.value, limit: '300' })
  const data = await api(`/api/quality/candidates?${q}`)
  candidates.value = data.items
  checked.value = []
  if (selected.value && !candidates.value.find((c) => c.id === selected.value.id)) selected.value = null
  if (!selected.value && candidates.value.length) select(candidates.value[0])
}

async function loadDlq() {
  const q = new URLSearchParams({ schema_id: schemaId.value, status: 'open', reason_code: dlqCode.value })
  const data = await api(`/api/quality/dlq?${q}`)
  dlqItems.value = data.items
  dlqChecked.value = []
}

async function loadSchemaDetail() {
  try {
    schemaDetail.value = await api(`/api/schemas/${encodeURIComponent(schemaId.value)}`)
  } catch {
    schemaDetail.value = null
  }
}

async function loadUploads() {
  try {
    const data = await api(`/api/files?session_id=${encodeURIComponent(props.sessionId || '')}`)
    uploads.value = data.uploads || []
  } catch {
    uploads.value = []
  }
}

async function reload() {
  if (!schemaId.value) return
  busy.value = true
  try {
    await loadSummary()
    if (tab.value === 'review' || tab.value === 'done') await loadCandidates()
    if (tab.value === 'dlq') await loadDlq()
    if (tab.value === 'extract' || tab.value === 'validate') await loadUploads()
    if (tab.value === 'validate') await loadShapes()
    if (tab.value === 'identity') await loadIdentity()
    if (tab.value === 'kge') await loadKge()
  } catch (err) {
    say(`불러오기 실패: ${err.message}`, true)
  } finally {
    busy.value = false
  }
}

function select(c) {
  selected.value = c
  Object.assign(edit, {
    subjectName: c.subject?.name || '', subjectClass: c.subject?.class || '',
    objectName: c.object?.name || '', predicate: c.predicate || '',
    value: c.value ?? '', tboxName: c.object?.name || '', tboxDescription: c.object?.description || '',
  })
  loadNeighborhood(c)
}

async function loadNeighborhood(c) {
  neighborhood.value = { nodes: [], edges: [] }
  if (c.kind === 'tbox') return
  try {
    neighborhood.value = await api(`/api/quality/candidates/${c.id}/neighborhood`)
  } catch (err) {
    neighborhood.value = { nodes: [], edges: [], error: err.message }
  }
  await nextTick()
  drawGraph(c)
}

function cssVar(name, fallback) {
  const v = getComputedStyle(document.documentElement).getPropertyValue(name).trim()
  return v || fallback
}

function drawGraph(c) {
  if (!graphEl.value) return
  if (cy) { cy.destroy(); cy = null }
  const { nodes, edges } = neighborhood.value
  const elements = [
    ...nodes.map((n) => ({ data: { id: n.id, label: `${n.name || '?'}\n${(n.labels || []).join(',')}`, focus: n.focus } })),
    ...edges.filter((e) => e.source && e.target).map((e) => ({
      data: { id: e.id, source: e.source, target: e.target, label: e.type },
    })),
  ]
  // 후보 관계는 아직 그래프에 없다 — 점선으로 "이게 들어오면 이렇게 붙는다" 를 보여 준다.
  // 이미 그래프에 있는(적재·승인된) 관계는 실선으로 그려지므로 점선을 겹쳐 그리지 않는다.
  if (c.kind === 'relation' && c.status === 'pending') {
    const s = nodes.find((n) => n.focus && n.name === c.subject?.name)
    const o = nodes.find((n) => n.focus && n.name === c.object?.name)
    const sid = s?.id || 'cand:s'
    const oid = o?.id || 'cand:o'
    if (!s) elements.push({ data: { id: sid, label: `${c.subject?.name}\n(신규)`, focus: true, ghost: true } })
    if (!o) elements.push({ data: { id: oid, label: `${c.object?.name}\n(신규)`, focus: true, ghost: true } })
    elements.push({ data: { id: 'cand:e', source: sid, target: oid, label: c.predicate, ghost: true } })
  }
  const text = cssVar('--text', '#1f2328')
  const muted = cssVar('--text-muted', '#656d76')
  const accent = cssVar('--accent', '#0969da')
  const surface = cssVar('--surface2', '#eaeef2')
  cy = cytoscape({
    container: graphEl.value,
    elements,
    // 노드가 몇 개 안 되면 cose 가 겹쳐 놓는다 — 그때는 원형으로 벌려 둔다.
    layout: elements.filter((e) => !e.data.source).length <= 4
      ? { name: 'circle', animate: false, padding: 40 }
      : { name: 'cose', animate: false, padding: 24, idealEdgeLength: () => 110, nodeRepulsion: () => 9000 },
    // 노드가 두세 개뿐이면 fit 이 크게 확대해 글자가 화면을 덮는다.
    maxZoom: 1.2,
    minZoom: 0.3,
    style: [
      { selector: 'node', style: {
        label: 'data(label)', 'text-wrap': 'wrap', 'font-size': 10, color: text,
        'background-color': surface, 'border-width': 1, 'border-color': muted, width: 22, height: 22,
      } },
      { selector: 'node[?focus]', style: { 'background-color': accent, 'border-color': accent } },
      { selector: 'node[?ghost]', style: { 'border-style': 'dashed', 'background-opacity': 0.3 } },
      { selector: 'edge', style: {
        label: 'data(label)', 'font-size': 9, color: muted, 'curve-style': 'bezier',
        'target-arrow-shape': 'triangle', width: 1, 'line-color': muted, 'target-arrow-color': muted,
      } },
      { selector: 'edge[?ghost]', style: { 'line-style': 'dashed', 'line-color': accent, 'target-arrow-color': accent, width: 2 } },
    ],
  })
}

async function decide(decision) {
  const c = selected.value
  if (!c) return
  const body = { decision, reviewer: 'studio-user' }
  if (decision === 'edit') {
    if (c.kind === 'relation') {
      body.edit = { subject: { name: edit.subjectName }, object: { name: edit.objectName }, predicate: edit.predicate }
    } else if (c.kind === 'property') {
      body.edit = { value: edit.value }
    } else if (c.kind === 'entity') {
      body.edit = { subject: { name: edit.subjectName, class: edit.subjectClass } }
    } else {
      body.edit = { tbox: { name: edit.tboxName, description: edit.tboxDescription } }
    }
  }
  busy.value = true
  try {
    const out = await api(`/api/quality/candidates/${c.id}/decide`, { method: 'POST', body: JSON.stringify(body) })
    say(`${statusLabel(out.status)}: ${tripleText(c)}${out.applied === 'schema' ? ' — 스키마에 반영됨' : ''}`)
    selected.value = null
    await loadSummary()
    await loadCandidates()
    if (out.applied === 'schema') await loadSchemaDetail()
  } catch (err) {
    say(err.message, true)
  } finally {
    busy.value = false
  }
}

async function bulk(decision) {
  busy.value = true
  try {
    const out = await api('/api/quality/candidates/bulk-decide', {
      method: 'POST', body: JSON.stringify({ ids: checked.value, decision, reviewer: 'studio-user' }),
    })
    const failed = out.results.filter((r) => r.error)
    say(`${out.results.length - failed.length}건 처리` + (failed.length ? `, ${failed.length}건 실패: ${failed[0].error}` : ''), !!failed.length)
    selected.value = null
    await loadSummary()
    await loadCandidates()
  } catch (err) {
    say(err.message, true)
  } finally {
    busy.value = false
  }
}

async function runExtract() {
  busy.value = true
  say('추출 중입니다. 청크 수와 샘플 수에 비례해 시간이 걸립니다…')
  try {
    lastRun.value = await api('/api/quality/extract', {
      method: 'POST',
      body: JSON.stringify({
        schema_id: schemaId.value, text: extractFile.value ? '' : extractText.value,
        filename: extractFile.value, session_id: props.sessionId || '',
        doc: extractDoc.value || extractFile.value || 'pasted-text',
      }),
    })
    say(`추출 완료 (${lastRun.value.run_id})`)
    await loadSummary()
  } catch (err) {
    say(`추출 실패: ${err.message}`, true)
  } finally {
    busy.value = false
  }
}

async function redrive() {
  const ids = dlqChecked.value.length ? dlqChecked.value : dlqItems.value.map((d) => d.id)
  busy.value = true
  try {
    const out = await api('/api/quality/dlq/redrive', { method: 'POST', body: JSON.stringify({ ids }) })
    const tally = {}
    for (const r of out.results) tally[r.outcome] = (tally[r.outcome] || 0) + 1
    say('재처리 결과: ' + Object.entries(tally).map(([k, n]) => `${k} ${n}`).join(', '))
    await loadSummary()
    await loadDlq()
  } catch (err) {
    say(err.message, true)
  } finally {
    busy.value = false
  }
}

async function discard(d) {
  busy.value = true
  try {
    await api(`/api/quality/dlq/${d.id}/discard`, { method: 'POST' })
    await loadSummary()
    await loadDlq()
  } catch (err) {
    say(err.message, true)
  } finally {
    busy.value = false
  }
}

async function savePolicy() {
  busy.value = true
  try {
    const out = await api(`/api/quality/policy/${schemaId.value}`, {
      method: 'PUT', body: JSON.stringify({ policy: { ...policyDraft } }),
    })
    policy.value = out.policy
    say('정책을 저장했습니다. 다음 추출·재처리부터 적용됩니다.')
  } catch (err) {
    say(err.message, true)
  } finally {
    busy.value = false
  }
}


// ── 2~4단계 ────────────────────────────────────────────────────────────────
const srcFile = ref('')
const srcMapping = ref('')
const srcPreview = ref(null)
const srcResult = ref(null)
const shapeList = ref([])
const shapeViolations = ref({})
const shapeSamples = ref({})
const lintResult = ref(null)
const identityReport = ref(null)
const imputeReport = ref(null)
const clusters = ref([])
const identityDlq = ref([])
const kgeStatus = ref({ trained: false })
const csvUploads = computed(() => uploads.value.filter((f) => f.name.toLowerCase().endsWith('.csv')))

function draftMapping(columns) {
  const cls = schemaDetail.value?.classes?.[0]
  const declared = (cls?.properties || []).map((p) => p.name)
  const key = columns.find((c) => /(^|_)(id|code|key)$/i.test(c)) || columns[0]
  const name = columns.find((c) => /name|명$/i.test(c)) || key
  const properties = {}
  for (const c of columns) if (declared.includes(c)) properties[c] = c
  return JSON.stringify({
    source_system: 'ERP', class: cls?.class_name || '', key, name, properties, relations: [],
    expectations: [{ type: 'not_null', column: key, severity: 'row' }],
  }, null, 2)
}

watch(srcFile, async (name) => {
  srcResult.value = null
  if (!name) return
  try {
    srcPreview.value = await api('/api/quality/source/preview', {
      method: 'POST', body: JSON.stringify({ filename: name, session_id: props.sessionId || '' }),
    })
    if (!srcMapping.value) srcMapping.value = draftMapping(srcPreview.value.columns)
  } catch (err) {
    say(err.message, true)
  }
})

async function uploadSource(event) {
  const file = event.target.files?.[0]
  if (!file) return
  const form = new FormData()
  form.append('files', file)
  form.append('session_id', props.sessionId || '')
  busy.value = true
  try {
    const res = await fetch(`${props.apiBase}/api/upload`, { method: 'POST', body: form })
    if (!res.ok) throw new Error(`업로드 실패 HTTP ${res.status}`)
    await loadUploads()
    srcFile.value = file.name
  } catch (err) {
    say(err.message, true)
  } finally {
    busy.value = false
  }
}

async function runSource(dryRun) {
  let mapping
  try {
    mapping = JSON.parse(srcMapping.value)
  } catch {
    say('매핑 JSON 을 해석할 수 없습니다', true)
    return
  }
  busy.value = true
  try {
    srcResult.value = await api('/api/quality/source/ingest', {
      method: 'POST', body: JSON.stringify({
        schema_id: schemaId.value, filename: srcFile.value, session_id: props.sessionId || '',
        mapping, dry_run: dryRun,
      }),
    })
    const st = srcResult.value.stats
    say(srcResult.value.blocked ? '차단 규칙 위반 — 적재를 멈추고 DLQ 에 격리했습니다'
      : dryRun ? '검증만 했습니다 (적재 안 함)'
        : `적재 ${st.rows_loaded}행 · 격리 ${st.rows_quarantined}행`, srcResult.value.blocked)
    await loadSummary()
  } catch (err) {
    say(err.message, true)
  } finally {
    busy.value = false
  }
}

async function loadShapes() {
  shapeList.value = (await api(`/api/quality/shapes?schema_id=${schemaId.value}`)).items
}

async function runShapes() {
  busy.value = true
  try {
    const rep = await api('/api/quality/shapes/run', { method: 'POST', body: JSON.stringify({ schema_id: schemaId.value }) })
    const v = {}
    const smp = {}
    for (const r of rep.results) { v[r.shape.id] = r.violations; smp[r.shape.id] = r.samples || [] }
    shapeViolations.value = v
    shapeSamples.value = smp
    await loadShapes()
    say(`형상 ${rep.shapes}개 검사 · 위반 ${rep.violations}건${rep.resolved ? ` · 해소 ${rep.resolved}건` : ''}`, rep.violations > 0)
    await loadSummary()
  } catch (err) {
    say(err.message, true)
  } finally {
    busy.value = false
  }
}

async function runLint() {
  busy.value = true
  try {
    lintResult.value = await api('/api/quality/lint', { method: 'POST', body: JSON.stringify({ schema_id: schemaId.value }) })
    say(`고립 노드 ${lintResult.value.orphans}건 — DLQ 에서 관계를 재추출할 수 있습니다`, lintResult.value.orphans > 0)
    await loadSummary()
  } catch (err) {
    say(err.message, true)
  } finally {
    busy.value = false
  }
}

async function loadIdentity() {
  clusters.value = (await api(`/api/quality/identity/clusters?schema_id=${schemaId.value}`)).items
  identityDlq.value = (await api(`/api/quality/dlq?schema_id=${schemaId.value}&reason_code=ER_CONFLICT`)).items
}

function conflictItem(clusterKey, prop) {
  return identityDlq.value.find((d) => d.payload?.cluster_key === clusterKey && d.payload?.property === prop)
}

async function runIdentity() {
  busy.value = true
  try {
    identityReport.value = await api('/api/quality/identity/run', { method: 'POST', body: JSON.stringify({ schema_id: schemaId.value }) })
    say(`SAME_AS 자동 ${identityReport.value.auto_linked}건 · 검수 제안 ${identityReport.value.proposals}건 · 충돌 ${identityReport.value.conflicts}건`)
    await loadIdentity()
    await loadSummary()
  } catch (err) {
    say(err.message, true)
  } finally {
    busy.value = false
  }
}

async function pickValue(clusterKey, prop, v) {
  const item = conflictItem(clusterKey, prop)
  if (!item) return
  busy.value = true
  try {
    await api(`/api/quality/identity/conflicts/${item.id}/resolve`, {
      method: 'POST', body: JSON.stringify({ value: v.value, source: v.source, reviewer: 'studio-user' }),
    })
    say(`${prop} 대표 값: ${v.value} (${v.source}) — 원천 값은 그대로 둡니다`)
    await loadIdentity()
    await loadSummary()
  } catch (err) {
    say(err.message, true)
  } finally {
    busy.value = false
  }
}

async function runImpute() {
  busy.value = true
  try {
    imputeReport.value = await api('/api/quality/impute', { method: 'POST', body: JSON.stringify({ schema_id: schemaId.value }) })
    say(`보정·예측 제안 ${imputeReport.value.pending}건을 검수 큐로 보냈습니다`)
    await loadSummary()
  } catch (err) {
    say(err.message, true)
  } finally {
    busy.value = false
  }
}

const kgeQuery = reactive({ h: '', r: '', t: '' })
const kgePredict = ref(null)

async function runPredict() {
  await runImpute()
  kgePredict.value = imputeReport.value
}
const kgeScores = ref([])

async function loadKge() {
  kgeStatus.value = await api(`/api/quality/kge?schema_id=${schemaId.value}`)
}

async function scoreKge() {
  busy.value = true
  try {
    const q = new URLSearchParams({ schema_id: schemaId.value, ...kgeQuery })
    kgeScores.value = [await api(`/api/quality/kge/score?${q}`), ...kgeScores.value].slice(0, 4)
  } catch (err) {
    say(err.message, true)
  } finally {
    busy.value = false
  }
}

async function trainKge() {
  busy.value = true
  say('KGE 학습 중…')
  try {
    const stats = await api('/api/quality/kge/train', { method: 'POST', body: JSON.stringify({ schema_id: schemaId.value }) })
    await loadKge()
    say(`학습 완료 — 삼중주 ${stats.triples} · MRR ${stats.mrr} · ${stats.seconds}초`)
  } catch (err) {
    say(err.message, true)
  } finally {
    busy.value = false
  }
}

watch(schemaId, async () => {
  selected.value = null
  lastRun.value = null
  await loadSchemaDetail()
  await reload()
})
watch(tab, () => { selected.value = null; reload() })
watch(schemaId, () => { srcMapping.value = ''; srcResult.value = null; clusters.value = []; identityReport.value = null; imputeReport.value = null; lintResult.value = null; shapeViolations.value = {} })
watch(kindFilter, () => loadCandidates().catch((e) => say(e.message, true)))
watch(dlqCode, () => loadDlq().catch((e) => say(e.message, true)))
watch(() => props.schemas, (list) => {
  if (!schemaId.value && list?.length) schemaId.value = list[0].id
}, { immediate: true })

onMounted(async () => {
  try {
    codes.value = (await api('/api/quality/codes')).codes || {}
  } catch {
    codes.value = {}
  }
  if (schemaId.value) {
    await loadSchemaDetail()
    await reload()
  }
})
onBeforeUnmount(() => { if (cy) cy.destroy() })
</script>

<style scoped>
.quality-root { display: flex; flex-direction: column; height: 100%; min-width: 0; background: var(--bg); color: var(--text); overflow: hidden; }
.quality-bar { display: flex; align-items: center; gap: 12px; padding: 10px 16px; border-bottom: 1px solid var(--border); flex-wrap: wrap; }
.quality-title { font-size: 16px; margin: 0; }
.quality-root > .ds-message { margin: 8px 16px 0; }
.spacer { flex: 1; }
.quality-tabs { display: flex; gap: 4px; }
.quality-tab { background: none; border: 1px solid transparent; color: var(--text-muted); padding: 5px 10px; border-radius: 6px; cursor: pointer; font: inherit; }
.quality-tab.active { border-color: var(--border); background: var(--surface); color: var(--text); }
.quality-count { margin-left: 6px; font-size: 11px; padding: 0 6px; border-radius: 9px; background: var(--accent); color: var(--bg); }
.quality-select, .quality-input { background: var(--surface); color: var(--text); border: 1px solid var(--border); border-radius: 6px; padding: 5px 8px; font: inherit; }
.quality-textarea { width: 100%; box-sizing: border-box; background: var(--surface); color: var(--text); border: 1px solid var(--border); border-radius: 6px; padding: 8px; font: inherit; resize: vertical; }
.quality-section { padding: 16px; overflow: auto; }
.quality-empty { padding: 32px; color: var(--text-muted); text-align: center; }
.quality-empty.small { padding: 16px; }
.quality-form { display: flex; gap: 12px; flex-wrap: wrap; margin: 8px 0; }
.quality-form label { display: flex; flex-direction: column; gap: 4px; font-size: 12px; color: var(--text-muted); }
.policy-grid { display: grid; grid-template-columns: repeat(auto-fill, minmax(180px, 1fr)); }
.quality-actions { display: flex; gap: 8px; margin: 10px 0; flex-wrap: wrap; }
.quality-run-stats { margin: 8px 0; font-size: 13px; }
.ok { color: var(--green); } .warn { color: var(--yellow); } .bad { color: var(--purple); }
.quality-subtitle { font-size: 13px; margin: 16px 0 6px; }
.muted { color: var(--text-muted); font-size: 12px; font-weight: normal; }
.quality-review { display: grid; grid-template-columns: minmax(280px, 380px) 1fr; flex: 1; min-height: 0; }
.quality-list { border-right: 1px solid var(--border); display: flex; flex-direction: column; min-height: 0; }
.quality-list-head { display: flex; gap: 6px; padding: 8px; border-bottom: 1px solid var(--border); flex-wrap: wrap; }
.quality-items { list-style: none; margin: 0; padding: 0; overflow: auto; }
.quality-item { display: flex; align-items: center; gap: 6px; padding: 7px 10px; border-bottom: 1px solid var(--border); cursor: pointer; font-size: 13px; }
.quality-item.active { background: var(--surface2); }
.quality-item-text { flex: 1; min-width: 0; overflow: hidden; text-overflow: ellipsis; white-space: nowrap; }
.kind-chip, .score-chip, .status-chip, .reason-chip { font-size: 11px; padding: 1px 6px; border-radius: 4px; border: 1px solid var(--border); white-space: nowrap; background: var(--surface); color: var(--text); }
.reason-chip { cursor: default; }
button.reason-chip { cursor: pointer; font: inherit; font-size: 11px; }
.reason-chip.active { border-color: var(--accent); color: var(--accent); }
.score-chip.high { border-color: var(--green); color: var(--green); }
.score-chip.mid { border-color: var(--yellow); color: var(--yellow); }
.score-chip.low { border-color: var(--purple); color: var(--purple); }
.quality-detail { padding: 16px; overflow: auto; min-width: 0; }
.quality-detail-title { font-size: 15px; margin: 0 0 8px; display: flex; gap: 8px; align-items: center; flex-wrap: wrap; }
.quality-reasons { display: flex; gap: 6px; flex-wrap: wrap; }
.quality-notes { margin: 6px 0; padding-left: 18px; font-size: 12px; color: var(--text-muted); }
.score-bars { display: flex; flex-direction: column; gap: 4px; }
.score-row { display: grid; grid-template-columns: 110px 1fr 44px minmax(0, 1.4fr); gap: 8px; align-items: center; font-size: 12px; }
.score-track { height: 8px; background: var(--surface2); border-radius: 4px; overflow: hidden; }
.score-fill { display: block; height: 100%; background: var(--accent); }
.score-fill.high { background: var(--green); } .score-fill.mid { background: var(--yellow); } .score-fill.low { background: var(--purple); }
.score-hint { color: var(--text-muted); overflow: hidden; text-overflow: ellipsis; white-space: nowrap; }
.evidence-box { border: 1px solid var(--border); border-radius: 6px; padding: 8px 10px; margin-bottom: 8px; background: var(--surface); }
.evidence-ref { font-size: 11px; color: var(--text-muted); margin-bottom: 4px; }
.evidence-text { margin: 0; font-size: 13px; line-height: 1.6; white-space: pre-wrap; max-height: 180px; overflow: auto; }
.evidence-text mark { background: color-mix(in srgb, var(--yellow) 35%, transparent); color: inherit; border-radius: 2px; }
.quality-graph { height: 240px; border: 1px solid var(--border); border-radius: 6px; background: var(--surface); }
.dlq-codes { display: flex; gap: 6px; flex-wrap: wrap; margin-bottom: 8px; }
.mono { font-family: 'SF Mono', Menlo, monospace; font-size: 12px; }
.banner { padding: 8px 12px; border-radius: 6px; margin: 8px 0; font-size: 13px; border: 1px solid var(--border); }
.banner.bad { border-color: var(--purple); color: var(--purple); }
.cluster-card { border: 1px solid var(--border); border-radius: 8px; padding: 10px 12px; margin: 10px 0; background: var(--surface); }
.cluster-head { display: flex; gap: 8px; flex-wrap: wrap; align-items: center; margin-bottom: 6px; }
.member-chip, .value-chip { font-size: 12px; padding: 2px 8px; border: 1px solid var(--border); border-radius: 12px; display: inline-flex; gap: 6px; align-items: center; margin: 2px 4px 2px 0; }
tr.conflict td { background: color-mix(in srgb, var(--purple) 10%, transparent); }
.ds-btn.mini { font-size: 11px; padding: 1px 6px; }
.kge-grid { display: grid; grid-template-columns: repeat(auto-fill, minmax(200px, 1fr)); gap: 10px; margin: 10px 0; }
.kge-stat { border: 1px solid var(--border); border-radius: 8px; padding: 10px 12px; background: var(--surface); display: flex; flex-direction: column; gap: 4px; }
.kge-stat span { font-size: 12px; color: var(--text-muted); }
.kge-stat b { font-size: 18px; }
.kge-score-row { display: grid; grid-template-columns: minmax(0, 2.2fr) 1fr 44px minmax(0, 2fr); gap: 10px; align-items: center; font-size: 13px; margin: 6px 0; }
code { font-size: 12px; background: var(--surface2); padding: 0 4px; border-radius: 3px; }
@media (max-width: 860px) {
  .quality-review { grid-template-columns: 1fr; }
  .quality-list { max-height: 40vh; border-right: none; border-bottom: 1px solid var(--border); }
}
</style>
