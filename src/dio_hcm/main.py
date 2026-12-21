from uuid import uuid4

from fastapi import FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse
from sqlalchemy.exc import IntegrityError

from dio_hcm.api import router
from dio_hcm.session_api import router as session_router
from dio_hcm.db import align_schema, build_fernet, make_engine, make_session_factory
from dio_hcm.errors import ApiError
from dio_hcm.ports import LocalErp, LocalMdm
from dio_hcm.settings import Settings


def _problem(request: Request, status: int, code: str, title: str, detail: str | None = None) -> JSONResponse:
    body = {
        "type": f"urn:dio:error:{code}",
        "title": title,
        "status": status,
        "error_code": code,
        "detail": detail or title,
        "request_id": getattr(request.state, "request_id", ""),
    }
    tenant_id = getattr(request.state, "tenant_id", None)
    if tenant_id:
        body["tenant_id"] = tenant_id
    return JSONResponse(status_code=status, content=body, media_type="application/problem+json")


def create_app(settings: Settings | None = None) -> FastAPI:
    settings = settings or Settings()
    engine = make_engine(settings.resolved_database_url(), settings.resolved_schema())
    align_schema(engine)
    app = FastAPI(title="Dio HCM API", version="0.1.0")
    app.state.settings = settings
    app.state.engine = engine
    app.state.session_factory = make_session_factory(engine)
    app.state.mdm = LocalMdm()
    app.state.erp = LocalErp()
    app.state.fernet = build_fernet(settings.data_key)
    app.add_middleware(
        CORSMiddleware,
        allow_origins=["http://localhost:4200", "http://127.0.0.1:4200"],
        allow_credentials=True,
        allow_methods=["*"],
        allow_headers=["*"],
    )

    @app.middleware("http")
    async def request_id(request: Request, call_next):
        request.state.request_id = request.headers.get("x-request-id") or str(uuid4())
        return await call_next(request)

    @app.exception_handler(ApiError)
    async def on_api_error(request: Request, exc: ApiError):
        return _problem(request, exc.status, exc.code, exc.title, exc.detail)

    @app.exception_handler(RequestValidationError)
    async def on_validation(request: Request, exc: RequestValidationError):
        return _problem(request, 400, "VALIDATION_ERROR", "El cuerpo no cumple el contrato")

    @app.exception_handler(IntegrityError)
    async def on_conflict(request: Request, exc: IntegrityError):
        return _problem(request, 409, "CONFLICT", "El registro entra en conflicto con uno existente")

    @app.get("/health")
    def health():
        return {"status": "ok", "service": "hcm"}

    app.include_router(session_router)
    app.include_router(router)
    return app


app = create_app()


def run() -> None:
    import uvicorn

    uvicorn.run("dio_hcm.main:app", host="127.0.0.1", port=8082, reload=False)
