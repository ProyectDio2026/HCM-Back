from uuid import UUID

from fastapi import APIRouter, Depends, Query, Request
from fastapi.responses import JSONResponse

from dio_hcm.auth import require
from dio_hcm.deps import Ctx, get_ctx
from dio_hcm.errors import ApiError
from dio_hcm.hr import (
    approve_leave,
    create_contract,
    create_employee,
    create_leave,
    get_employee,
    get_sensitive,
    list_balances,
    list_contracts,
    list_employees,
    list_leave,
    merge_employee,
    patch_employee,
    put_sensitive,
    terminate_employee,
)
from dio_hcm.idempotency import begin, finish
from dio_hcm.payroll import (
    approve_run,
    calculate_run,
    create_element,
    create_period,
    create_run,
    get_gl_map,
    get_inputs,
    get_params,
    list_elements,
    list_lines,
    list_payslips,
    list_periods,
    list_runs,
    post_run,
    put_gl_map,
    put_inputs,
    put_params,
)
from dio_hcm.schemas import (
    ContractWrite,
    EmployeeWrite,
    GlMapWrite,
    InputsWrite,
    LeaveWrite,
    MergeWrite,
    ParamsWrite,
    PayElementWrite,
    PeriodWrite,
    RunWrite,
    SensitiveWrite,
    TerminateWrite,
)

router = APIRouter(prefix="/v1/hcm")


def _path_id(value: str) -> str:
    try:
        return str(UUID(value))
    except ValueError as exc:
        raise ApiError(400, "VALIDATION_ERROR", "El identificador no es un UUID") from exc


def _limit(limit: int = Query(50, ge=1, le=100)) -> int:
    return limit


def _command(ctx: Ctx, body, status: int, producer):
    key = ctx.request.headers.get("idempotency-key")
    payload = None if body is None else body.model_dump(mode="json")
    digest, replay = begin(ctx.db, ctx.actor.tenant_id, key, ctx.request.url.path, payload)
    if replay is not None:
        headers = {"ETag": replay.etag} if replay.etag else {}
        return JSONResponse(status_code=replay.status_code, content=replay.response_json, headers=headers)
    result = producer()
    tag = str(result["version"]) if isinstance(result, dict) and "version" in result else None
    finish(ctx.db, ctx.actor.tenant_id, key or "", digest, status, result, tag)
    headers = {"ETag": tag} if tag else {}
    return JSONResponse(status_code=status, content=result, headers=headers)


@router.get("/employees")
def employees(ctx: Ctx = Depends(get_ctx), _=Depends(require("hcm.employee.read")), cursor: str | None = None, limit: int = Depends(_limit)):
    return list_employees(ctx, cursor, limit)


@router.post("/employees", status_code=201)
def post_employee(body: EmployeeWrite, ctx: Ctx = Depends(get_ctx), _=Depends(require("hcm.employee.write"))):
    return _command(ctx, body, 201, lambda: create_employee(ctx, body))


@router.get("/employees/{employee_id}")
def employee(employee_id: str, ctx: Ctx = Depends(get_ctx), _=Depends(require("hcm.employee.read"))):
    result = get_employee(ctx, _path_id(employee_id))
    return JSONResponse(result, headers={"ETag": str(result["version"])})


@router.patch("/employees/{employee_id}")
def patch_employee_route(
    employee_id: str,
    body: EmployeeWrite,
    request: Request,
    ctx: Ctx = Depends(get_ctx),
    _=Depends(require("hcm.employee.write")),
):
    result = patch_employee(ctx, _path_id(employee_id), body, request.headers.get("if-match"))
    return JSONResponse(result, headers={"ETag": str(result["version"])})


@router.get("/employees/{employee_id}/sensitive")
def read_sensitive(employee_id: str, ctx: Ctx = Depends(get_ctx), _=Depends(require("hcm.employee.sensitive_read", sensitive=True))):
    return get_sensitive(ctx, _path_id(employee_id))


@router.put("/employees/{employee_id}/sensitive")
def write_sensitive(
    employee_id: str,
    body: SensitiveWrite,
    ctx: Ctx = Depends(get_ctx),
    _=Depends(require("hcm.employee.sensitive_write", sensitive=True)),
):
    employee = _path_id(employee_id)
    return _command(ctx, body, 200, lambda: put_sensitive(ctx, employee, body))


@router.post("/employees/{employee_id}/terminate")
def terminate(employee_id: str, body: TerminateWrite, ctx: Ctx = Depends(get_ctx), _=Depends(require("hcm.employee.terminate"))):
    employee = _path_id(employee_id)
    return _command(ctx, body, 200, lambda: terminate_employee(ctx, employee, body))


@router.get("/contracts")
def contracts(
    ctx: Ctx = Depends(get_ctx),
    _=Depends(require("hcm.contract.read")),
    employee_id: str | None = None,
    cursor: str | None = None,
    limit: int = Depends(_limit),
):
    return list_contracts(ctx, employee_id, cursor, limit)


@router.post("/contracts", status_code=201)
def post_contract(body: ContractWrite, ctx: Ctx = Depends(get_ctx), _=Depends(require("hcm.contract.write"))):
    return _command(ctx, body, 201, lambda: create_contract(ctx, body))


@router.get("/leave-balances")
def balances(ctx: Ctx = Depends(get_ctx), _=Depends(require("hcm.leave.read")), employee_id: str | None = None):
    return list_balances(ctx, employee_id)


@router.get("/leave-requests")
def leaves(
    ctx: Ctx = Depends(get_ctx),
    _=Depends(require("hcm.leave.read")),
    employee_id: str | None = None,
    cursor: str | None = None,
    limit: int = Depends(_limit),
):
    return list_leave(ctx, employee_id, cursor, limit)


@router.post("/leave-requests", status_code=201)
def post_leave(body: LeaveWrite, ctx: Ctx = Depends(get_ctx), _=Depends(require("hcm.leave.write"))):
    return _command(ctx, body, 201, lambda: create_leave(ctx, body))


@router.post("/leave-requests/{leave_id}/approve")
def approve(leave_id: str, ctx: Ctx = Depends(get_ctx), _=Depends(require("hcm.leave.approve"))):
    leave = _path_id(leave_id)
    return _command(ctx, None, 200, lambda: approve_leave(ctx, leave))


@router.get("/pay-elements")
def elements(ctx: Ctx = Depends(get_ctx), _=Depends(require("hcm.payroll.config")), limit: int = Depends(_limit)):
    return list_elements(ctx, limit)


@router.post("/pay-elements", status_code=201)
def post_element(body: PayElementWrite, ctx: Ctx = Depends(get_ctx), _=Depends(require("hcm.payroll.config"))):
    return _command(ctx, body, 201, lambda: create_element(ctx, body))


@router.get("/payroll-params")
def read_params(ctx: Ctx = Depends(get_ctx), _=Depends(require("hcm.payroll.config"))):
    return get_params(ctx)


@router.put("/payroll-params")
def write_params(body: ParamsWrite, ctx: Ctx = Depends(get_ctx), _=Depends(require("hcm.payroll.config"))):
    return _command(ctx, body, 200, lambda: put_params(ctx, body))


@router.get("/payroll-periods")
def periods(ctx: Ctx = Depends(get_ctx), _=Depends(require("hcm.payroll.read")), limit: int = Depends(_limit)):
    return list_periods(ctx, limit)


@router.post("/payroll-periods", status_code=201)
def post_period(body: PeriodWrite, ctx: Ctx = Depends(get_ctx), _=Depends(require("hcm.payroll.write"))):
    return _command(ctx, body, 201, lambda: create_period(ctx, body))


@router.get("/payroll-runs")
def runs(ctx: Ctx = Depends(get_ctx), _=Depends(require("hcm.payroll.read")), limit: int = Depends(_limit)):
    return list_runs(ctx, limit)


@router.post("/payroll-runs", status_code=201)
def post_payroll_run(body: RunWrite, ctx: Ctx = Depends(get_ctx), _=Depends(require("hcm.payroll.write"))):
    return _command(ctx, body, 201, lambda: create_run(ctx, body))


@router.get("/payroll-runs/{run_id}/inputs")
def read_inputs(run_id: str, ctx: Ctx = Depends(get_ctx), _=Depends(require("hcm.payroll.read"))):
    return get_inputs(ctx, _path_id(run_id))


@router.put("/payroll-runs/{run_id}/inputs")
def write_inputs(run_id: str, body: InputsWrite, ctx: Ctx = Depends(get_ctx), _=Depends(require("hcm.payroll.write"))):
    run = _path_id(run_id)
    return _command(ctx, body, 200, lambda: put_inputs(ctx, run, body))


@router.post("/payroll-runs/{run_id}/calculate")
def calculate(run_id: str, ctx: Ctx = Depends(get_ctx), _=Depends(require("hcm.payroll.calculate"))):
    run = _path_id(run_id)
    return _command(ctx, None, 200, lambda: calculate_run(ctx, run))


@router.get("/payroll-runs/{run_id}/lines")
def lines(run_id: str, ctx: Ctx = Depends(get_ctx), _=Depends(require("hcm.payroll.lines_read", sensitive=True))):
    return list_lines(ctx, _path_id(run_id))


@router.post("/payroll-runs/{run_id}/approve")
def approve_payroll(run_id: str, ctx: Ctx = Depends(get_ctx), _=Depends(require("hcm.payroll.approve"))):
    run = _path_id(run_id)
    return _command(ctx, None, 200, lambda: approve_run(ctx, run))


@router.post("/payroll-runs/{run_id}/post")
def post_payroll(run_id: str, ctx: Ctx = Depends(get_ctx), _=Depends(require("hcm.payroll.post"))):
    run = _path_id(run_id)
    return _command(ctx, None, 200, lambda: post_run(ctx, run))


@router.get("/payslips")
def payslips(
    ctx: Ctx = Depends(get_ctx),
    _=Depends(require("hcm.payslip.read")),
    employee_id: str | None = None,
    limit: int = Depends(_limit),
):
    return list_payslips(ctx, employee_id, limit)


@router.get("/payroll-gl-map")
def read_gl(ctx: Ctx = Depends(get_ctx), _=Depends(require("hcm.payroll.config"))):
    return get_gl_map(ctx)


@router.put("/payroll-gl-map")
def write_gl(body: GlMapWrite, ctx: Ctx = Depends(get_ctx), _=Depends(require("hcm.payroll.config"))):
    return _command(ctx, body, 200, lambda: put_gl_map(ctx, body))


@router.post("/internal/employee-merged")
def merged(body: MergeWrite, ctx: Ctx = Depends(get_ctx), _=Depends(require("mdm.employee.merge"))):
    return merge_employee(ctx, str(body.survivor_master_id), str(body.loser_master_id))
