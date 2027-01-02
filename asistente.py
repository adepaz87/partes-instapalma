"""
Asistente personal de Alberto en lenguaje natural (Claude).

Alberto escribe como a una persona («recuérdame el jueves a las 10 llamar a Borja»,
«apunta en Kairos: pedir presupuesto», «qué tengo pendiente de facturación») y el
asistente usa la agenda y los recordatorios que ya tiene el bot (agenda_bot y
agenda_recordatorios): no guarda datos aparte, salvo las últimas frases de la
conversación para entender «bórrala» o «ponle prioridad».

Solo se activa con la variable ANTHROPIC_API_KEY y para el número de Alberto. Si la
variable ASISTENTE_OFF existe, queda apagado y el bot funciona como antes.

Cómo responde sin pasar de los 15 s que da Twilio:
  1. La primera llamada a Claude es síncrona (como mucho ~12 s). Si Claude dice que el
     mensaje es para el bot de partes (herramienta pasar_al_bot) o la llamada falla,
     se devuelve None y el bot sigue como siempre.
  2. Si Claude contesta sin usar herramientas, la respuesta sale en el mismo mensaje.
  3. Si usa herramientas, se contesta vacío a Twilio y el resto se hace en un hilo; la
     respuesta final se envía por la API de Twilio desde el número del bot.
"""
import json
import os
import re
import secrets
import threading
import time
from datetime import datetime, timedelta

import agenda_bot as A

MODELO = os.environ.get('ASISTENTE_MODELO', 'claude-opus-5-6')
ESFUERZO = os.environ.get('ASISTENTE_ESFUERZO', 'low')
EN_CAMINO = '\x00asistente-en-camino'      # procesar() lo devuelve cuando la respuesta sale después
MAX_VUELTAS = 8
HIST_MAX = 12                              # mensajes de conversación que se recuerdan…
HIST_HORAS = 3                             # …y durante cuánto tiempo
TIMEOUT_PRIMERA = 12.0
TIMEOUT_RESTO = 60.0

_DIAS = ['lunes', 'martes', 'miércoles', 'jueves', 'viernes', 'sábado', 'domingo']

# Órdenes del bot de partes que nunca se mandan al asistente (ahorra la llamada).
_DEL_BOT = {'hola', 'buenas', 'menu', 'menú', 'inicio', 'parte', 'partes', 'nuevo parte',
            'vehiculos', 'vehiculo', 'herramientas', 'herramienta', 'vacaciones', 'pedido',
            'pedidos', 'material', 'reset', 'reiniciar', 'si', 'no', 'ok', 'vale', 'gracias'}


def disponible():
    return bool(os.environ.get('ANTHROPIC_API_KEY')) and not os.environ.get('ASISTENTE_OFF')


def parece_del_bot(t):
    """t ya normalizado (sin tildes, minúsculas)."""
    if t in _DEL_BOT or len(t) < 3:
        return True
    if re.fullmatch(r'[\d\s.,:/-]+', t):                # números, fechas u horas sueltas
        return True
    return bool(re.match(r'^(aprobar|rechazar|parte|vehiculo|km|kilometros|asignar|ot)\b', t))


# ---------------------------------------------------------------- instrucciones y herramientas

SISTEMA = """Eres el asistente personal de Alberto de Paz, gerente de Instapalma (obras, instalaciones y mantenimiento en La Palma, Canarias). Hablas con él por WhatsApp, a través del mismo bot que usan los operarios para los partes.

Gestionas su agenda (el tablero «Seguimiento operativo») y sus recordatorios con las herramientas. La agenda tiene estos bloques:
- urgente: Urgentes
- facturacion: Facturación
- pagos: Pagos
- obras: Obras
- operativo: Pendientes por persona
- administracion: Administración
- proyectos: Proyectos
Además Alberto puede crear sus propias secciones (claves que empiezan por x-); si tiene alguna, van al principio de su mensaje. Si pide crear una sección nueva, usa crear_seccion.
Cada tarea puede tener una «persona / cliente» (grupo), estado (pendiente, en_curso, hecho), estrella de prioridad, una nota y un recordatorio.

Además tiene una sección de NOTAS: apuntes sueltos numerados (1, 2, 3…; el número de cada nota no cambia) con ideas, datos o cosas que te deja dichas. Si dice «nota», «toma nota», «anota», «apúntate que…» o te cuenta algo para que lo tengas en cuenta, va a notas, no a la agenda. Una tarea es algo que hay que hacer; una nota es algo que hay que saber. Si algo que te pide puede depender de lo que te dejó apuntado, mira las notas. Al crear una nota, di su número.

Cada mensaje de Alberto empieza con la fecha y hora actuales de Canarias entre corchetes. Úsalas para entender «mañana», «el jueves», «en dos horas», etc.

Cómo trabajar:
- Si el mensaje no es para la agenda ni para ti (un saludo suelto, un número, una respuesta a una pregunta del bot, o algo del bot de partes: partes de trabajo, vehículos, kilómetros, vacaciones, pedidos de material, herramientas, aprobar o rechazar, OT), llama solo a pasar_al_bot y no escribas nada más.
- Antes de cambiar, borrar o poner un recordatorio a una tarea existente, búscala con buscar_tareas para tener su id. Si hay varias que encajan y no está claro cuál es, pregunta mostrando las opciones numeradas.
- Para una tarea nueva, elige el bloque por el sentido (una factura que emitir va a facturacion, un pago a pagos, algo con una persona concreta puede ir a operativo con esa persona). Si no está claro, usa urgente. Si Alberto nombra a una persona o cliente («en Kairos: …», «lo de Borja»), ponlo como persona_cliente.
- Recordatorios: si no dice la hora, usa las 9:00. Si la fecha u hora ya ha pasado, pregunta. Un recordatorio puede ir suelto o unido a una tarea.
- Borra solo si lo pide claramente. «Hecho», «ya está», «terminado» significan marcar como hecha, no borrar.
- No inventes tareas ni datos: si algo no está en la agenda, dilo.
- Si te pregunta qué tiene (hoy, mañana, esta semana), mira los recordatorios y las tareas prioritarias y urgentes, y resume.

Cómo responder:
- En español, corto y claro, como en WhatsApp. Confirma lo que has hecho en una o dos líneas, con un emoji al principio (➕ añadida, ✅ hecha, ⏰ recordatorio, 🗑️ borrada, 📝 nota, ★ prioridad).
- Para listas usa líneas con números. Negrita con un solo asterisco: *así*. Sin tablas ni títulos con #.
- Al listar notas, pon su número tal cual: «*4.* texto».
- Máximo unos 1200 caracteres.
"""

_CATS_BASE = [c for c, _ in A.CATS_BASE]
_DESC_BLOQUE = ('Clave del bloque: ' + ', '.join(_CATS_BASE) +
                ', o la clave (x-…) de una sección propia de Alberto, que van en la línea «Secciones propias» de su mensaje.')


def _cats():
    return [c for c, _ in A.CATS]          # fijos + propios (A.cargar_secciones los pone al día)

HERRAMIENTAS = [
    {
        'name': 'pasar_al_bot',
        'description': 'El mensaje no es para el asistente sino para el bot de partes (o es un saludo, un número o una respuesta suelta). Llámala sola y no escribas nada más.',
        'input_schema': {'type': 'object', 'properties': {}, 'additionalProperties': False},
    },
    {
        'name': 'buscar_tareas',
        'description': 'Busca tareas de la agenda. Devuelve id, bloque, persona/cliente, estado, prioridad, texto, nota y recordatorio de cada una. Sin filtros devuelve las abiertas de todos los bloques.',
        'input_schema': {
            'type': 'object',
            'properties': {
                'bloque': {'type': 'string', 'description': 'Bloque a mirar; «todos» por defecto. ' + _DESC_BLOQUE},
                'texto': {'type': 'string', 'description': 'Palabras a buscar en el texto, la persona/cliente o la nota (sin distinguir tildes ni mayúsculas).'},
                'solo_prioritarias': {'type': 'boolean'},
                'incluir_hechas': {'type': 'boolean', 'description': 'Incluir también las ya hechas (por defecto no).'},
            },
            'additionalProperties': False,
        },
    },
    {
        'name': 'crear_tarea',
        'description': 'Añade una tarea nueva a la agenda.',
        'input_schema': {
            'type': 'object',
            'properties': {
                'texto': {'type': 'string', 'description': 'La tarea, breve, empezando por mayúscula.'},
                'bloque': {'type': 'string', 'description': _DESC_BLOQUE},
                'persona_cliente': {'type': 'string', 'description': 'Persona o cliente al que se refiere, si lo hay.'},
                'prioritaria': {'type': 'boolean'},
                'nota': {'type': 'string'},
            },
            'required': ['texto', 'bloque'],
            'additionalProperties': False,
        },
    },
    {
        'name': 'modificar_tarea',
        'description': 'Cambia una tarea existente (por su id de buscar_tareas): estado, prioridad, añadir una nota, texto, bloque o persona/cliente. Solo pasa los campos que cambian.',
        'input_schema': {
            'type': 'object',
            'properties': {
                'id': {'type': 'string'},
                'estado': {'type': 'string', 'enum': ['pendiente', 'en_curso', 'hecho']},
                'prioritaria': {'type': 'boolean'},
                'anadir_nota': {'type': 'string', 'description': 'Texto que se añade al final de la nota, con la fecha.'},
                'nuevo_texto': {'type': 'string'},
                'bloque': {'type': 'string', 'description': _DESC_BLOQUE},
                'persona_cliente': {'type': 'string'},
            },
            'required': ['id'],
            'additionalProperties': False,
        },
    },
    {
        'name': 'crear_seccion',
        'description': 'Crea una sección (bloque) nueva en la agenda, además de los 7 fijos, y devuelve su clave. Solo si Alberto lo pide.',
        'input_schema': {'type': 'object', 'properties': {'nombre': {'type': 'string'}},
                         'required': ['nombre'], 'additionalProperties': False},
    },
    {
        'name': 'borrar_seccion',
        'description': 'Borra una sección propia (clave x-…) que no tenga tareas abiertas. Los 7 bloques fijos no se pueden borrar.',
        'input_schema': {'type': 'object', 'properties': {'clave': {'type': 'string'}},
                         'required': ['clave'], 'additionalProperties': False},
    },
    {
        'name': 'borrar_tarea',
        'description': 'Borra una tarea de la agenda (solo si Alberto lo pide claramente).',
        'input_schema': {'type': 'object', 'properties': {'id': {'type': 'string'}},
                         'required': ['id'], 'additionalProperties': False},
    },
    {
        'name': 'crear_recordatorio',
        'description': 'Programa un recordatorio: el bot le escribirá a Alberto a esa hora. Puede ir unido a una tarea (tarea_id) o suelto.',
        'input_schema': {
            'type': 'object',
            'properties': {
                'texto': {'type': 'string', 'description': 'Qué hay que recordar.'},
                'cuando': {'type': 'string', 'description': 'Fecha y hora de Canarias, formato AAAA-MM-DDTHH:MM.'},
                'tarea_id': {'type': 'string'},
            },
            'required': ['texto', 'cuando'],
            'additionalProperties': False,
        },
    },
    {
        'name': 'crear_nota',
        'description': 'Guarda una nota nueva en la sección de notas de Alberto. Devuelve su número.',
        'input_schema': {'type': 'object', 'properties': {'texto': {'type': 'string'}},
                         'required': ['texto'], 'additionalProperties': False},
    },
    {
        'name': 'ver_notas',
        'description': 'Lista las notas (número y texto completo). Con texto, solo las que contienen esas palabras.',
        'input_schema': {'type': 'object', 'properties': {'texto': {'type': 'string'}}, 'additionalProperties': False},
    },
    {
        'name': 'editar_nota',
        'description': 'Cambia una nota por su número: nuevo_texto la sustituye; anadir añade una línea con la fecha.',
        'input_schema': {'type': 'object', 'properties': {
            'numero': {'type': 'integer'}, 'nuevo_texto': {'type': 'string'}, 'anadir': {'type': 'string'}},
            'required': ['numero'], 'additionalProperties': False},
    },
    {
        'name': 'borrar_nota',
        'description': 'Borra una nota por su número (solo si Alberto lo pide).',
        'input_schema': {'type': 'object', 'properties': {'numero': {'type': 'integer'}},
                         'required': ['numero'], 'additionalProperties': False},
    },
    {
        'name': 'ver_recordatorios',
        'description': 'Lista los recordatorios pendientes (id, fecha y hora, texto).',
        'input_schema': {'type': 'object', 'properties': {}, 'additionalProperties': False},
    },
    {
        'name': 'anular_recordatorio',
        'description': 'Anula un recordatorio pendiente por su id de ver_recordatorios.',
        'input_schema': {'type': 'object', 'properties': {'id': {'type': 'integer'}},
                         'required': ['id'], 'additionalProperties': False},
    },
]


# ---------------------------------------------------------------- herramientas (código)

def _ahora_txt():
    n = A._ahora()
    return f"{_DIAS[n.weekday()]} {n.strftime('%d/%m/%Y %H:%M')}"


def _linea(it):
    partes = [f"id={it['id']}", f"bloque={it.get('cat')}"]
    if it.get('grupo'):
        partes.append(f"persona={it['grupo']}")
    partes.append(f"estado={it.get('estado') or 'pendiente'}")
    if it.get('prioridad'):
        partes.append('★')
    partes.append(f"texto={A._corta(it.get('texto'), 160)}")
    if it.get('nota'):
        partes.append(f"nota={A._corta(it['nota'], 160)}")
    rec = A._recordatorio_futuro(it)
    if rec:
        import agenda_recordatorios as R
        partes.append(f"recordatorio={R.fmt(rec)}")
    return ' | '.join(partes)


def _buscar(cur, e):
    items = A._vista(cur)
    bloque = e.get('bloque') or 'todos'
    if bloque != 'todos':
        items = [i for i in items if i.get('cat') == bloque]
    if not e.get('incluir_hechas'):
        items = A._abiertos(items)
    if e.get('solo_prioritarias'):
        items = [i for i in items if i.get('prioridad')]
    q = A._norm(e.get('texto') or '')
    if q:
        palabras = q.split()
        items = [i for i in items
                 if all(p in A._norm(f"{i.get('texto')} {i.get('grupo') or ''} {i.get('nota') or ''}") for p in palabras)]
    orden = {c: k for k, c in enumerate(_cats())}
    items = sorted(A._ordenar(items), key=lambda i: orden.get(i.get('cat'), 9))
    if not items:
        return 'Ninguna tarea encaja.'
    lineas = [_linea(i) for i in items[:60]]
    if len(items) > 60:
        lineas.append(f'…y {len(items) - 60} más (afina la búsqueda).')
    return f'{len(items)} tarea(s):\n' + '\n'.join(lineas)


def _tarea(cur, iid):
    return next((i for i in A._vista(cur) if i['id'] == iid), None)


def _grupo(cur, cat, grupo):
    """Reutiliza el nombre y el orden de una persona/cliente que ya exista en ese bloque."""
    grupo = re.sub(r'\s+', ' ', str(grupo or '')).strip()
    if not grupo:
        return '', None
    for i in A._vista(cur):
        if i.get('cat') == cat and i.get('grupo') and A._norm(i['grupo']) == A._norm(grupo):
            return i['grupo'], i.get('grupoOrden')
    return grupo[:60], None


def _crear(cur, e):
    texto = str(e.get('texto') or '').strip()
    cat = e.get('bloque')
    if not texto or cat not in _cats():
        return 'Error: faltan texto o bloque válido.', True
    ahora = A._ahora()
    grupo, orden = _grupo(cur, cat, e.get('persona_cliente'))
    datos = {'cat': cat, 'grupo': grupo, 'texto': texto[:500], 'estado': 'pendiente',
             'prioridad': bool(e.get('prioritaria')), 'nota': str(e.get('nota') or '')[:1000],
             'alta': ahora.date().isoformat(), 'actualizado': ahora.isoformat(timespec='seconds'),
             'origen': 'whatsapp', 'n': 1000 if cat == 'urgente' else None}
    if orden is not None:
        datos['grupoOrden'] = orden
    iid = 'w-' + format(int(time.time() * 1000), 'x') + secrets.token_hex(2)
    A._encolar(cur, iid, 'crear', datos)
    return f'Creada id={iid} en {A.CAT_NOMBRE[cat]}' + (f' › {grupo}' if grupo else ''), False


def _modificar(cur, e):
    it = _tarea(cur, e.get('id'))
    if not it:
        return 'Error: no existe esa tarea (busca primero su id).', True
    ahora = A._ahora()
    cambios = {}
    if e.get('estado') in A.ESTADOS:
        cambios['estado'] = e['estado']
    if 'prioritaria' in e:
        cambios['prioridad'] = bool(e['prioritaria'])
    if e.get('anadir_nota'):
        nueva = f"{ahora.strftime('%d/%m')}: {str(e['anadir_nota']).strip()}"
        cambios['nota'] = (f"{it['nota']}\n{nueva}" if it.get('nota') else nueva)[:2000]
    if e.get('nuevo_texto'):
        cambios['texto'] = str(e['nuevo_texto']).strip()[:500]
    cat = e.get('bloque') if e.get('bloque') in _cats() else it.get('cat')
    if cat != it.get('cat'):
        cambios['cat'] = cat
        cambios['n'] = 1000 if cat == 'urgente' else None
    if 'persona_cliente' in e or 'cat' in cambios:
        grupo, orden = _grupo(cur, cat, e.get('persona_cliente', it.get('grupo')))
        cambios['grupo'] = grupo
        if orden is not None:
            cambios['grupoOrden'] = orden
    if not cambios:
        return 'No había nada que cambiar.', False
    cambios['actualizado'] = ahora.isoformat(timespec='seconds')
    A._encolar(cur, it['id'], 'actualizar', cambios)
    if cambios.get('estado') == 'hecho':
        import agenda_recordatorios as R
        R.anular_de_item(cur, it['id'])
    return f"Cambiada «{A._corta(it.get('texto'), 80)}»: " + ', '.join(k for k in cambios if k != 'actualizado'), False


def _borrar(cur, e):
    it = _tarea(cur, e.get('id'))
    if not it:
        return 'Error: no existe esa tarea.', True
    A._encolar(cur, it['id'], 'borrar', {})
    import agenda_recordatorios as R
    R.anular_de_item(cur, it['id'])
    return f"Borrada «{A._corta(it.get('texto'), 80)}»", False


def _recordatorio(cur, e):
    import agenda_recordatorios as R
    cuando = R.de_iso_local(e.get('cuando'))
    if cuando is None:
        return 'Error: fecha no válida; usa AAAA-MM-DDTHH:MM.', True
    if cuando <= R.ahora():
        return 'Error: esa fecha y hora ya han pasado.', True
    iid = e.get('tarea_id') or None
    texto = str(e.get('texto') or '').strip()
    if iid:
        it = _tarea(cur, iid)
        if not it:
            return 'Error: no existe esa tarea.', True
        texto = texto or str(it.get('texto'))
    if not texto:
        return 'Error: falta el texto.', True
    rid = R.crear(cur, texto[0].upper() + texto[1:], cuando, iid, 'asistente')
    if iid:
        A._encolar(cur, iid, 'actualizar', {'recordatorio': R.iso_local(cuando),
                                            'actualizado': R.ahora().isoformat(timespec='seconds')})
    return f'Recordatorio id={rid} para {R.fmt(cuando)}', False


def _ver_recordatorios(cur, e):
    import agenda_recordatorios as R
    filas = R.pendientes(cur)
    if not filas:
        return 'No hay recordatorios pendientes.'
    return '\n'.join(f"id={rid} | {R.fmt(cuando)} | {A._corta(texto, 120)}" + (' | no le llegó' if est == 'fallido' else '')
                     for rid, _iid, texto, cuando, est in filas[:40])


def _anular(cur, e):
    try:
        rid = int(e.get('id'))
    except (TypeError, ValueError):
        return 'Error: id no válido.', True
    cur.execute("UPDATE agenda_recordatorios SET estado = 'anulado' "
                "WHERE id = %s AND estado IN ('pendiente', 'fallido') RETURNING texto, item_id", (rid,))
    r = cur.fetchone()
    if not r:
        return 'Error: no hay un recordatorio pendiente con ese id.', True
    if r[1]:
        import agenda_recordatorios as R
        A._encolar(cur, r[1], 'actualizar', {'recordatorio': '', 'actualizado': R.ahora().isoformat(timespec='seconds')})
    return f"Anulado «{A._corta(r[0], 80)}»", False


def _crear_seccion(cur, e):
    try:
        clave, nombre, nueva = A.crear_seccion(cur, e.get('nombre'))
    except ValueError:
        return 'Error: nombre no válido.', True
    return (f'Sección «{nombre}» creada, clave={clave}' if nueva else f'Ya existía la sección «{nombre}», clave={clave}'), False


def _borrar_seccion(cur, e):
    r = A.borrar_seccion(cur, str(e.get('clave') or ''))
    return (r, True) if r.startswith('⚠️') else (f'Sección «{r}» borrada', False)


def _num(e):
    try:
        return int(e.get('numero'))
    except (TypeError, ValueError):
        return None


def _crear_nota(cur, e):
    import notas as N
    if not str(e.get('texto') or '').strip():
        return 'Error: nota vacía.', True
    return f"Nota {N.crear(cur, e['texto'])} guardada", False


def _ver_notas(cur, e):
    import notas as N
    filas = N.listar(cur, e.get('texto') or '')
    if not filas:
        return 'No hay notas' + (' con eso.' if e.get('texto') else '.')
    return '\n'.join(f"{num}. ({N._fecha(c)}) {A._corta(t, 600)}" for num, t, c in filas[:80])


def _editar_nota(cur, e):
    import notas as N
    n = _num(e)
    if n is None or not (e.get('nuevo_texto') or e.get('anadir')):
        return 'Error: falta el número o el cambio.', True
    r = N.editar(cur, n, e.get('nuevo_texto'), e.get('anadir'))
    return (f'Nota {n} cambiada', False) if r else (f'Error: no existe la nota {n}.', True)


def _borrar_nota(cur, e):
    import notas as N
    n = _num(e)
    r = N.borrar(cur, n) if n is not None else None
    return (f"Nota {n} borrada «{A._corta(r, 80)}»", False) if r else (f'Error: no existe la nota {n}.', True)


_FUNCIONES = {
    'crear_seccion': _crear_seccion, 'borrar_seccion': _borrar_seccion,
    'crear_nota': _crear_nota, 'ver_notas': _ver_notas, 'editar_nota': _editar_nota, 'borrar_nota': _borrar_nota,
    'buscar_tareas': _buscar, 'crear_tarea': _crear, 'modificar_tarea': _modificar,
    'borrar_tarea': _borrar, 'crear_recordatorio': _recordatorio,
    'ver_recordatorios': _ver_recordatorios, 'anular_recordatorio': _anular,
}


def _ejecutar(nombre, entrada):
    fn = _FUNCIONES.get(nombre)
    if not fn:
        return f'Error: herramienta desconocida {nombre}.', True
    if not isinstance(entrada, dict):
        return 'Error: entrada no válida.', True
    conn = A._db()
    try:
        cur = conn.cursor()
        A.cargar_secciones(cur)
        r = fn(cur, entrada)
        conn.commit()
        return r if isinstance(r, tuple) else (r, False)
    except Exception as ex:
        conn.rollback()
        print(f'Asistente ({nombre}): {ex}', flush=True)
        return f'Error interno: {ex}', True
    finally:
        conn.close()


# ---------------------------------------------------------------- conversación

def _historial(cur):
    cur.execute("SELECT valor FROM agenda_meta WHERE clave = 'asistente_hist'")
    r = cur.fetchone()
    hist = r[0] if r and isinstance(r[0], list) else []
    limite = time.time() - HIST_HORAS * 3600
    hist = [m for m in hist if m.get('t', 0) >= limite][-HIST_MAX:]
    while hist and hist[0].get('role') != 'user':      # siempre empieza por Alberto
        hist.pop(0)
    return hist


def _guardar_turno(texto_usuario, respuesta):
    conn = A._db()
    try:
        cur = conn.cursor()
        hist = _historial(cur)
        ahora = time.time()
        hist += [{'role': 'user', 'content': texto_usuario, 't': ahora},
                 {'role': 'assistant', 'content': respuesta, 't': ahora}]
        cur.execute("""INSERT INTO agenda_meta (clave, valor) VALUES ('asistente_hist', %s)
                       ON CONFLICT (clave) DO UPDATE SET valor = EXCLUDED.valor""",
                    (json.dumps(hist[-HIST_MAX:], ensure_ascii=False),))
        conn.commit()
    except Exception as ex:
        print(f'Asistente (historial): {ex}', flush=True)
    finally:
        conn.close()


_cliente = None


def _client():
    global _cliente
    if _cliente is None:
        import anthropic
        _cliente = anthropic.Anthropic(max_retries=1)
    return _cliente


def _llamar(mensajes, timeout):
    return _client().beta.messages.create(
        model=MODELO,
        max_tokens=4000,
        system=SISTEMA,
        tools=HERRAMIENTAS,
        messages=mensajes,
        output_config={'effort': ESFUERZO},
        cache_control={'type': 'ephemeral'},
        betas=['server-side-fallback-2026-07-01'],
        fallbacks='default',
        timeout=timeout,
    )


def _texto(resp):
    return '\n'.join(b.text for b in resp.content if b.type == 'text').strip()


def _usos(resp):
    return [b for b in resp.content if b.type == 'tool_use']


# ---------------------------------------------------------------- solo en su número
# El asistente solo contesta a lo que Alberto escribe al número del asistente (por defecto el 7014);
# en el número de partes (2048) la agenda sigue con sus órdenes de siempre.
NUMERO = os.environ.get('ASISTENTE_NUMERO', 'whatsapp:+15554087014')
_canal = threading.local()


def _digitos(n):
    return re.sub(r'\D', '', str(n or ''))


def fijar_canal(destino):
    """El número de WhatsApp al que ha llegado el mensaje que se está atendiendo (campo To)."""
    _canal.v = destino or None


def canal():
    return getattr(_canal, 'v', None)


def en_su_numero():
    return bool(canal()) and _digitos(canal()) == _digitos(NUMERO)


def activo_aqui():
    return disponible() and en_su_numero()


def atender(numero, texto):
    """Primera vuelta, síncrona. Devuelve el texto de respuesta, EN_CAMINO o None (que siga el bot)."""
    conn = A._db()
    try:
        cur = conn.cursor()
        hist = _historial(cur)
        propias = A._secciones(cur)
    finally:
        conn.close()
    secs = ('[Secciones propias: ' + ', '.join(f"{x['nombre']} (clave {x['clave']})" for x in propias) + '] ') if propias else ''
    entrada = f'[{_ahora_txt()}] {secs}{texto}'
    mensajes = [{'role': m['role'], 'content': m['content']} for m in hist]
    mensajes.append({'role': 'user', 'content': entrada})
    try:
        resp = _llamar(mensajes, TIMEOUT_PRIMERA)
    except Exception as ex:
        print(f'Asistente: primera llamada falló ({type(ex).__name__}: {ex}); sigue el bot', flush=True)
        return None
    usos = _usos(resp)
    if any(u.name == 'pasar_al_bot' for u in usos):
        return None
    if resp.stop_reason == 'tool_use' and usos:
        threading.Thread(target=_continuar, args=(numero, entrada, mensajes, resp, canal()), daemon=True).start()
        return EN_CAMINO
    respuesta = _texto(resp)
    if resp.stop_reason not in ('end_turn', 'stop_sequence') or not respuesta:
        print(f'Asistente: parada {resp.stop_reason}; sigue el bot', flush=True)
        return None
    _guardar_turno(entrada, respuesta)
    return respuesta[:1600]


def _continuar(numero, entrada, mensajes, resp, origen=None):
    respuesta = None
    try:
        for _ in range(MAX_VUELTAS):
            usos = _usos(resp)
            if resp.stop_reason != 'tool_use' or not usos:
                break
            mensajes.append({'role': 'assistant', 'content': resp.content})
            resultados = []
            for u in usos:
                if u.name == 'pasar_al_bot':
                    contenido, error = 'Aquí no se puede pasar al bot; responde a Alberto.', True
                else:
                    contenido, error = _ejecutar(u.name, u.input)
                resultados.append({'type': 'tool_result', 'tool_use_id': u.id, 'content': contenido,
                                   **({'is_error': True} if error else {})})
            mensajes.append({'role': 'user', 'content': resultados})
            resp = _llamar(mensajes, TIMEOUT_RESTO)
        if resp.stop_reason in ('end_turn', 'stop_sequence'):
            respuesta = _texto(resp)
        else:
            print(f'Asistente: parada {resp.stop_reason}', flush=True)
    except Exception as ex:
        print(f'Asistente: error en la conversación ({type(ex).__name__}: {ex})', flush=True)
    if not respuesta:
        respuesta = ('⚠️ No he podido terminar lo que me pedías. Revisa la agenda con *agenda* '
                     'o vuelve a escribírmelo.')
    else:
        _guardar_turno(entrada, respuesta)
    _enviar(numero, respuesta, origen)


def _enviar(numero, texto, origen=None):
    try:
        import ot_respuestas as OR
        origen = origen or canal() or os.environ.get('TWILIO_WA_NUMBER', 'whatsapp:+19784402048')
        destino = numero if str(numero).startswith('whatsapp:') else f'whatsapp:+{A._limpio(numero)}'
        OR._client().messages.create(from_=origen, to=destino, body=texto[:1600])
    except Exception as ex:
        print(f'Asistente: no se pudo enviar la respuesta ({ex})', flush=True)
