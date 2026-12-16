"""
Avisos de OT al operario y respuestas de cierre, para la app de OT de Claude.

La base de datos de las OT sigue siendo la app «Órdenes de Trabajo SPAR» de
Claude. El bot solo:
  1. envía al operario el aviso de la OT asignada (por el número del bot), y
  2. recoge su respuesta «OT 178 terminada <lo que ha hecho>» y la guarda
     hasta que la app la recoge y cierra la OT.

La app llama a estas funciones a través del endpoint MCP (/mcp):
  avisar_operario, respuestas_operarios, marcar_respuesta_procesada.
"""
import json
import os
import re

import psycopg2

PLANTILLA = 'ot_operario'
_SIN_TILDES = str.maketrans('áéíóúüñÁÉÍÓÚÜÑ', 'aeiouunAEIOUUN')   # misma longitud
_PATRON_CIERRE = re.compile(
    r'^\s*(?:la\s+)?(?:ot|orden(?:\s+de\s+trabajo)?)\s*(?:n[o.º°]*\s*)?(\d{1,5})\b'
    r'[\s:,.\-]*(?:ya\s+)?(?:esta\s+)?'
    r'(terminad[ao]|resuelt[ao]|hech[ao]|acabad[ao]|finalizad[ao]|cerrad[ao]|list[ao])\b'
    r'[\s:,.\-]*(.*)$', re.I | re.S)


def _db():
    return psycopg2.connect(os.environ.get('DATABASE_URL', ''))


def limpiar_numero(n):
    """'whatsapp:+34 616 233 640' / '616233640' -> '34616233640' (None si no vale)."""
    d = re.sub(r'\D', '', str(n or ''))
    if d.startswith('00'):
        d = d[2:]
    if len(d) == 9:
        d = '34' + d
    return d if 10 <= len(d) <= 15 else None


def asegurar_tablas():
    conn = _db()
    try:
        cur = conn.cursor()
        cur.execute("""
            CREATE TABLE IF NOT EXISTS ot_avisos_operario (
                id SERIAL PRIMARY KEY,
                ot INTEGER NOT NULL,
                telefono VARCHAR(20) NOT NULL,
                operario VARCHAR(100),
                centro TEXT,
                trabajo TEXT,
                sid VARCHAR(64),
                con_plantilla BOOLEAN DEFAULT FALSE,
                enviado_at TIMESTAMP DEFAULT NOW()
            )""")
        cur.execute("""
            CREATE TABLE IF NOT EXISTS ot_respuestas (
                id SERIAL PRIMARY KEY,
                ot INTEGER NOT NULL,
                telefono VARCHAR(20) NOT NULL,
                operario VARCHAR(100),
                texto TEXT,
                notas TEXT,
                foto_url TEXT,
                recibida_at TIMESTAMP DEFAULT NOW(),
                procesada_at TIMESTAMP,
                resultado TEXT
            )""")
        cur.execute("ALTER TABLE ot_respuestas ADD COLUMN IF NOT EXISTS responsable_avisado TEXT")
        cur.execute("""
            CREATE TABLE IF NOT EXISTS ot_responsables (
                id SERIAL PRIMARY KEY,
                ot INTEGER NOT NULL,
                telefono VARCHAR(20) NOT NULL,
                nombre VARCHAR(100),
                centro TEXT,
                trabajo TEXT,
                operario VARCHAR(100),
                aviso VARCHAR(50),
                tipo VARCHAR(20),
                sid VARCHAR(64),
                estado TEXT,
                enviado_at TIMESTAMP DEFAULT NOW()
            )""")
        conn.commit()
    finally:
        conn.close()


# ── 1. Aviso al operario ─────────────────────────────────────────────────────

def _plantilla_aprobada(nombre=PLANTILLA):
    """(sid, estado) de una plantilla de plantillas.PLANTILLAS; la crea y pide aprobación si falta."""
    from plantillas import _contenidos, _api, _cuerpo_contenido, _pedir_aprobacion, _estado_whatsapp, PLANTILLAS
    item = _contenidos().get(nombre)
    if not item:
        nuevo = _api('POST', '/Content', _cuerpo_contenido(nombre, PLANTILLAS[nombre]))
        _pedir_aprobacion(nuevo['sid'], nombre)
        print(f'Plantilla WA {nombre}: creada y enviada a aprobar', flush=True)
        return nuevo['sid'], 'pending'
    estado = _estado_whatsapp(item)['estado']
    if estado in ('sin pedir', 'unsubmitted'):
        _pedir_aprobacion(item['sid'], nombre)
        estado = 'pending'
    return item['sid'], estado


def _client():
    from twilio.rest import Client
    return Client(os.environ.get('TWILIO_ACCOUNT_SID', ''), os.environ.get('TWILIO_AUTH_TOKEN', ''))


def _enviar(tel, plantilla, variables, texto_libre, comprobar=True):
    """Envía con la plantilla si está aprobada; si no, texto libre (solo llega con la ventana de 24 h abierta).
    Devuelve dict con sid, status, plantilla, con_plantilla y, si WhatsApp lo rechaza, ventana_cerrada."""
    origen = os.environ.get('TWILIO_WA_NUMBER', 'whatsapp:+19784402048')
    try:
        sid_pl, estado_pl = _plantilla_aprobada(plantilla)
    except Exception as e:
        sid_pl, estado_pl = None, f'error: {e}'
    con_plantilla = estado_pl == 'approved'
    client = _client()
    if con_plantilla:
        msg = client.messages.create(from_=origen, to=f'whatsapp:+{tel}', content_sid=sid_pl,
                                     content_variables=json.dumps({k: str(v)[:500] for k, v in variables.items()},
                                                                  ensure_ascii=False))
    else:
        msg = client.messages.create(from_=origen, to=f'whatsapp:+{tel}', body=texto_libre[:1600])
    res = {'sid': msg.sid, 'status': str(msg.status), 'plantilla': estado_pl, 'con_plantilla': con_plantilla}
    if comprobar:
        try:
            import time
            time.sleep(4)
            e = estado_envio(msg.sid)
            res['status'] = e['status']
            if e.get('error_code'):
                res['error_code'] = e['error_code']
            if e.get('ventana_cerrada'):
                res['ventana_cerrada'] = True
        except Exception as e:
            print(f'No se pudo comprobar el envío {msg.sid}: {e}', flush=True)
    return res


def texto_aviso(nombre, ot, centro, trabajo, prioridad='', aviso='', notas=''):
    primero = (nombre or '').split(' ')[0] or 'compañero'
    t = f'Hola {primero}, tienes asignada la *OT {ot}*.\n\nCentro: {centro}\nTrabajo: {trabajo}'
    if prioridad and prioridad.lower() not in ('sin especificar', ''):
        t += f'\nPrioridad: {prioridad}'
    if aviso:
        t += f'\nAviso: {aviso}'
    if notas:
        t += f'\nNotas: {notas}'
    t += (f'\n\nCuando la termines, responde a este mensaje con:\n*OT {ot} terminada* y lo que has hecho.\n'
          f'Ejemplo: OT {ot} terminada, cambiado el diferencial del cuadro.')
    return t


def avisar_operario(ot, telefono, operario, centro, trabajo, prioridad='', aviso='', notas=''):
    """Envía el aviso por el número del bot. Devuelve dict con sid/estado o error."""
    from twilio.rest import Client
    tel = limpiar_numero(telefono)
    if not tel:
        raise ValueError('teléfono no válido')
    ot = int(ot)
    client = Client(os.environ.get('TWILIO_ACCOUNT_SID', ''), os.environ.get('TWILIO_AUTH_TOKEN', ''))
    origen = os.environ.get('TWILIO_WA_NUMBER', 'whatsapp:+19784402048')
    primero = (operario or '').split(' ')[0] or 'compañero'
    res = {'ot': ot, 'telefono': '+' + tel, 'operario': operario}
    try:
        sid_pl, estado_pl = _plantilla_aprobada()
    except Exception as e:
        sid_pl, estado_pl = None, f'error: {e}'
    res['plantilla'] = estado_pl
    con_plantilla = estado_pl == 'approved'
    if con_plantilla:
        variables = {'1': primero, '2': str(ot), '3': str(centro)[:200], '4': str(trabajo)[:500], '5': str(ot)}
        msg = client.messages.create(from_=origen, to=f'whatsapp:+{tel}', content_sid=sid_pl,
                                     content_variables=json.dumps(variables, ensure_ascii=False))
    else:
        # Sin plantilla aprobada solo llega si el operario escribió al bot en las últimas 24 h.
        msg = client.messages.create(from_=origen, to=f'whatsapp:+{tel}',
                                     body=texto_aviso(operario, ot, centro, trabajo, prioridad, aviso, notas)[:1600])
    res.update({'sid': msg.sid, 'status': str(msg.status), 'con_plantilla': con_plantilla})
    conn = _db()
    try:
        cur = conn.cursor()
        cur.execute("""INSERT INTO ot_avisos_operario (ot, telefono, operario, centro, trabajo, sid, con_plantilla)
                       VALUES (%s,%s,%s,%s,%s,%s,%s)""",
                    (ot, tel, operario, centro, trabajo, msg.sid, con_plantilla))
        conn.commit()
    finally:
        conn.close()
    print(f'Aviso OT {ot} -> +{tel}: {msg.status} plantilla={estado_pl}', flush=True)
    # WhatsApp rechaza el texto libre unos segundos después si la ventana de 24 h está cerrada.
    try:
        import time
        time.sleep(4)
        e = estado_envio(msg.sid)
        res['status'] = e['status']
        if e.get('error_code'):
            res['error_code'] = e['error_code']
        if e.get('ventana_cerrada'):
            res['ventana_cerrada'] = True
    except Exception as e:
        print(f'No se pudo comprobar el envío {msg.sid}: {e}', flush=True)
    copia_supervisor(operario, tel, ot, texto_aviso(operario, ot, centro, trabajo, prioridad, aviso, notas), res)
    return res


def copia_supervisor(nombre, tel, ot, texto, res):
    """Manda a Alberto (SUPERVISOR_WA) por el bot una copia de cada aviso enviado y si llegó."""
    sup = limpiar_numero(os.environ.get('SUPERVISOR_WA', 'whatsapp:+34690875940'))
    if not sup or sup == tel:
        return
    st = str(res.get('status') or '')
    if res.get('ventana_cerrada'):
        estado = '⚠️ No le ha llegado: WhatsApp exige la plantilla aprobada. La app se lo envía desde tu móvil.'
    elif st in ('failed', 'undelivered'):
        estado = f'⚠️ No le ha llegado ({st}).'
    elif st in ('delivered', 'read'):
        estado = '✅ Entregado.'
    else:
        estado = f'Estado: {st or "enviado"}.'
    cuerpo = f'📤 *Copia* · OT {ot} → {nombre} (+{tel})\n{estado}\n\n{texto}'
    try:
        _client().messages.create(from_=os.environ.get('TWILIO_WA_NUMBER', 'whatsapp:+19784402048'),
                                  to=f'whatsapp:+{sup}', body=cuerpo[:1600])
    except Exception as e:
        print(f'No se pudo mandar la copia de la OT {ot} a Alberto: {e}', flush=True)


def estado_envio(sid):
    from twilio.rest import Client
    client = Client(os.environ.get('TWILIO_ACCOUNT_SID', ''), os.environ.get('TWILIO_AUTH_TOKEN', ''))
    m = client.messages(sid).fetch()
    r = {'sid': sid, 'status': str(m.status), 'error_code': m.error_code}
    if str(m.error_code) == '63016':
        r['ventana_cerrada'] = True
    return r


# ── 1b. Aviso al responsable del cliente (Fernando / José Gabriel) ────────────

def texto_responsable(tipo, nombre, ot, centro, trabajo, operario='', aviso='', realizado=''):
    primero = (nombre or '').split(' ')[0] or ''
    ref = f'\nAviso GIM: {aviso}' if aviso else ''
    if tipo == 'cerrada':
        return (f'Buenas, {primero}. La OT {ot} de {centro} queda resuelta'
                f'{" (" + operario + ")" if operario else ""}.\n'
                f'Trabajo realizado: {realizado or "sin detalle"}{ref}\n'
                'Os informamos también por correo. Saludos, Instapalma.')
    return (f'Buenas, {primero}. OT {ot} de {centro} asignada a {operario or "Instapalma"}.\n'
            f'Trabajo: {trabajo}{ref}\nOs informamos también por correo. Saludos, Instapalma.')


def avisar_responsable(ot, tipo, telefono, nombre, centro, trabajo, operario='', aviso='', realizado='', fecha='',
                       comprobar=True):
    """tipo 'asignada' u 'cerrada'. Plantillas ot_asignada / ot_cerrada. Guarda el responsable de la OT
    para avisarle solo cuando el operario la dé por terminada."""
    tel = limpiar_numero(telefono)
    if not tel:
        raise ValueError('teléfono no válido')
    if tipo not in ('asignada', 'cerrada'):
        raise ValueError('tipo debe ser asignada o cerrada')
    ot = int(ot)
    if tipo == 'asignada':
        variables = {'1': ot, '2': centro, '3': trabajo, '4': operario or 'Instapalma'}
    else:
        if not fecha:
            from datetime import datetime
            from zoneinfo import ZoneInfo
            fecha = datetime.now(ZoneInfo('Atlantic/Canary')).strftime('%d/%m/%Y')
        variables = {'1': ot, '2': centro, '3': fecha, '4': realizado or 'sin detalle'}
    res = _enviar(tel, 'ot_' + tipo, variables,
                  texto_responsable(tipo, nombre, ot, centro, trabajo, operario, aviso, realizado), comprobar)
    res.update({'ot': ot, 'tipo': tipo, 'telefono': '+' + tel, 'nombre': nombre})
    conn = _db()
    try:
        cur = conn.cursor()
        cur.execute("""INSERT INTO ot_responsables (ot, telefono, nombre, centro, trabajo, operario, aviso, tipo, sid, estado)
                       VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s,%s)""",
                    (ot, tel, nombre, centro, trabajo, operario, aviso, tipo, res['sid'],
                     'ventana_cerrada' if res.get('ventana_cerrada') else res['status']))
        conn.commit()
    finally:
        conn.close()
    print(f'Aviso responsable OT {ot} ({tipo}) -> +{tel}: {res["status"]} plantilla={res["plantilla"]}', flush=True)
    copia_supervisor(nombre, tel, ot, texto_responsable(tipo, nombre, ot, centro, trabajo, operario, aviso, realizado), res)
    return res


def _avisar_cierre_al_responsable(rid, ot, operario, notas):
    """En segundo plano: avisa al responsable guardado de la OT y anota el resultado en la respuesta."""
    resultado = 'sin responsable'
    try:
        conn = _db()
        try:
            cur = conn.cursor()
            cur.execute("SELECT telefono, nombre, centro, trabajo, aviso FROM ot_responsables "
                        "WHERE ot=%s ORDER BY id DESC LIMIT 1", (ot,))
            r = cur.fetchone()
        finally:
            conn.close()
        if r:
            res = avisar_responsable(ot, 'cerrada', r[0], r[1], r[2], r[3], operario, r[4] or '', notas)
            if res.get('ventana_cerrada') or res.get('status') in ('failed', 'undelivered'):
                resultado = 'error: ' + ('ventana cerrada' if res.get('ventana_cerrada') else res.get('status'))
            else:
                resultado = 'ok'
    except Exception as e:
        resultado = f'error: {e}'[:200]
    conn = _db()
    try:
        cur = conn.cursor()
        cur.execute("UPDATE ot_respuestas SET responsable_avisado=%s WHERE id=%s", (resultado, rid))
        conn.commit()
    finally:
        conn.close()
    print(f'Cierre OT {ot}: aviso al responsable -> {resultado}', flush=True)


# ── 2. Respuesta del operario por WhatsApp ───────────────────────────────────

def interpretar_cierre(texto):
    """'OT 178 terminada, cambiado X' -> (178, 'cambiado X'); None si no es un cierre."""
    t = str(texto or '')
    m = _PATRON_CIERRE.match(t.translate(_SIN_TILDES))
    if not m:
        return None
    return int(m.group(1)), t[m.start(3):m.end(3)].strip()


def registrar_respuesta(numero, texto, media_url='', operarios=None, supervisor_wa=None, enviar_whatsapp=None):
    """Si el mensaje es un cierre de OT de un operario conocido, lo guarda y devuelve
    la contestación para el operario. Devuelve None si el mensaje no es para esto."""
    c = interpretar_cierre(texto)
    if not c:
        return None
    ot, notas = c
    tel = limpiar_numero(numero)
    operarios = operarios or {}
    conn = _db()
    try:
        cur = conn.cursor()
        cur.execute("SELECT operario FROM ot_avisos_operario WHERE ot=%s AND telefono=%s ORDER BY id DESC LIMIT 1", (ot, tel))
        fila = cur.fetchone()
        nombre = operarios.get(tel) or (fila[0] if fila else None)
        if not nombre:
            return None          # número desconocido: que siga el flujo normal del bot
        cur.execute("""INSERT INTO ot_respuestas (ot, telefono, operario, texto, notas, foto_url, responsable_avisado)
                       VALUES (%s,%s,%s,%s,%s,%s,'enviando') RETURNING id""",
                    (ot, tel, nombre, str(texto)[:2000], notas[:2000], media_url or None))
        rid = cur.fetchone()[0]
        conn.commit()
    finally:
        conn.close()
    print(f'Respuesta OT {ot} de +{tel} ({nombre}): {notas!r} id={rid}', flush=True)
    import threading
    threading.Thread(target=_avisar_cierre_al_responsable, args=(rid, ot, nombre, notas), daemon=True).start()
    if enviar_whatsapp and supervisor_wa and limpiar_numero(supervisor_wa) != tel:
        try:
            enviar_whatsapp(supervisor_wa, f'✅ *OT {ot} terminada* por {nombre}\n'
                                           f'{notas or "(sin detalle del trabajo)"}\n\n'
                                           'Se cerrará en la app de OT al abrirla.')
        except Exception as e:
            print(f'Error avisando al supervisor de la OT {ot}: {e}', flush=True)
    primero = nombre.split(' ')[0]
    extra = '' if notas else f'\n\nSi quieres, cuéntame qué has hecho: *OT {ot} terminada, <trabajo realizado>*.'
    return f'✅ Gracias, {primero}. Queda anotado que la *OT {ot}* está terminada.{extra}'


# ── 3. Entrega a la app ──────────────────────────────────────────────────────

def listar_respuestas(pendientes=True, limite=100):
    conn = _db()
    try:
        conn.set_session(readonly=True, autocommit=False)
        cur = conn.cursor()
        # Mientras el bot está avisando al responsable (un minuto como mucho) no se entrega a la app,
        # para que la app no le mande el mismo aviso por otro lado.
        cur.execute("SELECT id, ot, telefono, operario, texto, notas, foto_url, recibida_at, procesada_at, resultado, "
                    "responsable_avisado FROM ot_respuestas " +
                    ("WHERE procesada_at IS NULL AND NOT (COALESCE(responsable_avisado,'')='enviando' "
                     "AND recibida_at > NOW() - INTERVAL '60 seconds') " if pendientes else "") +
                    "ORDER BY id LIMIT %s", (int(limite),))
        filas = cur.fetchall()
        conn.rollback()
    finally:
        conn.close()
    return [{'id': r[0], 'ot': r[1], 'telefono': '+' + r[2], 'operario': r[3], 'texto': r[4], 'notas': r[5],
             'foto_url': r[6], 'recibida_at': str(r[7]) if r[7] else None,
             'procesada_at': str(r[8]) if r[8] else None, 'resultado': r[9],
             'responsable_avisado': r[10] == 'ok', 'aviso_responsable': r[10]} for r in filas]


def marcar_procesada(rid, resultado='cerrada'):
    """Marca una respuesta como procesada una sola vez. True si la marcó esta llamada."""
    conn = _db()
    try:
        cur = conn.cursor()
        cur.execute("UPDATE ot_respuestas SET procesada_at=NOW(), resultado=%s WHERE id=%s AND procesada_at IS NULL RETURNING id",
                    (str(resultado or 'cerrada')[:200], int(rid)))
        ok = cur.fetchone() is not None
        conn.commit()
        return ok
    finally:
        conn.close()
