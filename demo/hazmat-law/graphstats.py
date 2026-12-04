"""그래프 실측(읽기 전용) — 클래스별 노드 수, 관계 타입별 수, 발행된 모델.
   runtime/studio/python/bin/python3 graphstats.py <Studio 데이터 폴더> [클래스 …]
앱이 떠 있을 때만 된다: 백엔드 프로세스의 NEO4J_* 환경(같은 bolt 포트)을 /proc 에서 읽어 그대로 접속한다. 비밀번호는 출력하지 않는다.
"""
import json
import os
import sys

from neo4j import GraphDatabase, READ_ACCESS

ud = sys.argv[1]
labels = sys.argv[2:]
bolt = json.load(open(os.path.join(ud, 'ports.json')))['bolt']
uri = f'bolt://127.0.0.1:{bolt}'
env = None
for pid in os.listdir('/proc'):
    if not pid.isdigit():
        continue
    try:
        raw = open(f'/proc/{pid}/environ', 'rb').read().split(b'\0')
    except Exception:
        continue
    e = dict(x.decode('utf-8', 'replace').split('=', 1) for x in raw if b'=' in x)
    if e.get('NEO4J_URI') == uri and e.get('NEO4J_PASSWORD'):
        env = e
        break
if not env:
    print(json.dumps({'error': f'no process with NEO4J_URI={uri}'}))
    sys.exit(0)

out = {'classes': {}, 'relationships': [], 'published_models': []}
drv = GraphDatabase.driver(uri, auth=(env['NEO4J_USER'], env['NEO4J_PASSWORD']))
db = env.get('NEO4J_DATABASE') or None


def q(cy, p=None):
    with drv.session(database=db, default_access_mode=READ_ACCESS) as s:
        return [r.data() for r in s.run(cy, p or {})]


try:
    for lb in labels:
        try:
            out['classes'][lb] = q(f'MATCH (n:_Entity:`{lb}`) RETURN count(n) AS n')[0]['n']
        except Exception as ex:  # noqa: BLE001
            out['classes'][lb] = f'error: {ex}'
    try:
        rows = q('MATCH (a:_Entity)-[r]->(b:_Entity) RETURN labels(a) AS la, type(r) AS t, labels(b) AS lb, count(*) AS n')
        agg = {}
        for r in rows:
            fa = '|'.join(sorted(x for x in r['la'] if x != '_Entity'))
            fb = '|'.join(sorted(x for x in r['lb'] if x != '_Entity'))
            k = (fa, r['t'], fb)
            agg[k] = agg.get(k, 0) + r['n']
        out['relationships'] = [{'rel': f'{a} -[{t}]-> {b}', 'count': n} for (a, t, b), n in sorted(agg.items(), key=lambda x: -x[1])]
    except Exception as ex:  # noqa: BLE001
        try:
            rows = q('MATCH (:_Entity)-[r]->(:_Entity) RETURN type(r) AS t, count(*) AS n')
            out['relationships'] = [{'rel': r['t'], 'count': r['n']} for r in rows]
            out['relationships_note'] = f'labels per type unavailable: {ex}'
        except Exception as ex2:  # noqa: BLE001
            out['relationships_error'] = str(ex2)
    try:
        out['published_models'] = q('MATCH (m:_OntologyModel) RETURN m.schema_id AS schema_id, m.name AS name, m.published_at AS published_at')
    except Exception as ex:  # noqa: BLE001
        out['published_error'] = str(ex)
finally:
    drv.close()
print(json.dumps(out, ensure_ascii=False, default=str))
