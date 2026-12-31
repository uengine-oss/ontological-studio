<template>
  <div class="fds">
    <!-- ── left: data sources + the virtual graph ── -->
    <aside class="fds-side">
      <header class="fds-side-head">
        <h2>Data fabric</h2>
        <button class="fds-btn fds-btn-icon" title="데이터소스 연결" @click="openConnect">
          <LiteIcon name="plus" />
        </button>
      </header>
      <p v-if="onNeo4j" class="fds-side-graph">그래프 저장소 <b>Neo4j</b> · 데이터베이스 <b>{{ overview.graph }}</b></p>
      <p v-else class="fds-side-graph">그래프 <b>{{ overview.graph || '…' }}</b> · Ontological</p>

      <h3>데이터소스 <span class="fds-count">{{ overview.datasources.length }}</span></h3>
      <div v-if="loading && !overview.datasources.length" class="fds-side-note">불러오는 중…</div>
      <div v-else-if="!overview.datasources.length" class="fds-side-note">
        연결된 데이터소스가 없습니다.
        <button class="fds-linkbtn" @click="openConnect">연결하기</button>
      </div>
      <button
        v-for="ds in overview.datasources"
        :key="ds.name"
        class="fds-ds"
        :class="{ active: sel.kind === 'ds' && sel.name === ds.name }"
        @click="selectDatasource(ds.name)"
      >
        <LiteIcon name="datasources" class="fds-ds-icon" />
        <span class="fds-ds-body">
          <span class="fds-ds-name">{{ ds.name }} <span class="fds-tag">{{ ds.engine }}</span></span>
          <span class="fds-ds-meta">{{ ds.host }} · 테이블 {{ ds.table_count }}<template v-if="!onNeo4j"> · 노드 {{ nodesOf(ds.name).length }}</template></span>
        </span>
      </button>

      <template v-if="loadList.length">
        <h3>Neo4j 적재</h3>
        <button
          v-for="o in loadList"
          :key="o.mapping"
          class="fds-ds"
          :class="{ active: sel.kind === 'load' && sel.name === o.mapping }"
          @click="selectLoad(o.mapping)"
        >
          <LiteIcon name="download" class="fds-ds-icon" />
          <span class="fds-ds-body">
            <span class="fds-ds-name">{{ o.name }}</span>
            <span class="fds-ds-meta">클래스 {{ o.classes.length }} · 적재됨 {{ o.classes.filter((c) => c.loaded?.at).length }}</span>
          </span>
        </button>
      </template>

      <h3 v-if="!onNeo4j">가상 그래프</h3>
      <button
        v-for="g in graphList"
        :key="g"
        class="fds-ds"
        :class="{ active: sel.kind === 'graph' && sel.name === g }"
        @click="selectGraph(g)"
      >
        <LiteIcon name="fabric" class="fds-ds-icon" />
        <span class="fds-ds-body">
          <span class="fds-ds-name">{{ g }} <span v-if="g === overview.graph" class="fds-tag fds-tag-dim">Studio</span><span v-else-if="g === overview.sample_graph" class="fds-tag fds-tag-dim">예제</span></span>
          <span class="fds-ds-meta">노드 {{ nodesIn(g).length }} · 관계 {{ relsIn(g).length }}</span>
        </span>
      </button>

      <div class="fds-side-foot">
        <p v-if="onNeo4j">테이블은 조회할 때마다 원천에서 읽습니다. 온톨로지 클래스에 테이블을 바인딩하면 질의와 액션에서 사용할 수 있고, 발행한 뒤에는 Neo4j에 적재할 수 있습니다.</p>
        <p v-else>데이터는 복사하지 않습니다. 가상 노드는 질의할 때마다 원천을 그 자리에서 읽습니다.</p>
        <button v-if="!onNeo4j" class="fds-linkbtn" @click="openPortal">
          Ontological Portal 에서 질의 <LiteIcon name="external" class="fds-inline-icon" />
        </button>
      </div>
    </aside>

    <!-- ── main ── -->
    <main class="fds-main">
      <div v-if="loadError" class="fds-err fds-err-top">
        <LiteIcon name="alert" class="fds-inline-icon" /> {{ loadError }}
        <button class="fds-btn" @click="reload">다시 시도</button>
      </div>

      <!-- datasource -->
      <template v-if="sel.kind === 'ds' && currentDs">
        <header class="fds-head">
          <div class="fds-head-text">
            <div class="fds-kicker">Datasource</div>
            <h1>{{ currentDs.name }} <span class="fds-tag">{{ currentDs.engine }}</span></h1>
            <div class="fds-sub">{{ currentDs.host }} · 테이블 {{ tables.length }}<template v-if="!onNeo4j"> · 가상 노드 {{ nodesOf(currentDs.name).length }}</template></div>
          </div>
          <div class="fds-head-actions">
            <button class="fds-btn" :disabled="busy" title="REFRESH DATASOURCE — 원천에 새로 생긴 테이블을 가져옵니다" @click="refreshDatasource">
              <LiteIcon name="refresh" class="fds-inline-icon" /> 테이블 다시 읽기
            </button>
            <ConfirmButton
              label="연결 해제"
              confirm-label="해제"
              :hint="`DROP DATASOURCE ${currentDs.name}`"
              :disabled="busy"
              @confirm="dropDatasource"
            />
          </div>
        </header>
        <div v-if="actionError" class="fds-banner" role="alert">
          <LiteIcon name="alert" class="fds-inline-icon" />
          <div class="fds-banner-body">
            <b>{{ friendly(actionError) }}</b>
            <code v-if="friendly(actionError) !== actionError">{{ actionError }}</code>
          </div>
          <button class="fds-btn fds-btn-icon fds-btn-sm" title="닫기" @click="actionError = ''"><LiteIcon name="close" /></button>
        </div>

        <div class="fds-split">
          <section class="fds-tables">
            <div class="fds-search">
              <LiteIcon name="search" class="fds-inline-icon" />
              <input v-model="tableFilter" placeholder="테이블 찾기" spellcheck="false" />
            </div>
            <div v-if="tablesLoading" class="fds-side-note">불러오는 중…</div>
            <button
              v-for="t in filteredTables"
              :key="t.name"
              class="fds-table"
              :class="{ active: currentTable && currentTable.name === t.name }"
              @click="selectTable(t.name)"
            >
              <LiteIcon name="table" class="fds-inline-icon" />
              <span class="fds-table-name">{{ t.name }}</span>
              <span class="fds-table-cols">{{ t.column_count }}</span>
              <span v-if="t.virtual_node" class="fds-node-chip" :title="`가상 노드 :${t.virtual_node}`">:{{ t.virtual_node }}</span>
            </button>
          </section>

          <section v-if="currentTable" class="fds-detail">
            <div class="fds-card">
              <header class="fds-card-head">
                <span class="fds-mono fds-card-title">{{ currentDs.name }}.{{ currentTable.name }}</span>
                <span v-if="currentTable.virtual_node" class="fds-node-chip">가상 노드 :{{ currentTable.virtual_node }}</span>
                <span v-else-if="!onNeo4j" class="fds-tag fds-tag-dim">노출 안 됨</span>
              </header>
              <div v-if="columnsLoading" class="fds-empty">컬럼을 읽는 중…</div>
              <table v-else class="fds-grid">
                <thead><tr><th>컬럼</th><th>타입</th><th>제약</th><th></th></tr></thead>
                <tbody>
                  <tr v-for="c in columns" :key="c.name">
                    <td class="fds-mono">{{ c.name }}</td>
                    <td class="fds-mono fds-type">{{ c.type }}</td>
                    <td class="fds-mono fds-dim">{{ c.nullable ? '' : 'NOT NULL' }}</td>
                    <td><span v-if="c.primary_key" class="fds-key" title="가상 노드의 KEY"><LiteIcon name="key" class="fds-inline-icon" />KEY</span></td>
                  </tr>
                </tbody>
              </table>
            </div>

            <!-- mapped: preview -->
            <div v-if="currentTable.virtual_node || onNeo4j" class="fds-card">
              <header class="fds-card-head">
                <span class="fds-card-label">미리보기</span>
                <code class="fds-code-inline">{{ previewCypher }}</code>
                <span v-if="primaryGraph" class="fds-tag">그래프 {{ primaryGraph }}</span>
                <button class="fds-btn fds-btn-icon" title="문장 복사" @click="copy(previewCypher)"><LiteIcon name="copy" /></button>
                <span class="fds-grow"></span>
                <ConfirmButton
                  v-if="!onNeo4j"
                  label="노출 해제"
                  confirm-label="해제"
                  :hint="`DROP VIRTUAL NODE ${primaryNode} IN ${primaryGraph}`"
                  :disabled="busy"
                  @confirm="dropVirtualNode(primaryNode, primaryGraph)"
                />
              </header>
              <div v-if="previewLoading" class="fds-empty">원천을 읽는 중…</div>
              <div v-else-if="!preview.rows.length" class="fds-empty">{{ preview.note || '행이 없습니다.' }}</div>
              <div v-else class="fds-rows-wrap">
                <table class="fds-rows">
                  <thead><tr><th v-for="c in preview.columns" :key="c">{{ c }}</th></tr></thead>
                  <tbody>
                    <tr v-for="(r, i) in preview.rows" :key="i">
                      <td v-for="(v, j) in r" :key="j" :class="cellClass(v)">{{ v === null ? 'null' : v }}</td>
                    </tr>
                  </tbody>
                </table>
              </div>
              <footer class="fds-card-foot">{{ preview.rows.length }}행 · {{ onNeo4j ? '데이터 패브릭' : 'Bolt → Ontological' }} → {{ fdwOf(currentDs) }} → 원천</footer>
            </div>

            <!-- not mapped: expose as a virtual node -->
            <div v-else class="fds-card fds-card-accent">
              <header class="fds-card-head">
                <LiteIcon name="node" class="fds-inline-icon fds-accent" />
                <span class="fds-card-label">가상 노드로 노출</span>
                <span class="fds-hint">원천 행 하나가 노드 하나가 됩니다. 데이터는 복사하지 않습니다.</span>
              </header>
              <div class="fds-form">
                <label>노드 타입 이름
                  <input v-model="nodeForm.label" class="fds-mono" spellcheck="false" />
                </label>
                <label>그래프
                  <select v-model="nodeForm.graph" class="fds-mono">
                    <option v-for="g in graphList" :key="g" :value="g">{{ g }}</option>
                  </select>
                </label>
                <label>KEY 컬럼
                  <select v-model="nodeForm.key" class="fds-mono">
                    <option v-for="c in columns" :key="c.name" :value="c.name">{{ c.name }}</option>
                  </select>
                </label>
              </div>
              <div class="fds-props">
                <div class="fds-props-head">
                  <span>속성</span>
                  <span class="fds-hint">고르지 않으면 모든 컬럼이 같은 이름의 속성이 됩니다.</span>
                </div>
                <label v-for="p in nodeForm.props" :key="p.column" class="fds-prop" :class="{ off: !p.on }">
                  <input v-model="p.on" type="checkbox" :disabled="p.column === nodeForm.key" />
                  <span class="fds-mono">{{ p.column }}</span>
                  <span class="fds-arrow">→</span>
                  <input v-model="p.as" class="fds-mono fds-prop-as" :disabled="!p.on" spellcheck="false" />
                </label>
              </div>
              <StatementBox :statement="nodeStatement.text" :error="nodeStatement.error" />
              <div class="fds-form-actions">
                <button class="fds-btn fds-btn-primary" :disabled="busy || !nodeStatement.text" @click="createVirtualNode">
                  가상 노드 만들기
                </button>
              </div>
            </div>
          </section>
          <section v-else class="fds-detail fds-empty fds-empty-big">왼쪽에서 테이블을 고르세요.</section>
        </div>
      </template>

      <!-- virtual graph -->
      <FabricLoadPanel v-else-if="sel.kind === 'load'" :state="loads" :mapping="sel.name" @reload="reloadLoads" />

      <template v-else-if="sel.kind === 'graph'">
        <header class="fds-head">
          <div class="fds-head-text">
            <div class="fds-kicker">Virtual graph</div>
            <h1>{{ sel.name }} <span class="fds-tag">그래프</span></h1>
            <div class="fds-sub">가상 노드 {{ nodesIn(sel.name).length }}, 관계 {{ relsIn(sel.name).length }}. 관계는 두 노드의 속성 값이 같은 행끼리 잇습니다.</div>
          </div>
        </header>
        <div v-if="actionError" class="fds-banner" role="alert">
          <LiteIcon name="alert" class="fds-inline-icon" />
          <div class="fds-banner-body">
            <b>{{ friendly(actionError) }}</b>
            <code v-if="friendly(actionError) !== actionError">{{ actionError }}</code>
          </div>
          <button class="fds-btn fds-btn-icon fds-btn-sm" title="닫기" @click="actionError = ''"><LiteIcon name="close" /></button>
        </div>

        <div class="fds-scroll">
          <div v-if="graphMap.nodes.length" class="fds-card">
            <header class="fds-card-head">
              <span class="fds-card-label">지도</span>
              <span class="fds-hint">열 = 데이터소스. 노드를 누르면 원천 테이블로 갑니다.</span>
            </header>
            <svg class="fds-map" :viewBox="`0 0 ${graphMap.w} ${graphMap.h}`" :style="{ maxHeight: graphMap.h * 1.1 + 'px' }">
              <defs>
                <marker id="fds-arrow" viewBox="0 0 10 10" refX="9" refY="5" markerWidth="7" markerHeight="7" orient="auto-start-reverse">
                  <path d="M0 0L10 5L0 10z" class="fds-map-arrow" />
                </marker>
              </defs>
              <g v-for="c in graphMap.cols" :key="c.name">
                <text :x="c.x" y="22" class="fds-map-col">{{ c.name }}</text>
                <line :x1="c.x - graphMap.nw / 2" :x2="c.x + graphMap.nw / 2" y1="32" y2="32" class="fds-map-rule" />
              </g>
              <g v-for="e in graphMap.edges" :key="e.name" class="fds-map-edge">
                <path :d="e.d" marker-end="url(#fds-arrow)" />
                <rect :x="e.lx - e.lw / 2" :y="e.ly - 9" :width="e.lw" height="18" rx="9" />
                <text :x="e.lx" :y="e.ly + 4">{{ e.name }}</text>
              </g>
              <g v-for="n in graphMap.nodes" :key="n.node" class="fds-map-node" @click="jumpToTable(n.source)">
                <rect :x="n.x - graphMap.nw / 2" :y="n.y - 17" :width="graphMap.nw" height="34" rx="8" />
                <circle :cx="n.x - graphMap.nw / 2 + 14" :cy="n.y" r="4" />
                <text :x="n.x - graphMap.nw / 2 + 26" :y="n.y - 1" class="fds-map-label">{{ n.node }}</text>
                <text :x="n.x - graphMap.nw / 2 + 26" :y="n.y + 11" class="fds-map-src">{{ n.table }} · {{ n.key }}</text>
              </g>
            </svg>
          </div>

          <div class="fds-card">
            <header class="fds-card-head"><span class="fds-card-label">노드 타입</span></header>
            <table class="fds-grid">
              <thead><tr><th>노드</th><th>원천</th><th>KEY</th><th>속성</th><th>저장</th><th></th></tr></thead>
              <tbody>
                <tr v-for="n in nodesIn(sel.name)" :key="n.node">
                  <td><span class="fds-node-chip">:{{ n.node }}</span></td>
                  <td class="fds-mono"><button class="fds-linkbtn fds-mono" @click="jumpToTable(n.source)">{{ n.source }}</button></td>
                  <td class="fds-mono">{{ n.key }}</td>
                  <td class="fds-dim">{{ n.properties }}</td>
                  <td><span class="fds-tag" :class="{ 'fds-tag-warn': n.storage !== 'virtual' }">{{ n.storage === 'virtual' ? '가상' : '물리화' }}</span></td>
                  <td class="fds-right">
                    <ConfirmButton label="삭제" confirm-label="삭제" small :hint="`DROP VIRTUAL NODE ${n.node} IN ${n.graph}`" :disabled="busy" @confirm="dropVirtualNode(n.node, n.graph)" />
                  </td>
                </tr>
                <tr v-if="!nodesIn(sel.name).length"><td colspan="6" class="fds-empty">이 그래프에는 가상 노드가 없습니다. 데이터소스의 테이블에서 만드세요.</td></tr>
              </tbody>
            </table>
          </div>

          <div class="fds-card">
            <header class="fds-card-head"><span class="fds-card-label">관계</span></header>
            <table class="fds-grid">
              <thead><tr><th>관계</th><th>출발</th><th></th><th>도착</th><th></th></tr></thead>
              <tbody>
                <tr v-for="r in relsIn(sel.name)" :key="r.relationship">
                  <td><span class="fds-rel-chip">[:{{ r.relationship }}]</span></td>
                  <td class="fds-mono">{{ r.from }}</td>
                  <td class="fds-arrow">→</td>
                  <td class="fds-mono">{{ r.to }}</td>
                  <td class="fds-right">
                    <ConfirmButton label="삭제" confirm-label="삭제" small :hint="`DROP VIRTUAL RELATIONSHIP ${r.relationship} IN ${r.graph}`" :disabled="busy" @confirm="dropVirtualRelationship(r.relationship, r.graph)" />
                  </td>
                </tr>
                <tr v-if="!relsIn(sel.name).length"><td colspan="5" class="fds-empty">관계가 없습니다.</td></tr>
              </tbody>
            </table>
          </div>

          <div class="fds-card fds-card-accent">
            <header class="fds-card-head">
              <LiteIcon name="link" class="fds-inline-icon fds-accent" />
              <span class="fds-card-label">관계 만들기</span>
              <span class="fds-hint">출발 노드의 속성 값이 도착 노드의 속성 값과 같은 행끼리 이어집니다.</span>
            </header>
            <div class="fds-form fds-form-rel">
              <label>관계 이름
                <input v-model="relForm.name" class="fds-mono" placeholder="SUPPLIES" spellcheck="false" />
              </label>
              <label>출발 노드
                <select v-model="relForm.fromNode" class="fds-mono">
                  <option value="" disabled>노드</option>
                  <option v-for="n in nodesIn(sel.name)" :key="n.node" :value="n.node">{{ n.node }}</option>
                </select>
              </label>
              <label>속성
                <select v-model="relForm.fromProp" class="fds-mono" :disabled="!relForm.fromNode">
                  <option v-for="p in propsOf(relForm.fromNode)" :key="p" :value="p">{{ p }}</option>
                </select>
              </label>
              <span class="fds-arrow fds-arrow-big">→</span>
              <label>도착 노드
                <select v-model="relForm.toNode" class="fds-mono">
                  <option value="" disabled>노드</option>
                  <option v-for="n in nodesIn(sel.name)" :key="n.node" :value="n.node">{{ n.node }}</option>
                </select>
              </label>
              <label>속성
                <select v-model="relForm.toProp" class="fds-mono" :disabled="!relForm.toNode">
                  <option v-for="p in propsOf(relForm.toNode)" :key="p" :value="p">{{ p }}</option>
                </select>
              </label>
            </div>
            <StatementBox :statement="relStatement.text" :error="relStatement.error" />
            <div class="fds-form-actions">
              <button class="fds-btn fds-btn-primary" :disabled="busy || !relStatement.text" @click="createVirtualRelationship">관계 만들기</button>
            </div>
          </div>
        </div>
      </template>

      <div v-else-if="!loading" class="fds-empty fds-empty-big">왼쪽에서 데이터소스를 고르세요.</div>

      <!-- what ran -->
      <footer v-if="log.length" class="fds-log" :class="{ open: logOpen }">
        <button class="fds-log-toggle" @click="logOpen = !logOpen">
          실행한 문장 <span class="fds-count">{{ log.length }}</span>
          <span class="fds-log-last" :class="{ bad: !log[0].ok }">{{ log[0].ok ? '✓' : '✕' }} {{ log[0].result || log[0].error }}</span>
        </button>
        <ol v-if="logOpen">
          <li v-for="(e, i) in log" :key="i" :class="{ bad: !e.ok }">
            <code v-html="highlight(e.statement)"></code>
            <span>{{ e.ok ? e.result : e.error }}</span>
          </li>
        </ol>
      </footer>
    </main>

    <!-- ── connect dialog ── -->
    <div v-if="connect.open" class="fds-modal-back" @click.self="connect.open = false" @keydown.esc="connect.open = false">
      <div class="fds-modal" role="dialog" aria-label="데이터소스 연결">
        <header>
          <div>
            <div class="fds-kicker">CREATE DATASOURCE</div>
            <h2>데이터소스 연결</h2>
          </div>
          <button class="fds-btn fds-btn-icon" title="닫기" @click="connect.open = false"><LiteIcon name="close" /></button>
        </header>
        <p class="fds-modal-desc">
          원천 스키마의 테이블을 외부 테이블로 들여옵니다({{ engineForm.fdw }}). 행은 복사하지 않습니다 — {{ onNeo4j ? '조회할 때 원천에서 읽습니다.' : '가상 노드로 노출한 뒤 질의할 때 읽습니다.' }}
        </p>
        <div class="fds-form fds-form-grid">
          <label class="span2">이름 <span class="fds-hint">패브릭에서 스키마 이름이 됩니다 (영문 소문자·숫자·밑줄)</span>
            <input v-model="connect.form.name" class="fds-mono" placeholder="sales" spellcheck="false" />
          </label>
          <label>엔진
            <select v-model="connect.form.engine" @change="engineChanged">
              <optgroup v-for="g in ENGINE_GROUPS" :key="g.label" :label="g.label">
                <option v-for="k in g.engines" :key="k" :value="k" :disabled="!availableEngines.includes(k)">{{ ENGINE_FORM[k].label }}{{ availableEngines.includes(k) ? '' : ' — 이 설치에 없음' }}</option>
              </optgroup>
            </select>
          </label>
          <label v-if="engineForm.schema !== null">{{ engineForm.schemaLabel || '스키마' }} <span class="fds-hint">{{ engineForm.schemaHint }}</span>
            <input v-model="connect.form[engineForm.schemaKey || 'schema']" class="fds-mono" :placeholder="engineForm.schema" spellcheck="false" />
          </label>
          <label v-else></label>
          <template v-if="engineForm.port !== null">
            <label>호스트 <span v-if="engineForm.hostHint" class="fds-hint">{{ engineForm.hostHint }}</span>
              <input v-model="connect.form.host" class="fds-mono" spellcheck="false" />
            </label>
            <label>포트
              <input v-model.number="connect.form.port" class="fds-mono" type="number" min="1" max="65535" />
            </label>
          </template>
          <label v-if="engineForm.db" class="span2">{{ engineForm.dbLabel }} <span v-if="engineForm.dbNote" class="fds-hint">{{ engineForm.dbNote }}</span>
            <input v-model="connect.form[engineForm.db]" class="fds-mono" :placeholder="engineForm.dbHint" spellcheck="false" />
          </label>
          <label v-for="x in engineForm.extras || []" :key="x.key" :class="{ span2: x.wide }">{{ x.label }} <span v-if="x.hint" class="fds-hint">{{ x.hint }}</span>
            <input v-model="connect.form[x.key]" class="fds-mono" :placeholder="x.placeholder || ''" spellcheck="false" />
          </label>
          <label v-if="!engineForm.noUser">사용자 <span v-if="engineForm.userHint" class="fds-hint">{{ engineForm.userHint }}</span>
            <input v-model="connect.form.user" class="fds-mono" spellcheck="false" autocomplete="off" />
          </label>
          <label v-if="!engineForm.noPassword && !engineForm.secretArea">{{ engineForm.passwordLabel || '비밀번호' }}
            <input v-model="connect.form.password" class="fds-mono" type="password" autocomplete="new-password" />
          </label>
          <label v-if="engineForm.secretArea" class="span2">{{ engineForm.passwordLabel }} <span class="fds-hint">{{ engineForm.secretHint }}</span>
            <textarea v-model="connect.form.password" class="fds-mono fds-secret" rows="4" spellcheck="false" autocomplete="off"></textarea>
          </label>
          <div v-if="engineForm.flags" class="span2 fds-checks">
            <label v-for="x in engineForm.flags" :key="x.key" class="fds-check">
              <input v-model="connect.form[x.key]" type="checkbox" /> {{ x.label }} <span v-if="x.hint" class="fds-hint">{{ x.hint }}</span>
            </label>
          </div>
          <label v-if="engineForm.tz" class="span2">원천 시간대 <span class="fds-hint">시간대 없는 날짜시각(MySQL DATETIME 등)을 이 시간대로 읽습니다. 비우면 UTC</span>
            <input v-model="connect.form.timezone" class="fds-mono" placeholder="Asia/Seoul" spellcheck="false" />
          </label>
        </div>
        <StatementBox :statement="connectStatement.text" :error="connectStatement.error" />
        <footer>
          <span v-if="connect.error" class="fds-err" :title="connect.error">{{ friendly(connect.error) }}</span>
          <span class="fds-grow"></span>
          <button class="fds-btn" @click="connect.open = false">취소</button>
          <button class="fds-btn fds-btn-primary" :disabled="busy || !connectStatement.text" @click="createDatasource">연결</button>
        </footer>
      </div>
    </div>
  </div>
</template>

<script setup>
/**
 * 데이터소스 탭 — Ontological 데이터 패브릭을 직접 다룬다.
 *
 * Lite 패키지에는 robo-data-frontend·MindsDB 가 없다. 대신 패브릭이 그래프 DB 안에
 * 있으므로, 이 화면은 셸의 패브릭 브리지(`/fabric-bridge/fabric/*`)를 부르고, 브리지는
 * 정해진 형식의 패브릭 문장 하나씩만 Bolt 로 보낸다 (SHOW … / CREATE DATASOURCE … /
 * CREATE VIRTUAL NODE … / CREATE VIRTUAL RELATIONSHIP … / DROP …). 임의 SQL 은 없다.
 *
 * 쓰기 전에는 브리지에 `dry: true` 로 물어 **실제로 실행될 문장**을 보여 준다 — 화면이
 * 문장을 따로 조립하지 않으니, 보이는 것과 실행되는 것이 어긋나지 않는다.
 *
 * 그래프가 Neo4j 에 있는 프로젝트(graph-store.js)에는 가상 노드가 없다: 가상 그래프와 노출 양식을
 * 빼고, 고른 테이블의 행을 바로 보여 준다.
 */
import { computed, defineComponent, h, onMounted, reactive, ref, watch } from 'vue'
import LiteIcon from './LiteIcon.vue'
import FabricLoadPanel from './FabricLoadPanel.vue'
import { api } from './fabric-api'
import { IS_NEO4J as onNeo4j } from './graph-store'

const emit = defineEmits(['open-portal'])

// In the desktop shell the portal opens as its own tab, next to this one; otherwise the
// Studio view that embeds it.
function openPortal() {
  if (window.liteShell?.openTab) window.liteShell.openTab({ kind: 'portal' })
  else emit('open-portal')
}

// ── statement highlighting (portal: keywords blue, names teal, literals amber) ──
const KW = /\b(CREATE|DROP|REFRESH|DATASOURCE|WITH|ENGINE|PARAMETERS|VIRTUAL|NODE|RELATIONSHIP|FROM|TO|KEY|PROPERTIES|AS|MATCH|RETURN|LIMIT|SHOW|TABLES|COLUMNS)\b/g
const esc = (s) => String(s).replace(/[&<>]/g, (c) => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;' })[c])
function highlight(s) {
  return esc(s || '')
    .replace(/'[^']*'/g, (m) => `<span class="lit">${m}</span>`)
    .replace(KW, '<span class="kw">$1</span>')
}

const StatementBox = defineComponent({
  props: { statement: String, error: String },
  setup(props) {
    return () => h('div', { class: 'fds-stmt' }, [
      h('div', { class: 'fds-stmt-label' }, '실행될 문장'),
      props.error
        ? h('div', { class: 'fds-stmt-err' }, props.error)
        : h('pre', { class: 'fds-stmt-code', innerHTML: props.statement ? highlight(props.statement) : '…' }),
    ])
  },
})

// Two-step destructive button: the first click arms it and shows the statement.
const ConfirmButton = defineComponent({
  props: { label: String, confirmLabel: String, hint: String, disabled: Boolean, small: Boolean },
  emits: ['confirm'],
  setup(props, { emit }) {
    const armed = ref(false)
    return () => armed.value
      ? h('span', { class: 'fds-confirm' }, [
          h('code', { class: 'fds-confirm-hint', innerHTML: highlight(props.hint) }),
          h('button', { class: ['fds-btn', 'fds-btn-danger', props.small && 'fds-btn-sm'], disabled: props.disabled, onClick: () => { armed.value = false; emit('confirm') } }, props.confirmLabel),
          h('button', { class: ['fds-btn', props.small && 'fds-btn-sm'], onClick: () => { armed.value = false } }, '취소'),
        ])
      : h('button', { class: ['fds-btn', 'fds-btn-ghost-danger', props.small && 'fds-btn-sm'], disabled: props.disabled, onClick: () => { armed.value = true } }, props.label)
  },
})

// Engine messages (English, exact) → what to do about it. The original stays visible under it.
const FRIENDLY = [
  [/still backs virtual types \(([^)]*)\)/, (m) => `가상 노드 ${m[1]} 이(가) 이 데이터소스를 읽고 있어 해제할 수 없습니다. 왼쪽 「가상 그래프」에서 그 노드를 먼저 지우세요.`],
  [/backs virtual types \(([^)]*)\); replacing/, (m) => `가상 노드 ${m[1]} 이(가) 같은 이름의 데이터소스를 읽고 있습니다. 다른 이름을 쓰세요.`],
  [/cannot name a datasource/, () => '데이터소스 이름은 영문 소문자·숫자·밑줄만 쓸 수 있고, 시스템 스키마 이름은 쓸 수 없습니다.'],
  [/already holds local tables|already exists/i, () => '같은 이름이 이미 있습니다. 다른 이름을 쓰세요.'],
  [/password authentication failed|no password supplied|Access denied for user|ORA-01017|Login failed for user/i, () => '원천 DB 인증에 실패했습니다. 사용자와 비밀번호를 확인하세요.'],
  [/could not connect|connection refused|could not translate host name|timeout expired|Can't connect to|Unknown MySQL server host|ORA-12541|ORA-12170|Unable to connect|DB-Library error/i, () => '원천 DB 에 접속하지 못했습니다. 호스트와 포트를 확인하세요.'],
  [/ORA-12514|listener does not currently know of service/i, () => 'Oracle 리스너가 그 서비스 이름을 모릅니다. 서비스 이름(예: FREEPDB1)을 확인하세요.'],
  [/Unknown database '([^']+)'/, (m) => `원천에 데이터베이스 ${m[1]} 이(가) 없습니다.`],
  [/certificate verify failed|self[- ]signed certificate|TLS\/SSL error/i, () => '원천 DB 의 TLS 인증서를 확인하지 못했습니다. 서버 인증서(자체 서명 여부)를 확인하세요.'],
  [/database "([^"]+)" does not exist/, (m) => `원천에 데이터베이스 ${m[1]} 이(가) 없습니다.`],
  [/schema "([^"]+)" is not present|schema "([^"]+)" does not exist/, (m) => `원천에 스키마 ${m[1] || m[2]} 이(가) 없습니다.`],
  [/has no declared property '([^']+)'/, (m) => `노드에 ${m[1]} 속성이 없습니다. 관계는 노드의 속성으로 잇습니다.`],
  [/'([^']+)' is not a column of/, (m) => `${m[1]} 은(는) 이 테이블의 컬럼이 아닙니다.`],
  [/unknown timezone '([^']+)'/, (m) => `시간대 ${m[1]} 을(를) 모릅니다. Asia/Seoul, UTC 같은 IANA 이름을 쓰세요.`],
  [/are of different types, so a relationship joining them/, () => '두 속성의 타입이 달라(예: 문자 vs 숫자) 같은 값으로 이을 수 없습니다. 한쪽을 변환한 뷰 노드(CREATE VIRTUAL NODE … AS SELECT …)를 만들고 그 속성으로 이으세요.'],
  [/virtual relationships still join on '([^']+)' \(([^)]*)\)/, (m) => `관계 ${m[2]} 이(가) ${m[1]} 노드를 잇고 있어 지울 수 없습니다. 관계를 먼저 지우세요.`],
]
function friendly(msg) {
  for (const [re, f] of FRIENDLY) { const m = String(msg).match(re); if (m) return f(m) }
  return msg
}

// ── state ──
const overview = reactive({ graph: '', sample_graph: '', graphs: [], datasources: [], virtual_nodes: [], virtual_relationships: [] })
const loading = ref(true)
const loadError = ref('')
const busy = ref(false)
const actionError = ref('')
const sel = reactive({ kind: '', name: '' })
const tables = ref([])
const tablesLoading = ref(false)
const tableFilter = ref('')
const currentTableName = ref('')
const columns = ref([])
const columnsLoading = ref(false)
const preview = ref({ columns: [], rows: [] })
const previewLoading = ref(false)
const log = ref([])
const logOpen = ref(false)
const loads = reactive({ available: false, ontologies: [], left: [], job: null }) // rows loaded into the Neo4j
const nodeProps = reactive({}) // node -> [property names]

const currentDs = computed(() => overview.datasources.find((d) => d.name === sel.name) || null)
const currentTable = computed(() => tables.value.find((t) => t.name === currentTableName.value) || null)
const filteredTables = computed(() => {
  const f = tableFilter.value.trim().toLowerCase()
  return f ? tables.value.filter((t) => t.name.toLowerCase().includes(f) || (t.virtual_node || '').toLowerCase().includes(f)) : tables.value
})
const primaryNode = computed(() => String(currentTable.value?.virtual_node || '').split(',')[0].trim())
const primaryGraph = computed(() => overview.virtual_nodes.find((n) => n.node === primaryNode.value && currentTable.value && n.source === `${sel.name}.${currentTable.value.name}`)?.graph || '')
const previewCypher = computed(() => (onNeo4j ? `SELECT * FROM ${sel.name}.${currentTableName.value} LIMIT 20` : `MATCH (n:${primaryNode.value}) RETURN n LIMIT 20`))
// graphs: the sample's first, then Studio's, then any other
const graphList = computed(() => {
  const order = [overview.sample_graph, overview.graph]
  return [...new Set([...order.filter((g) => overview.graphs.includes(g)), ...overview.graphs])]
})
const nodesIn = (g) => overview.virtual_nodes.filter((n) => n.graph === g)
const relsIn = (g) => overview.virtual_relationships.filter((r) => r.graph === g)

const nodesOf = (ds) => overview.virtual_nodes.filter((n) => String(n.source).startsWith(`${ds}.`))

function record(statement, ok, text) {
  log.value.unshift({ statement, ok, [ok ? 'result' : 'error']: text })
  if (log.value.length > 30) log.value.length = 30
}

// copies of what is not published any more need a place too when no ontology has one
const loadList = computed(() => (loads.ontologies.length || !loads.left.length ? loads.ontologies : [{ mapping: '', name: '연결 정보가 없는 적재본', classes: [], relations: [] }]))
async function reloadLoads() {
  if (!onNeo4j) return
  try { Object.assign(loads, await api('GET', '/loads')) } catch (e) { loadError.value = e.message }
  if (sel.kind === 'load' && !loadList.value.some((o) => o.mapping === sel.name)) sel.kind = ''
}

async function reload() {
  reloadLoads()
  loading.value = true
  loadError.value = ''
  try {
    Object.assign(overview, await api('GET', '/overview'))
    // a tab opened on a data source (home list → ?ds=erp)
    const wanted = new URLSearchParams(location.search).get('ds')
    if (!sel.kind && wanted && overview.datasources.some((d) => d.name === wanted)) await selectDatasource(wanted)
    else if (!sel.kind && overview.datasources.length) await selectDatasource(overview.datasources[0].name)
    else if (sel.kind === 'ds' && !currentDs.value) {
      sel.kind = ''
      if (overview.datasources.length) await selectDatasource(overview.datasources[0].name)
    }
  } catch (e) {
    loadError.value = `패브릭 정보를 읽지 못했습니다: ${e.message}`
  } finally {
    loading.value = false
  }
}

async function loadTables(keepTable = true) {
  if (sel.kind !== 'ds') return
  tablesLoading.value = true
  try {
    tables.value = (await api('GET', `/datasources/${encodeURIComponent(sel.name)}/tables`)).tables
  } catch (e) {
    tables.value = []
    loadError.value = e.message
  } finally {
    tablesLoading.value = false
  }
  const keep = keepTable && tables.value.some((t) => t.name === currentTableName.value)
  await selectTable(keep ? currentTableName.value : tables.value[0]?.name || '')
}

async function selectDatasource(name) {
  sel.kind = 'ds'
  sel.name = name
  actionError.value = ''
  tableFilter.value = ''
  currentTableName.value = ''
  await loadTables(false)
}

function selectGraph(g) {
  sel.kind = 'graph'
  sel.name = g
  actionError.value = ''
}

function selectLoad(mapping) {
  sel.kind = 'load'
  sel.name = mapping
  actionError.value = ''
  reloadLoads() // published, or loaded in another tab, since
}

async function jumpToTable(source) {
  const [ds, table] = String(source).split('.')
  await selectDatasource(ds)
  await selectTable(table)
}

// ── table detail ──
const nodeForm = reactive({ label: '', key: '', graph: '', props: [] })

const pascal = (s) => String(s).split(/[^A-Za-z0-9]+/).filter(Boolean).map((w) => w[0].toUpperCase() + w.slice(1)).join('')
function guessKey(cols) {
  return (cols.find((c) => c.primary_key) || cols.find((c) => !c.nullable && /(^id$|_id$|_no$|_code$|_key$)/i.test(c.name)) || cols.find((c) => !c.nullable) || cols[0] || {}).name || ''
}

async function selectTable(name) {
  currentTableName.value = name
  actionError.value = ''
  columns.value = []
  preview.value = { columns: [], rows: [] }
  if (!name) return
  const ds = sel.name
  columnsLoading.value = true
  try {
    columns.value = (await api('GET', `/datasources/${encodeURIComponent(ds)}/tables/${encodeURIComponent(name)}/columns`)).columns
  } catch (e) {
    actionError.value = e.message
  } finally {
    columnsLoading.value = false
  }
  if (currentTable.value?.virtual_node || onNeo4j) await loadPreview()
  else {
    let label = pascal(name)
    if (/^[0-9]/.test(label)) label = `T${label}`
    nodeForm.label = label
    nodeForm.key = guessKey(columns.value)
    // where this data source's other nodes are, else the sample graph
    nodeForm.graph = nodesOf(sel.name)[0]?.graph || overview.sample_graph || overview.graph
    nodeForm.props = columns.value.map((c) => ({ column: c.name, as: c.name, on: true }))
  }
}

async function loadPreview() {
  previewLoading.value = true
  try {
    const p = await api('GET', `/datasources/${encodeURIComponent(sel.name)}/tables/${encodeURIComponent(currentTableName.value)}/preview?limit=20`)
    // The node map comes back in key order; show it in the table's column order.
    const order = columns.value.map((c) => c.name)
    const idx = p.columns.map((c, i) => [c, i]).sort((a, b) => rank(order, a[0]) - rank(order, b[0]))
    preview.value = { ...p, columns: idx.map(([c]) => c), rows: p.rows.map((r) => idx.map(([, i]) => r[i])) }
  } catch (e) {
    preview.value = { columns: [], rows: [], note: e.message }
  } finally {
    previewLoading.value = false
  }
}
const rank = (order, c) => { const i = order.indexOf(c); return i < 0 ? 1e6 : i }
const cellClass = (v) => (v === null ? 'nul' : typeof v === 'number' ? 'num' : 'str')

// ── statements shown before they run (bridge dry-run) ──
function useDryRun(source, path) {
  const out = reactive({ text: '', error: '' })
  let seq = 0
  let timer = null
  watch(source, (body) => {
    clearTimeout(timer)
    if (!body) { out.text = ''; out.error = ''; return }
    timer = setTimeout(async () => {
      const mine = ++seq
      try {
        const r = await api('POST', path, { ...body, dry: true })
        if (mine === seq) { out.text = r.statement; out.error = '' }
      } catch (e) {
        if (mine === seq) { out.text = ''; out.error = e.message }
      }
    }, 180)
  }, { deep: true, immediate: true })
  return out
}

const nodeBody = computed(() => {
  if (onNeo4j || sel.kind !== 'ds' || !currentTable.value || currentTable.value.virtual_node || !columns.value.length) return null
  const picked = nodeForm.props.filter((p) => p.on || p.column === nodeForm.key)
  const all = picked.length === nodeForm.props.length && picked.every((p) => p.as === p.column)
  return {
    label: nodeForm.label.trim(),
    graph: nodeForm.graph,
    source: `${sel.name}.${currentTable.value.name}`,
    key: nodeForm.key,
    properties: all ? [] : picked.map((p) => ({ column: p.column, as: (p.as || p.column).trim() })),
  }
})
const nodeStatement = useDryRun(nodeBody, '/virtual-nodes')

const relForm = reactive({ name: '', fromNode: '', fromProp: '', toNode: '', toProp: '' })
const relBody = computed(() => {
  if (sel.kind !== 'graph' || !relForm.name || !relForm.fromNode || !relForm.toNode || !relForm.fromProp || !relForm.toProp) return null
  return { name: relForm.name.trim(), graph: sel.name, from: { node: relForm.fromNode, property: relForm.fromProp }, to: { node: relForm.toNode, property: relForm.toProp } }
})
const relStatement = useDryRun(relBody, '/virtual-relationships')

function propsOf(node) {
  if (!node) return []
  if (!nodeProps[node]) loadNodeProps(node)
  return nodeProps[node] || []
}
async function loadNodeProps(node) {
  nodeProps[node] = []
  const n = overview.virtual_nodes.find((x) => x.node === node && (sel.kind !== 'graph' || x.graph === sel.name))
  if (!n) return
  const [ds, table] = String(n.source).split('.')
  try {
    // Property names as the node carries them (PROPERTIES … AS may rename), else the columns.
    const p = await api('GET', `/datasources/${ds}/tables/${table}/preview?limit=1`)
    const cols = (await api('GET', `/datasources/${ds}/tables/${table}/columns`)).columns.map((c) => c.name)
    nodeProps[node] = p.columns.length ? [...p.columns].sort((a, b) => rank(cols, a) - rank(cols, b)) : cols
  } catch {
    nodeProps[node] = []
  }
}
watch(() => relForm.fromNode, (n) => { relForm.fromProp = ''; if (n) loadNodeProps(n).then(() => { relForm.fromProp = guessJoin(n, relForm.toNode, true) }) })
watch(() => relForm.toNode, (n) => { relForm.toProp = ''; if (n) loadNodeProps(n).then(() => { relForm.toProp = guessJoin(n, relForm.fromNode, false) }) })
// A first guess for the join: the target's key, or a property both sides share.
function guessJoin(node, other, isFrom) {
  const props = nodeProps[node] || []
  const key = overview.virtual_nodes.find((x) => x.node === (isFrom ? other : node))?.key
  if (key && props.includes(key)) return key
  const shared = props.find((p) => (nodeProps[other] || []).includes(p))
  return shared || props[0] || ''
}

// ── map of the virtual graph: one column per data source ──
const graphMap = computed(() => {
  const W = 1000, ROW = 58, TOP = 62
  const byDs = new Map()
  for (const n of nodesIn(sel.name)) {
    const [ds, table] = String(n.source).split('.')
    if (!byDs.has(ds)) byDs.set(ds, [])
    byDs.get(ds).push({ ...n, ds, table })
  }
  const names = [...byDs.keys()].sort()
  const colW = W / Math.max(1, names.length)
  const nw = Math.min(210, colW - 90)
  const pos = new Map()
  const cols = names.map((name, i) => ({ name, x: colW * (i + 0.5) }))
  const nodes = []
  names.forEach((ds, i) => byDs.get(ds).forEach((n, j) => {
    const p = { ...n, x: colW * (i + 0.5), y: TOP + j * ROW }
    pos.set(n.node, p); nodes.push(p)
  }))
  const rows = Math.max(1, ...names.map((d) => byDs.get(d).length))
  const edges = []
  const loops = new Map() // column x -> loops drawn so far, to stagger them
  for (const r of relsIn(sel.name)) {
    const a = pos.get(String(r.from).split('.')[0]), b = pos.get(String(r.to).split('.')[0])
    if (!a || !b) continue
    let d, lx, ly
    if (a.x === b.x) { // same source: loop out to the side, further out for each extra loop
      const k = loops.get(a.x) || 0
      loops.set(a.x, k + 1)
      const x = a.x + nw / 2, bend = 34 + k * 30
      d = `M${x} ${a.y} C${x + bend} ${a.y} ${x + bend} ${b.y} ${x + 2} ${b.y}`
      lx = x + bend * 0.75; ly = (a.y + b.y) / 2
      lx = Math.max(lx, x + (r.relationship.length * 7.2 + 16) / 2 + 6) // clear of the node
    } else {
      const dir = b.x > a.x ? 1 : -1
      const x1 = a.x + dir * nw / 2, x2 = b.x - dir * (nw / 2 + 2)
      const mx = (x1 + x2) / 2
      d = `M${x1} ${a.y} C${mx} ${a.y} ${mx} ${b.y} ${x2} ${b.y}`
      lx = mx; ly = (a.y + b.y) / 2
    }
    edges.push({ name: r.relationship, d, lx, ly, lw: r.relationship.length * 7.2 + 16 })
  }
  // Labels that would overlap move down until they do not.
  const placed = []
  for (const e of [...edges].sort((p, q) => p.ly - q.ly || p.lx - q.lx)) {
    for (let tries = 0; tries < 8 && placed.some((o) => Math.abs(o.lx - e.lx) < (o.lw + e.lw) / 2 + 4 && Math.abs(o.ly - e.ly) < 20); tries++) e.ly += 21
    placed.push(e)
  }
  const h = Math.max(TOP + (rows - 1) * ROW + 34, ...edges.map((e) => e.ly + 16))
  return { w: W, h, nw, cols, nodes, edges }
})

// ── writes ──
async function run(method, path, body, after) {
  busy.value = true
  actionError.value = ''
  try {
    const r = await api(method, path, body)
    record(r.statement, true, r.result || '완료')
    await after?.()
    return true
  } catch (e) {
    record(e.statement || `${method} ${path}`, false, e.message)
    actionError.value = e.message
    return false
  } finally {
    busy.value = false
  }
}

async function refreshAfterWrite() {
  Object.assign(overview, await api('GET', '/overview'))
  for (const k of Object.keys(nodeProps)) delete nodeProps[k]
  if (sel.kind === 'ds') await loadTables(true)
}

const createVirtualNode = () => run('POST', '/virtual-nodes', nodeBody.value, refreshAfterWrite)
const dropVirtualNode = (label, graph) => run('DELETE', `/virtual-nodes/${encodeURIComponent(label)}`, { graph }, refreshAfterWrite)
const createVirtualRelationship = () => run('POST', '/virtual-relationships', relBody.value, async () => {
  relForm.name = ''
  await refreshAfterWrite()
})
const dropVirtualRelationship = (name, graph) => run('DELETE', `/virtual-relationships/${encodeURIComponent(name)}`, { graph }, refreshAfterWrite)
const refreshDatasource = () => run('POST', `/datasources/${encodeURIComponent(sel.name)}/refresh`, {}, refreshAfterWrite)
const dropDatasource = () => run('DELETE', `/datasources/${encodeURIComponent(sel.name)}`, {}, async () => {
  sel.kind = ''
  await reload()
})

// ── connect ──
// Engines this package has connectors for (scripts/build-fdw.sh, fdw/og_connectors) — the bridge
// checks the same and is the one that knows which parameters each engine takes (fabric-bridge.js).
// port null: no host and port (a file, a cloud account). schema null: no schema field.
// required: what the form needs before it asks the bridge for the statement.
const TLS = { key: 'ssl', label: 'TLS(HTTPS) 사용', hint: '비우면 포트로 판단' }
const NO_VERIFY = { key: 'tls_verify_off', label: '인증서 검증 안 함', hint: '자체 서명 인증서' }
const ENGINE_FORM = {
  postgres: { label: 'PostgreSQL', fdw: 'postgres_fdw', port: 5432, schema: 'public', schemaHint: '', db: 'database', dbLabel: '데이터베이스', dbHint: '', tz: true, required: ['host', 'database', 'user'] },
  timescaledb: { label: 'TimescaleDB', fdw: 'postgres_fdw', port: 5432, schema: 'public', schemaHint: '하이퍼테이블·연속 집계도 테이블로 들여옵니다', db: 'database', dbLabel: '데이터베이스', dbHint: '', tz: true, required: ['host', 'database', 'user'] },
  mysql: { label: 'MySQL · MariaDB', fdw: 'mysql_fdw', port: 3306, schema: null, db: 'database', dbLabel: '데이터베이스 (MySQL 에서는 이것이 스키마)', dbHint: '', tz: true, required: ['host', 'database', 'user'] },
  oracle: { label: 'Oracle', fdw: 'oracle_fdw', port: 1521, schema: '', schemaHint: '소유자, 보통 대문자 (예: HR)', db: 'service', dbLabel: '서비스 이름', dbHint: 'FREEPDB1 · ORCLPDB1 …', tz: true, required: ['host', 'service', 'schema', 'user'] },
  sqlserver: { label: 'SQL Server · Azure SQL', fdw: 'tds_fdw', port: 1433, schema: 'dbo', schemaHint: '', db: 'database', dbLabel: '데이터베이스', dbHint: '', tz: true, required: ['host', 'database', 'user'] },
  databricks: { label: 'Databricks SQL Warehouse', fdw: 'databricks_fdw', port: 443, schema: '', schemaHint: '카탈로그.스키마 (예: telecom_kr_100m.src_gis)', db: 'warehouse_id', dbLabel: 'SQL Warehouse ID', dbHint: 'HTTP path 끝부분 — /sql/1.0/warehouses/<ID>', user: 'token', userHint: '토큰 인증은 token', passwordLabel: '개인 액세스 토큰 (dapi…)', required: ['host', 'warehouse_id', 'schema', 'user'] },
  snowflake: { label: 'Snowflake', fdw: 'og_snowflake_fdw', port: null, schema: 'PUBLIC', schemaHint: '데이터베이스의 스키마', db: 'database', dbLabel: '데이터베이스', dbHint: 'ANALYTICS',
    extras: [{ key: 'account', label: '계정 식별자', hint: '조직-계정 (URL 의 앞부분)', placeholder: 'myorg-acct1' }, { key: 'warehouse', label: '웨어하우스', placeholder: 'COMPUTE_WH' }, { key: 'role', label: '역할', hint: '비우면 사용자 기본 역할', placeholder: 'ANALYST' }],
    passwordLabel: '프로그래밍 방식 액세스 토큰 또는 개인 키', secretArea: true, secretHint: '토큰 문자열, 또는 키 페어 인증의 PKCS#8 PEM(-----BEGIN PRIVATE KEY-----)', tz: true, required: ['account', 'database', 'schema', 'user', 'password'] },
  bigquery: { label: 'Google BigQuery', fdw: 'og_bigquery_fdw', port: null, schema: '', schemaKey: 'dataset', schemaLabel: '데이터세트', schemaHint: '프로젝트의 데이터세트', db: 'project', dbLabel: '프로젝트 ID', dbHint: 'my-gcp-project',
    extras: [{ key: 'location', label: '위치', hint: '비우면 데이터세트 위치', placeholder: 'asia-northeast3' }, { key: 'billing_project', label: '과금 프로젝트', hint: '비우면 위 프로젝트', placeholder: '' }],
    noUser: true, passwordLabel: '서비스 계정 키 (JSON) 또는 액세스 토큰', secretArea: true, secretHint: 'BigQuery 데이터 뷰어·작업 사용자 권한이 있는 서비스 계정의 키 파일 내용', tz: true, required: ['project', 'dataset', 'password'] },
  clickhouse: { label: 'ClickHouse', fdw: 'og_clickhouse_fdw', port: 8123, schema: null, db: 'database', dbLabel: '데이터베이스', dbHint: 'default', dbNote: 'HTTP 인터페이스 (8123, TLS 8443)', flags: [TLS, NO_VERIFY], required: ['host', 'database'] },
  influxdb: { label: 'InfluxDB', fdw: 'og_influxdb_fdw', port: 8086, schema: null, db: 'database', dbLabel: '데이터베이스 (v2 는 DBRP 로 연결된 버킷)', dbHint: 'telemetry', userHint: 'v2 토큰 인증은 token', passwordLabel: '비밀번호 또는 API 토큰', flags: [TLS, NO_VERIFY], required: ['host', 'database'] },
  mongodb: { label: 'MongoDB', fdw: 'og_mongodb_fdw', port: 27017, schema: null, db: 'database', dbLabel: '데이터베이스', dbHint: '', hostHint: 'mongodb+srv:// 연결 문자열도 가능',
    extras: [{ key: 'auth_source', label: '인증 데이터베이스', hint: '비우면 admin', placeholder: 'admin' }], flags: [{ key: 'tls', label: 'TLS 사용' }], required: ['host', 'database'] },
  elasticsearch: { label: 'Elasticsearch', fdw: 'og_elastic_fdw', port: 9200, schema: '*', schemaKey: 'index', schemaLabel: '인덱스', schemaHint: '패턴 가능 (예: logs-*)', db: null, flags: [TLS, NO_VERIFY], required: ['host'] },
  opensearch: { label: 'OpenSearch', fdw: 'og_opensearch_fdw', port: 9200, schema: '*', schemaKey: 'index', schemaLabel: '인덱스', schemaHint: '패턴 가능 (예: logs-*), SQL 플러그인 필요', db: null, flags: [TLS, NO_VERIFY], required: ['host'] },
  sqlite: { label: 'SQLite', fdw: 'og_sqlite_fdw', port: null, schema: null, db: 'database', dbLabel: '파일 경로', dbHint: '/data/plant.db · C:\\data\\plant.db', dbNote: '데이터 패브릭이 실행되는 컴퓨터의 경로, 읽기 전용으로 엽니다', noUser: true, noPassword: true, tz: true, required: ['database'] },
}
const ENGINE_GROUPS = [
  { label: '관계형 데이터베이스', engines: ['postgres', 'mysql', 'oracle', 'sqlserver', 'sqlite'] },
  { label: '클라우드 데이터 웨어하우스', engines: ['databricks', 'snowflake', 'bigquery'] },
  { label: '분석·시계열', engines: ['clickhouse', 'timescaledb', 'influxdb'] },
  { label: '문서·검색', engines: ['mongodb', 'elasticsearch', 'opensearch'] },
]
const ENGINE_KEY = {
  postgres: 'postgres', postgresql: 'postgres', timescaledb: 'timescaledb', timescale: 'timescaledb', mysql: 'mysql', mariadb: 'mysql', mindsdb: 'mysql',
  oracle: 'oracle', sqlserver: 'sqlserver', mssql: 'sqlserver', databricks: 'databricks', sqlite: 'sqlite', mongodb: 'mongodb', mongo: 'mongodb',
  influxdb: 'influxdb', influx: 'influxdb', clickhouse: 'clickhouse', snowflake: 'snowflake', bigquery: 'bigquery',
  elasticsearch: 'elasticsearch', elastic: 'elasticsearch', opensearch: 'opensearch',
}
const fdwOf = (ds) => (ENGINE_FORM[ENGINE_KEY[String(ds?.engine || '').toLowerCase()]] || ENGINE_FORM.postgres).fdw
const connect = reactive({ open: false, error: '', form: {} })
// which connectors this installation carries (a build may have fewer)
const availableEngines = ref(Object.keys(ENGINE_FORM))
fetch('/fabric-bridge/fabric/engines').then((r) => r.json()).then((j) => { if (Array.isArray(j.engines)) availableEngines.value = j.engines }).catch(() => {})
const engineForm = computed(() => ENGINE_FORM[connect.form.engine] || ENGINE_FORM.postgres)
const EMPTY_FORM = { name: '', engine: 'postgres', host: '127.0.0.1', port: 5432, database: '', service: '', warehouse_id: '', schema: 'public', user: '', password: '', timezone: '',
  account: '', warehouse: '', role: '', project: '', dataset: '', location: '', billing_project: '', index: '', auth_source: '', ssl: false, tls_verify_off: false, tls: false }
function openConnect() {
  connect.error = ''
  connect.form = { ...EMPTY_FORM }
  connect.open = true
}
function engineChanged() {
  const e = engineForm.value
  if (e.port !== null) connect.form.port = e.port
  connect.form[e.schemaKey || 'schema'] = e.schema || ''
  connect.form.user = e.user || ''
}
const connectBody = computed(() => {
  const f = connect.form, e = engineForm.value
  if (!connect.open || !f.name) return null
  if (e.required.some((k) => !String(f[k] ?? '').trim())) return null
  const body = { name: f.name.trim(), engine: f.engine }
  const keys = ['database', 'service', 'warehouse_id', 'schema', 'user', 'password', 'timezone', 'account', 'warehouse', 'role', 'project', 'dataset', 'location', 'billing_project', 'index', 'auth_source']
  if (e.port !== null) Object.assign(body, { host: f.host, port: f.port })
  for (const k of keys) if (String(f[k] ?? '').trim()) body[k] = k === 'password' ? f[k] : String(f[k]).trim()
  if (e.schema === null) delete body.schema
  if (e.noUser) delete body.user
  // switches: TLS only when ticked (unticked leaves it to the port); verification only when turned off
  for (const x of e.flags || []) {
    if (x.key === 'tls_verify_off') { if (f.tls_verify_off) body.tls_verify = false }
    else if (f[x.key]) body[x.key] = true
  }
  return body
})
const connectStatement = useDryRun(connectBody, '/datasources')
async function createDatasource() {
  const name = connectBody.value.name
  const ok = await run('POST', '/datasources', connectBody.value, async () => {
    await reload()
    await selectDatasource(name)
  })
  if (ok) connect.open = false
  else connect.error = actionError.value
}

async function copy(text) {
  try { await navigator.clipboard.writeText(text) } catch { /* clipboard may be unavailable */ }
}

onMounted(reload)
</script>

<style>
/* Not scoped: StatementBox / ConfirmButton are render-function children whose inner
   elements would not get the scope id. Every class is prefixed fds- instead. */
.fds {
  display: flex;
  flex: 1;
  min-width: 0;
  min-height: 0;
  align-self: stretch;
  background: var(--bg);
  color: var(--text);
  font-size: 13px;
  position: relative;
}
.fds-mono { font-family: var(--mono); font-size: 12px; }
.fds-dim { color: var(--text-muted); }
.fds-right { text-align: right; }
.fds-grow { flex: 1; }
.fds-accent { color: var(--accent); }
.fds-inline-icon { width: 15px; height: 15px; vertical-align: -3px; }
.fds-hint { color: var(--text-muted); font-size: 12px; font-weight: 400; }
.fds-count { color: var(--text-muted); font-weight: 400; margin-left: 4px; font-size: 11px; }

/* side (the portal's sidebar) */
.fds-side {
  width: 272px;
  flex: none;
  background: var(--surface);
  border-right: 1px solid var(--border);
  padding: 16px 12px;
  display: flex;
  flex-direction: column;
  overflow-y: auto;
}
.fds-side-head { display: flex; align-items: center; justify-content: space-between; padding: 0 4px; }
.fds-side h2, .fds-side h3, .fds-kicker, .fds-card-label, .fds-stmt-label {
  font-size: 11px; font-weight: 600; letter-spacing: 0.1em; text-transform: uppercase; color: var(--text-muted); margin: 0;
}
.fds-side h2 { font-size: 13px; }
.fds-side h3 { margin: 20px 4px 8px; letter-spacing: 0.08em; }
.fds-side-graph { margin: 6px 4px 0; color: var(--text-muted); font-size: 12px; }
.fds-side-graph b { color: var(--text); font-weight: 600; }
.fds-side-note { padding: 6px 4px; color: var(--text-muted); font-size: 12px; }
.fds-ds {
  display: flex; align-items: flex-start; gap: 10px; width: 100%; text-align: left;
  padding: 9px 10px; margin-bottom: 2px; border: 1px solid transparent; border-radius: 8px;
  background: transparent; color: var(--text); cursor: pointer; font: inherit;
}
.fds-ds:hover { background: var(--surface2); }
.fds-ds.active { background: var(--surface2); border-color: var(--border); box-shadow: inset 2px 0 0 var(--accent); }
.fds-ds-icon { width: 18px; height: 18px; margin-top: 1px; color: var(--text-muted); }
.fds-ds.active .fds-ds-icon { color: var(--accent); }
.fds-ds-body { display: flex; flex-direction: column; gap: 2px; min-width: 0; }
.fds-ds-name { font-weight: 600; font-size: 13.5px; display: flex; align-items: center; gap: 6px; }
.fds-ds-meta { color: var(--text-muted); font-size: 11.5px; white-space: nowrap; overflow: hidden; text-overflow: ellipsis; }
.fds-side-foot { margin-top: auto; padding: 16px 4px 0; border-top: 1px solid var(--border); color: var(--text-muted); font-size: 12px; line-height: 1.55; }
.fds-side-foot p { margin: 0 0 8px; }

/* tags & chips (portal chips) */
.fds-tag {
  display: inline-block; font-size: 10.5px; font-weight: 500; padding: 1px 7px; border-radius: 999px;
  border: 1px solid var(--border); color: var(--text-muted); background: var(--bg); font-family: var(--mono);
}
.fds-tag-dim { font-family: inherit; }
.fds-tag-warn { color: var(--yellow); border-color: color-mix(in srgb, var(--yellow) 50%, transparent); }
.fds-node-chip, .fds-rel-chip {
  display: inline-block; font-family: var(--mono); font-size: 11.5px; padding: 1px 8px; border-radius: 12px;
  background: var(--accent-soft); color: var(--accent); white-space: nowrap; overflow: hidden; text-overflow: ellipsis; max-width: 100%;
}
.fds-rel-chip { background: color-mix(in srgb, var(--neo4j) 14%, transparent); color: var(--neo4j); }
.fds-key { display: inline-flex; align-items: center; gap: 3px; font-size: 10.5px; font-weight: 600; color: var(--yellow); letter-spacing: 0.04em; }

/* buttons (portal .mini) */
.fds-btn {
  display: inline-flex; align-items: center; gap: 6px; height: 28px; padding: 0 11px; border-radius: 6px;
  border: 1px solid var(--border); background: var(--surface2); color: var(--text); font: inherit; font-size: 12.5px; cursor: pointer;
  white-space: nowrap; transition: border-color 0.12s, background 0.12s;
}
.fds-btn:hover:not(:disabled) { border-color: var(--og-line-2, var(--border)); background: var(--bg-hover); }
.fds-btn:disabled { opacity: 0.45; cursor: default; }
.fds-btn-sm { height: 24px; padding: 0 8px; font-size: 12px; }
.fds-btn-icon { width: 28px; padding: 0; justify-content: center; }
.fds-btn-icon .lite-icon { width: 16px; height: 16px; }
.fds-btn-primary { background: var(--accent); border-color: var(--accent); color: var(--on-accent, #08201c); font-weight: 600; }
.fds-btn-primary:hover:not(:disabled) { background: color-mix(in srgb, var(--accent) 88%, white); border-color: var(--accent); }
.fds-btn-danger { background: var(--color-danger, #e0554c); border-color: var(--color-danger, #e0554c); color: #fff; font-weight: 600; }
.fds-btn-ghost-danger { background: transparent; color: var(--text-muted); }
.fds-btn-ghost-danger:hover:not(:disabled) { color: var(--color-danger, #e0554c); border-color: color-mix(in srgb, var(--color-danger, #e0554c) 55%, transparent); background: transparent; }
.fds-linkbtn { background: none; border: 0; padding: 0; color: var(--accent); cursor: pointer; font: inherit; font-size: inherit; }
.fds-linkbtn:hover { text-decoration: underline; }
.fds-confirm { display: inline-flex; align-items: center; gap: 6px; }
.fds-confirm-hint { font-family: var(--mono); font-size: 11.5px; color: var(--text-muted); }

/* main */
.fds-main { flex: 1; min-width: 0; display: flex; flex-direction: column; min-height: 0; }
.fds-head {
  display: flex; align-items: flex-end; justify-content: space-between; gap: 16px;
  padding: 18px 24px 16px; border-bottom: 1px solid var(--border);
}
.fds-head h1 { margin: 4px 0 2px; font-size: 20px; font-weight: 650; display: flex; align-items: center; gap: 8px; letter-spacing: -0.01em; }
.fds-sub { color: var(--text-muted); font-size: 12.5px; }
.fds-head-actions { display: flex; gap: 8px; align-items: center; }

.fds-split { flex: 1; min-height: 0; display: flex; }
.fds-tables { width: 260px; flex: none; border-right: 1px solid var(--border); overflow-y: auto; padding: 12px 10px; }
.fds-search { display: flex; align-items: center; gap: 6px; padding: 0 9px; height: 30px; border: 1px solid var(--border); border-radius: 7px; background: var(--bg); color: var(--text-muted); margin-bottom: 8px; }
.fds-search:focus-within { border-color: var(--accent-line, var(--accent)); }
.fds-search input { flex: 1; min-width: 0; border: 0; outline: none; background: transparent; color: var(--text); font: inherit; font-size: 12.5px; }
.fds-table {
  display: grid; grid-template-columns: auto 1fr auto; grid-template-areas: 'i n c' '. v v'; align-items: center; column-gap: 8px; row-gap: 3px;
  width: 100%; text-align: left; padding: 7px 9px; border-radius: 7px; border: 1px solid transparent; background: transparent; color: var(--text); cursor: pointer; font: inherit;
}
.fds-table:hover { background: var(--surface); }
.fds-table.active { background: var(--surface2); border-color: var(--border); }
.fds-table .fds-inline-icon { grid-area: i; color: var(--text-muted); }
.fds-table.active .fds-inline-icon { color: var(--accent); }
.fds-table-name { grid-area: n; font-family: var(--mono); font-size: 12.5px; overflow: hidden; text-overflow: ellipsis; }
.fds-table-cols { grid-area: c; font-size: 11px; color: var(--text-muted); }
.fds-table .fds-node-chip { grid-area: v; justify-self: start; font-size: 10.5px; padding: 0 7px; }

.fds-detail { flex: 1; min-width: 0; overflow-y: auto; padding: 16px 20px 24px; display: flex; flex-direction: column; gap: 14px; }
.fds-scroll { flex: 1; min-height: 0; overflow-y: auto; padding: 16px 24px 24px; display: flex; flex-direction: column; gap: 14px; }

/* cards (portal result frames) */
.fds-card { background: var(--surface); border: 1px solid var(--border); border-radius: 8px; overflow: hidden; flex: none; }
.fds-card-accent { border-color: color-mix(in srgb, var(--accent) 35%, var(--border)); }
.fds-card-head { display: flex; align-items: center; gap: 10px; padding: 9px 14px; border-bottom: 1px solid var(--border); background: var(--surface2); min-height: 42px; flex-wrap: wrap; }
.fds-card-title { font-size: 13px; font-weight: 600; color: var(--text); }
.fds-card-foot { padding: 6px 14px; font-size: 11.5px; color: var(--text-muted); border-top: 1px solid var(--border); }
.fds-code-inline { font-family: var(--mono); font-size: 11.5px; color: var(--text-muted); }

table.fds-grid, table.fds-rows { width: 100%; border-collapse: collapse; }
.fds-grid th, .fds-rows th {
  text-align: left; padding: 7px 14px; font-size: 11px; font-weight: 600; color: var(--text-muted);
  border-bottom: 1px solid var(--border); background: var(--surface); position: sticky; top: 0;
}
.fds-grid td { padding: 7px 14px; border-bottom: 1px solid var(--border); vertical-align: middle; }
.fds-grid tr:last-child td { border-bottom: 0; }
.fds-grid tr:hover td { background: var(--bg-hover); }
.fds-type { color: var(--neo4j); }
.fds-rows-wrap { max-height: 420px; overflow: auto; }
.fds-rows th { font-family: var(--mono); background: var(--surface2); }
.fds-rows td { padding: 6px 14px; border-bottom: 1px solid var(--border); font-family: var(--mono); font-size: 12px; white-space: nowrap; }
.fds-rows td.num { color: var(--neo4j); text-align: right; }
.fds-rows td.str { color: var(--accent); }
.fds-rows td.nul { color: var(--text-muted); font-style: italic; }
.fds-rows tr:hover td { background: var(--bg-hover); }

/* map */
.fds-map { display: block; width: 100%; padding: 6px 8px 10px; }
.fds-map-col { text-anchor: middle; font-size: 11px; font-weight: 600; letter-spacing: .1em; text-transform: uppercase; fill: var(--text-muted); }
.fds-map-rule { stroke: var(--border); }
.fds-map-node { cursor: pointer; }
.fds-map-node rect { fill: var(--surface2); stroke: var(--border); transition: stroke .12s; }
.fds-map-node:hover rect { stroke: var(--accent); }
.fds-map-node circle { fill: var(--accent); }
.fds-map-label { font-size: 12.5px; font-weight: 600; fill: var(--text); }
.fds-map-src { font-family: var(--mono); font-size: 9.5px; fill: var(--text-muted); }
.fds-map-edge path { fill: none; stroke: var(--og-line-2, #4a5566); stroke-width: 1.5; }
.fds-map-edge rect { fill: var(--surface); stroke: color-mix(in srgb, var(--neo4j) 45%, transparent); }
.fds-map-edge text { text-anchor: middle; font-family: var(--mono); font-size: 10.5px; fill: var(--neo4j); }
.fds-map-edge:hover path { stroke: var(--neo4j); }
.fds-map-arrow { fill: var(--og-line-2, #4a5566); }

/* forms */
.fds-form { display: flex; gap: 12px; padding: 14px 14px 4px; flex-wrap: wrap; align-items: flex-end; }
.fds-form label, .fds-form-grid label { display: flex; flex-direction: column; gap: 5px; font-size: 11.5px; color: var(--text-muted); font-weight: 500; }
.fds-form input, .fds-form select {
  height: 30px; min-width: 180px; padding: 0 9px; border-radius: 6px; border: 1px solid var(--border);
  background: var(--bg); color: var(--text); font-size: 12.5px; outline: none;
}
.fds-form input:focus, .fds-form select:focus { border-color: var(--accent); }
.fds-form-rel input, .fds-form-rel select { min-width: 140px; }
.fds-arrow { color: var(--text-muted); font-family: var(--mono); }
.fds-arrow-big { align-self: center; padding-top: 18px; font-size: 16px; }
.fds-props { padding: 10px 14px 4px; }
.fds-props-head { display: flex; align-items: baseline; gap: 10px; font-size: 11.5px; color: var(--text-muted); font-weight: 500; margin-bottom: 6px; }
.fds-prop { display: grid; grid-template-columns: 18px minmax(120px, 200px) 18px minmax(140px, 220px); align-items: center; gap: 8px; padding: 3px 0; cursor: pointer; }
.fds-prop.off .fds-mono { color: var(--text-muted); text-decoration: line-through; }
.fds-prop-as { height: 26px; padding: 0 8px; border-radius: 5px; border: 1px solid var(--border); background: var(--bg); color: var(--text); outline: none; }
.fds-prop-as:focus { border-color: var(--accent); }
.fds-prop-as:disabled { opacity: 0.4; }
.fds-form-actions { display: flex; align-items: center; justify-content: flex-end; gap: 12px; padding: 0 14px 14px; }

/* statement preview (portal pre.code) */
.fds-stmt { margin: 12px 14px; border: 1px solid var(--border); border-radius: 7px; background: var(--bg); overflow: hidden; }
.fds-stmt-label { padding: 6px 10px; border-bottom: 1px solid var(--border); font-size: 10px; }
.fds-stmt-code { margin: 0; padding: 10px 12px; font-family: var(--mono); font-size: 12px; color: var(--text); white-space: pre-wrap; word-break: break-all; line-height: 1.55; }
.fds-stmt-err { padding: 10px 12px; font-size: 12px; color: var(--color-danger, #e0554c); }
.fds-stmt-code .kw, .fds-log .kw, .fds-confirm-hint .kw { color: var(--neo4j); }
.fds-stmt-code .lit, .fds-log .lit, .fds-confirm-hint .lit { color: var(--yellow); }

.fds-err { color: var(--color-danger, #e0554c); font-size: 12.5px; }
.fds-banner {
  display: flex; align-items: flex-start; gap: 10px; margin: 12px 24px 0; padding: 10px 12px; border-radius: 8px; flex: none;
  border: 1px solid color-mix(in srgb, var(--color-danger, #e0554c) 45%, transparent);
  background: color-mix(in srgb, var(--color-danger, #e0554c) 8%, transparent); color: var(--color-danger, #e0554c);
}
.fds-banner .fds-inline-icon { margin-top: 2px; }
.fds-banner-body { flex: 1; display: flex; flex-direction: column; gap: 3px; font-size: 12.5px; }
.fds-banner-body b { font-weight: 600; color: var(--text); }
.fds-banner-body code { font-family: var(--mono); font-size: 11.5px; color: var(--text-muted); }
.fds-err-top { display: flex; align-items: center; gap: 10px; padding: 10px 24px; border-bottom: 1px solid var(--border); background: color-mix(in srgb, var(--color-danger, #e0554c) 8%, transparent); }
.fds-empty { padding: 22px; text-align: center; color: var(--text-muted); font-size: 12.5px; }
.fds-empty-big { flex: 1; display: grid; place-items: center; }

/* log */
.fds-log { border-top: 1px solid var(--border); background: var(--surface); flex: none; max-height: 40vh; display: flex; flex-direction: column; }
.fds-log-toggle {
  display: flex; align-items: center; gap: 8px; width: 100%; padding: 8px 24px; border: 0; background: transparent; cursor: pointer;
  font: inherit; font-size: 11px; font-weight: 600; letter-spacing: 0.08em; text-transform: uppercase; color: var(--text-muted); text-align: left;
}
.fds-log-last { margin-left: 10px; text-transform: none; letter-spacing: 0; font-weight: 400; font-family: var(--mono); color: var(--accent); white-space: nowrap; overflow: hidden; text-overflow: ellipsis; }
.fds-log-last.bad { color: var(--color-danger, #e0554c); }
.fds-log ol { list-style: none; margin: 0; padding: 0 24px 10px; overflow-y: auto; }
.fds-log li { display: flex; flex-direction: column; gap: 2px; padding: 7px 0; border-top: 1px solid var(--border); }
.fds-log li code { font-family: var(--mono); font-size: 12px; color: var(--text); word-break: break-all; }
.fds-log li span { font-family: var(--mono); font-size: 11.5px; color: var(--accent); }
.fds-log li.bad span { color: var(--color-danger, #e0554c); }

/* connect dialog */
.fds-modal-back { position: absolute; inset: 0; background: rgba(5, 8, 12, 0.55); display: grid; place-items: center; z-index: 20; }
.fds-modal { width: min(640px, calc(100% - 48px)); background: var(--surface); border: 1px solid var(--border); border-radius: 10px; box-shadow: var(--shadow-pop); }
.fds-modal > header { display: flex; align-items: flex-start; justify-content: space-between; padding: 16px 18px 6px; }
.fds-modal h2 { margin: 4px 0 0; font-size: 17px; font-weight: 650; }
.fds-modal-desc { margin: 0; padding: 0 18px; color: var(--text-muted); font-size: 12.5px; line-height: 1.6; }
.fds-form-grid { display: grid; grid-template-columns: 1fr 1fr; gap: 12px 14px; padding: 16px 18px 4px; }
.fds-form-grid .span2 { grid-column: span 2; }
.fds-form-grid input, .fds-form-grid select {
  height: 32px; padding: 0 10px; border-radius: 6px; border: 1px solid var(--border); background: var(--bg); color: var(--text); font-size: 12.5px; outline: none;
}
.fds-form-grid input:focus, .fds-form-grid select:focus { border-color: var(--accent); }
.fds-form-grid textarea.fds-secret {
  padding: 8px 10px; border-radius: 6px; border: 1px solid var(--border); background: var(--bg); color: var(--text); font-size: 11.5px; outline: none; resize: vertical; -webkit-text-security: disc;
}
.fds-form-grid textarea.fds-secret:focus { border-color: var(--accent); }
.fds-checks { display: flex; flex-wrap: wrap; gap: 6px 18px; }
.fds-form-grid .fds-check { flex-direction: row; align-items: center; gap: 6px; color: var(--text); cursor: pointer; }
.fds-form-grid .fds-check input { height: auto; }
.fds-modal .fds-stmt { margin: 14px 18px; }
.fds-modal > footer { display: flex; align-items: center; gap: 8px; padding: 0 18px 16px; }
</style>
