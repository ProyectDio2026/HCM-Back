# HCM

System of Record del detalle laboral y salarial. El salario no se publica en MDM, en eventos de nómina ni en el asiento que recibe el ERP.

Contrato: `proyecto_dio/contracts/openapi/hcm.openapi.yaml`.

## Runtime

Python 3.12+ con FastAPI, SQLAlchemy y Alembic. En desarrollo la base es SQLite (`var/hcm.db`, relativa a esta carpeta). PostgreSQL usa el mismo esquema y, al migrar, activa row-level security con la variable de sesión `dio.tenant_id`.

MDM y el ERP se reemplazan por adaptadores locales mientras no existan.

### Ingreso

Solo se entra desde el portal DIO (proyecto Login); HCM no tiene login propio y no acepta identidad en cabeceras.

1. El portal firma un token de un solo uso (audiencia `hcm`) con su `SSO_SECRET`.
2. HCM-Front lo canjea en `POST /v1/hcm/auth/sso`: se verifica la firma con `HCM_SSO_SECRET` (la misma clave) y se devuelve una sesión de HCM firmada con `HCM_SESSION_SECRET`, con los permisos del rol que asignó Permisos.
3. Cada petición lleva `Authorization: Bearer <sesión>`. Tenant, actor y permisos salen de esa sesión firmada; sin ella la API responde 401.

Variables obligatorias (ver `.env.example`): `HCM_DATA_KEY`, `HCM_SSO_SECRET`, `HCM_SESSION_SECRET` y, para PostgreSQL, `HCM_DATABASE_URL` / `HCM_DATABASE_PASSWORD`.

```powershell
python -m pip install -e ".[dev]"
python -m pytest
python -m uvicorn dio_hcm.main:app --port 8082
```

La interfaz está en `HCM-Front`, ruta `/hcm`. El shell de desarrollo reenvía `/v1` a este puerto.

## Nómina

La semilla carga conceptos de Colombia y parámetros de referencia con vigencia 2026-01-01: salario mínimo 1.750.905 (Decreto 1469 de 2025) y auxilio de transporte 249.095 (Decreto 1470 de 2025). `GET` y `PUT /v1/hcm/payroll-params` los editan por vigencia (`effective_from` / `effective_to`). La semilla no pisa un valor que el tenant ya guardó. Si al guardar falta un parámetro obligatorio, vuelve el valor de referencia.

`NET_PAY` es la contrapartida del neto. El asiento se arma solo con el mapa contable y los totales de concepto. Si faltan cuentas responde `GL_MAP_INCOMPLETE`. Si no cuadra, `UNBALANCED_PAYROLL_GL`. Si el ERP rechaza, la corrida sigue `approved`.

La retención usa `retefuente_brackets`: tramos `{from, to, rate, subtract}` en pesos. El impuesto del tramo es `base * rate - subtract`, sobre el devengado gravable. Con la tabla vacía se usa `retefuente_rate`, que la semilla deja en 0. La base no incluye el auxilio ni las cesantías.

Las horas se cargan en `PUT /v1/hcm/payroll-runs/{id}/inputs` antes de calcular. `OVERTIME` es hora extra diurna (semilla 1,25) y `OT_NIGHT` nocturna (semilla 1,75). `RECARGO_NOCTURNO` (0,35) y `RECARGO_DOMINICAL` (0,90) se suman a la hora ordinaria, que ya está en el básico. La hora sale de `salario / ordinary_hours_month` (semilla 182). Esas horas entran al IBC; el auxilio no. Esas tasas son parámetros, no una tabla cerrada.

`run_kind` elige la corrida: `regular`, `prima`, `cesantias` o `final`. Prima y cesantías son `(salario + auxilio si aplica) * días del periodo / benefit_divisor` (semilla 360). Los intereses son `cesantías * cesantias_interest_rate * días / 360` (semilla 12 %). La liquidación final suma prima, cesantías, intereses y vacaciones (`salario * saldo / vacation_pay_divisor`, semilla 30). No repite el salario del mes. Un periodo puede tener una corrida de cada tipo.

La nómina electrónica queda en `dian_ne_status = none`. El despacho DIAN es de la Fase 1.6. Aprobar una ausencia publica `leave.approved` con el empleado, el tipo y las fechas, sin salario.
