import json
from datetime import date
from decimal import Decimal
from uuid import uuid4

import pytest
from fastapi.testclient import TestClient

from dio_hcm.catalog import PARAM_DEFAULTS
from dio_hcm.main import create_app
from dio_hcm.models import AuditLog, OutboxEvent, PayrollParam
from dio_hcm.settings import Settings

TENANT = "11111111-1111-4111-8111-111111111111"
TENANT_B = "44444444-4444-4444-8444-444444444444"
ACTOR = "22222222-2222-4222-8222-222222222222"
OTHER = "66666666-6666-4666-8666-666666666666"
LEGAL = "33333333-3333-4333-8333-333333333333"

HR = " ".join(
    [
        "hcm.employee.read",
        "hcm.employee.write",
        "hcm.employee.sensitive_read",
        "hcm.employee.sensitive_write",
        "hcm.employee.terminate",
        "hcm.contract.read",
        "hcm.contract.write",
        "hcm.leave.read",
        "hcm.leave.write",
        "hcm.leave.approve",
        "hcm.payroll.read",
        "hcm.payroll.write",
        "hcm.payroll.calculate",
        "hcm.payroll.approve",
        "hcm.payroll.post",
        "hcm.payroll.config",
        "hcm.payroll.lines_read",
        "hcm.payslip.read",
        "mdm.employee.merge",
    ]
)


@pytest.fixture
def app():
    return create_app(Settings(database_url="sqlite://", data_key="test-key"))


@pytest.fixture
def client(app):
    with TestClient(app) as test:
        yield test


def headers(tenant=TENANT, actor=ACTOR, scopes=HR, licensed="hcm"):
    """Sesión firmada de HCM (como la que entrega POST /v1/hcm/auth/sso)."""
    from dio_hcm.auth import create_session_token

    token = create_session_token(
        Settings(database_url="sqlite://").session_secret,
        tenant_id=tenant,
        user_id=actor,
        scopes=scopes.split(),
        licensed=licensed.replace(",", " ").split(),
        minutes=5,
    )
    return {"Authorization": f"Bearer {token}"}


def ik(base=None, key=None):
    data = dict(base or headers())
    data["Idempotency-Key"] = key or str(uuid4())
    return data


def employee_body(**extra):
    body = {
        "legal_entity_master_id": LEGAL,
        "hire_date": "2026-01-01",
        "person_doc_type": "CC",
        "person_doc_number": "1234567890",
        "first_name": "Ana",
        "last_name": "Ruiz",
        "work_email": "ana@example.com",
        "position_title": "Analista",
    }
    body.update(extra)
    return body


def hire(client, body=None, tenant=TENANT):
    response = client.post("/v1/hcm/employees", headers=ik(headers(tenant)), json=body or employee_body())
    assert response.status_code == 201, response.text
    return response.json()


def contract(client, employee_id, salary="5000000", tenant=TENANT):
    response = client.post(
        "/v1/hcm/contracts",
        headers=ik(headers(tenant)),
        json={
            "employee_id": employee_id,
            "contract_type": "indefinite",
            "start_date": "2026-01-01",
            "salary_base": salary,
            "salary_currency": "COP",
            "pay_frequency": "monthly",
        },
    )
    assert response.status_code == 201, response.text
    return response.json()


def period(client, code="2026-01", start="2026-01-01", end="2026-01-31", tenant=TENANT):
    response = client.post(
        "/v1/hcm/payroll-periods",
        headers=ik(headers(tenant)),
        json={
            "legal_entity_master_id": LEGAL,
            "code": code,
            "start_date": start,
            "end_date": end,
            "pay_date": "2026-02-05",
        },
    )
    assert response.status_code == 201, response.text
    return response.json()


def run(client, period_id, tenant=TENANT, kind="regular"):
    response = client.post(
        "/v1/hcm/payroll-runs",
        headers=ik(headers(tenant)),
        json={"period_id": period_id, "legal_entity_master_id": LEGAL, "run_kind": kind},
    )
    assert response.status_code == 201, response.text
    return response.json()


def balanced_map(client, tenant=TENANT):
    elements = client.get("/v1/hcm/pay-elements", headers=headers(tenant)).json()["items"]
    by_code = {item["code"]: item["id"] for item in elements}

    def item(code, account, side):
        return {"pay_element_id": by_code[code], "account_code": account, "side": side}

    items = [
        item("BASIC", "510506", "debit"),
        item("TRANSPORT", "510527", "debit"),
        item("HEALTH_EE", "237005", "credit"),
        item("PENSION_EE", "238005", "credit"),
        item("HEALTH_ER", "510569", "debit"),
        item("HEALTH_ER", "237005", "credit"),
        item("PENSION_ER", "510570", "debit"),
        item("PENSION_ER", "238005", "credit"),
        item("SENA_ER", "510572", "debit"),
        item("SENA_ER", "237010", "credit"),
        item("ICBF_ER", "510572", "debit"),
        item("ICBF_ER", "237010", "credit"),
        item("CAJA_ER", "510572", "debit"),
        item("CAJA_ER", "237010", "credit"),
        item("NET_PAY", "250505", "credit"),
    ]
    response = client.put("/v1/hcm/payroll-gl-map", headers=ik(headers(tenant)), json={"items": items})
    assert response.status_code == 200, response.text


def events(app, tenant=TENANT):
    db = app.state.session_factory()
    try:
        return db.query(OutboxEvent).filter(OutboxEvent.tenant_id == tenant).all()
    finally:
        db.close()


def test_health(client):
    assert client.get("/health").json()["service"] == "hcm"


def test_hire_anchors_mdm_and_hides_salary(client, app):
    created = hire(client)
    assert created["employee_master_id"]
    assert created["employment_status"] == "active"
    assert "salary_base" not in created
    listed = client.get("/v1/hcm/employees", headers=headers()).json()["items"]
    assert listed[0]["id"] == created["id"]
    hired = [row.payload for row in events(app) if row.event_type == "employee.hired"]
    assert hired[0]["source"] == "urn:dio:hcm"
    assert "salary" not in json.dumps(hired[0])
    same = client.post("/v1/hcm/employees", headers=ik(), json=employee_body())
    assert same.status_code == 409
    assert same.json()["error_code"] == "EMPLOYEE_ALREADY_EXISTS"


def test_idempotent_replay_and_conflict(client):
    key = str(uuid4())
    first = client.post("/v1/hcm/employees", headers=ik(key=key), json=employee_body())
    second = client.post("/v1/hcm/employees", headers=ik(key=key), json=employee_body())
    assert first.json()["id"] == second.json()["id"]
    conflict = client.post(
        "/v1/hcm/employees",
        headers=ik(key=key),
        json=employee_body(person_doc_number="999"),
    )
    assert conflict.status_code == 409
    assert conflict.json()["error_code"] == "IDEMPOTENCY_CONFLICT"


def test_mdm_failure_blocks_hire(client, app):
    app.state.mdm.fail = True
    response = client.post("/v1/hcm/employees", headers=ik(), json=employee_body())
    assert response.status_code == 422
    assert response.json()["error_code"] == "EMPLOYEE_MASTER_REQUIRED"


def test_contract_carries_salary_and_employee_does_not(client):
    created = hire(client)
    saved = contract(client, created["id"])
    assert saved["salary_base"] == "5000000"
    fetched = client.get(f"/v1/hcm/employees/{created['id']}", headers=headers())
    assert "salary_base" not in fetched.json()
    assert fetched.headers["etag"] == "1"


def test_sensitive_is_masked_and_scoped(client):
    created = hire(client)
    saved = client.put(
        f"/v1/hcm/employees/{created['id']}/sensitive",
        headers=ik(),
        json={"bank_account_masked": "123456789012", "bank_code": "007", "account_type": "savings"},
    )
    assert saved.status_code == 200
    assert saved.json()["bank_account_masked"] == "********9012"
    assert "123456789012" not in saved.text
    denied = client.get(
        f"/v1/hcm/employees/{created['id']}/sensitive",
        headers=headers(scopes="hcm.employee.read"),
    )
    assert denied.status_code == 403
    assert denied.json()["error_code"] == "SENSITIVE_SCOPE_DENIED"


def test_leave_approval_consumes_vacation_balance(client, app):
    created = hire(client)
    request = client.post(
        "/v1/hcm/leave-requests",
        headers=ik(),
        json={
            "employee_id": created["id"],
            "leave_type": "vacation",
            "start_date": "2026-02-02",
            "end_date": "2026-02-02",
        },
    )
    assert request.status_code == 201
    approved = client.post(f"/v1/hcm/leave-requests/{request.json()['id']}/approve", headers=ik())
    assert approved.status_code == 200
    assert approved.json()["status"] == "approved"
    balances = client.get("/v1/hcm/leave-balances", headers=headers()).json()["items"]
    vacation = next(item for item in balances if item["leave_type"] == "vacation")
    assert vacation["balance_days"] == "14"
    published = next(row.payload for row in events(app) if row.event_type == "leave.approved")
    assert published["data"]["employee_master_id"] == created["employee_master_id"]
    assert published["data"]["leave_type"] == "vacation"
    blob = json.dumps(published["data"])
    assert "salary" not in blob
    assert "bank" not in blob


def test_calculate_publishes_aggregates_without_lines(client, app):
    created = hire(client)
    contract(client, created["id"])
    opened = period(client)
    payroll = run(client, opened["id"])
    calculated = client.post(f"/v1/hcm/payroll-runs/{payroll['id']}/calculate", headers=ik())
    assert calculated.status_code == 200, calculated.text
    totals = calculated.json()["aggregate_totals"]
    assert totals == {
        "total_earnings": "5000000",
        "total_deductions": "400000",
        "employee_net": "4600000",
        "employer_cost": "6475000",
    }
    published = [row.payload for row in events(app) if row.event_type == "payrollrun.calculated"]
    assert "employee_master_id" not in json.dumps(published[0]["data"])
    assert "lines" not in published[0]["data"]
    denied = client.get(
        f"/v1/hcm/payroll-runs/{payroll['id']}/lines",
        headers=headers(scopes="hcm.payroll.read"),
    )
    assert denied.status_code == 403
    assert denied.json()["error_code"] == "SENSITIVE_SCOPE_DENIED"
    lines = client.get(f"/v1/hcm/payroll-runs/{payroll['id']}/lines", headers=headers())
    assert lines.status_code == 200
    assert len(lines.json()["items"]) == 9


def test_post_sends_a_balanced_journal_once(client, app):
    created = hire(client)
    contract(client, created["id"])
    opened = period(client)
    payroll = run(client, opened["id"])
    assert client.post(f"/v1/hcm/payroll-runs/{payroll['id']}/calculate", headers=ik()).status_code == 200
    approved = client.post(f"/v1/hcm/payroll-runs/{payroll['id']}/approve", headers=ik())
    assert approved.status_code == 200
    assert any(row.event_type == "payrollrun.approved" for row in events(app))
    missing = client.post(f"/v1/hcm/payroll-runs/{payroll['id']}/post", headers=ik())
    assert missing.status_code == 409
    assert missing.json()["error_code"] == "GL_MAP_INCOMPLETE"
    balanced_map(client)
    key = str(uuid4())
    posted = client.post(f"/v1/hcm/payroll-runs/{payroll['id']}/post", headers=ik(key=key))
    assert posted.status_code == 200, posted.text
    replay = client.post(f"/v1/hcm/payroll-runs/{payroll['id']}/post", headers=ik(key=key))
    again = client.post(f"/v1/hcm/payroll-runs/{payroll['id']}/post", headers=ik())
    assert posted.json()["erp_journal_id"] == replay.json()["erp_journal_id"] == again.json()["erp_journal_id"]
    assert len(app.state.erp.payloads) == 1
    payload = app.state.erp.payloads[0]
    assert "employee_master_id" not in json.dumps(payload)
    debit = sum(Decimal(line["debit"]) for line in payload["lines"])
    credit = sum(Decimal(line["credit"]) for line in payload["lines"])
    assert debit == credit == Decimal("6475000")
    posted_event = next(row.payload for row in events(app) if row.event_type == "payrollrun.posted")
    assert posted_event["data"]["erp_journal_id"] == posted.json()["erp_journal_id"]


def test_unbalanced_map_is_rejected(client):
    created = hire(client)
    contract(client, created["id"])
    opened = period(client)
    payroll = run(client, opened["id"])
    client.post(f"/v1/hcm/payroll-runs/{payroll['id']}/calculate", headers=ik())
    client.post(f"/v1/hcm/payroll-runs/{payroll['id']}/approve", headers=ik())
    elements = client.get("/v1/hcm/pay-elements", headers=headers()).json()["items"]
    basic = next(item["id"] for item in elements if item["code"] == "BASIC")
    net = next(item["id"] for item in elements if item["code"] == "NET_PAY")
    client.put(
        "/v1/hcm/payroll-gl-map",
        headers=ik(),
        json={"items": [
            {"pay_element_id": basic, "account_code": "510506", "side": "debit"},
            {"pay_element_id": net, "account_code": "250505", "side": "debit"},
        ]},
    )
    response = client.post(f"/v1/hcm/payroll-runs/{payroll['id']}/post", headers=ik())
    assert response.status_code == 409
    assert response.json()["error_code"] in {"GL_MAP_INCOMPLETE", "UNBALANCED_PAYROLL_GL"}


def test_erp_rejection_keeps_the_run_approved(client, app):
    created = hire(client)
    contract(client, created["id"])
    opened = period(client)
    payroll = run(client, opened["id"])
    client.post(f"/v1/hcm/payroll-runs/{payroll['id']}/calculate", headers=ik())
    client.post(f"/v1/hcm/payroll-runs/{payroll['id']}/approve", headers=ik())
    balanced_map(client)
    app.state.erp.fail = True
    response = client.post(f"/v1/hcm/payroll-runs/{payroll['id']}/post", headers=ik())
    assert response.status_code == 409
    assert response.json()["error_code"] == "ERP_POST_FAILED"
    runs = client.get("/v1/hcm/payroll-runs", headers=headers()).json()["items"]
    assert runs[0]["status"] == "approved"
    assert app.state.erp.journals == {}


def test_terminate_excludes_the_next_run(client, app):
    created = hire(client)
    contract(client, created["id"])
    response = client.post(
        f"/v1/hcm/employees/{created['id']}/terminate",
        headers=ik(),
        json={"termination_date": "2026-01-15"},
    )
    assert response.status_code == 200
    assert response.json()["employment_status"] == "terminated"
    assert app.state.mdm.terminated[created["employee_master_id"]] == "2026-01-15"
    opened = period(client, code="2026-03", start="2026-03-01", end="2026-03-31")
    payroll = run(client, opened["id"])
    calculated = client.post(f"/v1/hcm/payroll-runs/{payroll['id']}/calculate", headers=ik())
    assert calculated.json()["aggregate_totals"]["employee_net"] == "0"
    assert any(row.event_type == "employee.terminated" for row in events(app))


def test_merge_repoints_open_lines(client):
    created = hire(client)
    contract(client, created["id"])
    opened = period(client)
    payroll = run(client, opened["id"])
    client.post(f"/v1/hcm/payroll-runs/{payroll['id']}/calculate", headers=ik())
    survivor = "77777777-7777-4777-8777-777777777777"
    response = client.post(
        "/v1/hcm/internal/employee-merged",
        headers=headers(),
        json={"survivor_master_id": survivor, "loser_master_id": created["employee_master_id"]},
    )
    assert response.status_code == 200
    assert response.json()["updated_lines"] > 0
    employee = client.get(f"/v1/hcm/employees/{created['id']}", headers=headers()).json()
    assert employee["employee_master_id"] == survivor
    lines = client.get(f"/v1/hcm/payroll-runs/{payroll['id']}/lines", headers=headers()).json()["items"]
    assert {line["employee_master_id"] for line in lines} == {survivor}


def test_tenant_isolation_on_payslips(client):
    created = hire(client)
    contract(client, created["id"])
    opened = period(client)
    payroll = run(client, opened["id"])
    client.post(f"/v1/hcm/payroll-runs/{payroll['id']}/calculate", headers=ik())
    own = client.get("/v1/hcm/payslips", headers=headers()).json()["items"]
    foreign = client.get("/v1/hcm/payslips", headers=headers(TENANT_B)).json()["items"]
    assert len(own) == 1
    assert foreign == []


def test_unlicensed_module_is_forbidden(client):
    response = client.get("/v1/hcm/employees", headers=headers(licensed="erp"))
    assert response.status_code == 403
    assert response.json()["error_code"] == "MODULE_NOT_LICENSED"


def test_dual_approval_blocks_the_calculator(client, app):
    created = hire(client)
    contract(client, created["id"])
    opened = period(client)
    payroll = run(client, opened["id"])
    client.post(f"/v1/hcm/payroll-runs/{payroll['id']}/calculate", headers=ik())
    db = app.state.session_factory()
    db.add(
        PayrollParam(
            tenant_id=TENANT,
            key="require_dual_approve",
            value_json=True,
            effective_from=date(2026, 1, 2),
        )
    )
    db.commit()
    db.close()
    denied = client.post(f"/v1/hcm/payroll-runs/{payroll['id']}/approve", headers=ik())
    assert denied.status_code == 403
    assert denied.json()["error_code"] == "SOD_CONFLICT"
    approved = client.post(
        f"/v1/hcm/payroll-runs/{payroll['id']}/approve",
        headers=ik(headers(actor=OTHER)),
    )
    assert approved.status_code == 200
    assert approved.json()["approved_by"] == OTHER


def test_audit_has_no_amount_column(app):
    assert "amount" not in {column.name for column in AuditLog.__table__.columns}


def _param_body(**overrides):
    items = []
    for key, value in PARAM_DEFAULTS.items():
        items.append({"key": key, "value": overrides.get(key, value), "effective_from": "2026-01-01"})
    return {"items": items}


def test_payroll_params_apply_by_effective_date(client):
    created = hire(client)
    contract(client, created["id"])
    saved = client.put("/v1/hcm/payroll-params", headers=ik(), json=_param_body(smmlv="10000000"))
    assert saved.status_code == 200, saved.text
    assert any(item["key"] == "smmlv" and item["value"] == "10000000" for item in saved.json()["items"])
    opened = period(client)
    payroll = run(client, opened["id"])
    calculated = client.post(f"/v1/hcm/payroll-runs/{payroll['id']}/calculate", headers=ik())
    assert calculated.status_code == 200, calculated.text
    lines = client.get(f"/v1/hcm/payroll-runs/{payroll['id']}/lines", headers=headers()).json()["items"]
    elements = {item["code"]: item["id"] for item in client.get("/v1/hcm/pay-elements", headers=headers()).json()["items"]}
    amounts = {line["pay_element_id"]: line["amount"] for line in lines}
    assert amounts[elements["TRANSPORT"]] == "249095"


def test_overtime_input_is_calculated(client):
    created = hire(client)
    contract(client, created["id"])
    client.put(
        "/v1/hcm/payroll-params",
        headers=ik(),
        json=_param_body(ordinary_hours_month="200"),
    )
    opened = period(client)
    payroll = run(client, opened["id"])
    stored = client.put(
        f"/v1/hcm/payroll-runs/{payroll['id']}/inputs",
        headers=ik(),
        json={"items": [{"employee_id": created["id"], "code": "OVERTIME", "quantity": "2"}]},
    )
    assert stored.status_code == 200, stored.text
    assert stored.json()["items"][0]["quantity"] == "2"
    client.post(f"/v1/hcm/payroll-runs/{payroll['id']}/calculate", headers=ik())
    lines = client.get(f"/v1/hcm/payroll-runs/{payroll['id']}/lines", headers=headers()).json()["items"]
    elements = {item["code"]: item["id"] for item in client.get("/v1/hcm/pay-elements", headers=headers()).json()["items"]}
    amounts = {line["pay_element_id"]: line["amount"] for line in lines}
    assert amounts[elements["OVERTIME"]] == "62500"


def test_prima_run_can_share_the_period(client):
    created = hire(client)
    contract(client, created["id"], salary="3600000")
    opened = period(client, code="2026-S1", start="2026-01-01", end="2026-01-30")
    monthly = run(client, opened["id"])
    prima = run(client, opened["id"], kind="prima")
    assert monthly["run_kind"] == "regular"
    assert prima["run_kind"] == "prima"
    calculated = client.post(f"/v1/hcm/payroll-runs/{prima['id']}/calculate", headers=ik())
    assert calculated.status_code == 200, calculated.text
    assert calculated.json()["aggregate_totals"]["employee_net"] == "300000"
    assert "BASIC" not in {
        item["code"]
        for item in client.get("/v1/hcm/pay-elements", headers=headers()).json()["items"]
        if item["id"] in {
            line["pay_element_id"]
            for line in client.get(f"/v1/hcm/payroll-runs/{prima['id']}/lines", headers=headers()).json()["items"]
        }
    }


# ---------- Ingreso solo desde el portal ----------


def portal_token(**overrides):
    from datetime import datetime, timedelta, timezone

    import jwt

    claims = {
        "iss": "dio-login",
        "aud": "hcm",
        "sub": "ana",
        "name": "Ana Ruiz",
        "email": "ana@example.com",
        "tenant_id": TENANT,
        "actor_id": ACTOR,
        "role": "hcm_readonly",
        "exp": datetime.now(timezone.utc) + timedelta(seconds=60),
    }
    claims.update(overrides)
    secret = overrides.pop("secret", None) or Settings(database_url="sqlite://").sso_secret
    claims.pop("secret", None)
    return jwt.encode(claims, secret, algorithm="HS256")


def test_cabeceras_inventadas_no_dan_acceso(client):
    """Lo que el navegador ponga en cabeceras ya no identifica a nadie."""
    forged = {
        "X-Tenant-Id": TENANT,
        "X-Actor-Id": ACTOR,
        "X-Scopes": HR,
        "X-Licensed-Modules": "hcm",
    }
    response = client.get("/v1/hcm/employees", headers=forged)
    assert response.status_code == 401
    assert client.get("/v1/hcm/employees").status_code == 401
    assert client.get("/v1/hcm/employees", headers={"Authorization": "Bearer basura"}).status_code == 401


def test_sesion_firmada_con_otra_clave_no_sirve(client):
    from dio_hcm.auth import create_session_token

    fake = create_session_token(
        "clave-de-un-atacante", tenant_id=TENANT, user_id=ACTOR, scopes=HR.split(), licensed=["hcm"], minutes=5
    )
    response = client.get("/v1/hcm/employees", headers={"Authorization": f"Bearer {fake}"})
    assert response.status_code == 401


def test_sso_del_portal_da_sesion_con_permisos_del_rol(client):
    response = client.post("/v1/hcm/auth/sso", json={"token": portal_token()})
    assert response.status_code == 200
    body = response.json()
    assert body["user"]["role"] == "hcm_readonly"
    assert body["user"]["tenant_id"] == TENANT
    assert "hcm.employee.write" not in body["scopes"]
    session = {"Authorization": f"Bearer {body['access_token']}"}

    assert client.get("/v1/hcm/employees", headers=session).status_code == 200
    # Solo lectura: no puede crear empleados aunque lo intente.
    denied = client.post("/v1/hcm/employees", headers=ik(session), json=employee_body())
    assert denied.status_code == 403


def test_sso_rechaza_tokens_que_no_son_del_portal(client):
    from datetime import datetime, timezone

    invalid = [
        portal_token(secret="otra-clave"),
        portal_token(aud="crm"),
        portal_token(iss="alguien"),
        portal_token(exp=datetime(2020, 1, 1, tzinfo=timezone.utc)),
        portal_token(role="superadmin"),
        portal_token(tenant_id="no-es-uuid"),
        "basura",
    ]
    for token in invalid:
        response = client.post("/v1/hcm/auth/sso", json={"token": token})
        assert response.status_code in (401, 403), token
