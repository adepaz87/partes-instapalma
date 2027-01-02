"""
Recordatorios de la agenda de Alberto: el bot le escribe a la hora indicada.

Se crean:
  - por WhatsApp, dentro o fuera de la agenda:
        recordar 3 mañana 9:00          (tarea 3 de la última lista de la agenda)
        recuérdame llamar a Raquel el lunes 8:30
  - desde el tablero «Seguimiento operativo»: campo «recordatorio» de la tarea
    (llega al bot con agenda_sincronizar)
  - con la herramienta MCP agenda_crear_recordatorio

A la hora, un hilo del bot los envía (plantilla «recordatorio_agenda» si WhatsApp
la ha aprobado; si no, texto libre, que solo llega con la ventana de 24 h abierta).
Si no llega, se entrega en cuanto Alberto escriba al bot.
Tras el aviso Alberto puede contestar «hecha» o «posponer 1h / mañana 9…».
"""
import json
import os
import re
import threading
import time
from datetime import datetime, timedelta

import agenda_bot as A

HORA_POR_DEFECTO = 9
DIAS = {'lunes': 0, 'martes': 1, 'miercoles': 2, 'jueves': 3, 'viernes': 4, 'sabado': 5, 'domingo': 6}
PLANTILLA = 'recordatorio_agenda'


def asegurar_tabla(cur):
    cur.execute("""
        CREATE TABLE IF NOT EXISTS agenda_recordatorios (
            id SERIAL PRIMARY KEY,
            item_id TEXT,
            texto TEXT NOT NULL,
            cuando TIMESTAMPTZ NOT NULL,
            estado VARCHAR(20) NOT NULL DEFAULT 'pendiente',
            origen VARCHAR(20) NOT NULL DEFAULT 'whatsapp',
            creado_at TIMESTAMPTZ DEFAULT NOW(),
            enviado_at TIMESTAMPTZ,
            sid VARCHAR(64),
            detalle TEXT
        )""")
    cur.execute("CREATE INDEX IF NOT EXISTS agenda_recordatorios_pend ON agenda_recordatorios (estado, cuando)")


# ---------------------------------------------------------------- fechas

def _tz():
    return A._TZ


def ahora():
    return A._ahora()


def _hora(h, m, ampm=None):
    h, m = int(h), int(m or 0)
    if ampm in ('pm', 'tarde', 'noche') and h < 12:
        h += 12
    if not (0 <= h <= 23 and 0 <= m <= 59):
        raise ValueError
    return h, m


_RE_HORA = r'(?:a\s+las?\s+)?(\d{1,2})(?:[:.h](\d{2}))?\s*(?:h|horas?)?\s*(am|pm|de la (?:manana|tarde|noche))?'


def interpretar_cuando(texto, base=None):
    """Fecha/hora al final del texto («llamar a Víctor hoy 15:21») o, si no, al principio
    («hoy 15:21 llamar a Víctor»). Devuelve (datetime con zona, resto del texto) o (None, texto)."""
    dt, resto = _cuando_final(texto, base)
    if dt is not None:
        return dt, resto
    palabras = str(texto or '').split()
    for k in range(min(6, len(palabras) - 1), 0, -1):       # el principio más largo que sea solo fecha/hora
        dt, sobra = _cuando_final(' '.join(palabras[:k]), base)
        if dt is not None and not str(sobra or '').strip():
            tarea = re.sub(r'^(?:de|que|a|para)\s+', '', ' '.join(palabras[k:]), flags=re.I).strip(' ,.:')
            if tarea:
                return dt, tarea
    return None, texto


def _cuando_final(texto, base=None):
    """Busca una fecha/hora al FINAL del texto. Devuelve (datetime con zona, resto del texto) o (None, texto).

    Vale: «hoy 18:30», «mañana 9», «pasado mañana 10:15», «el lunes 8:30», «24/12 10:00»,
    «24/12/2026», «a las 17», «en 2 horas», «en 30 min», «en 3 días».
    """
    base = base or ahora()
    t = A._norm(texto)
    if not t:
        return None, texto

    def resto(m):
        # recorta el texto ORIGINAL a la misma longitud (_norm conserva las posiciones salvo espacios)
        corte = len(A._norm(texto)[:m.start()])
        return _recorta(texto, corte)

    # en N minutos / horas / días
    m = re.search(r'(?:^|\s)(?:dentro de|en)\s+(\d{1,3})\s*(min|minutos?|m|h|horas?|dias?|d)\s*$', t)
    if m:
        n, u = int(m.group(1)), m.group(2)
        d = timedelta(minutes=n) if u.startswith('m') else timedelta(hours=n) if u.startswith('h') else timedelta(days=n)
        return (base + d).replace(second=0, microsecond=0), resto(m)

    hora = r'(?:\s+' + _RE_HORA + r')?'
    patrones = [
        (r'(?:^|\s)(?:el\s+)?(\d{1,2})[/\-](\d{1,2})(?:[/\-](\d{2,4}))?' + hora + r'\s*$', 'fecha'),
        (r'(?:^|\s)(pasado manana|manana|hoy|esta tarde|esta noche)' + hora + r'\s*$', 'rel'),
        (r'(?:^|\s)(?:el\s+|este\s+|el proximo\s+)?(lunes|martes|miercoles|jueves|viernes|sabado|domingo)' + hora + r'\s*$', 'dia'),
        (r'(?:^|\s)' + _RE_HORA.replace(r'(?:a\s+las?\s+)?', r'(?:a\s+las?\s+)') + r'\s*$', 'solo_hora'),
        (r'(?:^|\s)(\d{1,2}):(\d{2})\s*$', 'solo_hora2'),
    ]
    for pat, tipo in patrones:
        m = re.search(pat, t)
        if not m:
            continue
        g = m.groups()
        try:
            if tipo == 'fecha':
                dd, mm, aa = int(g[0]), int(g[1]), g[2]
                year = int(aa) + (2000 if aa and len(aa) == 2 else 0) if aa else base.year
                h, mi = _hora(g[3], g[4], _ampm(g[5])) if g[3] else (HORA_POR_DEFECTO, 0)
                dt = base.replace(year=year, month=mm, day=dd, hour=h, minute=mi, second=0, microsecond=0)
                if not aa and dt < base - timedelta(hours=12):
                    dt = dt.replace(year=year + 1)
            elif tipo == 'rel':
                palabra = g[0]
                dias = {'hoy': 0, 'esta tarde': 0, 'esta noche': 0, 'manana': 1, 'pasado manana': 2}[palabra]
                if g[1]:
                    h, mi = _hora(g[1], g[2], _ampm(g[3]) or ('pm' if palabra in ('esta tarde', 'esta noche') else None))
                else:
                    h, mi = {'esta tarde': (17, 0), 'esta noche': (21, 0)}.get(palabra, (HORA_POR_DEFECTO, 0))
                dt = (base + timedelta(days=dias)).replace(hour=h, minute=mi, second=0, microsecond=0)
            elif tipo == 'dia':
                objetivo = DIAS[g[0]]
                h, mi = _hora(g[1], g[2], _ampm(g[3])) if g[1] else (HORA_POR_DEFECTO, 0)
                dias = (objetivo - base.weekday()) % 7
                dt = (base + timedelta(days=dias)).replace(hour=h, minute=mi, second=0, microsecond=0)
                if dt <= base:
                    dt += timedelta(days=7)
            else:
                if tipo == 'solo_hora':
                    h, mi = _hora(g[0], g[1], _ampm(g[2]))
                else:
                    h, mi = _hora(g[0], g[1])
                dt = base.replace(hour=h, minute=mi, second=0, microsecond=0)
                if dt <= base:
                    dt += timedelta(days=1)
        except ValueError:
            return None, texto
        return dt, resto(m)
    return None, texto


def _ampm(s):
    if not s:
        return None
    return 'pm' if ('pm' in s or 'tarde' in s or 'noche' in s) else 'am'


def _recorta(original, n):
    """Primeros n caracteres «normalizados» del original (los espacios repetidos cuentan uno)."""
    out, cuenta, prev_esp = [], 0, False
    s = str(original).strip()
    for ch in s:
        if cuenta >= n:
            break
        es = ch.isspace()
        if es and prev_esp:
            out.append(ch)
            continue
        out.append(ch)
        cuenta += 1
        prev_esp = es
    r = ''.join(out).strip()
    return re.sub(r'(?:\s+(?:el|a las|a la|para|de))+\s*$', '', r, flags=re.I).strip(' ,.;:-')


def fmt(dt):
    if dt is None:
        return ''
    if _tz():
        dt = dt.astimezone(_tz())
    hoy = ahora().date()
    dia = ('hoy' if dt.date() == hoy else 'mañana' if dt.date() == hoy + timedelta(days=1)
           else ['lun', 'mar', 'mié', 'jue', 'vie', 'sáb', 'dom'][dt.weekday()] + ' ' + dt.strftime('%d/%m'))
    return f"{dia} a las {dt.strftime('%H:%M')}"


def iso_local(dt):
    if _tz():
        dt = dt.astimezone(_tz())
    return dt.strftime('%Y-%m-%dT%H:%M')


def de_iso_local(s):
    s = str(s or '').strip()
    if not s:
        return None
    try:
        dt = datetime.fromisoformat(s.replace('Z', '+00:00'))
    except ValueError:
        return None
    if dt.tzinfo is None and _tz():
        dt = dt.replace(tzinfo=_tz())
    return dt


# ---------------------------------------------------------------- altas y bajas

def crear(cur, texto, cuando, item_id=None, origen='whatsapp'):
    if item_id:
        cur.execute("UPDATE agenda_recordatorios SET estado = 'anulado' "
                    "WHERE item_id = %s AND estado IN ('pendiente', 'fallido')", (item_id,))
    cur.execute("INSERT INTO agenda_recordatorios (item_id, texto, cuando, origen) VALUES (%s, %s, %s, %s) RETURNING id",
                (item_id, texto[:500], cuando, origen))
    return cur.fetchone()[0]


def pendientes(cur):
    cur.execute("SELECT id, item_id, texto, cuando, estado FROM agenda_recordatorios "
                "WHERE estado IN ('pendiente', 'fallido') ORDER BY cuando")
    return cur.fetchall()


def anular_de_item(cur, item_id):
    cur.execute("UPDATE agenda_recordatorios SET estado = 'anulado' "
                "WHERE item_id = %s AND estado IN ('pendiente', 'fallido')", (item_id,))


def desde_tablero(cur, items):
    """agenda_sincronizar: el campo «recordatorio» de cada tarea del tablero."""
    cur.execute("SELECT item_id, cuando, origen FROM agenda_recordatorios "
                "WHERE item_id IS NOT NULL AND estado IN ('pendiente', 'fallido', 'enviado', 'enviando')")
    existentes = {}
    for iid, cuando, origen in cur.fetchall():
        existentes.setdefault(iid, []).append((cuando, origen))
    limite = datetime.now(_tz()) - timedelta(minutes=5) if _tz() else datetime.now() - timedelta(minutes=5)
    for iid, d in items.items():
        cuando = de_iso_local(d.get('recordatorio'))
        if d.get('estado') == 'hecho':
            anular_de_item(cur, iid)
            continue
        if cuando is None:
            if not d.get('recordatorio'):
                cur.execute("UPDATE agenda_recordatorios SET estado = 'anulado' WHERE item_id = %s "
                            "AND origen = 'tablero' AND estado IN ('pendiente', 'fallido')", (iid,))
            continue
        if any(abs((c - cuando).total_seconds()) < 60 for c, _ in existentes.get(iid, [])):
            continue
        if cuando < limite:
            continue
        crear(cur, str(d.get('texto') or 'Tarea de la agenda'), cuando, iid, 'tablero')


# ---------------------------------------------------------------- envío

def _texto_aviso(texto, item):
    lineas = [f"⏰ *Recordatorio*\n{texto}"]
    if item:
        donde = A.CAT_NOMBRE.get(item.get('cat'), '') + (f" › {item['grupo']}" if item.get('grupo') else '')
        if donde:
            lineas.append(f"_{donde}_")
        if item.get('nota'):
            lineas.append(f"📝 {A._corta(item['nota'], 300)}")
    lineas.append("\nResponde *hecha* para marcarla o *posponer 1h* (o *posponer mañana 9*).")
    return '\n'.join(lineas)


def _enviar(texto_libre, texto_corto):
    """Los recordatorios salen del número del asistente (7014), nunca del de partes.
    Primero texto libre (llega si Alberto ha escrito a ese número en las últimas 24 h); si WhatsApp
    lo rechaza, la plantilla aprobada desde el mismo número. Si tampoco, queda «fallido» y se
    reenvía en cuanto Alberto escriba."""
    import ot_respuestas as R
    origen = os.environ.get('ASISTENTE_NUMERO', 'whatsapp:+15554087014')
    destino = f'whatsapp:+{A.ALBERTO}'
    cli = R._client()

    def estado(res):
        time.sleep(4)
        try:
            e = R.estado_envio(res['sid'])
            res['status'] = e['status']
            if e.get('error_code'):
                res['error_code'] = e['error_code']
        except Exception as ex:
            print(f"No se pudo comprobar el envío {res['sid']}: {ex}", flush=True)
        return res

    m = cli.messages.create(from_=origen, to=destino, body=texto_libre[:1600])
    res = estado({'sid': m.sid, 'status': str(m.status), 'origen': origen, 'con_plantilla': False})
    if res['status'] in ('failed', 'undelivered'):
        try:
            sid_pl, est = R._plantilla_aprobada(PLANTILLA)
            if est == 'approved':
                m = cli.messages.create(from_=origen, to=destino, content_sid=sid_pl,
                                        content_variables=json.dumps({'1': str(texto_corto)[:500]}, ensure_ascii=False))
                res = estado({'sid': m.sid, 'status': str(m.status), 'origen': origen, 'con_plantilla': True})
        except Exception as ex:
            res['plantilla_error'] = str(ex)[:200]
    if res['status'] in ('failed', 'undelivered'):
        res['ventana_cerrada'] = True
    return res


def _item(cur, iid):
    if not iid:
        return None
    return next((i for i in A._vista(cur) if i['id'] == iid), None)


def enviar_vencidos(limite=10):
    """Envía los recordatorios cuya hora ya ha llegado. Devuelve cuántos ha intentado."""
    conn = A._db()
    try:
        cur = conn.cursor()
        cur.execute("UPDATE agenda_recordatorios SET estado = 'pendiente' "
                    "WHERE estado = 'enviando' AND enviado_at < NOW() - interval '5 minutes'")
        cur.execute("""
            UPDATE agenda_recordatorios SET estado = 'enviando', enviado_at = NOW()
            WHERE id IN (SELECT id FROM agenda_recordatorios
                         WHERE estado = 'pendiente' AND cuando <= NOW()
                         ORDER BY cuando LIMIT %s FOR UPDATE SKIP LOCKED)
            RETURNING id, item_id, texto""", (limite,))
        filas = cur.fetchall()
        conn.commit()
        for rid, iid, texto in filas:
            item = _item(cur, iid)
            if iid and (not item or item.get('estado') == 'hecho'):
                cur.execute("UPDATE agenda_recordatorios SET estado = 'anulado', detalle = 'tarea hecha o borrada' "
                            "WHERE id = %s", (rid,))
                conn.commit()
                continue
            _enviar_uno(cur, rid, iid, texto, item)
            conn.commit()
        return len(filas)
    finally:
        conn.close()


def _enviar_uno(cur, rid, iid, texto, item):
    try:
        res = _enviar(_texto_aviso(texto, item), A._corta(texto, 300))
        mal = res.get('ventana_cerrada') or res.get('status') in ('failed', 'undelivered')
        cur.execute("UPDATE agenda_recordatorios SET estado = %s, sid = %s, detalle = %s, enviado_at = NOW() "
                    "WHERE id = %s", ('fallido' if mal else 'enviado', res.get('sid'),
                                      json.dumps(res, default=str)[:500], rid))
        if not mal:
            _ultimo(cur, rid, iid, texto)
    except Exception as e:
        print(f'Recordatorio {rid}: no se pudo enviar: {e}', flush=True)
        cur.execute("UPDATE agenda_recordatorios SET estado = 'fallido', detalle = %s WHERE id = %s",
                    (str(e)[:500], rid))


def _ultimo(cur, rid, iid, texto):
    cur.execute("""INSERT INTO agenda_meta (clave, valor) VALUES ('ultimo_recordatorio', %s)
                   ON CONFLICT (clave) DO UPDATE SET valor = EXCLUDED.valor""",
                (json.dumps({'id': rid, 'item_id': iid, 'texto': texto,
                             'at': datetime.utcnow().isoformat(timespec='seconds')}, ensure_ascii=False),))


def entregar_fallidos():
    """Alberto acaba de escribir: la ventana de 24 h está abierta, se mandan los que no llegaron."""
    conn = A._db()
    try:
        cur = conn.cursor()
        cur.execute("""UPDATE agenda_recordatorios SET estado = 'enviando', enviado_at = NOW()
                       WHERE estado = 'fallido' AND cuando > NOW() - interval '3 days'
                       RETURNING id, item_id, texto""")
        filas = cur.fetchall()
        conn.commit()
        for rid, iid, texto in filas:
            item = _item(cur, iid)
            if iid and (not item or item.get('estado') == 'hecho'):
                cur.execute("UPDATE agenda_recordatorios SET estado = 'anulado' WHERE id = %s", (rid,))
            else:
                _enviar_uno(cur, rid, iid, texto, item)
            conn.commit()
        try:
            _urgentes_si_faltan(cur)
        except Exception as e:
            print(f'Urgentes pendientes: {e}', flush=True)
    finally:
        conn.close()


# ---------------------------------------------------------------- urgentes de cada mañana

HORA_URGENTES = 7       # el bot manda la lista de urgentes a partir de esta hora…
HORA_URGENTES_FIN = 12  # …y no más tarde (si el bot estuvo parado toda la mañana, no se manda)


def texto_urgentes(cur):
    """Lista de urgentes abiertas con los datos del bot (copia del tablero + cambios de WhatsApp)."""
    lista = A._ordenar(A._abiertos(A._vista(cur), 'urgente'))
    lineas = [f"☀️ *Buenos días* — 📂 *Urgentes* ({len(lista)} abiertas)"]
    previo = object()
    for k, it in enumerate(lista, 1):
        g = it.get('grupo') or ''
        if g != previo:
            lineas.append(f"\n*{g}*" if g else "\n_Sin persona / cliente_")
            previo = g
        estrella = '★ ' if it.get('prioridad') else ''
        lineas.append(f"{k}. {A._icono(it)} {estrella}{A._corta(it.get('texto'))}")
        if sum(len(x) + 1 for x in lineas) > A.MAX_CHARS - 150:
            if k < len(lista):
                lineas.append(f"…y {len(lista) - k} más")
            break
    if not lista:
        lineas.append("No hay urgentes abiertas. 👍")
    lineas.append("\nPara gestionarlas escribe *lista* al bot de partes (+1 978 440 2048): hecho N · borrar N · recordatorio N mañana 9.")
    return '\n'.join(lineas), len(lista)


def _meta_urgentes(cur):
    cur.execute("SELECT valor FROM agenda_meta WHERE clave = 'urgentes_diario'")
    r = cur.fetchone()
    return r[0] if r and isinstance(r[0], dict) else {}


def _guardar_meta_urgentes(cur, valor):
    cur.execute("""INSERT INTO agenda_meta (clave, valor) VALUES ('urgentes_diario', %s)
                   ON CONFLICT (clave) DO UPDATE SET valor = EXCLUDED.valor""",
                (json.dumps(valor, ensure_ascii=False),))


# El aviso con plantilla saldría por el número del bot: desactivado (por el bot solo van mensajes de funcionamiento).
AVISO_PLANTILLA_URGENTES = False


def _mandar_urgentes(cur, plantilla_si_falla):
    """Manda la lista como texto libre; si la ventana de 24 h está cerrada, un aviso corto con plantilla."""
    import ot_respuestas as R
    texto, n = texto_urgentes(cur)
    # Los informes (y esta lista) salen por el número de informes, no por el del bot (Alberto, 30/12/2026).
    origen = os.environ.get('INFORMES_WA_NUMBER', 'whatsapp:+15554087014')
    msg = R._client().messages.create(from_=origen, to=f'whatsapp:+{A.ALBERTO}', body=texto[:1600])
    res = {'sid': msg.sid, 'status': str(msg.status), 'n': n}
    try:
        time.sleep(4)
        e = R.estado_envio(msg.sid)
        res['status'] = e['status']
        if e.get('ventana_cerrada') or e['status'] in ('failed', 'undelivered'):
            res['ventana_cerrada'] = True
    except Exception as e:
        print(f'Urgentes: no se pudo comprobar {msg.sid}: {e}', flush=True)
    if res.get('ventana_cerrada') and plantilla_si_falla and AVISO_PLANTILLA_URGENTES:
        corto = (f"tienes {n} urgentes abiertas; escribe lista para verlas" if n
                 else "no tienes urgentes abiertas")
        try:
            res['aviso'] = R._enviar(A.ALBERTO, PLANTILLA, {'1': corto}, corto)
        except Exception as e:
            res['aviso'] = {'error': str(e)}
    return res


def enviar_urgentes_diario(forzar=False):
    """Una vez al día, a partir de las 7:00 (hora de Canarias), manda a Alberto sus urgentes.
    Si WhatsApp no deja (ventana de 24 h cerrada), la lista completa sale en cuanto Alberto escriba."""
    now = ahora()
    if not forzar and not (HORA_URGENTES <= now.hour < HORA_URGENTES_FIN):
        return None
    hoy = now.date().isoformat()
    conn = A._db()
    try:
        cur = conn.cursor()
        cur.execute("SELECT pg_try_advisory_xact_lock(7007)")
        if not cur.fetchone()[0]:
            return None
        if not forzar and _meta_urgentes(cur).get('dia') == hoy:
            return None
        _guardar_meta_urgentes(cur, {'dia': hoy, 'entregado': False})
        conn.commit()          # marcado antes de enviar: nunca dos veces el mismo día
        res = _mandar_urgentes(cur, plantilla_si_falla=True)
        _guardar_meta_urgentes(cur, {'dia': hoy, 'entregado': not res.get('ventana_cerrada'),
                                     'sid': res.get('sid'), 'status': res.get('status')})
        conn.commit()
        return res
    finally:
        conn.close()


def _urgentes_si_faltan(cur):
    """Alberto ha escrito: si la lista de hoy no le llegó, se la manda ahora."""
    m = _meta_urgentes(cur)
    if m.get('dia') != ahora().date().isoformat() or m.get('entregado', True):
        return
    cur.execute("SELECT pg_try_advisory_xact_lock(7008)")
    if not cur.fetchone()[0]:
        return
    _guardar_meta_urgentes(cur, dict(m, entregado=True))
    cur.connection.commit()
    res = _mandar_urgentes(cur, plantilla_si_falla=False)
    _guardar_meta_urgentes(cur, dict(m, entregado=not res.get('ventana_cerrada'), sid=res.get('sid'),
                                     status=res.get('status')))
    cur.connection.commit()


_hilo = None


def iniciar(intervalo=30):
    """Hilo que revisa cada `intervalo` segundos si hay recordatorios que enviar."""
    global _hilo
    if _hilo is not None or os.environ.get('AGENDA_SIN_HILO'):
        return
    def bucle():
        try:   # pide la aprobación de la plantilla al arrancar (una vez)
            import ot_respuestas as R
            R._plantilla_aprobada(PLANTILLA)
        except Exception as e:
            print(f'Plantilla {PLANTILLA}: {e}', flush=True)
        while True:
            try:
                enviar_vencidos()
            except Exception as e:
                print(f'Recordatorios: {e}', flush=True)
            try:
                enviar_urgentes_diario()
            except Exception as e:
                print(f'Urgentes diarios: {e}', flush=True)
            time.sleep(intervalo)
    _hilo = threading.Thread(target=bucle, daemon=True, name='recordatorios-agenda')
    _hilo.start()


# ---------------------------------------------------------------- WhatsApp

def lista_texto(cur, numero):
    filas = pendientes(cur)
    if not filas:
        A._guardar_sesion(cur, numero, lista=[])
        return ("⏰ No tienes recordatorios pendientes.\n\n"
                "Crea uno con *recuérdame llamar a Raquel mañana 9* o, en una lista de la agenda, *recordar 3 lunes 8:30*.")
    lineas = ["⏰ *Recordatorios pendientes*"]
    ids = []
    for rid, iid, texto, cuando, estado in filas[:25]:
        ids.append(f'r:{rid}')
        aviso = ' ⚠️ no te llegó' if estado == 'fallido' else ''
        lineas.append(f"{len(ids)}. {fmt(cuando)} — {A._corta(texto, 70)}{aviso}")
    lineas.append("\n_quitar N para anularlo_")
    A._guardar_sesion(cur, numero, lista=ids)
    return '\n'.join(lineas)


def orden(cur, numero, ses, original, t, en_flujo=False):
    """Órdenes de recordatorios. Devuelve texto o None si no es una de ellas."""
    if t in ('recordatorios', 'recordatorio', 'mis recordatorios'):
        return lista_texto(cur, numero)

    # quitar N (de la lista de recordatorios)
    m = re.fullmatch(r'(?:quitar|anular|cancelar)\s+(\d{1,3})', t)
    if m and ses is not None:
        lista = ses.get('lista') or []
        n = int(m.group(1))
        if 1 <= n <= len(lista) and str(lista[n - 1]).startswith('r:'):
            rid = int(str(lista[n - 1])[2:])
            cur.execute("UPDATE agenda_recordatorios SET estado = 'anulado' WHERE id = %s RETURNING texto, item_id", (rid,))
            r = cur.fetchone()
            if r and r[1]:
                A._encolar(cur, r[1], 'actualizar', {'recordatorio': '', 'actualizado': ahora().isoformat(timespec='seconds')})
            A._guardar_sesion(cur, numero)
            return f"🔕 Recordatorio anulado: {A._corta(r[0] if r else '', 100)}"

    # recordar N <cuándo>  (tarea N de la última lista)
    m = re.match(r'^\s*(?:recordar|recuerdame|recuérdame|recordatorio)\s+(\d{1,3})\b\s*(.*)$', original, re.I | re.S)
    if m and ses is not None:
        it, error = A._item_por_num(cur, ses, int(m.group(1)))
        if error:
            return error
        cuando, _ = interpretar_cuando(m.group(2))
        if cuando is None:
            return ("¿Cuándo te lo recuerdo? Ejemplos: *recordar %s mañana 9*, *recordar %s lunes 8:30*, "
                    "*recordar %s 24/12 10:00*, *recordar %s en 2 horas*." % ((m.group(1),) * 4))
        if cuando <= ahora():
            return "Esa hora ya ha pasado. Dime una hora futura."
        crear(cur, str(it.get('texto')), cuando, it['id'], 'whatsapp')
        A._encolar(cur, it['id'], 'actualizar', {'recordatorio': iso_local(cuando),
                                                 'actualizado': ahora().isoformat(timespec='seconds')})
        A._guardar_sesion(cur, numero)
        return f"⏰ Te lo recuerdo {fmt(cuando)}: {A._corta(it.get('texto'), 120)}"

    # recuérdame <texto> <cuándo>  (recordatorio suelto)
    m = re.match(r'^\s*(?:recu[eé]rdame|recu[eé]rdamelo|recordarme|recordármelo|recordarmelo|recu[eé]rda(?:me)?|recordar|av[ií]same|recordatorio:?)\s*:?\s+(?:de\s+|que\s+)?(.+)$', original, re.I | re.S)
    if m and _asistente_activo():
        return None            # lo entiende mejor el asistente (frases libres, varias cosas a la vez)
    if m:
        cuando, texto = interpretar_cuando(m.group(1))
        texto = (texto or '').strip()
        if cuando is None or not texto:
            return ("Dime qué y cuándo. Ejemplos:\n• *recuérdame llamar a Raquel mañana 9*\n"
                    "• *recuérdame pagar el IGIC el lunes 8:30*\n• *recuérdame revisar el correo en 2 horas*")
        if cuando <= ahora():
            return "Esa hora ya ha pasado. Dime una hora futura."
        crear(cur, texto[0].upper() + texto[1:], cuando, None, 'whatsapp')
        if ses is not None:
            A._guardar_sesion(cur, numero)
        return f"⏰ Te lo recuerdo {fmt(cuando)}: {A._corta(texto, 120)}"

    # respuesta al último recordatorio: «hecha» / «posponer …»
    if en_flujo:
        return None
    ult = _ultimo_reciente(cur)
    if not ult:
        return None
    if t in ('hecha', 'hecho', 'ya esta hecha', 'hecha!'):
        if ult.get('item_id'):
            it = _item(cur, ult['item_id'])
            if it and it.get('estado') != 'hecho':
                A._encolar(cur, it['id'], 'actualizar', {'estado': 'hecho',
                                                         'actualizado': ahora().isoformat(timespec='seconds')})
        _olvidar_ultimo(cur)
        return f"✅ Hecha: {A._corta(ult.get('texto'), 120)}"
    m = re.fullmatch(r'(?:posponer|pospon|aplazar|recuerdamelo luego)(?:\s+(.*))?', t)
    if m:
        arg = (m.group(1) or '1 h').strip()
        if re.fullmatch(r'\d{1,3}\s*(?:min|minutos?|m|h|horas?|dias?|d)', arg):
            arg = 'en ' + arg
        cuando, _ = interpretar_cuando(arg)
        if cuando is None:
            return "¿Para cuándo? Ejemplos: *posponer 1h*, *posponer en 30 min*, *posponer mañana 9*."
        crear(cur, ult.get('texto') or 'Recordatorio', cuando, ult.get('item_id'), 'whatsapp')
        if ult.get('item_id'):
            A._encolar(cur, ult['item_id'], 'actualizar', {'recordatorio': iso_local(cuando),
                                                           'actualizado': ahora().isoformat(timespec='seconds')})
        _olvidar_ultimo(cur)
        return f"⏰ Pospuesto: te lo recuerdo {fmt(cuando)}."
    return None


def _asistente_activo():
    try:
        import asistente as AS
        return AS.activo_aqui()
    except Exception:
        return False


def _ultimo_reciente(cur, horas=12):
    cur.execute("SELECT valor FROM agenda_meta WHERE clave = 'ultimo_recordatorio'")
    r = cur.fetchone()
    if not r or not r[0]:
        return None
    try:
        at = datetime.fromisoformat(r[0]['at'])
    except Exception:
        return None
    return r[0] if datetime.utcnow() - at < timedelta(hours=horas) else None


def _olvidar_ultimo(cur):
    cur.execute("DELETE FROM agenda_meta WHERE clave = 'ultimo_recordatorio'")
