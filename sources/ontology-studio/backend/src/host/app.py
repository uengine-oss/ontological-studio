"""FastAPI application assembly for the backend host."""

from __future__ import annotations

from contextlib import asynccontextmanager

from cliagents import shutdown_all
from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware

from ..modules.agent_bridge_mcp import router as agent_bridge_mcp
from ..modules.agent_session.api import router as agent_session_router
from ..modules.agent_session.service import warm_up_agent
from ..modules.board.api import router as board_router
from ..modules.files.api import router as files_router
from ..modules.kinetic.api import router as kinetic_router
from ..modules.ontology.api import router as ontology_router
from ..modules.ontology.datasource_api import router as datasource_router
from ..modules.quality.api import router as quality_router
from ..modules.release.api import router as release_router
from ..shared.logging import SmartLogger


@asynccontextmanager
async def lifespan(app: FastAPI):
    """Warm up infrastructure used by the application, and clean up after it."""

    del app
    SmartLogger.instance().log_startup_status()
    warm_up_agent()
    try:
        async with agent_bridge_mcp.lifespan():
            yield
    finally:
        # An external agent CLI belongs to the request that started it. One
        # still running here has outlived the server, and nothing would ever
        # collect it — a `--reload` cycle would just stack another on top.
        closed = shutdown_all()
        if closed:
            SmartLogger.log(
                "INFO",
                "Closed agent processes still running at shutdown",
                category="agent_backend",
                params={"count": closed},
            )


def create_app() -> FastAPI:
    """Create the FastAPI application."""

    app = FastAPI(title="Ontology Studio", lifespan=lifespan)
    app.add_middleware(
        CORSMiddleware,
        allow_origins=["*"],
        allow_methods=["*"],
        allow_headers=["*"],
    )
    # Registered first: the ontology router's DELETE /api/schema/classes/{name:path}
    # is greedy and would otherwise capture the nested binding/behavior routes.
    # /api/board/** 는 위 greedy 경로(/api/schema/classes/{name:path})와 겹치지
    # 않으므로 순서에 영향을 받지 않는다.
    app.include_router(board_router)
    app.include_router(datasource_router)
    # 키네틱 액션 (spec 014). /api/schema/classes/{name}/actions 가 아래 greedy DELETE 에
    # 먹히지 않도록 ontology_router 보다 먼저 둔다 — 바인딩 라우터와 같은 이유.
    app.include_router(kinetic_router)
    app.include_router(ontology_router)
    app.include_router(release_router)
    app.include_router(quality_router)
    app.include_router(files_router)
    app.include_router(agent_session_router)
    agent_bridge_mcp.mount(app)
    return app


app = create_app()
