<template>
  <!--
    시스템 등록 (spec 014 계약 §3·§8) — 키네틱 액션이 부르는 서비스를 서비스 레지스트리에 올리는 곳.
    원천은 kinetic-action 이고 스튜디오는 `/api/act/systems*` 프록시로만 닿는다. 등록된 시스템은
    api-gateway 의 `/svc/<name>` 경로로 노출되고, 액션 편집기의 단계·보상 드롭다운과 빌드 에이전트의
    `system_operations` 가 이 목록을 본다.

    화면 모양은 「데이터소스」 등록 화면(카드 격자 + 아이콘 + 상태 점)을 따르고, 등록 절차는 API 관리
    도구(Kong·Apigee·Azure APIM)의 공통 항목을 단계로 나눈다. 비밀 **값**은 이 화면을 지나지 않는다 —
    값을 담은 환경변수(비밀 저장소) **이름**만 적는다.
  -->
  <div class="sr-root" data-testid="system-registry">
    <header class="sr-bar">
      <button v-if="page !== 'grid'" type="button" class="ds-btn-inline" @click="goGrid">‹ 목록</button>
      <h2 class="sr-title">시스템 등록</h2>
      <span class="sr-sub">키네틱 액션이 호출하는 서비스 · 게이트웨이 경로 <code>/svc/&lt;이름&gt;</code></span>
      <div class="sr-spacer"></div>
      <span v-if="identity" class="sr-identity" :class="{ warn: !isAdmin }"
            :title="isAdmin ? '레지스트리 쓰기 가능' : 'kinetic_admin 역할이 없어 등록·수정·삭제가 거부됩니다'">
        {{ identity.sub || '신원 미설정' }} · {{ isAdmin ? '관리자' : '조회 전용' }}
      </span>
      <button v-if="page === 'grid'" type="button" class="ds-btn" :disabled="loading" @click="loadSystems">새로고침</button>
    </header>

    <p v-if="health && !health.reachable" class="ds-message error sr-banner">
      kinetic-action 에 닿지 못했습니다 ({{ health.url }}). {{ health.error }}
    </p>
    <p v-if="banner.text" class="ds-message sr-banner" :class="{ error: banner.error }" data-testid="system-banner">{{ banner.text }}</p>

    <!-- ── 카드 격자 ───────────────────────────────────────────────── -->
    <div v-if="page === 'grid'" class="sr-scroll">
      <div class="sr-grid-cards" data-testid="system-grid">
        <article
          v-for="s in systems"
          :key="s.name"
          class="sr-card-item"
          :data-testid="`system-card-${s.name}`"
          @click="openDetail(s.name)"
        >
          <div class="sr-card-header" :style="{ background: iconOf(s).gradient }">
            <span class="sr-card-icon" aria-hidden="true">{{ iconOf(s).emoji }}</span>
            <span class="sr-proto">{{ protocolLabel(s.protocol) }}</span>
            <span class="sr-dot" :class="healthClass(s.name)" :title="healthTitle(s.name)">
              <span aria-hidden="true">{{ healthMark(s.name) }}</span>
            </span>
          </div>
          <div class="sr-card-body">
            <h3 class="sr-card-name">{{ s.display_name || s.name }}</h3>
            <span v-if="s.display_name" class="sr-card-slug">{{ s.name }}</span>
            <p v-if="s.description" class="sr-card-desc">{{ s.description }}</p>
            <div class="sr-card-meta">
              <span>API {{ s.operations_count ?? '?' }}개</span>
              <span v-if="s.owner_team">· {{ s.owner_team }}</span>
              <span v-if="s.adapter_required || s.executable === false" class="sr-adapter">어댑터 필요</span>
            </div>
            <div v-if="s.tags?.length" class="sr-tags">
              <span v-for="t in s.tags" :key="t" class="sr-tag">{{ t }}</span>
            </div>
          </div>
        </article>

        <button type="button" class="sr-card-item sr-card-add" data-testid="system-new" @click="openRegister">
          <span class="sr-add-plus">+</span>
          <span>시스템 등록</span>
          <span class="sr-add-sub">REST(OpenAPI·Swagger) · SOAP · gRPC · GraphQL …</span>
        </button>
      </div>
      <p v-if="!systems.length && !loading" class="sr-empty">등록된 시스템이 없습니다. 「+ 시스템 등록」으로 시작하세요.</p>
    </div>

    <!-- ── 등록·편집 단계 ───────────────────────────────────────────── -->
    <div v-else-if="page === 'form'" class="sr-scroll">
      <div class="sr-wizard" data-testid="system-form">
        <nav class="sr-steps">
          <button
            v-for="st in STEPS"
            :key="st.no"
            type="button"
            class="sr-step"
            :class="{ current: step === st.no, done: step !== st.no && stepValid(st.no) }"
            :data-testid="`system-step-${st.no}`"
            @click="step = st.no"
          >
            <span class="sr-step-no">{{ step !== st.no && stepValid(st.no) ? '✓' : st.no }}</span>
            <span>{{ st.label }}</span>
          </button>
        </nav>

        <section class="sr-pane">
          <h3>{{ formMode === 'create' ? '새 시스템' : `${form.name} 편집` }} — {{ STEPS[step - 1].label }}</h3>

          <!-- ① 기본 정보 -->
          <template v-if="step === 1">
            <div class="sr-row2">
              <div class="ds-field">
                <label>표시 이름</label>
                <input v-model="form.display_name" type="text" placeholder="설비보전 CMMS" data-testid="system-display-name" />
              </div>
              <div class="ds-field">
                <label>이름 (레지스트리 키 · 영문 소문자·숫자·-)</label>
                <input v-model="form.name" type="text" placeholder="mock-cmms" :disabled="formMode === 'edit'"
                       data-testid="system-name" />
                <p v-if="form.name && !nameValid" class="ds-hint sr-err">영문 소문자·숫자·- 만, 'routes' 는 예약어입니다.</p>
              </div>
            </div>
            <div class="ds-field">
              <label>설명</label>
              <input v-model="form.description" type="text" placeholder="설비보전 — 정비 작업지시" />
            </div>
            <div class="sr-row2">
              <div class="ds-field">
                <label>담당 팀</label>
                <input v-model="form.owner_team" type="text" placeholder="설비보전팀" />
              </div>
              <div class="ds-field">
                <label>연락처</label>
                <input v-model="form.contact" type="text" placeholder="maint-ops@example.com" />
              </div>
            </div>
            <div class="ds-field">
              <label>태그 (쉼표로 구분)</label>
              <input v-model="form.tagsText" type="text" placeholder="보전, 설비, P1" />
            </div>
            <div class="ds-field">
              <label>아이콘</label>
              <div class="sr-icon-picker">
                <button
                  v-for="(meta, key) in ICONS"
                  :key="key"
                  type="button"
                  class="sr-icon-opt"
                  :class="{ active: form.icon === key }"
                  :style="{ background: meta.gradient }"
                  :title="meta.label"
                  @click="form.icon = key"
                >
                  <span>{{ meta.emoji }}</span>
                  <small>{{ meta.label }}</small>
                </button>
              </div>
            </div>
          </template>

          <!-- ② 프로토콜·스펙 -->
          <template v-else-if="step === 2">
            <div class="ds-field">
              <label>프로토콜</label>
              <div class="sr-proto-picker">
                <label v-for="p in PROTOCOLS" :key="p.value" class="sr-proto-opt" :class="{ active: form.protocol === p.value }">
                  <input v-model="form.protocol" type="radio" :value="p.value" :disabled="formMode === 'edit'" />
                  <b>{{ p.label }}</b>
                  <small>{{ p.hint }}</small>
                </label>
              </div>
            </div>
            <p v-if="!protocolExecutable" class="ds-message error" data-testid="system-adapter-warning">
              실행 어댑터 필요 — 등록만 됩니다. 실행기는 지금 HTTP+JSON(REST·OData)만 호출하므로, 이 시스템을 쓰는
              액션은 계획 단계에서 거부(not_executable)됩니다. 스펙은 올려 두면 API 목록으로 보입니다.
            </p>

            <div class="ds-field">
              <label>스펙</label>
              <div class="sr-radio">
                <label class="ds-inline-check"><input v-model="form.specMode" type="radio" value="file" :disabled="formMode === 'edit'" /> 파일 업로드</label>
                <label class="ds-inline-check"><input v-model="form.specMode" type="radio" value="url" /> URL</label>
                <label class="ds-inline-check"><input v-model="form.specMode" type="radio" value="none" /> 없음 (API 를 직접 추가)</label>
              </div>
              <div
                v-if="form.specMode === 'file'"
                class="sr-drop"
                :class="{ over: dragOver }"
                data-testid="system-spec-drop"
                @dragover.prevent="dragOver = true"
                @dragleave="dragOver = false"
                @drop.prevent="onDrop"
                @click="fileInput?.click()"
              >
                <input ref="fileInput" type="file" hidden :accept="SPEC_ACCEPT" data-testid="system-spec-file" @change="onFile" />
                <template v-if="form.specFileName">
                  <b>{{ form.specFileName }}</b>
                  <span class="sr-drop-sub">{{ SPEC_FORMAT_LABEL[form.spec_format] || '형식 미상' }} · {{ form.specText.length.toLocaleString() }}자 · 다시 고르려면 클릭</span>
                </template>
                <template v-else>
                  <b>스펙 파일을 끌어다 놓거나 클릭해서 고르세요</b>
                  <span class="sr-drop-sub">OpenAPI 3 · Swagger 2.0 (.json · .yaml · .yml) · WSDL · .proto · GraphQL SDL · AsyncAPI</span>
                </template>
              </div>
              <input v-else-if="form.specMode === 'url'" v-model="form.openapi_url" type="text"
                     placeholder="http://localhost:8034/openapi.json" data-testid="system-openapi-url" />
              <p v-if="formMode === 'edit' && form.specMode === 'url'" class="ds-hint">URL 을 바꾸면 저장 뒤 스펙을 다시 읽습니다.</p>
            </div>
            <div v-if="form.specMode !== 'none'" class="ds-field">
              <label>스펙 형식</label>
              <select v-model="form.spec_format">
                <option value="">자동 판별</option>
                <option v-for="(label, key) in SPEC_FORMAT_LABEL" :key="key" :value="key">{{ label }}</option>
              </select>
            </div>
          </template>

          <!-- ③ 환경·주소 -->
          <template v-else-if="step === 3">
            <p class="ds-hint">환경마다 주소가 다르면 모두 적고, 지금 쓸 환경을 고릅니다. 게이트웨이는 활성 환경 주소로 넘깁니다.</p>
            <div class="ds-field">
              <div class="ds-field-header">
                <label>환경</label>
                <button type="button" class="ds-btn-inline" @click="form.environments.push({ name: '', base_url: '' })">환경 추가</button>
              </div>
              <div v-for="(env, i) in form.environments" :key="`env-${i}`" class="ds-condition-row">
                <label class="ds-inline-check" title="활성 환경"><input v-model="form.active_environment" type="radio" :value="env.name" :disabled="!env.name" /></label>
                <input v-model="env.name" type="text" placeholder="dev" class="sr-env-name" />
                <input v-model="env.base_url" type="text" placeholder="http://localhost:8034" :data-testid="`system-env-url-${i}`" />
                <button type="button" class="ds-btn-inline danger" :disabled="form.environments.length === 1"
                        @click="removeEnv(i)">삭제</button>
              </div>
              <p v-if="!envValid" class="ds-hint sr-err">환경 이름과 http(s) 주소를 하나 이상 적고 활성 환경을 고르세요.</p>
            </div>
          </template>

          <!-- ④ 인증 -->
          <template v-else-if="step === 4">
            <div class="ds-field">
              <label>인증 방식</label>
              <select v-model="form.auth_kind" data-testid="system-auth-kind">
                <option value="none">없음</option>
                <option value="api_key">API 키</option>
                <option value="basic">Basic</option>
                <option value="bearer">Bearer 토큰</option>
                <option value="oauth2_client_credentials">OAuth2 Client Credentials</option>
                <option value="login_token">로그인 토큰 (JSON 로그인)</option>
              </select>
            </div>
            <template v-if="form.auth_kind === 'api_key'">
              <div class="sr-radio">
                <label class="ds-inline-check"><input v-model="form.api_key_in" type="radio" value="header" /> 헤더</label>
                <label class="ds-inline-check"><input v-model="form.api_key_in" type="radio" value="query" /> 쿼리 파라미터</label>
              </div>
              <div class="sr-row2">
                <div class="ds-field">
                  <label>{{ form.api_key_in === 'header' ? '헤더 이름' : '쿼리 파라미터 이름' }}</label>
                  <input v-if="form.api_key_in === 'header'" v-model="form.auth_header" type="text" placeholder="X-Api-Key" />
                  <input v-else v-model="form.auth_query_param" type="text" placeholder="api_key" />
                </div>
                <div class="ds-field">
                  <label>키 값을 담은 환경변수 이름</label>
                  <input v-model="form.auth_secret_env" type="text" placeholder="CMMS_API_KEY" />
                </div>
              </div>
            </template>
            <template v-else-if="form.auth_kind === 'basic'">
              <div class="ds-field">
                <label>"user:password" 를 담은 환경변수 이름</label>
                <input v-model="form.auth_secret_env" type="text" placeholder="ERP_BASIC_CREDENTIALS" />
              </div>
            </template>
            <template v-else-if="form.auth_kind === 'bearer'">
              <div class="sr-row2">
                <div class="ds-field">
                  <label>헤더 (기본 Authorization)</label>
                  <input v-model="form.auth_header" type="text" placeholder="Authorization" />
                </div>
                <div class="ds-field">
                  <label>토큰을 담은 환경변수 이름</label>
                  <input v-model="form.auth_secret_env" type="text" placeholder="APS_TOKEN" />
                </div>
              </div>
            </template>
            <template v-else-if="form.auth_kind === 'oauth2_client_credentials'">
              <div class="ds-field">
                <label>토큰 URL</label>
                <input v-model="form.token_url" type="text" placeholder="https://idp.example.com/oauth2/token" />
              </div>
              <div class="sr-row2">
                <div class="ds-field">
                  <label>Client ID</label>
                  <input v-model="form.client_id" type="text" placeholder="kinetic-gateway" />
                </div>
                <div class="ds-field">
                  <label>Client Secret 환경변수 이름</label>
                  <input v-model="form.client_secret_env" type="text" placeholder="SAP_CLIENT_SECRET" />
                </div>
              </div>
              <div class="ds-field">
                <label>스코프 (공백 또는 쉼표로 구분)</label>
                <input v-model="form.scopesText" type="text" placeholder="api.read api.write" />
              </div>
              <p class="ds-hint">게이트웨이가 토큰을 발급·캐시하고(만료 60초 전 갱신) Bearer 로 붙입니다.</p>
            </template>
            <template v-else-if="form.auth_kind === 'login_token'">
              <div class="ds-field">
                <label>로그인 URL</label>
                <input v-model="form.token_url" type="text" placeholder="http://localhost:8080/api/auth/login" data-testid="system-login-url" />
              </div>
              <div class="sr-row2">
                <div class="ds-field">
                  <label>아이디 필드 (기본 loginId)</label>
                  <input v-model="form.username_field" type="text" placeholder="loginId" />
                </div>
                <div class="ds-field">
                  <label>아이디를 담은 환경변수 이름</label>
                  <input v-model="form.username_env" type="text" placeholder="PRIMES_USER" data-testid="system-login-user-env" />
                </div>
              </div>
              <div class="sr-row2">
                <div class="ds-field">
                  <label>비밀번호 필드 (기본 password)</label>
                  <input v-model="form.password_field" type="text" placeholder="password" />
                </div>
                <div class="ds-field">
                  <label>비밀번호를 담은 환경변수 이름</label>
                  <input v-model="form.password_env" type="text" placeholder="PRIMES_PASSWORD" data-testid="system-login-password-env" />
                </div>
              </div>
              <div class="ds-field">
                <label>로그인 본문 고정 필드 (JSON, 선택)</label>
                <input v-model="form.login_body_text" type="text" placeholder='{"tenant": "standard"}' />
              </div>
              <div class="sr-row3">
                <div class="ds-field">
                  <label>토큰 위치 (응답 점 경로)</label>
                  <input v-model="form.token_path" type="text" placeholder="token" />
                </div>
                <div class="ds-field">
                  <label>헤더 (기본 Authorization)</label>
                  <input v-model="form.auth_header" type="text" placeholder="Authorization" />
                </div>
                <div class="ds-field">
                  <label>스킴 (기본 Bearer)</label>
                  <input v-model="form.scheme" type="text" placeholder="Bearer" />
                </div>
              </div>
              <p v-if="loginTokenError" class="ds-hint sr-err">{{ loginTokenError }}</p>
              <p class="ds-hint">게이트웨이가 로그인해 토큰을 받아 캐시하고(JWT exp 또는 30분, 만료 60초 전 갱신) 헤더에 붙입니다. 401 이면 한 번 다시 로그인합니다.</p>
            </template>
            <p v-if="form.auth_kind !== 'none'" class="sr-secret-note">🔒 비밀 값은 저장하지 않습니다 — 환경변수(비밀 저장소) <b>이름</b>만 저장하고, 게이트웨이가 실행 시점에 값을 읽습니다.</p>
          </template>

          <!-- ⑤ 정책 -->
          <template v-else-if="step === 5">
            <div class="sr-row3">
              <div class="ds-field">
                <label>타임아웃 (ms)</label>
                <input v-model.number="form.timeout_ms" type="number" min="100" step="100" class="sr-input" />
              </div>
              <div class="ds-field">
                <label>재시도 (GET · 멱등 키 POST)</label>
                <input v-model.number="form.retries" type="number" min="0" max="5" class="sr-input" />
              </div>
              <div class="ds-field">
                <label>헬스 체크 경로</label>
                <input v-model="form.health_path" type="text" placeholder="/health" />
              </div>
            </div>
            <p class="ds-hint">재시도는 5xx·연결 오류에만, 멱등 키가 있는 호출에만 합니다. 서비스는 Idempotency-Key 로 중복을 걸러야 합니다.</p>
          </template>

          <!-- ⑥ 연결 테스트·저장 -->
          <template v-else>
            <dl class="sr-info">
              <dt>이름</dt><dd>{{ form.display_name || form.name }} <code>{{ form.name }}</code></dd>
              <dt>프로토콜</dt><dd>{{ protocolLabel(form.protocol) }}<span v-if="!protocolExecutable" class="sr-adapter">어댑터 필요</span></dd>
              <dt>스펙</dt><dd>{{ specSummary }}</dd>
              <dt>활성 환경</dt><dd>{{ form.active_environment }} · <code>{{ activeBaseUrl }}</code></dd>
              <dt>인증</dt><dd>{{ authSummary }}</dd>
              <dt>정책</dt><dd>{{ form.timeout_ms }}ms · 재시도 {{ form.retries }} · 헬스 {{ form.health_path || '—' }}</dd>
            </dl>
            <div class="ds-actions">
              <button type="button" class="ds-btn" :disabled="busy || !formValid" data-testid="system-test" @click="runTest">연결 테스트</button>
            </div>
            <div v-if="testResult" class="sr-test" data-testid="system-test-result">
              <div class="sr-test-row" :class="testSpec.ok ? 'ok' : 'bad'">
                <b>스펙</b>
                <span>{{ testSpec.text }}</span>
              </div>
              <div class="sr-test-row" :class="testHealth.ok ? 'ok' : 'bad'">
                <b>헬스</b>
                <span>{{ testHealth.text }}</span>
              </div>
              <div class="sr-test-row" :class="testMissing.length ? 'bad' : 'ok'">
                <b>환경변수</b>
                <span>{{ testMissing.length ? `없음: ${testMissing.join(', ')}` : '필요한 이름이 모두 있습니다 (값은 보지 않음)' }}</span>
              </div>
              <ul v-if="testOps.length" class="sr-test-ops">
                <li v-for="op in testOps.slice(0, 12)" :key="op.operation_id || op.path">
                  <span class="sr-method" :class="`m-${(op.method || '').toLowerCase()}`">{{ op.method }}</span>
                  <code>{{ op.path }}</code> — {{ op.operation_id }}
                </li>
                <li v-if="testOps.length > 12">… {{ testOps.length - 12 }}개 더</li>
              </ul>
              <details>
                <summary>응답 원문</summary>
                <pre>{{ JSON.stringify(testResult, null, 2) }}</pre>
              </details>
            </div>
            <p v-if="testError" class="ds-message error">{{ testError }}</p>
          </template>

          <p v-if="formError" class="ds-message error">{{ formError }}</p>
          <footer class="sr-wizard-foot">
            <button type="button" class="ds-btn" :disabled="busy" @click="goGrid">취소</button>
            <div class="sr-spacer"></div>
            <button v-if="step > 1" type="button" class="ds-btn" @click="step -= 1">이전</button>
            <button v-if="step < STEPS.length" type="button" class="ds-btn primary" data-testid="system-next" @click="step += 1">다음</button>
            <button v-else type="button" class="ds-btn primary" :disabled="busy || !formValid" data-testid="system-submit"
                    @click="submitForm">{{ formMode === 'create' ? '등록' : '저장' }}</button>
          </footer>
        </section>
      </div>
    </div>

    <!-- ── 상세 ──────────────────────────────────────────────────────── -->
    <div v-else-if="page === 'detail' && selected" class="sr-scroll">
      <div class="sr-detail" data-testid="system-detail">
        <div class="sr-detail-head">
          <span class="sr-detail-icon" :style="{ background: iconOf(selected).gradient }">{{ iconOf(selected).emoji }}</span>
          <div>
            <h3>{{ selected.display_name || selected.name }} <code class="sr-slug">{{ selected.name }}</code></h3>
            <div class="sr-detail-badges">
              <span class="sr-badge">{{ protocolLabel(selected.protocol) }}</span>
              <span v-if="selected.adapter_required || selected.executable === false" class="sr-adapter">어댑터 필요</span>
              <span class="sr-dot inline" :class="healthClass(selected.name)">{{ healthMark(selected.name) }}</span>
              <span class="sr-health-text">{{ healthTitle(selected.name) }}</span>
            </div>
          </div>
          <div class="sr-spacer"></div>
          <button type="button" class="ds-btn-inline" :disabled="busy" @click="checkHealth(selected.name)">상태 확인</button>
          <button type="button" class="ds-btn-inline" :disabled="busy || !selected.openapi_url"
                  :title="selected.openapi_url ? 'OpenAPI 를 다시 읽어 API 를 갱신합니다 (직접 추가한 API 는 유지)' : 'OpenAPI URL 이 없습니다'"
                  data-testid="system-refresh" @click="refreshSpec">스펙 다시 읽기</button>
          <button type="button" class="ds-btn-inline" :disabled="busy" @click="openEdit">편집</button>
          <button type="button" class="ds-btn-inline danger" :disabled="busy" @click="removeSystem">삭제</button>
        </div>
        <p v-if="selected.description" class="sr-desc-full">{{ selected.description }}</p>
        <dl class="sr-info">
          <dt>게이트웨이</dt><dd><code>{{ selected.route || `/svc/${selected.name}` }}</code></dd>
          <dt>활성 주소</dt><dd><code>{{ selected.base_url }}</code><template v-if="selected.active_environment"> ({{ selected.active_environment }})</template></dd>
          <template v-if="(selected.environments || []).length > 1">
            <dt>환경</dt>
            <dd><span v-for="e in selected.environments" :key="e.name" class="sr-env-chip">{{ e.name }} · <code>{{ e.base_url }}</code></span></dd>
          </template>
          <dt>스펙</dt><dd><code v-if="selected.openapi_url">{{ selected.openapi_url }}</code><span v-else>{{ selected.spec_format ? SPEC_FORMAT_LABEL[selected.spec_format] || selected.spec_format : '—' }}</span></dd>
          <dt>인증</dt><dd>{{ authLabel(selected) }}</dd>
          <dt>정책</dt><dd>{{ selected.timeout_ms ? `${selected.timeout_ms} ms` : '기본 타임아웃' }} · 재시도 {{ selected.retries ?? '기본' }} · 헬스 <code>{{ selected.health_path || '—' }}</code></dd>
          <template v-if="selected.owner_team || selected.contact">
            <dt>담당</dt><dd>{{ selected.owner_team || '' }} <span v-if="selected.contact">· {{ selected.contact }}</span></dd>
          </template>
          <template v-if="selected.tags?.length">
            <dt>태그</dt><dd><span v-for="t in selected.tags" :key="t" class="sr-tag">{{ t }}</span></dd>
          </template>
          <dt>수정</dt><dd>{{ formatTime(selected.updated_at || selected.created_at) }}</dd>
        </dl>

        <div class="ds-field-header sr-ops-head">
          <label>API (operation) {{ operations.length }}개</label>
          <button type="button" class="ds-btn-inline" data-testid="operation-add-open" @click="toggleOpForm">
            {{ opForm.open ? 'API 추가 닫기' : 'API 추가' }}
          </button>
        </div>
        <div class="ds-table-scroll">
          <table class="ds-table" data-testid="operation-table">
            <thead><tr><th>메서드</th><th>경로</th><th>operationId</th><th>설명</th><th>출처</th><th></th></tr></thead>
            <tbody>
              <tr v-for="op in operations" :key="op.operation_id">
                <td><span class="sr-method" :class="`m-${(op.method || '').toLowerCase()}`">{{ op.method }}</span></td>
                <td><code>{{ op.path }}</code></td>
                <td><code>{{ op.operation_id }}</code></td>
                <td>{{ op.summary || '' }}</td>
                <td><span class="sr-source" :class="op.source">{{ op.source === 'manual' ? '직접 추가' : '스펙' }}</span></td>
                <td>
                  <button v-if="(op.method || '').toUpperCase() === 'GET' && !(op.path || '').includes('{')" type="button"
                          class="ds-btn-inline" :disabled="queryState.loading" data-testid="operation-query"
                          title="GET 조회 — 계획·승인 없이 현재 값을 읽습니다" @click="runQuery(op)">조회</button>
                  <button v-if="op.source === 'manual'" type="button" class="ds-btn-inline danger" :disabled="busy"
                          @click="removeOperation(op)">삭제</button>
                </td>
              </tr>
              <tr v-if="!operations.length"><td colspan="6" class="sr-empty">API 가 없습니다.</td></tr>
            </tbody>
          </table>
        </div>
        <p class="ds-hint">스펙에서 온 API 는 스펙을 고친 뒤 「스펙 다시 읽기」로 갱신합니다. 직접 추가한 API 만 여기서 지울 수 있습니다.</p>
        <div v-if="queryState.operation_id" class="sr-query" data-testid="operation-query-result">
          <div class="ds-field-header">
            <label>조회 결과 · <code>{{ queryState.operation_id }}</code>
              <template v-if="queryState.result"> · HTTP {{ queryState.result.http_status ?? '?' }} · {{ queryState.result.latency_ms ?? '?' }}ms<span v-if="queryState.result.truncated"> · 잘림</span></template>
            </label>
            <button type="button" class="ds-btn-inline" @click="queryState.operation_id = ''">닫기</button>
          </div>
          <p v-if="queryState.loading" class="ds-hint">조회 중…</p>
          <p v-else-if="queryState.error" class="ds-hint sr-err">{{ queryState.error }}</p>
          <pre v-else class="sr-query-pre">{{ queryPreview }}</pre>
        </div>

        <form v-if="opForm.open" class="sr-opform" data-testid="operation-form" @submit.prevent="submitOperation">
          <div class="sr-row3">
            <div class="ds-field">
              <label>operationId</label>
              <input v-model="opForm.operation_id" type="text" placeholder="getWorkOrder" data-testid="operation-id" />
            </div>
            <div class="ds-field">
              <label>메서드</label>
              <select v-model="opForm.method" data-testid="operation-method">
                <option v-for="m in METHODS" :key="m" :value="m">{{ m }}</option>
              </select>
            </div>
            <div class="ds-field">
              <label>경로</label>
              <input v-model="opForm.path" type="text" placeholder="/work-orders/{id}" data-testid="operation-path" />
            </div>
          </div>
          <div class="ds-field">
            <label>설명</label>
            <input v-model="opForm.summary" type="text" placeholder="작업지시 한 건 조회" />
          </div>
          <div class="ds-field">
            <div class="ds-field-header">
              <label>파라미터</label>
              <button type="button" class="ds-btn-inline" @click="addParam">파라미터 추가</button>
            </div>
            <div v-for="(p, i) in opForm.parameters" :key="`p-${i}`" class="ds-condition-row">
              <input v-model="p.name" type="text" placeholder="id" />
              <select v-model="p.in">
                <option value="path">path</option>
                <option value="query">query</option>
                <option value="header">header</option>
              </select>
              <select v-model="p.type">
                <option value="string">string</option>
                <option value="integer">integer</option>
                <option value="number">number</option>
                <option value="boolean">boolean</option>
              </select>
              <label class="ds-inline-check"><input v-model="p.required" type="checkbox" /> 필수</label>
              <button type="button" class="ds-btn-inline danger" @click="opForm.parameters.splice(i, 1)">삭제</button>
            </div>
            <p v-if="pathParamsMissing.length" class="ds-hint">
              경로의 <code v-for="n in pathParamsMissing" :key="n">{{ '{' + n + '}' }}</code> 를 path 파라미터로 추가하세요.
              <button type="button" class="ds-btn-inline" @click="addMissingPathParams">자동 추가</button>
            </p>
          </div>
          <div class="ds-field">
            <label>요청 본문 (JSON Schema · 선택)</label>
            <textarea v-model="opForm.bodyText" rows="5" class="ds-sql" spellcheck="false"
                      placeholder='{"type": "object", "properties": {"reason": {"type": "string"}}, "required": ["reason"]}' />
          </div>
          <p v-if="opError" class="ds-message error">{{ opError }}</p>
          <footer class="ds-actions">
            <button type="submit" class="ds-btn primary" :disabled="busy || !opValid" data-testid="operation-submit">API 추가</button>
          </footer>
        </form>
      </div>
    </div>
  </div>
</template>

<script setup>
import { computed, onMounted, reactive, ref } from 'vue'
import { roleErrorMessage, useKineticApi } from './useKineticApi.js'

const METHODS = ['GET', 'POST', 'PUT', 'PATCH', 'DELETE']

const STEPS = [
  { no: 1, label: '기본 정보' },
  { no: 2, label: '프로토콜·스펙' },
  { no: 3, label: '환경·주소' },
  { no: 4, label: '인증' },
  { no: 5, label: '정책' },
  { no: 6, label: '연결 테스트·저장' },
]

// 계약 §8 icon 키 → 카드 모양. 「데이터소스」 카드처럼 그라데이션 머리 + 큰 아이콘.
const ICONS = {
  mes: { emoji: '🏭', label: 'MES', gradient: 'linear-gradient(135deg, #2563eb, #0ea5e9)' },
  cmms: { emoji: '🔧', label: 'CMMS', gradient: 'linear-gradient(135deg, #ea580c, #f59e0b)' },
  aps: { emoji: '📅', label: 'APS', gradient: 'linear-gradient(135deg, #7c3aed, #a855f7)' },
  erp: { emoji: '🏢', label: 'ERP', gradient: 'linear-gradient(135deg, #0f766e, #14b8a6)' },
  sap: { emoji: '💼', label: 'SAP', gradient: 'linear-gradient(135deg, #1d4ed8, #3b82f6)' },
  scm: { emoji: '🚚', label: 'SCM', gradient: 'linear-gradient(135deg, #b45309, #d97706)' },
  wms: { emoji: '📦', label: 'WMS', gradient: 'linear-gradient(135deg, #be123c, #f43f5e)' },
  generic: { emoji: '🔌', label: '기타', gradient: 'linear-gradient(135deg, #475569, #64748b)' },
}

const PROTOCOLS = [
  { value: 'rest', label: 'REST', hint: 'OpenAPI 3 · Swagger 2.0' },
  { value: 'odata', label: 'OData', hint: '$metadata' },
  { value: 'soap', label: 'SOAP', hint: 'WSDL · 어댑터 필요' },
  { value: 'grpc', label: 'gRPC', hint: '.proto · 어댑터 필요' },
  { value: 'graphql', label: 'GraphQL', hint: 'SDL · 어댑터 필요' },
  { value: 'db_procedure', label: 'DB 프로시저', hint: '어댑터 필요' },
  { value: 'async', label: '비동기 메시지', hint: 'AsyncAPI · 어댑터 필요' },
]
const EXECUTABLE_PROTOCOLS = ['rest', 'odata']

const SPEC_FORMAT_LABEL = {
  openapi3: 'OpenAPI 3',
  swagger2: 'Swagger 2.0',
  wsdl: 'WSDL',
  graphql_sdl: 'GraphQL SDL',
  proto: 'Protocol Buffers',
  asyncapi: 'AsyncAPI',
  odata_metadata: 'OData $metadata',
}
const SPEC_ACCEPT = '.json,.yaml,.yml,.wsdl,.xml,.proto,.graphql,.graphqls,.gql'

const props = defineProps({
  apiBase: { type: String, default: undefined },
})

const api = useKineticApi(props.apiBase)

const health = ref(null)
const identity = computed(() => health.value?.identity || null)
const isAdmin = computed(() => (identity.value?.roles || []).includes('kinetic_admin'))

const page = ref('grid')
const systems = ref([])
const loading = ref(false)
const busy = ref(false)
const banner = reactive({ text: '', error: false })
const healthByName = reactive({})

const selected = ref(null)
const operations = ref([])

const formMode = ref('')
const step = ref(1)
const formError = ref('')
const form = reactive(blankForm())
const fileInput = ref(null)
const dragOver = ref(false)
const testResult = ref(null)
const testError = ref('')

const opForm = reactive(blankOpForm())
const queryState = reactive({ operation_id: '', loading: false, error: '', result: null })
const queryPreview = computed(() => {
  const data = queryState.result?.data
  const shown = Array.isArray(data) && data.length > 20 ? [...data.slice(0, 20), `… 외 ${data.length - 20}건`] : data
  return JSON.stringify(shown, null, 2)
})

/** GET operation 을 바로 불러 본다 (계약 §9.2). 쓰기 operation 은 실행기가 거절한다. */
async function runQuery(op) {
  if (!selected.value) return
  Object.assign(queryState, { operation_id: op.operation_id, loading: true, error: '', result: null })
  try {
    queryState.result = await api.querySystem(selected.value.name, { operation_id: op.operation_id })
  } catch (e) {
    queryState.error = e.message
  } finally {
    queryState.loading = false
  }
}
const opError = ref('')

function blankForm() {
  return {
    name: '', display_name: '', description: '', owner_team: '', contact: '', tagsText: '', icon: 'generic',
    protocol: 'rest', specMode: 'file', spec_format: '', specText: '', specFileName: '', openapi_url: '',
    environments: [{ name: 'default', base_url: '' }], active_environment: 'default',
    auth_kind: 'none', api_key_in: 'header', auth_header: '', auth_query_param: '', auth_secret_env: '',
    token_url: '', client_id: '', client_secret_env: '', scopesText: '',
    login_body_text: '', username_field: 'loginId', username_env: '', password_field: 'password', password_env: '',
    token_path: 'token', scheme: 'Bearer',
    timeout_ms: 5000, retries: 2, health_path: '/health',
  }
}

function blankOpForm() {
  return { open: false, operation_id: '', method: 'POST', path: '', summary: '', parameters: [], bodyText: '' }
}

function notify(text, error = false) {
  banner.text = text
  banner.error = error
}

// ── 표시 도우미 ──────────────────────────────────────────────────────────
function iconOf(system) {
  return ICONS[system?.icon] || ICONS[guessIcon(system?.name || '')] || ICONS.generic
}
function guessIcon(name) {
  return Object.keys(ICONS).find((key) => key !== 'generic' && name.toLowerCase().includes(key)) || 'generic'
}
function protocolLabel(protocol) {
  return PROTOCOLS.find((p) => p.value === (protocol || 'rest'))?.label || protocol
}
function healthOf(name) {
  return healthByName[name] || null
}
function healthClass(name) {
  const s = healthOf(name)
  if (!s || s.loading) return 'unknown'
  return s.ok ? 'ok' : 'bad'
}
function healthMark(name) {
  const c = healthClass(name)
  return c === 'ok' ? '✓' : c === 'bad' ? '!' : '?'
}
function healthTitle(name) {
  const s = healthOf(name)
  if (!s) return '상태 미확인'
  if (s.loading) return '확인 중'
  if (s.ok) return `정상 · ${s.latency_ms ?? '?'}ms`
  return s.http_status ? `이상 · HTTP ${s.http_status}` : `응답 없음${s.error ? ` · ${s.error}` : ''}`
}
function formatTime(value) {
  if (!value) return ''
  const date = typeof value === 'number' ? new Date(value < 1e12 ? value * 1000 : value) : new Date(value)
  return Number.isNaN(date.getTime()) ? String(value) : date.toLocaleString()
}
function authLabel(s) {
  const auth = s.auth || {}
  const kind = auth.kind || s.auth_kind || 'none'
  if (kind === 'none') return '없음'
  if (kind === 'oauth2_client_credentials') {
    return `OAuth2 client credentials · ${auth.client_id || '?'} ← $${auth.client_secret_env || '?'} · ${auth.token_url || ''}`
  }
  if (kind === 'login_token') {
    const header = `${auth.header || 'Authorization'}: ${auth.scheme ?? 'Bearer'}`.trim()
    return `로그인 토큰 · ${auth.token_url || '?'} · ${auth.username_field || 'loginId'} ← $${auth.username_env || '?'}, ${auth.password_field || 'password'} ← $${auth.password_env || '?'} · 응답 ${auth.token_path || 'token'} → ${header}`
  }
  const env = auth.secret_env || s.auth_secret_env || '?'
  if (kind === 'basic') return `Basic ← $${env}`
  const where = auth.query_param ? `?${auth.query_param}` : (auth.header || s.auth_header || '(헤더)')
  return `${kind === 'bearer' ? 'Bearer' : 'API 키'} · ${where} ← $${env}`
}

// ── 단계 검증 ────────────────────────────────────────────────────────────
const nameValid = computed(() => /^[a-z0-9][a-z0-9-]*$/.test(form.name.trim()) && form.name.trim() !== 'routes')
const protocolExecutable = computed(() => EXECUTABLE_PROTOCOLS.includes(form.protocol))
const cleanEnvs = computed(() =>
  form.environments
    .map((e) => ({ name: e.name.trim(), base_url: e.base_url.trim() }))
    .filter((e) => e.name && /^https?:\/\//.test(e.base_url))
)
const envValid = computed(() =>
  cleanEnvs.value.length > 0 && cleanEnvs.value.some((e) => e.name === form.active_environment)
)
const activeBaseUrl = computed(() => cleanEnvs.value.find((e) => e.name === form.active_environment)?.base_url || '')
/** 환경변수 **이름**만 받는다 — 값(비밀번호 자체)을 적는 실수를 막는다. */
const ENV_NAME = /^[A-Za-z_][A-Za-z0-9_]*$/
const FIELD_NAME = /^[A-Za-z_][A-Za-z0-9_.-]*$/
function parseLoginBody() {
  const text = form.login_body_text.trim()
  if (!text) return { ok: true, value: null }
  try {
    const value = JSON.parse(text)
    if (!value || typeof value !== 'object' || Array.isArray(value)) return { ok: false }
    return { ok: true, value }
  } catch {
    return { ok: false }
  }
}
const loginTokenError = computed(() => {
  if (form.auth_kind !== 'login_token') return ''
  if (!/^https?:\/\//.test(form.token_url.trim())) return '로그인 URL 은 http(s) 주소여야 합니다.'
  if (!ENV_NAME.test(form.username_env.trim())) return '아이디 환경변수 이름을 적으세요 (영문·숫자·_ — 값이 아니라 이름).'
  if (!ENV_NAME.test(form.password_env.trim())) return '비밀번호 환경변수 이름을 적으세요 (영문·숫자·_ — 값이 아니라 이름).'
  for (const [label, value] of [['아이디 필드', form.username_field], ['비밀번호 필드', form.password_field], ['토큰 위치', form.token_path]]) {
    if (value.trim() && !FIELD_NAME.test(value.trim())) return `${label} '${value}' 은(는) 쓸 수 없습니다.`
  }
  if (!parseLoginBody().ok) return '로그인 본문 고정 필드는 JSON 객체여야 합니다.'
  return ''
})
const authValid = computed(() => {
  switch (form.auth_kind) {
    case 'api_key':
      return Boolean(form.auth_secret_env.trim() && (form.api_key_in === 'header' ? form.auth_header.trim() : form.auth_query_param.trim()))
    case 'basic':
    case 'bearer':
      return Boolean(form.auth_secret_env.trim())
    case 'oauth2_client_credentials':
      return Boolean(form.token_url.trim() && form.client_id.trim() && form.client_secret_env.trim())
    case 'login_token':
      return !loginTokenError.value
    default:
      return true
  }
})
function stepValid(no) {
  if (no === 1) return nameValid.value
  if (no === 2) return form.specMode === 'none' || (form.specMode === 'url' ? Boolean(form.openapi_url.trim()) : Boolean(form.specText))
  if (no === 3) return envValid.value
  if (no === 4) return authValid.value
  if (no === 5) return true
  return Boolean(testResult.value)
}
const formValid = computed(() => [1, 2, 3, 4].every(stepValid))

const specSummary = computed(() => {
  if (form.specMode === 'file') return form.specFileName ? `${form.specFileName} (${SPEC_FORMAT_LABEL[form.spec_format] || '자동 판별'})` : '파일 없음'
  if (form.specMode === 'url') return form.openapi_url || 'URL 없음'
  return '없음 — API 를 직접 추가'
})
const authSummary = computed(() => {
  const payload = authPayload()
  return authLabel({ auth: payload })
})

// ── 연결 테스트 결과 해석 (계약 §8 — 모양이 확정되지 않은 부분은 방어적으로 읽는다) ──
const testSpec = computed(() => {
  const r = testResult.value || {}
  const spec = r.spec || r.openapi || {}
  const count = spec.operations_count ?? (Array.isArray(spec.operations) ? spec.operations.length : spec.operations) ?? r.operations_count
  if (spec.error || r.spec_error) return { ok: false, text: `해석 실패: ${spec.error || r.spec_error}` }
  if (form.specMode === 'none') return { ok: true, text: '스펙 없음 — 저장 뒤 API 를 직접 추가합니다' }
  if (count === undefined || count === null) return { ok: false, text: '결과에 operation 수가 없습니다' }
  return { ok: Number(count) > 0, text: `operation ${count}개${spec.format ? ` · ${SPEC_FORMAT_LABEL[spec.format] || spec.format}` : ''}${spec.converted_from ? ` (${spec.converted_from} 에서 변환)` : ''}` }
})
const testOps = computed(() => {
  const r = testResult.value || {}
  const ops = (r.spec && Array.isArray(r.spec.operations) && r.spec.operations) || (Array.isArray(r.operations) && r.operations) || []
  return ops
})
const testHealth = computed(() => {
  const h = (testResult.value || {}).health
  if (!h) return { ok: false, text: form.health_path ? '결과 없음' : '헬스 경로 없음' }
  if (h.ok) return { ok: true, text: `정상 · HTTP ${h.http_status ?? '?'} · ${h.latency_ms ?? '?'}ms` }
  return { ok: false, text: h.error || (h.http_status ? `HTTP ${h.http_status}` : '응답 없음') }
})
const testMissing = computed(() => {
  const r = testResult.value || {}
  return r.missing_env || r.auth?.missing_env || []
})

// ── 목록·상세 ────────────────────────────────────────────────────────────
async function checkHealth(name) {
  healthByName[name] = { loading: true }
  try {
    healthByName[name] = await api.systemHealth(name)
  } catch (e) {
    healthByName[name] = { ok: false, error: e.message, http_status: e.status && e.status !== 503 ? e.status : 0 }
  }
}

async function loadSystems() {
  loading.value = true
  try {
    systems.value = await api.listSystems()
    for (const s of systems.value) checkHealth(s.name)
  } catch (e) {
    systems.value = []
    notify(e.message, true)
  } finally {
    loading.value = false
  }
}

function goGrid() {
  page.value = 'grid'
  formMode.value = ''
}

async function openDetail(name) {
  opForm.open = false
  queryState.operation_id = ''
  try {
    const detail = await api.getSystem(name)
    selected.value = detail
    operations.value = Array.isArray(detail.operations) ? detail.operations : await api.listOperations(name)
    page.value = 'detail'
    if (!healthByName[name]) checkHealth(name)
  } catch (e) {
    notify(e.message, true)
  }
}

// ── 등록·편집 ────────────────────────────────────────────────────────────
function openRegister() {
  Object.assign(form, blankForm())
  formError.value = ''
  testResult.value = null
  testError.value = ''
  formMode.value = 'create'
  step.value = 1
  page.value = 'form'
}

function openEdit() {
  const s = selected.value
  if (!s) return
  const auth = s.auth || {}
  const envs = (s.environments || []).length ? s.environments : [{ name: s.active_environment || 'default', base_url: s.base_url || '' }]
  Object.assign(form, blankForm(), {
    name: s.name,
    display_name: s.display_name || '',
    description: s.description || '',
    owner_team: s.owner_team || '',
    contact: s.contact || '',
    tagsText: (s.tags || []).join(', '),
    icon: s.icon || guessIcon(s.name),
    protocol: s.protocol || 'rest',
    specMode: s.openapi_url ? 'url' : 'none',
    spec_format: s.spec_format || '',
    openapi_url: s.openapi_url || '',
    environments: envs.map((e) => ({ name: e.name, base_url: e.base_url })),
    active_environment: s.active_environment || envs[0].name,
    auth_kind: auth.kind || s.auth_kind || 'none',
    api_key_in: auth.query_param ? 'query' : 'header',
    auth_header: auth.header || s.auth_header || '',
    auth_query_param: auth.query_param || '',
    auth_secret_env: auth.secret_env || s.auth_secret_env || '',
    token_url: auth.token_url || '',
    client_id: auth.client_id || '',
    client_secret_env: auth.client_secret_env || '',
    scopesText: (auth.scopes || []).join(' '),
    login_body_text: auth.login_body && typeof auth.login_body === 'object' ? JSON.stringify(auth.login_body) : '',
    username_field: auth.username_field || 'loginId',
    username_env: auth.username_env || '',
    password_field: auth.password_field || 'password',
    password_env: auth.password_env || '',
    token_path: auth.token_path || 'token',
    scheme: auth.scheme ?? 'Bearer',
    timeout_ms: s.timeout_ms || 5000,
    retries: s.retries ?? 2,
    health_path: s.health_path || '',
  })
  formError.value = ''
  testResult.value = null
  testError.value = ''
  formMode.value = 'edit'
  step.value = 1
  page.value = 'form'
}

function removeEnv(index) {
  const [gone] = form.environments.splice(index, 1)
  if (gone && gone.name === form.active_environment) form.active_environment = form.environments[0]?.name || ''
}

/** 스펙 원문에서 형식을 짐작한다. 틀려도 실행기가 다시 판정한다 — 화면 표시와 기본값용. */
function detectSpecFormat(text, filename) {
  const lower = filename.toLowerCase()
  if (lower.endsWith('.proto')) return 'proto'
  if (/\.(graphql|graphqls|gql)$/.test(lower)) return 'graphql_sdl'
  if (lower.endsWith('.wsdl') || /<(wsdl:)?definitions[\s>]/.test(text)) return 'wsdl'
  if (/<edmx:Edmx/.test(text)) return 'odata_metadata'
  try {
    const doc = JSON.parse(text)
    if (doc.swagger) return 'swagger2'
    if (doc.openapi) return 'openapi3'
    if (doc.asyncapi) return 'asyncapi'
  } catch {
    if (/^\s*swagger\s*:/m.test(text)) return 'swagger2'
    if (/^\s*openapi\s*:/m.test(text)) return 'openapi3'
    if (/^\s*asyncapi\s*:/m.test(text)) return 'asyncapi'
  }
  return ''
}

const PROTOCOL_BY_FORMAT = { wsdl: 'soap', proto: 'grpc', graphql_sdl: 'graphql', asyncapi: 'async', odata_metadata: 'odata' }

async function readSpecFile(file) {
  if (!file) return
  const text = await file.text()
  form.specText = text
  form.specFileName = file.name
  form.spec_format = detectSpecFormat(text, file.name)
  const proto = PROTOCOL_BY_FORMAT[form.spec_format]
  if (proto && formMode.value === 'create') form.protocol = proto
  testResult.value = null
}

function onDrop(event) {
  dragOver.value = false
  readSpecFile(event.dataTransfer?.files?.[0])
}

function onFile(event) {
  readSpecFile(event.target.files?.[0])
  event.target.value = ''
}

function authPayload() {
  const kind = form.auth_kind
  if (kind === 'none') return { kind }
  if (kind === 'api_key') {
    return form.api_key_in === 'header'
      ? { kind, header: form.auth_header.trim(), secret_env: form.auth_secret_env.trim() }
      : { kind, query_param: form.auth_query_param.trim(), secret_env: form.auth_secret_env.trim() }
  }
  if (kind === 'basic') return { kind, secret_env: form.auth_secret_env.trim() }
  if (kind === 'bearer') return { kind, header: form.auth_header.trim() || 'Authorization', secret_env: form.auth_secret_env.trim() }
  if (kind === 'login_token') {
    const body = parseLoginBody().value
    return {
      kind,
      token_url: form.token_url.trim(),
      ...(body ? { login_body: body } : {}),
      username_field: form.username_field.trim() || 'loginId',
      username_env: form.username_env.trim(),
      password_field: form.password_field.trim() || 'password',
      password_env: form.password_env.trim(),
      token_path: form.token_path.trim() || 'token',
      header: form.auth_header.trim() || 'Authorization',
      scheme: form.scheme.trim(),
    }
  }
  return {
    kind,
    token_url: form.token_url.trim(),
    client_id: form.client_id.trim(),
    client_secret_env: form.client_secret_env.trim(),
    scopes: form.scopesText.split(/[\s,]+/).map((s) => s.trim()).filter(Boolean),
  }
}

function systemPayload() {
  const body = {
    name: form.name.trim(),
    display_name: form.display_name.trim(),
    description: form.description.trim(),
    owner_team: form.owner_team.trim(),
    contact: form.contact.trim(),
    tags: form.tagsText.split(',').map((t) => t.trim()).filter(Boolean),
    icon: form.icon,
    protocol: form.protocol,
    environments: cleanEnvs.value,
    active_environment: form.active_environment,
    base_url: activeBaseUrl.value,
    auth: authPayload(),
    timeout_ms: Number(form.timeout_ms) || undefined,
    retries: Number.isFinite(Number(form.retries)) ? Number(form.retries) : undefined,
    health_path: form.health_path.trim(),
  }
  if (form.spec_format) body.spec_format = form.spec_format
  if (form.specMode === 'url' && form.openapi_url.trim()) body.openapi_url = form.openapi_url.trim()
  if (form.specMode === 'file' && form.specText) body.openapi_text = form.specText
  return body
}

async function runTest() {
  testError.value = ''
  testResult.value = null
  busy.value = true
  try {
    testResult.value = await api.testSystem(systemPayload())
  } catch (e) {
    testError.value = [404, 405].includes(e.status)
      ? `실행기가 연결 테스트(POST /systems/test)를 아직 지원하지 않습니다. 저장은 할 수 있습니다. (${e.message})`
      : roleErrorMessage(e, 'kinetic_admin')
  } finally {
    busy.value = false
  }
}

async function submitForm() {
  formError.value = ''
  busy.value = true
  try {
    const body = systemPayload()
    if (formMode.value === 'create') {
      const saved = await api.registerSystem(body)
      notify(`시스템 '${saved.display_name || saved.name || body.name}' 을(를) 등록했습니다 — API ${saved.operations_count ?? '?'}개.`
        + (saved.adapter_required || saved.executable === false ? ' 실행 어댑터가 필요해 액션 실행은 거부됩니다.' : ''))
      await loadSystems()
      await openDetail(body.name)
    } else {
      const { name, protocol, openapi_text: _text, ...patch } = body
      void protocol
      void _text
      const urlChanged = Boolean(patch.openapi_url) && patch.openapi_url !== (selected.value?.openapi_url || '')
      await api.updateSystem(name, patch)
      // PATCH 는 openapi_url 을 저장만 한다 — 바뀌었으면 다시 읽는다.
      if (urlChanged) await api.refreshSystem(name)
      notify(`'${name}' 을(를) 저장했습니다.`)
      await loadSystems()
      await openDetail(name)
    }
    formMode.value = ''
  } catch (e) {
    formError.value = roleErrorMessage(e, 'kinetic_admin')
  } finally {
    busy.value = false
  }
}

async function refreshSpec() {
  const name = selected.value?.name
  if (!name) return
  busy.value = true
  try {
    const saved = await api.refreshSystem(name)
    notify(`'${name}' 의 스펙을 다시 읽었습니다 — API ${saved.operations_count ?? '?'}개 (직접 추가한 API 는 유지).`)
    await loadSystems()
    await openDetail(name)
  } catch (e) {
    notify(roleErrorMessage(e, 'kinetic_admin'), true)
  } finally {
    busy.value = false
  }
}

async function removeSystem() {
  const name = selected.value?.name
  if (!name) return
  if (!window.confirm(`시스템 '${name}' 을(를) 레지스트리에서 지울까요?\n이 시스템을 쓰는 발행된 액션은 실행이 실패하게 됩니다.`)) return
  busy.value = true
  try {
    const result = await api.deleteSystem(name)
    const usedBy = result?.used_by || []
    notify(
      usedBy.length
        ? `'${name}' 을(를) 지웠습니다. 주의 — 이 시스템을 쓰던 액션: ${usedBy.join(', ')}. 액션 단계를 고치고 다시 발행하세요.`
        : `'${name}' 을(를) 지웠습니다.`,
      usedBy.length > 0,
    )
    selected.value = null
    page.value = 'grid'
    await loadSystems()
  } catch (e) {
    notify(roleErrorMessage(e, 'kinetic_admin'), true)
  } finally {
    busy.value = false
  }
}

// ── 수동 API ─────────────────────────────────────────────────────────────
const opValid = computed(() => Boolean(opForm.operation_id.trim() && opForm.path.trim().startsWith('/')))
const pathParamsMissing = computed(() => {
  const names = [...opForm.path.matchAll(/\{([^}]+)\}/g)].map((m) => m[1])
  return names.filter((n) => !opForm.parameters.some((p) => p.in === 'path' && p.name === n))
})

function toggleOpForm() {
  const open = !opForm.open
  Object.assign(opForm, blankOpForm(), { open })
  opError.value = ''
}

function addParam() {
  opForm.parameters.push({ name: '', in: 'path', type: 'string', required: true })
}

function addMissingPathParams() {
  for (const name of pathParamsMissing.value) opForm.parameters.push({ name, in: 'path', type: 'string', required: true })
}

async function submitOperation() {
  const name = selected.value?.name
  if (!name) return
  opError.value = ''
  let body = null
  if (opForm.bodyText.trim()) {
    try {
      body = JSON.parse(opForm.bodyText)
    } catch (e) {
      opError.value = `요청 본문 JSON 오류: ${e.message}`
      return
    }
  }
  const payload = {
    operation_id: opForm.operation_id.trim(),
    method: opForm.method,
    path: opForm.path.trim(),
    summary: opForm.summary.trim(),
    parameters: opForm.parameters
      .filter((p) => p.name.trim())
      .map((p) => ({ name: p.name.trim(), in: p.in, required: Boolean(p.required) || p.in === 'path', schema: { type: p.type } })),
    request_body_schema: body,
  }
  busy.value = true
  try {
    await api.addOperation(name, payload)
    notify(`API '${payload.operation_id}' 을(를) 추가했습니다.`)
    Object.assign(opForm, blankOpForm())
    await openDetail(name)
    loadSystems()
  } catch (e) {
    opError.value = roleErrorMessage(e, 'kinetic_admin')
  } finally {
    busy.value = false
  }
}

async function removeOperation(op) {
  const name = selected.value?.name
  if (!name) return
  if (!window.confirm(`API '${op.operation_id}' 을(를) 지울까요?`)) return
  busy.value = true
  try {
    await api.deleteOperation(name, op.operation_id)
    notify(`API '${op.operation_id}' 을(를) 지웠습니다.`)
    await openDetail(name)
    loadSystems()
  } catch (e) {
    notify(e.status === 409 ? `스펙에서 온 API 는 지울 수 없습니다 — 스펙을 고치고 다시 읽으세요. (${e.message})` : roleErrorMessage(e, 'kinetic_admin'), true)
  } finally {
    busy.value = false
  }
}

onMounted(async () => {
  api.health().then((h) => { health.value = h }).catch(() => {})
  await loadSystems()
})
</script>

<style scoped>
.sr-root {
  display: flex;
  flex-direction: column;
  min-height: 0;
  height: 100%;
  background: var(--bg);
  color: var(--text);
  overflow: hidden;
}
.sr-bar {
  display: flex;
  align-items: center;
  gap: 10px;
  padding: 12px 20px;
  border-bottom: 1px solid var(--border);
  background: var(--surface);
  flex-wrap: wrap;
}
.sr-title { margin: 0; font-size: 1.05rem; }
.sr-sub { font-size: 0.78rem; color: var(--text-muted); }
.sr-spacer { flex: 1; }
.sr-identity {
  font-size: 0.74rem;
  padding: 2px 10px;
  border-radius: 10px;
  border: 1px solid var(--green);
  color: var(--green);
}
.sr-identity.warn { border-color: var(--yellow); color: var(--yellow); }
.sr-banner { margin: 10px 20px 0; }
.sr-scroll { flex: 1; min-height: 0; overflow: auto; padding: 18px 20px 24px; }
.sr-empty { color: var(--text-muted); text-align: center; padding: 16px; }
.sr-err { color: #d1242f; }

/* ── 카드 격자 (데이터소스 카드와 같은 문법) ── */
.sr-grid-cards {
  display: grid;
  grid-template-columns: repeat(auto-fill, minmax(250px, 1fr));
  gap: 16px;
}
.sr-card-item {
  position: relative;
  overflow: hidden;
  background: var(--surface);
  border: 1px solid var(--border);
  border-radius: 16px;
  cursor: pointer;
  transition: transform 0.15s, box-shadow 0.15s, border-color 0.15s;
  text-align: left;
  color: var(--text);
  padding: 0;
  font: inherit;
}
.sr-card-item:hover {
  transform: translateY(-2px);
  border-color: var(--accent);
  box-shadow: 0 8px 20px rgba(0, 0, 0, 0.12);
}
.sr-card-header {
  position: relative;
  display: flex;
  align-items: flex-start;
  min-height: 80px;
  padding: 16px;
}
.sr-card-icon { font-size: 2.5rem; filter: drop-shadow(0 2px 4px rgba(0, 0, 0, 0.2)); }
.sr-proto {
  position: absolute;
  left: 16px;
  bottom: 8px;
  margin-left: 52px;
  font-size: 0.66rem;
  font-weight: 700;
  letter-spacing: 0.05em;
  padding: 1px 8px;
  border-radius: 8px;
  background: rgba(255, 255, 255, 0.85);
  color: #1f2937;
}
.sr-dot {
  position: absolute;
  top: 10px;
  right: 10px;
  width: 22px;
  height: 22px;
  border-radius: 50%;
  display: flex;
  align-items: center;
  justify-content: center;
  font-size: 0.72rem;
  font-weight: 700;
  color: #fff;
  border: 2px solid rgba(255, 255, 255, 0.7);
}
.sr-dot.inline { position: static; width: 18px; height: 18px; border: none; }
.sr-dot.ok { background: #16a34a; }
.sr-dot.bad { background: #dc2626; }
.sr-dot.unknown { background: #94a3b8; }
.sr-card-body { padding: 14px 16px 16px; display: flex; flex-direction: column; gap: 4px; }
.sr-card-name { margin: 0; font-size: 1.02rem; font-weight: 600; }
.sr-card-slug { font-family: monospace; font-size: 0.72rem; color: var(--text-muted); }
.sr-card-desc { margin: 4px 0 0; font-size: 0.78rem; color: var(--text-muted); line-height: 1.4; }
.sr-card-meta { display: flex; gap: 6px; align-items: center; font-size: 0.74rem; color: var(--text-muted); margin-top: 6px; flex-wrap: wrap; }
.sr-adapter {
  font-size: 0.66rem;
  padding: 1px 7px;
  border-radius: 8px;
  border: 1px solid var(--yellow);
  color: var(--yellow);
  margin-left: 4px;
}
.sr-tags { display: flex; gap: 4px; flex-wrap: wrap; margin-top: 4px; }
.sr-tag {
  font-size: 0.66rem;
  padding: 0 7px;
  border-radius: 8px;
  background: var(--surface2);
  border: 1px solid var(--border);
  margin-right: 3px;
}
.sr-card-add {
  min-height: 190px;
  display: flex;
  flex-direction: column;
  align-items: center;
  justify-content: center;
  gap: 6px;
  border-style: dashed;
  background: transparent;
  color: var(--text-muted);
}
.sr-add-plus { font-size: 2.2rem; line-height: 1; }
.sr-add-sub { font-size: 0.7rem; }

/* ── 등록 단계 ── */
.sr-wizard {
  display: grid;
  grid-template-columns: 200px minmax(0, 760px);
  gap: 20px;
  align-items: start;
}
.sr-steps { display: flex; flex-direction: column; gap: 4px; position: sticky; top: 0; }
.sr-step {
  display: flex;
  align-items: center;
  gap: 8px;
  padding: 8px 10px;
  border-radius: 8px;
  border: 1px solid transparent;
  background: transparent;
  color: var(--text-muted);
  font: inherit;
  font-size: 0.82rem;
  text-align: left;
  cursor: pointer;
}
.sr-step.current { background: var(--surface); border-color: var(--accent); color: var(--text); font-weight: 600; }
.sr-step.done { color: var(--green); }
.sr-step-no {
  width: 22px;
  height: 22px;
  border-radius: 50%;
  display: inline-flex;
  align-items: center;
  justify-content: center;
  background: var(--surface2);
  font-size: 0.72rem;
  font-weight: 700;
}
.sr-pane {
  border: 1px solid var(--border);
  border-radius: 12px;
  background: var(--surface);
  padding: 18px 20px;
  display: flex;
  flex-direction: column;
  gap: 12px;
}
.sr-pane h3 { margin: 0 0 4px; font-size: 0.98rem; }
.sr-row2 { display: grid; grid-template-columns: 1fr 1fr; gap: 10px; }
.sr-query { margin-top: 10px; }
.sr-query-pre { max-height: 280px; overflow: auto; font-size: 12px; background: #f6f8fa; border-radius: 6px; padding: 8px; margin: 4px 0 0; }
.sr-row3 { display: grid; grid-template-columns: 1fr 1fr 1fr; gap: 10px; }
.sr-radio { display: flex; gap: 14px; flex-wrap: wrap; margin-bottom: 4px; }
.sr-input {
  background: var(--bg);
  border: 1px solid var(--border);
  border-radius: 5px;
  color: var(--text);
  font-size: 0.78rem;
  padding: 4px 7px;
  width: 100%;
}
.sr-icon-picker { display: flex; gap: 8px; flex-wrap: wrap; }
.sr-icon-opt {
  width: 68px;
  height: 64px;
  border-radius: 12px;
  border: 2px solid transparent;
  display: flex;
  flex-direction: column;
  align-items: center;
  justify-content: center;
  gap: 2px;
  cursor: pointer;
  color: #fff;
  font-size: 1.5rem;
  opacity: 0.7;
}
.sr-icon-opt small { font-size: 0.62rem; font-weight: 700; }
.sr-icon-opt.active { border-color: var(--text); opacity: 1; box-shadow: 0 0 0 2px var(--accent); }
.sr-proto-picker { display: grid; grid-template-columns: repeat(auto-fill, minmax(150px, 1fr)); gap: 8px; }
.sr-proto-opt {
  display: flex;
  flex-direction: column;
  gap: 2px;
  padding: 8px 10px;
  border: 1px solid var(--border);
  border-radius: 8px;
  cursor: pointer;
  font-size: 0.8rem;
}
.sr-proto-opt input { display: none; }
.sr-proto-opt small { color: var(--text-muted); font-size: 0.68rem; }
.sr-proto-opt.active { border-color: var(--accent); background: var(--surface2); }
.sr-drop {
  border: 2px dashed var(--border);
  border-radius: 10px;
  padding: 22px;
  display: flex;
  flex-direction: column;
  align-items: center;
  gap: 4px;
  cursor: pointer;
  font-size: 0.84rem;
}
.sr-drop.over { border-color: var(--accent); background: var(--surface2); }
.sr-drop-sub { font-size: 0.72rem; color: var(--text-muted); }
.sr-env-name { flex: 0 0 120px !important; }
.sr-secret-note {
  margin: 0;
  font-size: 0.76rem;
  padding: 8px 10px;
  border-radius: 8px;
  background: var(--surface2);
  border: 1px solid var(--border);
}
.sr-wizard-foot { display: flex; gap: 8px; border-top: 1px solid var(--border); padding-top: 12px; }
.sr-test { display: flex; flex-direction: column; gap: 6px; font-size: 0.8rem; }
.sr-test-row { display: flex; gap: 10px; padding: 6px 10px; border-radius: 8px; border: 1px solid var(--border); }
.sr-test-row b { flex: 0 0 70px; }
.sr-test-row.ok { border-color: var(--green); }
.sr-test-row.bad { border-color: #d1242f; }
.sr-test-ops { margin: 0; padding-left: 18px; font-size: 0.76rem; line-height: 1.7; }
.sr-test pre { font-size: 0.7rem; max-height: 220px; overflow: auto; background: var(--bg); padding: 6px 8px; border-radius: 6px; }

/* ── 상세 ── */
.sr-detail {
  max-width: 1100px;
  display: flex;
  flex-direction: column;
  gap: 12px;
}
.sr-detail-head { display: flex; align-items: center; gap: 12px; flex-wrap: wrap; }
.sr-detail-head h3 { margin: 0; font-size: 1.1rem; }
.sr-detail-icon {
  width: 56px;
  height: 56px;
  border-radius: 14px;
  display: flex;
  align-items: center;
  justify-content: center;
  font-size: 1.9rem;
}
.sr-slug { font-size: 0.74rem; color: var(--text-muted); font-weight: 400; }
.sr-detail-badges { display: flex; gap: 6px; align-items: center; margin-top: 4px; font-size: 0.74rem; }
.sr-badge {
  font-size: 0.66rem;
  font-weight: 700;
  padding: 1px 8px;
  border-radius: 8px;
  background: var(--surface2);
  border: 1px solid var(--border);
}
.sr-health-text { color: var(--text-muted); }
.sr-desc-full { margin: 0; font-size: 0.84rem; color: var(--text-muted); }
.sr-info {
  display: grid;
  grid-template-columns: 100px 1fr;
  gap: 5px 12px;
  margin: 0;
  font-size: 0.8rem;
}
.sr-info dt { color: var(--text-muted); }
.sr-info dd { margin: 0; word-break: break-all; }
.sr-env-chip { margin-right: 10px; }
.sr-ops-head { margin-top: 6px; }
.sr-opform {
  border: 1px dashed var(--border);
  border-radius: 10px;
  padding: 12px;
  display: flex;
  flex-direction: column;
  gap: 8px;
}
.sr-method {
  font-size: 0.68rem;
  font-weight: 700;
  padding: 1px 6px;
  border-radius: 4px;
  background: var(--surface2);
}
.sr-method.m-get { color: var(--green); }
.sr-method.m-post { color: var(--accent); }
.sr-method.m-delete { color: #d1242f; }
.sr-source { font-size: 0.7rem; color: var(--text-muted); }
.sr-source.manual { color: var(--yellow); }
@media (max-width: 900px) {
  .sr-wizard { grid-template-columns: 1fr; }
  .sr-steps { flex-direction: row; flex-wrap: wrap; position: static; }
  .sr-row2, .sr-row3 { grid-template-columns: 1fr; }
}
</style>
