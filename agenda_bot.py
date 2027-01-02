"""
Agenda de Alberto por WhatsApp (tablero «Seguimiento operativo» de Claude).

Es un apartado aparte del menú del bot: solo responde al número de Alberto y se
abre escribiendo «agenda». Los demás usuarios nunca lo ven.

Los datos siguen siendo del tablero de Claude. El bot guarda:
  - agenda_items:   copia del tablero que el propio tablero le envía (agenda_sincronizar)
  - agenda_cambios: lo que Alberto cambia por WhatsApp, en cola hasta que el tablero
                    lo recoge (agenda_cambios_pendientes) y lo aplica
                    (agenda_marcar_aplicados)
Lo que el bot enseña es la copia + los cambios aún en cola, así Alberto ve sus
cambios al momento aunque el tablero no esté abierto.
"""
import json
import os
import re
import secrets
import time
from datetime import datetime, timedelta

import psycopg2

try:
    from zoneinfo import ZoneInfo
    _TZ = ZoneInfo('Atlantic/Canary')
except Exception:          # pragma: no cover
    _TZ = None

ALBERTO = '34690875940'
MINUTOS_SESION = 20
MAX_CHARS = 1450

CATS = [('urgente', 'Urgentes'), ('facturacion', 'Facturación'), ('pagos', 'Pagos'),
        ('obras', 'Obras'), ('operativo', 'Pendientes por persona'),
        ('administracion', 'Administración'), ('proyectos', 'Proyectos')]
CATS_BASE = list(CATS)
CAT_NOMBRE = dict(CATS)
ESTADOS = {'pendiente': 'Pendiente', 'en_curso': 'En curso', 'hecho': 'Hecho'}
_SIN_TILDES = str.maketrans('áéíóúüñÁÉÍÓÚÜÑ', 'aeiouunAEIOUUN')
_ALIAS_CAT = {
    'urgente': 'urgente', 'urgentes': 'urgente', 'u': 'urgente',
    'facturacion': 'facturacion', 'factura': 'facturacion', 'facturas': 'facturacion',
    'pagos': 'pagos', 'pago': 'pagos',
    'obras': 'obras', 'obra': 'obras',
    'operativo': 'operativo', 'personas': 'operativo', 'persona': 'operativo', 'pendientes': 'operativo',
    'administracion': 'administracion', 'admin': 'administracion',
    'proyectos': 'proyectos', 'proyecto': 'proyectos',
}


# ---------------------------------------------------------------- secciones propias

def _secciones(cur):
    """Secciones que Alberto ha creado desde el bot: [{'clave': 'x-…', 'nombre': '…'}]."""
    cur.execute("SELECT valor FROM agenda_meta WHERE clave = 'secciones'")
    r = cur.fetchone()
    return [x for x in (r[0] if r and isinstance(r[0], list) else []) if x.get('clave') and x.get('nombre')]


def cargar_secciones(cur):
    """Pone al día CATS, CAT_NOMBRE y los alias con las secciones propias (se llama en cada mensaje)."""
    extra = [(x['clave'], x['nombre']) for x in _secciones(cur)]
    CATS[:] = CATS_BASE + extra
    CAT_NOMBRE.clear()
    CAT_NOMBRE.update(dict(CATS))
    for k in [k for k, v in _ALIAS_CAT.items() if v.startswith('x-')]:
        del _ALIAS_CAT[k]
    for clave, nombre in extra:
        _ALIAS_CAT.setdefault(_norm(nombre), clave)


def _guardar_secciones(cur, lista):
    cur.execute("""INSERT INTO agenda_meta (clave, valor) VALUES ('secciones', %s)
                   ON CONFLICT (clave) DO UPDATE SET valor = EXCLUDED.valor""", (json.dumps(lista, ensure_ascii=False),))
    cargar_secciones(cur)


def crear_seccion(cur, nombre):
    """Devuelve (clave, nombre, nueva). La cola le avisa al tablero para que añada la pestaña."""
    nombre = re.sub(r'\s+', ' ', str(nombre or '')).strip(' .:«»"')[:40]
    if len(nombre) < 2:
        raise ValueError('nombre demasiado corto')
    cargar_secciones(cur)
    for clave, n in CATS:
        if _norm(n) == _norm(nombre) or _ALIAS_CAT.get(_norm(nombre)) == clave:
            return clave, n, False
    base = 'x-' + (re.sub(r'[^a-z0-9]+', '-', _norm(nombre)).strip('-')[:30] or 'seccion')
    clave, k = base, 2
    while clave in CAT_NOMBRE:
        clave, k = f'{base}-{k}', k + 1
    nombre = nombre[0].upper() + nombre[1:]
    lista = _secciones(cur) + [{'clave': clave, 'nombre': nombre}]
    _guardar_secciones(cur, lista)
    _encolar(cur, 'sec-' + clave, 'seccion', {'clave': clave, 'nombre': nombre})
    return clave, nombre, True


def borrar_seccion(cur, clave):
    """Solo secciones propias y vacías. Devuelve el nombre o un texto de error que empieza por ⚠️."""
    lista = _secciones(cur)
    sec = next((x for x in lista if x['clave'] == clave), None)
    if not sec:
        return '⚠️ Esa sección no es tuya: los 7 bloques fijos no se pueden borrar.'
    n = len(_abiertos(_vista(cur), clave))
    if n:
        return f"⚠️ «{sec['nombre']}» tiene {n} tarea(s) abiertas. Márcalas como hechas, bórralas o muévelas antes."
    _guardar_secciones(cur, [x for x in lista if x['clave'] != clave])
    _encolar(cur, 'sec-' + clave, 'seccion', {'clave': clave, 'nombre': sec['nombre'], 'borrar': True})
    return sec['nombre']


def _orden_secciones(cur, numero, original, t):
    if t in ('secciones', 'bloques', 'mis secciones'):
        cargar_secciones(cur)
        lineas = ["🗂️ *Secciones*"]
        items = _vista(cur)
        for k, (c, nombre) in enumerate(CATS, 1):
            propia = ' _(tuya)_' if c.startswith('x-') else ''
            lineas.append(f"*{k}*. {nombre}: {len(_abiertos(items, c))}{propia}")
        lineas.append("\n_nueva sección Nombre · borrar sección N · escribe el número para abrirla_")
        return '\n'.join(lineas)
    m = re.match(r'^\s*(?:nueva|crear|crea|añadir|anadir)\s+(?:secci[oó]n|bloque|apartado)\s*:?\s+(.+)$', original, re.I | re.S) or \
        re.match(r'^\s*(?:secci[oó]n|bloque)\s+nuev[oa]\s*:?\s+(.+)$', original, re.I | re.S)
    if m:
        try:
            clave, nombre, nueva = crear_seccion(cur, m.group(1))
        except ValueError:
            return "Dime el nombre: *nueva sección Kairos*"
        k = [c for c, _ in CATS].index(clave) + 1
        _guardar_sesion(cur, numero, cat=clave, lista=[])
        if not nueva:
            return f"La sección *{nombre}* ya existe (es la *{k}*)."
        return (f"🗂️ Sección *{nombre}* creada (número *{k}*).\n"
                f"Ya estás dentro: añade tareas con *nueva texto*. Para abrirla otro día, escribe *{nombre.lower()}*.")
    if _ALIAS_CAT.get(t, '').startswith('x-'):          # el nombre de una sección propia la abre
        return _orden(cur, numero, _sesion(cur, numero) or {}, original, t)
    m = re.fullmatch(r'(?:borrar|borra|quitar|eliminar) (?:la )?(?:seccion|bloque) (.+)', t)
    if m:
        cargar_secciones(cur)
        arg = m.group(1).strip()
        clave = CATS[int(arg) - 1][0] if arg.isdigit() and 1 <= int(arg) <= len(CATS) else _ALIAS_CAT.get(arg)
        if not clave:
            return "No encuentro esa sección. Escribe *secciones* para verlas con su número."
        r = borrar_seccion(cur, clave)
        return r if r.startswith('⚠️') else f"🗑️ Sección *{r}* borrada."
    return None


def _db():
    return psycopg2.connect(os.environ.get('DATABASE_URL', ''))


def _ahora():
    return datetime.now(_TZ) if _TZ else datetime.now()


def _norm(t):
    return re.sub(r'\s+', ' ', str(t or '').translate(_SIN_TILDES).lower()).strip()


def _limpio(numero):
    d = re.sub(r'\D', '', str(numero or ''))
    return d[2:] if d.startswith('00') else d


def es_alberto(numero):
    return _limpio(numero) == ALBERTO


def asegurar_tablas():
    conn = _db()
    try:
        cur = conn.cursor()
        cur.execute("""
            CREATE TABLE IF NOT EXISTS agenda_items (
                id TEXT PRIMARY KEY,
                datos JSONB NOT NULL,
                sincronizado_at TIMESTAMP DEFAULT NOW()
            )""")
        cur.execute("""
            CREATE TABLE IF NOT EXISTS agenda_cambios (
                id SERIAL PRIMARY KEY,
                item_id TEXT NOT NULL,
                accion VARCHAR(20) NOT NULL,
                datos JSONB NOT NULL DEFAULT '{}'::jsonb,
                creado_at TIMESTAMP DEFAULT NOW(),
                aplicado_at TIMESTAMP
            )""")
        cur.execute("""
            CREATE TABLE IF NOT EXISTS agenda_sesion (
                numero VARCHAR(20) PRIMARY KEY,
                hasta TIMESTAMP NOT NULL,
                cat TEXT,
                lista JSONB NOT NULL DEFAULT '[]'::jsonb
            )""")
        cur.execute("""
            CREATE TABLE IF NOT EXISTS agenda_meta (
                clave TEXT PRIMARY KEY,
                valor JSONB
            )""")
        import agenda_recordatorios as R
        R.asegurar_tabla(cur)
        import ot_asignar as OA
        OA.asegurar_tabla(cur)
        import notas as N
        N.asegurar_tabla(cur)
        conn.commit()
    finally:
        conn.close()


# ---------------------------------------------------------------- datos

def _cambios_pendientes(cur):
    cur.execute("SELECT id, item_id, accion, datos, creado_at FROM agenda_cambios "
                "WHERE aplicado_at IS NULL ORDER BY id")
    return cur.fetchall()


def _vista(cur):
    """Copia del tablero con los cambios de WhatsApp aún no aplicados encima."""
    cur.execute("SELECT id, datos FROM agenda_items")
    items = {i: dict(d, id=i) for i, d in cur.fetchall()}
    for _cid, iid, accion, datos, _c in _cambios_pendientes(cur):
        if accion == 'crear':
            items[iid] = dict(datos, id=iid)
        elif accion == 'borrar':
            items.pop(iid, None)
        elif iid in items:
            items[iid].update(datos)
    return list(items.values())


def _ordenar(items):
    return sorted(items, key=lambda i: (0 if not i.get('grupo') else 1,
                                        _numv(i.get('grupoOrden')),
                                        str(i.get('grupo') or ''),
                                        _numv(i.get('n')),
                                        str(i.get('texto') or '')))


def _numv(v):
    try:
        return float(v)
    except (TypeError, ValueError):
        return 999.0


def _abiertos(items, cat=None):
    return [i for i in items if i.get('estado') != 'hecho' and (cat is None or i.get('cat') == cat)]


def _encolar(cur, item_id, accion, datos):
    cur.execute("INSERT INTO agenda_cambios (item_id, accion, datos) VALUES (%s, %s, %s)",
                (item_id, accion, json.dumps(datos, ensure_ascii=False)))


# ---------------------------------------------------------------- sesión

def _sesion(cur, numero):
    cur.execute("SELECT hasta, cat, lista FROM agenda_sesion WHERE numero = %s", (numero,))
    r = cur.fetchone()
    if not r or r[0] < datetime.utcnow():
        return None
    return {'cat': r[1], 'lista': r[2] or []}


def _guardar_sesion(cur, numero, cat=None, lista=None):
    hasta = datetime.utcnow() + timedelta(minutes=MINUTOS_SESION)
    cur.execute("""
        INSERT INTO agenda_sesion (numero, hasta, cat, lista) VALUES (%s, %s, %s, %s)
        ON CONFLICT (numero) DO UPDATE SET hasta = EXCLUDED.hasta,
            cat = COALESCE(EXCLUDED.cat, agenda_sesion.cat),
            lista = CASE WHEN %s THEN EXCLUDED.lista ELSE agenda_sesion.lista END""",
                (numero, hasta, cat, json.dumps(lista or []), lista is not None))


def _cerrar_sesion(cur, numero):
    cur.execute("DELETE FROM agenda_sesion WHERE numero = %s", (numero,))


# ---------------------------------------------------------------- textos

AYUDA = (
    "📒 *Agenda* (solo tú la ves)\n"
    "• número o nombre del bloque (o de tu sección): ver tareas abiertas\n"
    "• *hecho 3* · *curso 3* · *pendiente 3*\n"
    "• *prio 3* (marca/quita ★) · *nota 3 texto*\n"
    "• *ver 3* · *borrar 3* · varias: *borrar 3, 5, 7* o *hecho 2-4*\n"
    "• *nueva texto* (o *+ texto*) añade al bloque abierto\n"
    "  *nueva Persona: texto* con persona/cliente\n"
    "• *buscar palabra* · *hoy* (prioritarios)\n"
    "• *recordatorio 3 mañana 9* · *recuérdame llamar a X el lunes 8:30*\n"
    "• *recordatorios* (ver y *quitar N*)\n"
    "• *secciones* · *nueva sección Nombre* · *borrar sección N*\n"
    "• *notas* · *nota: texto* · *ver nota 3* · *borrar nota 3*\n"
    "• *lista*: tus urgentes · *todo*: todas las tareas abiertas\n"
    "• *ots*: OT sin asignar · *asignar 194 Toño*: asigna una OT\n"
    "• *agenda* resumen · *salir* para volver al bot\n"
    "💬 Para hablarme normal, escribe al asistente (+1 555 408 7014): *recuérdame el jueves a las 10 llamar a Borja*, "
    "*apunta en Kairos pedir presupuesto*, *qué tengo pendiente de facturación*"
)


def _corta(t, n=90):
    t = re.sub(r'\s+', ' ', str(t or '')).strip()
    return t if len(t) <= n else t[:n - 1].rstrip() + '…'


def _icono(it):
    return {'en_curso': '🔵', 'hecho': '✅'}.get(it.get('estado'), '⚪')


def _listar(cur, numero, titulo, lista, cat=None, vacio='Nada abierto aquí.', agrupar=True):
    """Pinta una lista numerada y guarda en la sesión qué id lleva cada número."""
    lineas = [titulo]
    ids, grupo_prev, cortado = [], object(), 0
    for it in lista:
        g = it.get('grupo') or ''
        bloque = []
        if agrupar and g != grupo_prev:
            bloque.append(f"\n*{g}*" if g else "\n_Sin persona / cliente_")
            grupo_prev = g
        n = len(ids) + 1
        estrella = '★ ' if it.get('prioridad') else ''
        extra = '' if agrupar or not g else f" — _{_corta(g, 30)}_"
        reloj = ' ⏰' if _recordatorio_futuro(it) else ''
        bloque.append(f"{n}. {_icono(it)} {estrella}{_corta(it.get('texto'))}{reloj}{extra}")
        if sum(len(x) + 1 for x in lineas + bloque) > MAX_CHARS - 120:
            cortado = len(lista) - len(ids)
            break
        lineas += bloque
        ids.append(it['id'])
    if not ids:
        lineas.append(vacio)
    if cortado:
        lineas.append(f"\n…y {cortado} más (abre el tablero o usa *buscar*).")
    lineas.append("\n_hecho N · curso N · nota N … · ? ayuda_\n"
                  "🗑️ *borrar N*\n"
                  "⏰ *recordatorio N mañana 9*\n"
                  "➕ *nueva texto*")
    _guardar_sesion(cur, numero, cat=cat, lista=ids)
    return '\n'.join(lineas)


def _todo(cur, numero):
    """Todas las tareas abiertas de todos los bloques, numeradas seguidas (sirven para «hecho N»).
    Si no cabe en un WhatsApp, el primer trozo va en la respuesta y el resto en mensajes aparte."""
    items = _vista(cur)
    abiertos = _abiertos(items)
    ids, trozos, lineas = [], [], [f"📋 *Todo lo abierto* ({len(abiertos)})"]

    def poner(linea):
        nonlocal lineas
        if sum(len(x) + 1 for x in lineas) + len(linea) > MAX_CHARS - 60:
            trozos.append('\n'.join(lineas))
            lineas = []
        lineas.append(linea)

    for cat, nombre in CATS:
        lista = _ordenar(_abiertos(items, cat))
        if not lista:
            continue
        poner(f"\n📂 *{nombre}* ({len(lista)})")
        for it in lista:
            ids.append(it['id'])
            g = f" — _{_corta(it['grupo'], 30)}_" if it.get('grupo') else ''
            estrella = '★ ' if it.get('prioridad') else ''
            reloj = ' ⏰' if _recordatorio_futuro(it) else ''
            poner(f"{len(ids)}. {_icono(it)} {estrella}{_corta(it.get('texto'), 80)}{reloj}{g}")
    if not ids:
        lineas.append("No tienes nada abierto. 👍")
    lineas.append("\n_hecho N · curso N · nota N … · borrar N · recordatorio N mañana 9_")
    trozos.append('\n'.join(lineas))
    _guardar_sesion(cur, numero, lista=ids)
    if len(trozos) > 1:
        total = len(trozos)
        trozos = [f"{t}\n_({k}/{total})_" for k, t in enumerate(trozos, 1)]
        resto = trozos[1:]

        def enviar_resto():
            for t in resto:
                time.sleep(3)          # que lleguen en orden, detrás del primero
                AS._enviar(numero, t, origen)
        import asistente as AS
        origen = AS.canal()            # los trozos salen del mismo número al que escribió
        _en_hilo(enviar_resto)
    return trozos[0]


def _recordatorio_futuro(it):
    if not it.get('recordatorio'):
        return None
    import agenda_recordatorios as R
    dt = R.de_iso_local(it['recordatorio'])
    return dt if dt and dt > _ahora() else None


def _resumen(cur, numero):
    items = _vista(cur)
    abiertos = _abiertos(items)
    lineas = ["📒 *Agenda — Seguimiento operativo*"]
    for k, (cat, nombre) in enumerate(CATS, 1):
        n = len(_abiertos(items, cat))
        p = sum(1 for i in _abiertos(items, cat) if i.get('prioridad'))
        lineas.append(f"*{k}*. {nombre}: {n}" + (f" (★{p})" if p else ''))
    curso = sum(1 for i in abiertos if i.get('estado') == 'en_curso')
    lineas.append(f"\nAbiertas: {len(abiertos)} · En curso: {curso}")
    sync = _ultima_sync(cur)
    pend = len(_cambios_pendientes(cur))
    if sync:
        lineas.append(f"_Tablero sincronizado: {sync}_")
    else:
        lineas.append("_Aún no se ha sincronizado con el tablero: ábrelo una vez en Claude._")
    if pend:
        lineas.append(f"_{pend} cambio(s) tuyos esperando a que se abra el tablero._")
    import agenda_recordatorios as R
    recs = R.pendientes(cur)
    if recs:
        lineas.append(f"⏰ {len(recs)} recordatorio(s); el próximo {R.fmt(recs[0][3])}: {_corta(recs[0][2], 50)}")
    import notas as N
    n_notas = len(N.listar(cur))
    if n_notas:
        lineas.append(f"📝 {n_notas} nota(s): escribe *notas* para verlas")
    lineas.append("\nEscribe el número del bloque, *hoy* para prioritarios, *recordatorios*, *?* ayuda o *salir*.")
    _guardar_sesion(cur, numero, lista=[])
    return '\n'.join(lineas)


def _ultima_sync(cur):
    cur.execute("SELECT valor FROM agenda_meta WHERE clave = 'ultima_sync'")
    r = cur.fetchone()
    if not r or not r[0]:
        return None
    try:
        d = datetime.fromisoformat(str(r[0]))
        if _TZ:
            d = d.replace(tzinfo=ZoneInfo('UTC')).astimezone(_TZ)
        return d.strftime('%d/%m %H:%M')
    except Exception:
        return None


def _detalle(it):
    lineas = [f"{_icono(it)} *{_corta(it.get('texto'), 400)}*",
              f"Bloque: {CAT_NOMBRE.get(it.get('cat'), it.get('cat') or '—')}"]
    if it.get('grupo'):
        lineas.append(f"Persona / cliente: {it['grupo']}")
    lineas.append(f"Estado: {ESTADOS.get(it.get('estado'), 'Pendiente')}" + (' · ★ prioritaria' if it.get('prioridad') else ''))
    if it.get('alta'):
        lineas.append(f"Desde: {_fecha(it['alta'])}")
    if it.get('nota'):
        lineas.append(f"📝 {_corta(it['nota'], 700)}")
    rec = _recordatorio_futuro(it)
    if rec:
        import agenda_recordatorios as R
        lineas.append(f"⏰ Recordatorio {R.fmt(rec)}")
    return '\n'.join(lineas)


def _fecha(s):
    try:
        return datetime.fromisoformat(str(s)[:10]).strftime('%d/%m/%Y')
    except Exception:
        return str(s)


# ---------------------------------------------------------------- entrada

def procesar(numero, texto, en_flujo=False, destino=None):
    """Devuelve la respuesta si el mensaje es de la agenda, o None para que siga el bot.

    en_flujo: Alberto está a mitad de otra gestión del bot (no se toman «hecha»/«posponer» sueltos).
    destino: número del bot al que escribió (To); el asistente solo contesta en el suyo."""
    if not es_alberto(numero):
        return None
    try:
        import asistente as AS
        AS.fijar_canal(destino)
    except Exception:
        pass
    import agenda_recordatorios as R
    _en_hilo(R.entregar_fallidos)
    numero = _limpio(numero)
    t = _norm(texto)
    if not t:
        return None
    conn = _db()
    try:
        cur = conn.cursor()
        cargar_secciones(cur)
        ses = _sesion(cur, numero)
        original = str(texto).strip()
        r = _orden_secciones(cur, numero, original, t)   # «nueva sección …» · «secciones»
        if r is not None:
            conn.commit()
            return r
        import ot_asignar as OA
        r = OA.orden(numero, original, t)          # «asignar 194 Toño» · «ots»
        if r is not None:
            conn.commit()
            return r
        import notas as N
        r = N.orden(cur, original, t)              # «notas» · «nota: …» · «borrar nota 3»
        if r is not None:
            conn.commit()
            return r
        if t in ('todo', 'lista todo', 'listar todo', 'listado', 'todas', 'todas las tareas', 'ver todo') \
                and (ses is not None or not en_flujo):
            r = _todo(cur, numero)
        elif t in ('lista', 'lista urgentes', 'urgentes', 'urgente') and (ses is not None or not en_flujo):
            r = _orden(cur, numero, ses or {}, original, '1')   # abre Urgentes
        elif ses is None:
            if t in ('agenda', 'mi agenda', 'agenda?'):
                r = _resumen(cur, numero)
            else:
                r = R.orden(cur, numero, None, original, t, en_flujo)
                if r is None:
                    r = _asistente(numero, original, t, en_flujo)
                if r is None:
                    return None
        else:
            r = R.orden(cur, numero, ses, original, t) or _orden(cur, numero, ses, original, t)
        conn.commit()
        return r
    except Exception:
        conn.rollback()
        raise
    finally:
        conn.close()


def _en_hilo(fn):
    import threading
    def correr():
        try:
            fn()
        except Exception as e:
            print(f'Agenda ({fn.__name__}): {e}', flush=True)
    threading.Thread(target=correr, daemon=True).start()


def _item_por_num(cur, ses, n):
    lista = ses.get('lista') or []
    if not (1 <= n <= len(lista)):
        return None, ("No tengo la tarea %d en la última lista. Abre un bloque (*agenda* y su número) o *todo*, "
                      "y usa el número que sale delante." % n)
    iid = lista[n - 1]
    if str(iid).startswith('r:'):
        return None, "Ese número es de la lista de recordatorios: usa *quitar %d* para anularlo." % n
    it = next((i for i in _vista(cur) if i['id'] == iid), None)
    if not it:
        return None, "Esa tarea ya no está en el tablero."
    return it, None


def _orden(cur, numero, ses, original, t):
    if t in ('salir', 'fin', 'cerrar', 'menu', 'menú', 'exit'):
        _cerrar_sesion(cur, numero)
        return "👋 Has salido de la agenda. Escribe *agenda* para volver."
    if t in ('?', 'ayuda', 'help'):
        _guardar_sesion(cur, numero)
        return AYUDA
    if t in ('agenda', 'resumen', 'inicio', '0'):
        return _resumen(cur, numero)

    # bloque por número o nombre
    cat = None
    if re.fullmatch(r'\d{1,2}', t) and 1 <= int(t) <= len(CATS):
        cat = CATS[int(t) - 1][0]
    elif t in _ALIAS_CAT:
        cat = _ALIAS_CAT[t]
    if cat:
        lista = _ordenar(_abiertos(_vista(cur), cat))
        return _listar(cur, numero, f"📂 *{CAT_NOMBRE[cat]}* — {len(lista)} abiertas", lista, cat=cat)

    if t in ('hoy', 'prioritarios', 'prioritarias', 'prio', '★'):
        items = _vista(cur)
        orden = {c: k for k, (c, _) in enumerate(CATS)}
        lista = sorted([i for i in _abiertos(items) if i.get('prioridad')],
                       key=lambda i: (orden.get(i.get('cat'), 9), str(i.get('grupo') or ''), str(i.get('texto'))))
        lista += _ordenar([i for i in _abiertos(items, 'urgente') if not i.get('prioridad')])
        return _listar(cur, numero, "⭐ *Prioritarios + urgentes*", lista, agrupar=False)

    m = re.fullmatch(r'(?:buscar|busca|b)\s+(.+)', t)
    if m:
        q = m.group(1)
        lista = [i for i in _abiertos(_vista(cur))
                 if q in _norm(f"{i.get('texto')} {i.get('grupo') or ''} {i.get('nota') or ''}")]
        return _listar(cur, numero, f"🔎 *{m.group(1)}* — {len(lista)} abiertas", _ordenar(lista),
                       agrupar=False, vacio='No encuentro nada abierto con eso.')

    # nueva tarea
    m = re.match(r'^\s*(?:\+|nueva\b|añadir\b|anadir\b)\s*(.+)$', original, re.S | re.I)
    if m:
        return _nueva(cur, numero, ses, m.group(1).strip())

    # varias a la vez: «borrar 9, 10, 11» · «hecho 3 y 5» · «borrar 9-12»
    m = re.fullmatch(r'(hecho|hecha|terminado|terminada|ok|curso|en curso|empezar|pendiente|reabrir|'
                     r'prio|prioridad|borrar|borra|eliminar|quitar)\s*:?\s*(\d{1,3}(?:\s*(?:,|y|-|–|al?|\s)\s*\d{1,3})+)\s*\.?', t)
    if m:
        return _varias(cur, numero, ses, m.group(1), m.group(2))

    m = re.fullmatch(r'(hecho|hecha|terminado|terminada|ok|curso|en curso|empezar|pendiente|reabrir|'
                     r'prio|prioridad|ver|borrar|eliminar|nota)\s+(\d{1,3})(?:\s+(.*))?', t, re.S)
    if m:
        accion, n = m.group(1), int(m.group(2))
        it, error = _item_por_num(cur, ses, n)
        if error:
            _guardar_sesion(cur, numero)
            return error
        if accion == 'ver':
            _guardar_sesion(cur, numero)
            return _detalle(it)
        ahora = _ahora().isoformat(timespec='seconds')
        if accion in ('borrar', 'eliminar'):
            _encolar(cur, it['id'], 'borrar', {})
            import agenda_recordatorios as R
            R.anular_de_item(cur, it['id'])
            _guardar_sesion(cur, numero)
            return f"🗑️ Borrada: {_corta(it.get('texto'), 120)}"
        if accion == 'nota':
            mo = re.match(r'^\s*\S+\s+\d{1,3}\s*[:\-]?\s*(.*)$', original, re.S)
            nota = (mo.group(1) if mo else '').strip()
            if not nota:
                return "Escribe la nota detrás: *nota 3 llamar el lunes*. Para borrarla: *nota 3 -*"
            if nota == '-':
                nota = ''
            elif it.get('nota'):
                nota = f"{it['nota']}\n{_ahora().strftime('%d/%m')}: {nota}"
            _encolar(cur, it['id'], 'actualizar', {'nota': nota, 'actualizado': ahora})
            _guardar_sesion(cur, numero)
            return f"📝 Nota guardada en: {_corta(it.get('texto'), 120)}"
        if accion in ('prio', 'prioridad'):
            nuevo = not it.get('prioridad')
            _encolar(cur, it['id'], 'actualizar', {'prioridad': nuevo, 'actualizado': ahora})
            _guardar_sesion(cur, numero)
            return ('★ Marcada prioritaria: ' if nuevo else '☆ Quitada la prioridad: ') + _corta(it.get('texto'), 120)
        estado = ('hecho' if accion in ('hecho', 'hecha', 'terminado', 'terminada', 'ok')
                  else 'en_curso' if accion in ('curso', 'en curso', 'empezar') else 'pendiente')
        _encolar(cur, it['id'], 'actualizar', {'estado': estado, 'actualizado': ahora})
        if estado == 'hecho':
            import agenda_recordatorios as R
            R.anular_de_item(cur, it['id'])
        _guardar_sesion(cur, numero)
        return f"{_icono({'estado': estado})} {ESTADOS[estado]}: {_corta(it.get('texto'), 120)}"

    _guardar_sesion(cur, numero)
    r = _asistente(numero, original, t, False, forzar=True)
    if r:
        return r
    return "No te he entendido.\n\n" + AYUDA


def _varias(cur, numero, ses, accion, numeros):
    """La misma orden sobre varios números de la última lista. Los números no se mueven al borrar."""
    nums = []
    for a, b in re.findall(r'(\d{1,3})(?:\s*(?:-|–|al?)\s*(\d{1,3}))?', numeros):
        a, b = int(a), int(b or a)
        if b < a or b - a > 60:
            b = a
        nums += [n for n in range(a, b + 1) if n not in nums]
    if len(nums) > 60:
        return "Son demasiadas a la vez (máximo 60)."
    import agenda_recordatorios as R
    ahora = _ahora().isoformat(timespec='seconds')
    hechas, fallos = [], []
    for n in nums:
        it, error = _item_por_num(cur, ses, n)
        if error:
            fallos.append(n)
            continue
        if accion in ('borrar', 'borra', 'eliminar', 'quitar'):
            _encolar(cur, it['id'], 'borrar', {})
            R.anular_de_item(cur, it['id'])
        elif accion in ('prio', 'prioridad'):
            _encolar(cur, it['id'], 'actualizar', {'prioridad': not it.get('prioridad'), 'actualizado': ahora})
        else:
            estado = ('hecho' if accion in ('hecho', 'hecha', 'terminado', 'terminada', 'ok')
                      else 'en_curso' if accion in ('curso', 'en curso', 'empezar') else 'pendiente')
            _encolar(cur, it['id'], 'actualizar', {'estado': estado, 'actualizado': ahora})
            if estado == 'hecho':
                R.anular_de_item(cur, it['id'])
        hechas.append(f"{n}. {_corta(it.get('texto'), 70)}")
    _guardar_sesion(cur, numero)
    titulo = {'borrar': '🗑️ Borradas', 'borra': '🗑️ Borradas', 'eliminar': '🗑️ Borradas', 'quitar': '🗑️ Borradas',
              'prio': '★ Prioridad cambiada', 'prioridad': '★ Prioridad cambiada',
              'curso': '🔵 En curso', 'en curso': '🔵 En curso', 'empezar': '🔵 En curso',
              'pendiente': '⚪ Pendientes', 'reabrir': '⚪ Pendientes'}.get(accion, '✅ Hechas')
    lineas = [f"{titulo} ({len(hechas)}):"] + hechas if hechas else []
    if fallos:
        lineas.append(f"\n⚠️ No encuentro {', '.join(map(str, fallos))} en la última lista "
                      "(abre el bloque otra vez o escribe *todo*).")
    return '\n'.join(lineas).strip()


def _asistente(numero, original, t, en_flujo, forzar=False):
    """Mensaje normal («recuérdame el jueves llamar a Borja»): lo entiende el asistente (Claude).
    None si no está activo o si el mensaje es para el bot de partes."""
    try:
        import asistente as AS
        if not AS.activo_aqui() or (en_flujo and not forzar):
            return None
        if not forzar and AS.parece_del_bot(t):
            return None
        return AS.atender(numero, original)
    except Exception as e:
        print(f'Asistente: {e}', flush=True)
        return None


def _nueva(cur, numero, ses, texto):
    cat = ses.get('cat') or 'urgente'
    grupo = ''
    m = re.match(r'^([^:\n]{2,40}):\s*(.+)$', texto, re.S)
    if m:
        grupo, texto = m.group(1).strip(), m.group(2).strip()
        # si el bloque se escribe delante («obras: Muelle: revisar…»)
        if _norm(grupo) in _ALIAS_CAT:
            cat = _ALIAS_CAT[_norm(grupo)]
            grupo = ''
            m2 = re.match(r'^([^:\n]{2,40}):\s*(.+)$', texto, re.S)
            if m2:
                grupo, texto = m2.group(1).strip(), m2.group(2).strip()
    if not texto:
        return "Escribe la tarea detrás del +: *+ llamar a Raquel*"
    items = _vista(cur)
    datos = {'cat': cat, 'grupo': '', 'texto': texto[:500], 'estado': 'pendiente', 'prioridad': False,
             'nota': '', 'alta': _ahora().date().isoformat(),
             'actualizado': _ahora().isoformat(timespec='seconds'), 'origen': 'whatsapp',
             'n': 1000 if cat == 'urgente' else None}
    if grupo:
        existentes = {_norm(i.get('grupo')): i for i in items if i.get('cat') == cat and i.get('grupo')}
        previo = existentes.get(_norm(grupo))
        datos['grupo'] = previo['grupo'] if previo else re.sub(r'\s+', ' ', grupo)
        if previo and previo.get('grupoOrden') is not None:
            datos['grupoOrden'] = previo['grupoOrden']
    iid = 'w-' + format(int(time.time() * 1000), 'x') + secrets.token_hex(2)
    _encolar(cur, iid, 'crear', datos)
    _guardar_sesion(cur, numero, cat=cat)
    destino = CAT_NOMBRE[cat] + (f" › {datos['grupo']}" if datos['grupo'] else '')
    return f"➕ Añadida a *{destino}*: {_corta(texto, 160)}"


# ---------------------------------------------------------------- para el tablero (MCP)

CAMPOS = ('cat', 'grupo', 'texto', 'estado', 'prioridad', 'nota', 'alta', 'actualizado',
          'origen', 'n', 'grupoOrden', 'recordatorio')


def sincronizar(items):
    """El tablero manda todas sus tareas; sustituyen a la copia."""
    if not isinstance(items, list):
        raise ValueError('items debe ser una lista')
    limpios = {}
    for it in items:
        if not isinstance(it, dict) or not it.get('id'):
            continue
        iid = str(it['id'])[:80]
        limpios[iid] = {k: it.get(k) for k in CAMPOS if k in it}
    conn = _db()
    try:
        cur = conn.cursor()
        cur.execute("DELETE FROM agenda_items")
        for iid, d in limpios.items():
            cur.execute("INSERT INTO agenda_items (id, datos) VALUES (%s, %s)",
                        (iid, json.dumps(d, ensure_ascii=False, default=str)))
        cur.execute("""INSERT INTO agenda_meta (clave, valor) VALUES ('ultima_sync', %s)
                       ON CONFLICT (clave) DO UPDATE SET valor = EXCLUDED.valor""",
                    (json.dumps(datetime.utcnow().isoformat(timespec='seconds')),))
        import agenda_recordatorios as R
        R.desde_tablero(cur, limpios)
        conn.commit()
        return len(limpios)
    finally:
        conn.close()


def cambios_pendientes():
    conn = _db()
    try:
        cur = conn.cursor()
        return [{'id': cid, 'item_id': iid, 'accion': acc, 'datos': datos,
                 'creado': c.isoformat(timespec='seconds') if c else None}
                for cid, iid, acc, datos, c in _cambios_pendientes(cur)]
    finally:
        conn.close()


def marcar_aplicados(ids):
    ids = [int(i) for i in (ids or [])][:500]
    if not ids:
        return 0
    conn = _db()
    try:
        cur = conn.cursor()
        cur.execute("UPDATE agenda_cambios SET aplicado_at = NOW() "
                    "WHERE id = ANY(%s) AND aplicado_at IS NULL", (ids,))
        n = cur.rowcount
        conn.commit()
        return n
    finally:
        conn.close()
