"""HTTP API for sandbox file operations."""

from __future__ import annotations

from fastapi import APIRouter, File, Form, UploadFile
from fastapi.responses import FileResponse

from .service import clear_workspace_files, copy_output_file, delete_upload_file, list_workspace_files, save_uploads
from .workspace import set_session

router = APIRouter(tags=["files"])


@router.post("/api/upload")
async def upload_files(
    files: list[UploadFile] = File(...),
    session_id: str = Form(""),
):
    """Upload user files into the sandbox workspace."""

    # 대화마다 폴더가 갈린다 — 한 폴더를 모두가 쓰면 앞 대화의 산출물이 다음 대화의
    # 파일 목록에 섞인다(`workspace._local_root` 참조). 프론트는 이미 이 값을 보내고
    # 있었고, 여기서 버려지고 있었다.
    set_session(session_id)
    uploaded = await save_uploads(files)
    return {"uploaded": uploaded}


@router.get("/api/files")
async def list_files(session_id: str = ""):
    """List uploaded and generated files."""

    set_session(session_id)
    return list_workspace_files()


@router.delete("/api/files/{filename:path}")
async def delete_file(filename: str, session_id: str = ""):
    """Delete an uploaded file."""
    set_session(session_id)
    deleted = delete_upload_file(filename)
    if deleted:
        return {"status": "ok", "filename": filename}
    return {"status": "not_found", "filename": filename}


@router.get("/api/uploads/{filename}")
async def get_upload_file(filename: str, session_id: str = "", download: bool = False):
    """올린 파일 하나를 돌려준다 — 파일 패널에서 눌러 보거나 내려받기.

    경로를 조립하지 않고 업로드 폴더의 실제 파일 목록에서 **이름이 정확히 같은 것만** 고른다
    (`../` 같은 경로 이동이 끼어들 자리가 없다). 텍스트 계열은 브라우저에서 바로 보이게
    inline 으로, `download=true` 면 첨부로 보낸다.
    """
    import mimetypes

    from .workspace import list_local_upload_files

    set_session(session_id)
    match = next((p for p in list_local_upload_files() if p.name == filename), None)
    if match is None:
        return {"error": f"파일을 찾을 수 없습니다: {filename}"}
    media = mimetypes.guess_type(match.name)[0] or "application/octet-stream"
    if match.suffix.lower() in (".md", ".markdown", ".txt", ".csv", ".json", ".sql", ".yaml", ".yml"):
        media = "text/plain; charset=utf-8"
    return FileResponse(
        match,
        media_type=media,
        filename=match.name,
        content_disposition_type="attachment" if download else "inline",
    )


@router.get("/api/download/{filename:path}")
async def download_file(filename: str, session_id: str = ""):
    """Download a generated output file from the sandbox."""

    set_session(session_id)
    local_path = copy_output_file(filename)
    if local_path:
        return FileResponse(
            local_path,
            media_type="application/octet-stream",
            filename=filename.split("/")[-1],
        )
    return {"error": f"파일을 찾을 수 없습니다: {filename}"}


@router.post("/api/sandbox/clear")
async def clear_sandbox(session_id: str = ""):
    """Delete all files in the sandbox /workspace directory."""
    try:
        set_session(session_id)
        clear_workspace_files()
        return {"status": "ok", "message": "샌드박스 파일이 모두 삭제되었습니다."}
    except Exception as exc:
        return {"status": "error", "error": str(exc)}
