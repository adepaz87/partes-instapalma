"""
Endpoint MCP (Model Context Protocol, transporte HTTP "streamable", respuestas JSON)
para el bot de partes de Instapalma.

    POST /mcp            JSON-RPC 2.0: initialize, ping, tools/list, tools/call
    POST /mcp/<token>    lo mismo, con el token en la ruta (para conectores de claude.ai,
                         que no permiten cabeceras propias)
    GET  /mcp            405 (no se usa streaming SSE)

Herramientas de solo lectura (devuelven JSON):
    partes(desde?)     partes de trabajo, como /partes?format=json
    resumenes(mes?)    resúmenes de fin de mes con su detalle diario
    vehiculos()        partes de vehículos

Herramientas de avisos de OT (la base de datos de OT es la app de Claude):
    avisar_operario(...)               envía al operario el aviso de la OT asignada
    avisar_responsable(...)            avisa a Fernando / José Gabriel (asignada o cerrada); el bot
                                       le avisa solo al momento cuando el operario termina
    respuestas_operarios(pendientes?)  cierres «OT N terminada» recibidos por WhatsApp
    marcar_respuesta_procesada(id)     la app la marca al cerrar la OT (una sola vez)
    estado_aviso(sid)                  estado de entrega de un aviso

Herramientas de pedidos de material (tabla pedidos_bot):
    pedidos(estado?, desde?)           lista de pedidos e incidencias
    importar_pedidos(pedidos)          alta de pedidos que vienen de la app (sin duplicar, por origen_id)
    actualizar_pedido(id, ...)         cambia estado, proveedor o nota de un pedido

Agenda de Alberto (tablero «Seguimiento operativo»; por WhatsApp escribiendo «agenda»):
    agenda_sincronizar(items)          el tablero manda su copia de tareas al bot
    agenda_cambios_pendientes()        cambios hechos por WhatsApp que el tablero debe aplicar
    agenda_marcar_aplicados(ids)       el tablero los marca al guardarlos
    agenda_recordatorios()             recordatorios pendientes de enviar a Alberto
    agenda_crear_recordatorio(...)     programa un recordatorio que el bot le enviará

OT por WhatsApp de Alberto («asignar 194 Toño», «ots»):
    ot_sincronizar(ots, operarios)     la app manda su copia de OT y operarios
    ot_asignaciones_pendientes()       asignaciones hechas por WhatsApp que la app debe guardar
    ot_marcar_asignacion(ids)          la app las marca al guardarlas

Protección: cabecera  Authorization: Bearer <MCP_TOKEN>  (o  X-Api-Token, o el token
en la ruta /mcp/<MCP_TOKEN>). Queda DESACTIVADO (503) sin la variable MCP_TOKEN.
Las tres herramientas de datos consultan en una transacción de solo lectura.
"""
import hmac
import json
import os
import re
from datetime import date, datetime

from flask import Blueprint, Response, request

PROTOCOL_VERSIONS = ('2025-06-18', '2025-03-26', '2024-11-05')
SERVER_INFO = {'name': 'partes-instapalma', 'title': 'Bot de partes Instapalma', 'version': '1.5.0'}

ESTADOS_PEDIDO = ('pendiente_validacion', 'cursado', 'entregado', 'resuelto', 'anulado',
                  'incidencia_registrada', 'incidencia_resuelta')

MESES = {'enero': 1, 'febrero': 2, 'marzo': 3, 'abril': 4, 'mayo': 5, 'junio': 6, 'julio': 7, 'agosto': 8,
         'septiembre': 9, 'setiembre': 9, 'octubre': 10, 'noviembre': 11, 'diciembre': 12}

TOOLS = [
    {
        'name': 'ot_sincronizar',
        'title': 'OT: copia para asignar por WhatsApp',
        'description': ('La app de OT manda al bot sus OT (al menos las abiertas: ot, centro, descripcion, prioridad, aviso, '
                        'empresa, operario, estado) y los operarios con su móvil ({nombre: teléfono}). Sustituye la copia '
                        'anterior. Con ella Alberto puede asignar por WhatsApp escribiendo «asignar 194 Toño».'),
        'inputSchema': {'type': 'object', 'properties': {
            'ots': {'type': 'array', 'items': {'type': 'object'}},
            'operarios': {'type': 'object', 'description': '{"Toño Guardia": "616233640", ...}'}},
            'required': ['ots']},
    },
    {
        'name': 'ot_asignaciones_pendientes',
        'title': 'OT: asignaciones hechas por WhatsApp',
        'description': ('Asignaciones que Alberto ha hecho por WhatsApp y la app aún no ha aplicado: id, ot, operario, '
                        'telefono, anterior, creada, operario_avisado y responsable_avisado (si el bot ya avisó por '
                        'WhatsApp al operario y a Fernando/José Gabriel; si no, los tiene que avisar la app).'),
        'inputSchema': {'type': 'object', 'properties': {}},
        'annotations': {'readOnlyHint': True},
    },
    {
        'name': 'ot_marcar_asignacion',
        'title': 'OT: marcar asignaciones aplicadas',
        'description': 'La app marca las asignaciones de WhatsApp que ya ha guardado en la OT (ids de ot_asignaciones_pendientes).',
        'inputSchema': {'type': 'object', 'properties': {
            'ids': {'type': 'array', 'items': {'type': 'integer'}}, 'resultado': {'type': 'string'}},
            'required': ['ids']},
    },
    {
        'name': 'agenda_recordatorios',
        'title': 'Agenda: recordatorios pendientes',
        'description': 'Recordatorios de la agenda de Alberto que el bot aún tiene que enviarle por WhatsApp (o que no le llegaron).',
        'inputSchema': {'type': 'object', 'properties': {}},
        'annotations': {'readOnlyHint': True},
    },
    {
        'name': 'notas',
        'title': 'Notas de Alberto',
        'description': 'Notas numeradas que Alberto guarda en el bot (ideas, datos, cosas que deja dichas).',
        'inputSchema': {'type': 'object', 'properties': {'buscar': {'type': 'string'}}},
        'annotations': {'readOnlyHint': True},
    },
    {
        'name': 'agenda_crear_recordatorio',
        'title': 'Agenda: crear recordatorio',
        'description': 'Programa un recordatorio que el bot enviará a Alberto por WhatsApp. cuando: fecha y hora de Canarias AAAA-MM-DDTHH:MM. item_id opcional (tarea del tablero).',
        'inputSchema': {'type': 'object', 'properties': {
            'texto': {'type': 'string'}, 'cuando': {'type': 'string'}, 'item_id': {'type': 'string'}},
            'required': ['texto', 'cuando']},
    },
    {
        'name': 'agenda_sincronizar',
        'title': 'Agenda: copia del tablero',
        'description': 'El tablero «Seguimiento operativo» manda todas sus tareas (colección items) para que el bot pueda enseñarlas a Alberto por WhatsApp. Sustituye la copia anterior.',
        'inputSchema': {'type': 'object', 'properties': {
            'items': {'type': 'array', 'items': {'type': 'object'},
                      'description': 'Tareas: id, cat, grupo, texto, estado, prioridad, nota, alta, actualizado, n, grupoOrden'}},
            'required': ['items']},
    },
    {
        'name': 'agenda_cambios_pendientes',
        'title': 'Agenda: cambios hechos por WhatsApp',
        'description': 'Cambios que Alberto ha hecho en su agenda por WhatsApp y que el tablero aún no ha aplicado. accion: crear (datos = tarea nueva con item_id como id), actualizar (datos = campos a cambiar) o borrar.',
        'inputSchema': {'type': 'object', 'properties': {}},
        'annotations': {'readOnlyHint': True},
    },
    {
        'name': 'agenda_marcar_aplicados',
        'title': 'Agenda: marcar cambios aplicados',
        'description': 'El tablero marca como aplicados los cambios de WhatsApp que ya ha guardado.',
        'inputSchema': {'type': 'object', 'properties': {
            'ids': {'type': 'array', 'items': {'type': 'integer'}}}, 'required': ['ids']},
    },
    {
        'name': 'pedidos',
        'title': 'Pedidos de material',
        'description': ('Pedidos de material e incidencias de pedido del bot (tabla pedidos_bot): id, tipo (pedido|incidencia), '
                        'obra, detalle, solicitante, estado (' + ', '.join(ESTADOS_PEDIDO) + '), proveedor, nota, origen_id, '
                        'creado, validado_por, validado_at, entregado_at. Sin filtros devuelve los 500 más recientes.'),
        'inputSchema': {
            'type': 'object',
            'properties': {
                'estado': {'type': 'string', 'description': 'Filtra por estado'},
                'desde': {'type': 'string', 'description': 'Fecha mínima de creación, AAAA-MM-DD'},
            },
            'additionalProperties': False,
        },
        'annotations': {'readOnlyHint': True, 'idempotentHint': True, 'openWorldHint': False},
    },
    {
        'name': 'importar_pedidos',
        'title': 'Importar pedidos',
        'description': ('Da de alta en el bot pedidos que ya existían fuera de él (p. ej. en la app de compras). '
                        'No envía ningún WhatsApp. Cada pedido lleva origen_id (id en la app): si ya se importó, se '
                        'devuelve el id existente y no se duplica. Devuelve [{origen_id, id, nuevo}].'),
        'inputSchema': {
            'type': 'object',
            'properties': {
                'pedidos': {
                    'type': 'array', 'maxItems': 200,
                    'items': {
                        'type': 'object',
                        'properties': {
                            'origen_id': {'type': 'string'},
                            'tipo': {'type': 'string', 'enum': ['pedido', 'incidencia']},
                            'obra': {'type': 'string'},
                            'detalle': {'type': 'string', 'description': 'Material (una línea por artículo)'},
                            'solicitante': {'type': 'string'},
                            'estado': {'type': 'string', 'enum': list(ESTADOS_PEDIDO)},
                            'proveedor': {'type': 'string'},
                            'nota': {'type': 'string'},
                            'fecha': {'type': 'string', 'description': 'Fecha del pedido, AAAA-MM-DD o AAAA-MM-DDTHH:MM'},
                            'cursado_at': {'type': 'string', 'description': 'Fecha en que se cursó, AAAA-MM-DD o AAAA-MM-DDTHH:MM'},
                        },
                        'required': ['origen_id', 'obra', 'detalle', 'estado'],
                        'additionalProperties': False,
                    },
                },
            },
            'required': ['pedidos'],
            'additionalProperties': False,
        },
        'annotations': {'readOnlyHint': False, 'destructiveHint': False, 'idempotentHint': True, 'openWorldHint': False},
    },
    {
        'name': 'actualizar_pedido',
        'title': 'Actualizar pedido',
        'description': ('Cambia el estado, el proveedor o la nota de un pedido del bot. No envía WhatsApp. '
                        'Al pasar a cursado guarda validado_por/validado_at; al pasar a entregado guarda entregado_at.'),
        'inputSchema': {
            'type': 'object',
            'properties': {
                'id': {'type': 'integer'},
                'estado': {'type': 'string', 'enum': list(ESTADOS_PEDIDO)},
                'proveedor': {'type': 'string'},
                'nota': {'type': 'string', 'description': 'Sustituye la nota del pedido'},
                'por': {'type': 'string', 'description': 'Quién lo cambia (por defecto Alberto)'},
            },
            'required': ['id'],
            'additionalProperties': False,
        },
        'annotations': {'readOnlyHint': False, 'destructiveHint': False, 'idempotentHint': True, 'openWorldHint': False},
    },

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
        'name': 'avisar_operario',
        'title': 'Avisar al operario de una OT',
        'description': ('Envía por WhatsApp, desde el número del bot, el aviso de una OT asignada al operario, '
                        'pidiéndole que responda «OT N terminada» al acabar. Usa la plantilla aprobada ot_operario si '
                        'está aprobada; si no, texto libre (solo llega si el operario escribió al bot en las últimas 24 h; '
                        'entonces devuelve ventana_cerrada: true).'),
        'inputSchema': {
            'type': 'object',
            'properties': {
                'ot': {'type': 'integer', 'description': 'Número de OT'},
                'telefono': {'type': 'string', 'description': 'Móvil del operario (9 cifras o con prefijo)'},
                'operario': {'type': 'string', 'description': 'Nombre del operario'},
                'centro': {'type': 'string'},
                'trabajo': {'type': 'string', 'description': 'Descripción de la avería o trabajo'},
                'prioridad': {'type': 'string'},
                'aviso': {'type': 'string', 'description': 'Nº de aviso GIM o referencia'},
                'notas': {'type': 'string'},
            },
            'required': ['ot', 'telefono', 'operario', 'centro', 'trabajo'],
            'additionalProperties': False,
        },
        'annotations': {'readOnlyHint': False, 'destructiveHint': False, 'idempotentHint': False, 'openWorldHint': True},
    },
    {
        'name': 'avisar_responsable',
        'title': 'Avisar al responsable del cliente',
        'description': ('Envía por WhatsApp, desde el número del bot, el aviso de OT asignada o cerrada al responsable de '
                        'mantenimiento del cliente (Fernando en TBSA, José Gabriel en Áridos). Con tipo "asignada" el bot '
                        'recuerda al responsable y, cuando el operario conteste «OT N terminada», le avisa él solo al momento '
                        '(la respuesta lo indica con responsable_avisado: true). Plantillas ot_asignada / ot_cerrada; sin '
                        'plantilla aprobada solo llega con la ventana de 24 h abierta (si no, ventana_cerrada: true).'),
        'inputSchema': {
            'type': 'object',
            'properties': {
                'ot': {'type': 'integer'},
                'tipo': {'type': 'string', 'enum': ['asignada', 'cerrada']},
                'telefono': {'type': 'string'},
                'nombre': {'type': 'string', 'description': 'Nombre del responsable'},
                'centro': {'type': 'string'},
                'trabajo': {'type': 'string', 'description': 'Avería o trabajo'},
                'operario': {'type': 'string'},
                'aviso': {'type': 'string', 'description': 'Nº de aviso GIM o referencia'},
                'realizado': {'type': 'string', 'description': 'Trabajo realizado (tipo cerrada)'},
            },
            'required': ['ot', 'tipo', 'telefono', 'nombre', 'centro', 'trabajo'],
            'additionalProperties': False,
        },
        'annotations': {'readOnlyHint': False, 'destructiveHint': False, 'idempotentHint': False, 'openWorldHint': True},
    },
    {
        'name': 'respuestas_operarios',
        'title': 'Cierres de OT enviados por los operarios',
        'description': ('Mensajes «OT N terminada <trabajo realizado>» que los operarios han enviado al bot. '
                        'Por defecto solo los pendientes de procesar.'),
        'inputSchema': {
            'type': 'object',
            'properties': {'pendientes': {'type': 'boolean', 'description': 'true (por defecto): solo los no procesados'}},
            'additionalProperties': False,
        },
        'annotations': {'readOnlyHint': True, 'idempotentHint': True, 'openWorldHint': False},
    },
    {
        'name': 'marcar_respuesta_procesada',
        'title': 'Marcar un cierre como procesado',
        'description': ('Marca una respuesta como procesada. Solo la primera llamada la marca (procesada: true); '
                        'así dos vistas abiertas a la vez no cierran la misma OT dos veces.'),
        'inputSchema': {
            'type': 'object',
            'properties': {'id': {'type': 'integer'}, 'resultado': {'type': 'string', 'description': 'p. ej. "cerrada"'}},
            'required': ['id'],
            'additionalProperties': False,
        },
        'annotations': {'readOnlyHint': False, 'destructiveHint': False, 'idempotentHint': True, 'openWorldHint': False},
    },
    {
        'name': 'estado_aviso',
        'title': 'Estado de entrega de un aviso',
        'description': 'Estado en WhatsApp de un aviso enviado (queued, sent, delivered, read, failed...).',
        'inputSchema': {'type': 'object', 'properties': {'sid': {'type': 'string'}}, 'required': ['sid'],
                        'additionalProperties': False},
        'annotations': {'readOnlyHint': True, 'idempotentHint': True, 'openWorldHint': True},
    },
    {
        'name': 'twilio_estado',
        'title': 'Estado de los números de Twilio',
        'description': ('Solo lectura: cuenta de Twilio, números, remitentes de WhatsApp (estado, webhook, calidad) '
                       'y mensajes enviados/recibidos de cada uno en los últimos días, con sus errores. '
                       'No cambia nada ni devuelve credenciales.'),
        'inputSchema': {'type': 'object', 'properties': {'dias': {'type': 'integer', 'minimum': 1, 'maximum': 30}},
                        'additionalProperties': False},
        'annotations': {'readOnlyHint': True, 'idempotentHint': True, 'openWorldHint': True},
    },
    {
        'name': 'twilio_prueba',
        'title': 'WhatsApp de prueba desde otro número',
        'description': ('Envía UN WhatsApp de prueba desde el número de Twilio indicado (p. ej. +15554087014) '
                       'solo a Alberto, para comprobar que ese número funciona. No cambia el número del bot.'),
        'inputSchema': {'type': 'object', 'properties': {
            'origen': {'type': 'string', 'description': 'Número remitente de WhatsApp en Twilio, p. ej. +15554087014'},
            'texto': {'type': 'string', 'description': 'Opcional: texto del mensaje (máx. 500)'}},
            'required': ['origen'], 'additionalProperties': False},
        'annotations': {'readOnlyHint': False, 'destructiveHint': False, 'idempotentHint': False, 'openWorldHint': True},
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

    def escribir(fn):
        conn = get_db()
        try:
            cur = conn.cursor()
            asegurar_pedidos(cur)
            r = fn(cur)
            conn.commit()
            cur.close()
            return r
        except Exception:
            conn.rollback()
            raise
        finally:
            conn.close()

    def asegurar_pedidos(cur):
        # columnas nuevas de pedidos_bot (idempotente)
        for col, tipo in (('proveedor', 'TEXT'), ('nota', 'TEXT'), ('origen_id', 'TEXT'), ('entregado_at', 'TIMESTAMP')):
            cur.execute(f"ALTER TABLE pedidos_bot ADD COLUMN IF NOT EXISTS {col} {tipo}")
        cur.execute("CREATE UNIQUE INDEX IF NOT EXISTS pedidos_bot_origen_id_key ON pedidos_bot (origen_id)")

    def _ts(s):
        if not s:
            return None
        s = str(s).strip().replace('T', ' ')
        for f in ('%Y-%m-%d %H:%M:%S', '%Y-%m-%d %H:%M', '%Y-%m-%d'):
            try:
                return datetime.strptime(s[:len(datetime.now().strftime(f))], f)
            except ValueError:
                pass
        raise ToolError(f'fecha no válida: {s}')


    # ---- herramientas ----
    def t_pedidos(args):
        estado = args.get('estado')
        if estado and estado not in ESTADOS_PEDIDO:
            raise ToolError('estado no válido')

        def leer(cur):
            sql = ("SELECT id, tipo, obra, detalle, creado_por_nombre, estado, proveedor, nota, origen_id, created_at, "
                   "validado_por, validado_at, entregado_at FROM pedidos_bot WHERE TRUE")
            p = []
            if estado:
                sql += " AND estado=%s"; p.append(estado)
            if args.get('desde'):
                sql += " AND created_at >= %s"; p.append(_fecha_param(args['desde']))
            cur.execute(sql + " ORDER BY created_at DESC LIMIT 500", p)
            return cur.fetchall()
        rows = escribir(leer)
        ped = [{'id': r[0], 'tipo': r[1], 'obra': r[2], 'detalle': r[3], 'solicitante': r[4], 'estado': r[5],
                'proveedor': r[6], 'nota': r[7], 'origen_id': r[8], 'creado': str(r[9]) if r[9] else None,
                'validado_por': r[10], 'validado_at': str(r[11]) if r[11] else None,
                'entregado_at': str(r[12]) if r[12] else None} for r in rows]
        return {'pedidos': ped, 'total': len(ped)}

    def t_importar(args):
        lista = args.get('pedidos')
        if not isinstance(lista, list) or not lista:
            raise ToolError('pedidos debe ser una lista no vacía')
        if len(lista) > 200:
            raise ToolError('máximo 200 pedidos por llamada')
        for p in lista:
            for k in ('origen_id', 'obra', 'detalle', 'estado'):
                if not str(p.get(k) or '').strip():
                    raise ToolError(f'falta {k} en un pedido')
            if p['estado'] not in ESTADOS_PEDIDO:
                raise ToolError(f"estado no válido: {p['estado']}")

        def alta(cur):
            out = []
            for p in lista:
                oid = str(p['origen_id']).strip()
                cur.execute("SELECT id FROM pedidos_bot WHERE origen_id=%s", (oid,))
                ya = cur.fetchone()
                if ya:
                    out.append({'origen_id': oid, 'id': ya[0], 'nuevo': False})
                    continue
                est = p['estado']
                creado = _ts(p.get('fecha')) or datetime.now()
                cursado = _ts(p.get('cursado_at')) if est in ('cursado', 'entregado', 'resuelto') else None
                cur.execute(
                    "INSERT INTO pedidos_bot (tipo, obra, detalle, creado_por_numero, creado_por_nombre, estado, "
                    "validado_por, validado_at, created_at, updated_at, proveedor, nota, origen_id, entregado_at) "
                    "VALUES (%s,%s,%s,NULL,%s,%s,%s,%s,%s,NOW(),%s,%s,%s,%s) RETURNING id",
                    (p.get('tipo') or 'pedido', str(p['obra']).strip(), str(p['detalle']).strip(),
                     str(p.get('solicitante') or '').strip() or None, est,
                     'Alberto' if cursado or est in ('cursado', 'entregado', 'resuelto') else None,
                     cursado, creado, str(p.get('proveedor') or '').strip() or None,
                     str(p.get('nota') or '').strip() or None, oid,
                     datetime.now() if est == 'entregado' else None))
                out.append({'origen_id': oid, 'id': cur.fetchone()[0], 'nuevo': True})
            return out
        r = escribir(alta)
        return {'importados': r, 'nuevos': sum(1 for x in r if x['nuevo']), 'total': len(r)}

    def t_actualizar(args):
        try:
            pid = int(args.get('id'))
        except (TypeError, ValueError):
            raise ToolError('id debe ser un número')
        est = args.get('estado')
        if est and est not in ESTADOS_PEDIDO:
            raise ToolError('estado no válido')
        if not any(args.get(k) is not None for k in ('estado', 'proveedor', 'nota')):
            raise ToolError('nada que cambiar')
        por = str(args.get('por') or 'Alberto')

        def cambiar(cur):
            sets, p = ['updated_at=NOW()'], []
            if est:
                sets.append('estado=%s'); p.append(est)
            if est == 'cursado':
                sets.append('validado_por=COALESCE(validado_por, %s)'); p.append(por)
                sets.append('validado_at=COALESCE(validado_at, NOW())')
            if est == 'entregado':
                sets.append('entregado_at=COALESCE(entregado_at, NOW())')
            if args.get('proveedor') is not None:
                sets.append('proveedor=%s'); p.append(str(args['proveedor']).strip() or None)
            if args.get('nota') is not None:
                sets.append('nota=%s'); p.append(str(args['nota']).strip() or None)
            cur.execute(f"UPDATE pedidos_bot SET {', '.join(sets)} WHERE id=%s "
                        "RETURNING id, estado, proveedor, nota, validado_at, entregado_at", p + [pid])
            return cur.fetchone()
        r = escribir(cambiar)
        if not r:
            raise ToolError(f'no existe el pedido #{pid}')
        return {'id': r[0], 'estado': r[1], 'proveedor': r[2], 'nota': r[3],
                'validado_at': str(r[4]) if r[4] else None, 'entregado_at': str(r[5]) if r[5] else None}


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

    def t_avisar(args):
        import ot_respuestas as R
        for k in ('ot', 'telefono', 'operario', 'centro', 'trabajo'):
            if args.get(k) in (None, ''):
                raise ToolError(f'falta {k}')
        try:
            ot = int(args['ot'])
        except (TypeError, ValueError):
            raise ToolError('ot debe ser un número')
        if not R.limpiar_numero(args['telefono']):
            raise ToolError('teléfono no válido')
        try:
            return R.avisar_operario(ot, args['telefono'], str(args['operario']), str(args['centro']),
                                     str(args['trabajo']), str(args.get('prioridad') or ''),
                                     str(args.get('aviso') or ''), str(args.get('notas') or ''))
        except Exception as e:
            raise ToolError(f'no se pudo enviar el aviso: {e}')

    def t_responsable(args):
        import ot_respuestas as R
        for k in ('ot', 'tipo', 'telefono', 'nombre', 'centro', 'trabajo'):
            if args.get(k) in (None, ''):
                raise ToolError(f'falta {k}')
        if args['tipo'] not in ('asignada', 'cerrada'):
            raise ToolError('tipo debe ser asignada o cerrada')
        try:
            ot = int(args['ot'])
        except (TypeError, ValueError):
            raise ToolError('ot debe ser un número')
        if not R.limpiar_numero(args['telefono']):
            raise ToolError('teléfono no válido')
        try:
            return R.avisar_responsable(ot, args['tipo'], args['telefono'], str(args['nombre']), str(args['centro']),
                                        str(args['trabajo']), str(args.get('operario') or ''),
                                        str(args.get('aviso') or ''), str(args.get('realizado') or ''))
        except Exception as e:
            raise ToolError(f'no se pudo enviar el aviso: {e}')

    def t_respuestas(args):
        import ot_respuestas as R
        r = R.listar_respuestas(pendientes=args.get('pendientes', True) is not False)
        return {'respuestas': r, 'total': len(r)}

    def t_marcar(args):
        import ot_respuestas as R
        try:
            rid = int(args.get('id'))
        except (TypeError, ValueError):
            raise ToolError('id debe ser un número')
        return {'id': rid, 'procesada': R.marcar_procesada(rid, args.get('resultado') or 'cerrada')}

    def t_estado(args):
        import ot_respuestas as R
        sid = str(args.get('sid') or '')
        if not re.fullmatch(r'(SM|MM)[0-9a-fA-F]{32}', sid):
            raise ToolError('sid no válido')
        try:
            return R.estado_envio(sid)
        except Exception as e:
            raise ToolError(f'no se pudo consultar: {e}')

    def t_agenda_sync(args):
        import agenda_bot as A
        try:
            return {'guardadas': A.sincronizar(args.get('items'))}
        except ValueError as e:
            raise ToolError(str(e))

    def t_agenda_cambios(_args):
        import agenda_bot as A
        r = A.cambios_pendientes()
        return {'cambios': r, 'total': len(r)}

    def t_agenda_marcar(args):
        import agenda_bot as A
        try:
            return {'marcados': A.marcar_aplicados(args.get('ids'))}
        except (TypeError, ValueError):
            raise ToolError('ids debe ser una lista de números')

    def t_agenda_recs(_args):
        import agenda_bot as A, agenda_recordatorios as R
        conn = get_db()
        try:
            filas = R.pendientes(conn.cursor())
        finally:
            conn.close()
        r = [{'id': i, 'item_id': it, 'texto': t, 'cuando': R.iso_local(c), 'estado': e} for i, it, t, c, e in filas]
        return {'recordatorios': r, 'total': len(r)}

    def t_notas(args):
        import notas as N
        conn = get_db()
        try:
            filas = N.listar(conn.cursor(), str(args.get('buscar') or ''))
        finally:
            conn.close()
        r = [{'numero': n, 'texto': t, 'creada': c.isoformat() if c else None} for n, t, c in filas]
        return {'notas': r, 'total': len(r)}

    def t_agenda_crear_rec(args):
        import agenda_bot as A, agenda_recordatorios as R
        texto = str(args.get('texto') or '').strip()
        cuando = R.de_iso_local(args.get('cuando'))
        if not texto or cuando is None:
            raise ToolError('faltan texto o cuando (AAAA-MM-DDTHH:MM)')
        if cuando <= A._ahora():
            raise ToolError('esa hora ya ha pasado')
        conn = get_db()
        try:
            cur = conn.cursor()
            rid = R.crear(cur, texto, cuando, (str(args['item_id'])[:80] if args.get('item_id') else None), 'claude')
            conn.commit()
        finally:
            conn.close()
        return {'id': rid, 'cuando': R.iso_local(cuando), 'texto': texto}

    def t_ot_sync(args):
        import ot_asignar as OA
        ots = args.get('ots')
        if not isinstance(ots, list):
            raise ToolError('ots debe ser una lista')
        ops = args.get('operarios')
        if ops is not None and not isinstance(ops, dict):
            raise ToolError('operarios debe ser un objeto {nombre: teléfono}')
        return OA.sincronizar(ots, ops)

    def t_ot_asig(_args):
        import ot_asignar as OA
        r = OA.pendientes()
        return {'asignaciones': r, 'total': len(r)}

    def t_ot_marcar(args):
        import ot_asignar as OA
        try:
            return {'marcadas': OA.marcar(args.get('ids') or [], args.get('resultado') or 'aplicada')}
        except (TypeError, ValueError):
            raise ToolError('ids debe ser una lista de números')

    def t_tw_estado(args):
        import twilio_prueba as TP
        try:
            return TP.estado(int(args.get('dias') or 7))
        except Exception as e:
            raise ToolError(f'no se pudo consultar Twilio: {str(e)[:200]}')

    def t_tw_prueba(args):
        import twilio_prueba as TP
        try:
            return TP.prueba(args.get('origen'), args.get('texto'))
        except ValueError as e:
            raise ToolError(str(e))
        except Exception as e:
            raise ToolError(f'Twilio no aceptó el envío: {str(e)[:300]}')

    HANDLERS = {'twilio_estado': t_tw_estado, 'twilio_prueba': t_tw_prueba,
                'partes': t_partes, 'resumenes': t_resumenes, 'vehiculos': t_vehiculos,
                'avisar_operario': t_avisar, 'avisar_responsable': t_responsable,
                'respuestas_operarios': t_respuestas,
                'marcar_respuesta_procesada': t_marcar, 'estado_aviso': t_estado,
                'pedidos': t_pedidos, 'importar_pedidos': t_importar, 'actualizar_pedido': t_actualizar,
                'agenda_sincronizar': t_agenda_sync, 'agenda_cambios_pendientes': t_agenda_cambios,
                'agenda_marcar_aplicados': t_agenda_marcar,
                'agenda_recordatorios': t_agenda_recs, 'agenda_crear_recordatorio': t_agenda_crear_rec,
                'notas': t_notas,
                'ot_sincronizar': t_ot_sync, 'ot_asignaciones_pendientes': t_ot_asig,
                'ot_marcar_asignacion': t_ot_marcar}

    # ---- protocolo ----
    def autorizado(token_ruta=None):
        token = os.environ.get('MCP_TOKEN', '')
        if not token:
            return {'error': 'MCP desactivado: falta MCP_TOKEN'}, 503
        auth = request.headers.get('Authorization', '')
        if token_ruta is not None:
            recibido = token_ruta
        else:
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
                            'instructions': 'Datos del bot de partes de Instapalma y avisos de OT a operarios por WhatsApp.'})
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
    @bp.route('/mcp/<token_ruta>', methods=['POST'])
    def mcp_post(token_ruta=None):
        rechazo = autorizado(token_ruta)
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
    @bp.route('/mcp/<token_ruta>', methods=['GET', 'DELETE'])
    def mcp_otros(token_ruta=None):
        rechazo = autorizado(token_ruta)
        if rechazo:
            return rechazo
        return Response('', status=405, headers={'Allow': 'POST'})

    return bp
