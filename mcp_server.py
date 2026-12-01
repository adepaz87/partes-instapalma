"""
Endpoint MCP (Model Context Protocol, transporte HTTP "streamable", respuestas JSON)
de SOLO LECTURA para el bot de partes de Instapalma.

    POST /mcp      JSON-RPC 2.0: initialize, ping, tools/list, tools/call
    GET  /mcp      405 (no se usa streaming SSE)

Herramientas (devuelven JSON):
    partes(desde?)     partes de trabajo, como /partes?format=json
    resumenes(mes?)    resúmenes de fin de mes con su detalle diario
    vehiculos()        partes de vehículos

Protección: cabecera  Authorization: Bearer <MCP_TOKEN>  (o  X-Api-Token: <MCP_TOKEN>).
Queda DESACTIVADO (503) mientras no exista la variable de Railway MCP_TOKEN.
No escribe nada en la base de datos: todas las consultas son SELECT en una
transacción de solo lectura.
"""
import hmac
import json
import os
import re
from datetime import date, datetime

from flask import Blueprint, Response, request

PROTOCOL_VERSIONS = ('2025-06-18', '2025-03-26', '2024-11-05')
SERVER_INFO = {'name': 'partes-instapalma', 'title': 'Bot de partes Instapalma (solo lectura)', 'version': '1.0.0'}

MESES = {'enero': 1, 'febrero': 2, 'marzo': 3, 'abril': 4, 'mayo': 5, 'junio': 6, 'julio': 7, 'agosto': 8,
         'septiembre': 9, 'setiembre': 9, 'octubre': 10, 'noviembre': 11, 'diciembre': 12}

TOOLS = [
    {
        'name': 'partes',
        'title': 'Partes de trabajo',
        'description': ('Partes de trabajo del bot, con los mismos campos que /partes?format=json '
                        '(id, numero_parte, fecha DD/MM/AAAA, operario, cliente, obra, operarios, albaranes, '
                        'material_stock, devolucion_almacen, devolucion_almacen_obra, descripcion, terminado, '
                        'tiempo_restante, created_at, verificaciones_finalizacion). Sin "desde" devuelve los 200 '
                        'más recientes, igual que /partes; con "desde" devuelve todos los partes desde esa fecha.'),
        'inputSchema': {
            'type': 'object',
            'properties': {'desde': {'type': 'string', 'description': 'Fecha mínima del parte, AAAA-MM-DD o DD/MM/AAAA (incluida)'}},
            'additionalProperties': False,
        },
        'annotations': {'readOnlyHint': True, 'idempotentHint': True, 'openWorldHint': False},
    },
    {
        'name': 'resumenes',
        'title': 'Resúmenes de fin de mes',
        'description': ('Resúmenes de fin de mes de los operarios: detalle diario (fecha, obra, horas), horas extra, '
                        'días de vacaciones y gastos. Filtro opcional por mes "AAAA-MM".'),
        'inputSchema': {
            'type': 'object',
            'properties': {'mes': {'type': 'string', 'pattern': r'^\d{4}-\d{2}$', 'description': 'Mes del resumen, AAAA-MM'}},
            'additionalProperties': False,
        },
        'annotations': {'readOnlyHint': True, 'idempotentHint': True, 'openWorldHint': False},
    },
    {
        'name': 'vehiculos',
        'title': 'Partes de vehículos',
        'description': 'Partes de vehículos: id, matrícula, modelo, mes, km inicio, km fin, operario y fecha.',
        'inputSchema': {'type': 'object', 'properties': {}, 'additionalProperties': False},
        'annotations': {'readOnlyHint': True, 'idempotentHint': True, 'openWorldHint': False},
    },
]


class ToolError(Exception):
    """Error de uso de una herramienta (se devuelve como resultado con isError)."""


# ── utilidades ────────────────────────────────────────────────────────────────
def _fecha_param(s):
    s = str(s or '').strip()
    for fmt in ('%Y-%m-%d', '%d/%m/%Y', '%d-%m-%Y'):
        try:
            return datetime.strptime(s, fmt).date()
        except ValueError:
            pass
    raise ToolError('fecha no válida: usa AAAA-MM-DD o DD/MM/AAAA')


def _num(v):
    """'8h', '55,5', '70,89€' -> número; 'Ninguno', '' -> None."""
    m = re.search(r'-?\d+(?:[.,]\d+)?', str(v or ''))
    return float(m.group().replace(',', '.')) if m else None


def _fecha_dmy(s):
    try:
        return datetime.strptime(str(s).strip()[:10], '%d/%m/%Y').date()
    except Exception:
        return None


def _mes_iso(mes_txt, detalle, creado):
    """Normaliza el texto libre del mes ('Noviembre 2026', 'Noviembre') a 'AAAA-MM'."""
    t = str(mes_txt or '').lower()
    m = re.search(r'(enero|febrero|marzo|abril|mayo|junio|julio|agosto|septiembre|setiembre|octubre|noviembre|diciembre)', t)
    if not m:
        fechas = [f for f in (_fecha_dmy(d.get('fecha')) for d in detalle) if f]
        return f'{fechas[0].year:04d}-{fechas[0].month:02d}' if fechas else None
    mes = MESES[m.group(1)]
    y = re.search(r'(20\d{2})', t)
    if y:
        anio = int(y.group(1))
    else:
        fechas = [f for f in (_fecha_dmy(d.get('fecha')) for d in detalle) if f and f.month == mes]
        if fechas:
            anio = fechas[0].year
        elif creado:
            anio = creado.year - (1 if mes > creado.month + 1 else 0)  # resumen de diciembre enviado en enero
        else:
            anio = date.today().year
    return f'{anio:04d}-{mes:02d}'


def _detalle(v):
    if v is None:
        return []
    if isinstance(v, str):
        try:
            v = json.loads(v)
        except Exception:
            return []
    out = []
    for d in v if isinstance(v, list) else []:
        if not isinstance(d, dict):
            continue
        h = d.get('horas', 0)
        try:
            h = float(h)
            h = int(h) if h.is_integer() else h
        except Exception:
            pass
        item = {'fecha': d.get('fecha'), 'obra': d.get('obra'), 'horas': h}
        if d.get('tipo'):
            item['tipo'] = d['tipo']
        out.append(item)
    return out


# ── blueprint ─────────────────────────────────────────────────────────────────
def crear_mcp_bp(get_db, texto_devolucion_material, nombre_operario):
    bp = Blueprint('mcp_server', __name__)

    def consulta(sql, params=()):
        conn = get_db()
        try:
            conn.set_session(readonly=True, autocommit=False)
            cur = conn.cursor()
            cur.execute(sql, params)
            rows = cur.fetchall()
            cur.close()
            conn.rollback()
            return rows
        finally:
            conn.close()

    # ---- herramientas ----
    def t_partes(args):
        cols = ("id, numero_parte, fecha, operario, cliente, obra, operarios, albaranes, material_stock, "
                "devolucion_almacen, descripcion, terminado, tiempo_restante, created_at, verificaciones_finalizacion")
        orden = "ORDER BY TO_DATE(fecha, 'DD/MM/YYYY') DESC, created_at DESC"
        if args.get('desde'):
            desde = _fecha_param(args['desde'])
            rows = consulta(f"SELECT {cols} FROM partes WHERE fecha ~ '^[0-9]{{1,2}}/[0-9]{{1,2}}/[0-9]{{4}}' "
                            f"AND TO_DATE(fecha, 'DD/MM/YYYY') >= %s {orden} LIMIT 5000", (desde,))
        else:
            rows = consulta(f"SELECT {cols} FROM partes {orden} LIMIT 200")
        partes = [{'id': r[0], 'numero_parte': r[1], 'fecha': r[2], 'operario': r[3], 'cliente': r[4], 'obra': r[5],
                   'operarios': r[6], 'albaranes': r[7], 'material_stock': r[8], 'devolucion_almacen': r[9],
                   'devolucion_almacen_obra': r[5] if texto_devolucion_material({'devolucion_almacen': r[9], 'obra': r[5]}) != 'Ninguno' else None,
                   'descripcion': r[10], 'terminado': r[11], 'tiempo_restante': r[12], 'created_at': str(r[13]),
                   'verificaciones_finalizacion': r[14]} for r in rows]
        return {'partes': partes, 'total': len(partes)}

    def t_resumenes(args):
        mes = args.get('mes')
        if mes is not None and not re.fullmatch(r'\d{4}-(0[1-9]|1[0-2])', str(mes)):
            raise ToolError('mes no válido: usa AAAA-MM, por ejemplo 2026-11')
        try:
            rows = consulta("SELECT id, nombre_operario, operario, mes, horas_extra, dias_vacaciones, total_gastos, "
                            "foto_url, created_at, horas_diarias FROM resumen_mes ORDER BY created_at DESC")
        except Exception as e:
            if 'horas_diarias' not in str(e):
                raise
            rows = [r + (None,) for r in consulta(
                "SELECT id, nombre_operario, operario, mes, horas_extra, dias_vacaciones, total_gastos, "
                "foto_url, created_at FROM resumen_mes ORDER BY created_at DESC")]
        out = []
        for rid, nombre, op, mes_txt, hx, dv, gastos, foto, creado, hd in rows:
            det = _detalle(hd)
            iso = _mes_iso(mes_txt, det, creado)
            if mes and iso != mes:
                continue
            horas = [d['horas'] for d in det if isinstance(d.get('horas'), (int, float))]
            out.append({
                'id': rid,
                'operario': nombre or nombre_operario(op or ''),
                'mes': mes_txt, 'mes_iso': iso,
                'detalle_diario': det,
                'total_horas': round(sum(horas), 2) if horas else 0,
                'horas_extra': hx, 'horas_extra_num': _num(hx),
                'dias_vacaciones': dv, 'dias_vacaciones_num': _num(dv),
                'gastos': gastos, 'gastos_num': _num(gastos),
                'foto_url': foto or None,
                'fecha': str(creado)[:10] if creado else None,
            })
        return {'resumenes': out, 'total': len(out), 'mes': mes}

    def t_vehiculos(_args):
        rows = consulta("SELECT id, matricula, marca_modelo, mes, km_inicio, km_fin, operario, created_at "
                        "FROM vehiculos ORDER BY created_at DESC")
        v = [{'id': r[0], 'matricula': r[1], 'modelo': r[2], 'mes': r[3], 'km_inicio': r[4], 'km_fin': r[5],
              'operario': nombre_operario(r[6] or ''), 'fecha': str(r[7])[:10] if r[7] else None} for r in rows]
        return {'vehiculos': v, 'total': len(v)}

    HANDLERS = {'partes': t_partes, 'resumenes': t_resumenes, 'vehiculos': t_vehiculos}

    # ---- protocolo ----
    def autorizado():
        token = os.environ.get('MCP_TOKEN', '')
        if not token:
            return {'error': 'MCP desactivado: falta MCP_TOKEN'}, 503
        auth = request.headers.get('Authorization', '')
        recibido = auth[7:].strip() if auth.lower().startswith('bearer ') else request.headers.get('X-Api-Token', '')
        if not recibido or not hmac.compare_digest(recibido.encode(), token.encode()):
            return {'error': 'no autorizado'}, 401
        return None

    def ok(mid, result):
        return {'jsonrpc': '2.0', 'id': mid, 'result': result}

    def err(mid, code, message):
        return {'jsonrpc': '2.0', 'id': mid, 'error': {'code': code, 'message': message}}

    def manejar(msg):
        if not isinstance(msg, dict) or msg.get('jsonrpc') != '2.0' or not isinstance(msg.get('method'), str):
            return err(msg.get('id') if isinstance(msg, dict) else None, -32600, 'petición no válida')
        mid, method, params = msg.get('id'), msg['method'], msg.get('params') or {}
        if 'id' not in msg:            # notificación (p. ej. notifications/initialized): sin respuesta
            return None
        if method == 'initialize':
            pv = params.get('protocolVersion')
            return ok(mid, {'protocolVersion': pv if pv in PROTOCOL_VERSIONS else PROTOCOL_VERSIONS[0],
                            'capabilities': {'tools': {'listChanged': False}},
                            'serverInfo': SERVER_INFO,
                            'instructions': 'Datos de solo lectura del bot de partes de Instapalma.'})
        if method == 'ping':
            return ok(mid, {})
        if method == 'tools/list':
            return ok(mid, {'tools': TOOLS})
        if method == 'tools/call':
            name, args = params.get('name'), params.get('arguments') or {}
            if name not in HANDLERS:
                return err(mid, -32602, f'herramienta desconocida: {name}')
            if not isinstance(args, dict):
                return err(mid, -32602, 'arguments debe ser un objeto')
            try:
                data = HANDLERS[name](args)
            except ToolError as e:
                return ok(mid, {'content': [{'type': 'text', 'text': str(e)}], 'isError': True})
            except Exception as e:
                print(f'[mcp] error en {name}: {e}')
                return ok(mid, {'content': [{'type': 'text', 'text': f'error consultando la base de datos: {e}'}], 'isError': True})
            texto = json.dumps(data, ensure_ascii=False, default=str)
            return ok(mid, {'content': [{'type': 'text', 'text': texto}], 'structuredContent': json.loads(texto)})
        return err(mid, -32601, f'método no soportado: {method}')

    @bp.route('/mcp', methods=['POST'])
    def mcp_post():
        rechazo = autorizado()
        if rechazo:
            return rechazo
        try:
            body = request.get_json(force=True, silent=False)
        except Exception:
            return err(None, -32700, 'JSON no válido'), 400
        if isinstance(body, list):
            resp = [r for r in (manejar(m) for m in body) if r is not None]
            return (Response(json.dumps(resp, ensure_ascii=False, default=str), mimetype='application/json')
                    if resp else ('', 202))
        resp = manejar(body)
        if resp is None:
            return '', 202
        return Response(json.dumps(resp, ensure_ascii=False, default=str), mimetype='application/json')

    @bp.route('/mcp', methods=['GET', 'DELETE'])
    def mcp_otros():
        rechazo = autorizado()
        if rechazo:
            return rechazo
        return Response('', status=405, headers={'Allow': 'POST'})

    return bp
