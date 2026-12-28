"""참고 모델 문서(patches/studio-backend/0012) — 업로드 역할, 색인 제외, 구축 지시문의 `[참고 모델]`.

`runtime/studio` 의 파이썬으로 돈다(LLM·데이터베이스 불필요, 샌드박스는 임시 폴더): test/backend-reference-models.test.js 가 부른다.
    PYTHONPATH=runtime/studio/app runtime/studio/python/bin/python3 test/backend/reference_models_check.py
"""

import json
import os
import sys
import tempfile
import unicodedata
from pathlib import Path

tmp_root = Path(tempfile.mkdtemp(prefix="refmodels-"))
os.environ["SANDBOX_BACKEND"] = "local"
os.environ["LOCAL_SANDBOX_ROOT"] = str(tmp_root / "sandbox")
os.environ["SESSION_DB_PATH"] = str(tmp_root / "sessions.db")

from fastapi import FastAPI  # noqa: E402
from fastapi.testclient import TestClient  # noqa: E402

from backend.src.modules.files import api as files_api  # noqa: E402
from backend.src.modules.files import workspace  # noqa: E402

results = {}


def check(name, ok, detail=""):
    results[name] = bool(ok)
    print(("ok   " if ok else "FAIL ") + name + (f" — {detail}" if detail else ""), flush=True)


app = FastAPI()
app.include_router(files_api.router)
client = TestClient(app)
base = Path(os.environ["LOCAL_SANDBOX_ROOT"])


def upload(session, name, body=b"x", role=None):
    data = {"session_id": session}
    if role is not None:
        data["role"] = role
    r = client.post("/api/upload", files=[("files", (name, body))], data=data)
    return r.json()["uploaded"]


def listing(session):
    return {u["name"]: u["role"] for u in client.get("/api/files", params={"session_id": session}).json()["uploads"]}


def put_role(session, name, role):
    from urllib.parse import quote

    return client.put(f"/api/files/{quote(name)}/role", params={"session_id": session}, json={"role": role}).json()


def roles_file(session):
    return base / "sessions" / session / "upload_roles.json"


# ── 1. 업로드 API ────────────────────────────────────────────────────────────

S1, S2 = "sess-one", "sess-two"
up = upload(S1, "data.csv", b"a,b\n1,2\n")
check("역할 없이 올리면 source", up[0].get("role") == "source" and listing(S1) == {"data.csv": "source"}, json.dumps(up, ensure_ascii=False))
check("source 뿐이면 역할 표를 만들지 않는다", not roles_file(S1).exists())

up = upload(S1, "TMF632 Party.pdf", b"%PDF-1.4", role="reference")
check("role=reference 로 올린다", up[0].get("role") == "reference")
check("목록에 역할이 붙는다", listing(S1) == {"data.csv": "source", "TMF632 Party.pdf": "reference"}, json.dumps(listing(S1), ensure_ascii=False))
check("역할 표는 업로드 폴더 밖 대화 폴더에", roles_file(S1).is_file()
      and not (base / "sessions" / S1 / "uploads" / "upload_roles.json").exists()
      and not (base / "uploads" / "upload_roles.json").exists())
check("역할 표는 목록에 뜨지 않는다", "upload_roles.json" not in listing(S1))

up = upload(S1, "bad.txt", b"x", role="no-such-role")
check("모르는 역할은 저장하지 않고 오류", "error" in up[0] and "bad.txt" not in listing(S1), json.dumps(up, ensure_ascii=False))
up = upload(S1, "empty-role.txt", b"x", role="")
check("빈 역할은 source", up[0].get("role") == "source")

r = put_role(S1, "data.csv", "reference")
check("PUT: source → reference", r == {"status": "ok", "name": "data.csv", "role": "reference"} and listing(S1)["data.csv"] == "reference", json.dumps(r))
r = put_role(S1, "data.csv", "source")
check("PUT: reference → source", r["status"] == "ok" and listing(S1)["data.csv"] == "source")
r = put_role(S1, "data.csv", "nope")
check("PUT: 모르는 역할은 error", r["status"] == "error" and listing(S1)["data.csv"] == "source", json.dumps(r, ensure_ascii=False))
r = put_role(S1, "ghost.pdf", "reference")
check("PUT: 없는 파일은 not_found, 표에 유령 항목 없음", r["status"] == "not_found"
      and "ghost.pdf" not in json.loads(roles_file(S1).read_text(encoding="utf-8")), json.dumps(r))

# 한글·공백·NFD
nfc = "표준 모델 정의서.pdf"
nfd = unicodedata.normalize("NFD", nfc)
assert nfd != nfc
up = upload(S1, nfd, b"%PDF", role="reference")
check("NFD 이름은 NFC 로 저장", up[0]["name"] == nfc and listing(S1).get(nfc) == "reference", up[0]["name"])
r = put_role(S1, nfd, "source")
check("PUT: NFD 이름으로도 찾고 NFC 로 돌려준다", r.get("status") == "ok" and r.get("name") == nfc and listing(S1)[nfc] == "source", json.dumps(r, ensure_ascii=False))
r = put_role(S1, nfc, "reference")
check("PUT: 한글·공백 이름", r.get("status") == "ok" and listing(S1)[nfc] == "reference")

# 이름이 role 로 끝나는 파일: PUT 과 DELETE 가 서로 가로채지 않는다
upload(S1, "role", b"x")
r = put_role(S1, "role", "reference")
check("PUT: 이름이 'role' 인 파일", r.get("status") == "ok" and listing(S1)["role"] == "reference", json.dumps(r))
d = client.delete("/api/files/role", params={"session_id": S1}).json()
check("DELETE /api/files/role 은 삭제 경로로 간다", d.get("status") == "ok" and "role" not in listing(S1), json.dumps(d))
d = client.delete("/api/files/x/role", params={"session_id": S1})
check("DELETE …/role 은 PUT 경로에 걸리지 않는다(405 아님)", d.status_code == 200 and d.json().get("status") == "not_found", str(d.status_code))
check("GET /api/files 는 그대로", client.get("/api/files", params={"session_id": S1}).status_code == 200)

# 지우고 같은 이름으로 다시 올리면 역할이 남지 않는다
d = client.delete(f"/api/files/{'TMF632 Party.pdf'}", params={"session_id": S1}).json()
check("삭제", d.get("status") == "ok" and "TMF632 Party.pdf" not in listing(S1))
check("삭제하면 역할도 지운다", "TMF632 Party.pdf" not in json.loads(roles_file(S1).read_text(encoding="utf-8")))
upload(S1, "TMF632 Party.pdf", b"%PDF-1.7")
check("다시 올리면 역할이 남지 않는다", listing(S1)["TMF632 Party.pdf"] == "source")
upload(S1, "TMF632 Party.pdf", b"%PDF-1.7", role="reference")
upload(S1, "TMF632 Party.pdf", b"%PDF-1.7")
check("같은 이름으로 다시 올리면 이번 역할(기본 source)", listing(S1)["TMF632 Party.pdf"] == "source")
upload(S1, "TMF632 Party.pdf", b"%PDF-1.7", role="reference")

# 대화끼리 갈린다
upload(S2, "data.csv", b"other")
check("다른 대화의 같은 이름은 영향 없음", listing(S2) == {"data.csv": "source"} and listing(S1)["TMF632 Party.pdf"] == "reference")
put_role(S2, "data.csv", "reference")
check("한 대화의 역할 변경은 다른 대화에 번지지 않는다", listing(S2)["data.csv"] == "reference" and listing(S1)["data.csv"] == "source")
r = put_role(S2, "TMF632 Party.pdf", "source")
check("다른 대화의 파일은 not_found", r["status"] == "not_found")

# 에이전트가 보는 샌드박스 루트 사본에도 역할 표는 없다
check("샌드박스 루트 uploads 에 역할 표 없음", not any(p.name.startswith("upload_roles") or p.name.endswith(".tmp")
                                               for p in (base / "uploads").iterdir()))
check("대화 업로드 폴더에도 없음", not any(p.name.startswith("upload_roles") for p in (base / "sessions" / S1 / "uploads").iterdir()))

# ── 2. 색인은 참고 자료를 빼고 ────────────────────────────────────────────────

try:
    from backend.src.modules.document_indexing.service import DocumentIndexingService

    svc = DocumentIndexingService(ocr_service=object())
    with workspace.session_scope(S1):
        docs = sorted(p.name for p in svc.list_uploaded_document_paths())
        pdfs = sorted(p.name for p in svc.list_uploaded_pdf_paths())
        refs = workspace.list_reference_upload_names()
    check("색인 대상에서 참고 자료 제외", "TMF632 Party.pdf" not in docs and nfc not in docs and "data.csv" in docs, json.dumps(docs, ensure_ascii=False))
    check("PDF 색인 대상에서도 제외", "TMF632 Party.pdf" not in pdfs and nfc not in pdfs, json.dumps(pdfs, ensure_ascii=False))
    check("list_reference_upload_names", sorted(refs) == sorted(["TMF632 Party.pdf", nfc]), json.dumps(refs, ensure_ascii=False))
except ImportError as exc:  # 무거운 의존성이 없으면
    check("DocumentIndexingService import", False, str(exc))

# ── 3. 구축 지시문 ───────────────────────────────────────────────────────────

from backend.src.modules.agent_session import service as svc_mod  # noqa: E402

payload = {
    "intent": "망 장애 영향 분석", "golden_questions": ["Q1"],
    "documents": ["data.csv", "TMF632 Party.pdf", nfd],
    "reference_documents": ["TMF632 Party.pdf", nfd, "TMF632 Party.pdf", "a/b.yang"],
}
ctx = svc_mod._parse_build_context(json.dumps(payload, ensure_ascii=False))
check("reference_documents: NFC·중복 제거·'/' 제거", ctx["reference_documents"] == ["TMF632 Party.pdf", nfc, "ab.yang"], json.dumps(ctx["reference_documents"], ensure_ascii=False))
check("documents 에서 참고 자료를 뺀다 (NFD 도)", ctx["documents"] == ["data.csv"], json.dumps(ctx["documents"], ensure_ascii=False))

prompt = svc_mod._compose_build_prompt("구축해 줘", ctx)


def block(text, label):
    if label not in text:
        return None
    return text.split(label, 1)[1].split("\n\n", 1)[0]


ref_block = block(prompt, "[참고 모델]")
doc_block = block(prompt, "[업로드 문서]")
check("[참고 모델] 에 경로", ref_block is not None and "/workspace/uploads/TMF632 Party.pdf" in ref_block
      and f"/workspace/uploads/{nfc}" in ref_block, ref_block)
check("[업로드 문서] 에 참고 자료 없음", doc_block is not None and "TMF632" not in doc_block and nfc not in doc_block, doc_block)

roundtrip = svc_mod._parse_build_context(json.dumps(ctx, ensure_ascii=False))
check("저장했다 되살린 문맥도 같다 (후속 턴)", roundtrip == ctx)

cont = svc_mod._compose_continuation_prompt("계속", ctx, "no-such-session", "build")
check("후속 지시문에도 [참고 모델]", "[참고 모델]\n- /workspace/uploads/TMF632 Party.pdf" in cont and "[업로드 문서]" not in cont)

ctx_none = svc_mod._parse_build_context(json.dumps({"intent": "i", "golden_questions": ["Q"], "documents": ["a.pdf"]}))
check("참고 자료가 없으면 [참고 모델] 블록 없음", "[참고 모델]" not in svc_mod._compose_build_prompt("p", ctx_none)
      and "[참고 모델]" not in svc_mod._compose_continuation_prompt("p", ctx_none, "no-such-session", "build"))

# 서버에 기억된 역할로 바로잡기 — 폼이 참고 자료를 documents 로 보내도, 후속 턴 문맥에 빠져 있어도
stale = svc_mod._parse_build_context(json.dumps({"intent": "i", "golden_questions": ["Q"],
                                                 "documents": ["data.csv", "TMF632 Party.pdf", nfc]}, ensure_ascii=False))
fixed = svc_mod._apply_upload_roles(stale, S1)
check("기억된 역할로 documents → reference_documents", fixed["documents"] == ["data.csv"]
      and fixed["reference_documents"] == ["TMF632 Party.pdf", nfc], json.dumps(fixed, ensure_ascii=False))
check("기억된 참고 자료가 없는 대화는 그대로", svc_mod._apply_upload_roles(stale, "empty-session") == stale)
keep = svc_mod._parse_build_context(json.dumps({"documents": ["x.pdf"], "reference_documents": ["y.yang"]}))
check("폼이 준 참고 자료는 유지", svc_mod._apply_upload_roles(keep, S2)["reference_documents"] == ["y.yang", "data.csv"])

# 반대 방향 — 첫 턴에 참고 자료였던 파일을 적재 대상으로 바꾸면 후속 턴(저장된 문맥)에 반영된다
first = svc_mod._parse_build_context(json.dumps({"intent": "i", "golden_questions": ["Q"],
                                                 "documents": ["data.csv"],
                                                 "reference_documents": ["TMF632 Party.pdf", nfc, "gone.owl"]},
                                                ensure_ascii=False))
saved = json.loads(json.dumps(first, ensure_ascii=False))          # DB 에 저장된 첫 턴 문맥
put_role(S1, "TMF632 Party.pdf", "source")
later = svc_mod._apply_upload_roles(svc_mod._parse_build_context(json.dumps(saved, ensure_ascii=False)), S1)
check("참고 자료 → 적재 대상 변경이 후속 턴에 반영", later["documents"] == ["data.csv", "TMF632 Party.pdf"]
      and later["reference_documents"] == [nfc, "gone.owl"], json.dumps(later, ensure_ascii=False))
cont = svc_mod._compose_continuation_prompt("계속", later, "no-such-session", "build")
check("후속 지시문의 [참고 모델] 에서 빠진다", "TMF632" not in (block(cont, "[참고 모델]") or ""), block(cont, "[참고 모델]"))
check("폴더에 없는 이름(gone.owl)은 그대로 참고 자료", "gone.owl" in later["reference_documents"])
put_role(S1, "TMF632 Party.pdf", "reference")
same = svc_mod._parse_build_context(json.dumps({"documents": ["data.csv", "empty-role.txt"],
                                                "reference_documents": ["TMF632 Party.pdf", nfc]}, ensure_ascii=False))
check("표와 맞으면 받은 문맥을 그대로 돌려준다", svc_mod._apply_upload_roles(same, S1) is same)
mixed = svc_mod._parse_build_context(json.dumps({"documents": ["TMF632 Party.pdf", "data.csv", "empty-role.txt"],
                                                 "reference_documents": ["z.owl"]}, ensure_ascii=False))
m = svc_mod._apply_upload_roles(mixed, S1)
check("순서: 제자리 → 옮겨 온 것 → 표에만 있는 것, 중복 없음", m["documents"] == ["data.csv", "empty-role.txt"]
      and m["reference_documents"] == ["z.owl", "TMF632 Party.pdf", nfc], json.dumps(m, ensure_ascii=False))

# ── 4. 비우기 ───────────────────────────────────────────────────────────────

c = client.post("/api/sandbox/clear", params={"session_id": S1}).json()
check("clear: 파일과 역할 표를 함께 지운다", c["status"] == "ok" and listing(S1) == {} and not roles_file(S1).exists())
check("clear: 다른 대화는 그대로", listing(S2) == {"data.csv": "reference"})

# ── 5. Docker 모드: 역할 표는 호스트 캐시 바로 아래 (docker 호출 없이 되는 부분만) ─────────────

from backend.src.shared.kernel import settings as settings_mod  # noqa: E402

os.environ["SANDBOX_BACKEND"] = "docker"
settings_mod.get_settings.cache_clear()
cache = tmp_root / "docker-cache" / "uploads"
cache.mkdir(parents=True)
workspace._DOCKER_LOCAL_UPLOAD_ROOT = cache
(cache / "spec.yang").write_text("module x {}")
ok = workspace.set_upload_role("spec.yang", "reference")
check("docker: 역할 표는 .cache/upload_roles.json", ok and (cache.parent / "upload_roles.json").is_file()
      and not (cache / "upload_roles.json").exists()
      and workspace.list_uploads() == [{"name": "spec.yang", "size": "11 B", "role": "reference"}], json.dumps(workspace.list_uploads()))
os.environ["SANDBOX_BACKEND"] = "local"
settings_mod.get_settings.cache_clear()

failed = [k for k, v in results.items() if not v]
print(f"\n{len(results) - len(failed)}/{len(results)} passed")
sys.exit(1 if failed else 0)
