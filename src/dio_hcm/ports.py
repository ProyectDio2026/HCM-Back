from uuid import UUID, uuid5

MDM_NAMESPACE = UUID("6f0d4c2e-9a1b-4d3e-8c70-1a2b3c4d5e6f")


class MdmError(Exception):
    pass


class ErpRejected(Exception):
    pass


class LocalMdm:
    """Adaptador local hasta que exista el process de MDM."""

    def __init__(self) -> None:
        self.people: dict[tuple[str, str, str], str] = {}
        self.terminated: dict[str, str] = {}
        self.fail = False

    def upsert_employee(
        self,
        *,
        tenant_id: str,
        doc_type: str,
        doc_number: str,
        first_name: str,
        last_name: str,
        hire_date: str,
        master_id: str | None = None,
    ) -> str:
        if self.fail:
            raise MdmError("mdm no disponible")
        key = (tenant_id, doc_type, doc_number)
        if key in self.people:
            return self.people[key]
        assigned = master_id or str(uuid5(MDM_NAMESPACE, "|".join(key)))
        self.people[key] = assigned
        return assigned

    def terminate(self, master_id: str, termination_date: str) -> None:
        if self.fail:
            raise MdmError("mdm no disponible")
        self.terminated[master_id] = termination_date


class LocalErp:
    """Adaptador local de journals/from-payroll. Una clave, un asiento."""

    def __init__(self) -> None:
        self.journals: dict[str, str] = {}
        self.payloads: list[dict] = []
        self.fail = False

    def post_payroll(self, *, idempotency_key: str, payload: dict) -> str:
        if self.fail:
            raise ErpRejected("periodo cerrado")
        self.payloads.append(payload)
        if idempotency_key not in self.journals:
            from uuid import uuid4

            self.journals[idempotency_key] = str(uuid4())
        return self.journals[idempotency_key]
