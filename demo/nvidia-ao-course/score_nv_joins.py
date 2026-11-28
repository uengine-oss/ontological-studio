"""NVIDIA 내보내기(YAML)의 semantic_fks 를 11-14 비교와 같은 규칙(score_joins_r3.py)으로 채점한다.
    python3 score_nv_joins.py <export.yaml> [true-fks.tsv]"""
import json, sys, yaml
exp = yaml.safe_load(open(sys.argv[1]))
truth_path = sys.argv[2] if len(sys.argv) > 2 else '/Users/uengine/worktrees/wwi-studio/data/true-fks.tsv'
truth = set()
for line in open(truth_path).read().splitlines()[1:]:
    if '\t' in line:
        ch, pa = line.split('\t'); s, t, c = ch.split('.'); ps, pt, pc = pa.split('.')
        truth.add((f"{t}.{c}", f"{pt}.{pc}"))
col = {}
for db in exp['data_layer']['databases']:
    for sc in db['schemas']:
        for t in sc['tables']:
            for c in t['columns']:
                col[c['id']] = f"{t['name']}.{c['name']}"
attr = {a['id']: col.get(a['column_id']) for t in exp['semantic_layer']['terms'] for a in t['columns_attributes']}
audit = lambda e: e[0].endswith('.lasteditedby')
def score(pred):
    out = {}
    for label, f in (('all', lambda e: True), ('business', lambda e: not audit(e)), ('audit', audit)):
        T = {e for e in truth if f(e)}; P = {e for e in pred if f(e)}
        und = {e for e in P if e in T or (e[1], e[0]) in T}
        out[label] = dict(pred=len(P), truth=len(T), tp=len(P & T), precision=round(len(und) / len(P), 3) if P else None,
                          recall=round(len(P & T) / len(T), 3) if T else None)
    return out
res = {}
for name, keep in (('all_semantic_fks', lambda e: True), ('use_in_join_paths', lambda e: e['use_in_join_paths'])):
    pred = {(col.get(e['column_id']), attr.get(e['column_attribute_id'])) for e in exp['semantic_layer']['semantic_fks'] if keep(e)}
    pred = {p for p in pred if p[0] and p[1]}
    res[name] = score(pred)
res['audit_not_in_source'] = sorted(' -> '.join(p) for p in {(col.get(e['column_id']), attr.get(e['column_attribute_id'])) for e in exp['semantic_layer']['semantic_fks']} if audit(p) and p not in truth)[:40]
print(json.dumps(res, indent=1))
