"""
Asignar OT desde el WhatsApp de Alberto: «asignar 194 Toño».

La base de datos de las OT sigue siendo la app «Órdenes de Trabajo SPAR» de Claude.
Aquí el bot guarda:
  - ot_fichas:       copia de las OT abiertas y de los operarios con su móvil, que la
                     app (o la tarea horaria) le manda con la herramienta MCP ot_sincronizar;
  - ot_asignaciones: las asignaciones que Alberto hace por WhatsApp, hasta que la app
                     las aplica (ot_asignaciones_pendientes / ot_marcar_asignacion).

Al asignar, el bot avisa en el momento al operario y al responsable del cliente
(Fernando, o José Gabriel si es de Áridos El Riachuelo) con las funciones de
ot_respuestas, que ya le mandan a Alberto la copia de cada aviso.
"""
import json
import re
import threading

import ot_respuestas as R

RESPONSABLES = {
    'Áridos El Riachuelo': ('José Gabriel', '+34696987654'),
}
RESPONSABLE_TBSA = ('Fernando', '+34676157877')
_SIN_TILDES = str.maketrans('áéíóúüñÁÉÍÓÚÜÑ', 'aeiouunAEIOUUN')
_PATRON = re.compile(r'^\s*(?:asignar|asigna|asignale|asignarle|asignale\s+la)\s+(?:la\s+)?(?:ot\s*)?(\d{1,5})\b'
                     r'(?:\s+(?:a|al|para)\b)?\s*(.*)$', re.I | re.S)


def _norm(s):
    return re.sub(r'\s+', ' ', str(s or '').translate(_SIN_TILDES).lower()).strip()


def asegurar_tabla(cur):
    cur.execute("""
        CREATE TABLE IF NOT EXISTS ot_fichas (
            ot INTEGER PRIMARY KEY,
            datos JSONB NOT NULL,
            actualizado TIMESTAMPTZ DEFAULT NOW()
        )""")
    cur.execute("""
        CREATE TABLE IF NOT EXISTS ot_asignaciones (
            id SERIAL PRIMARY KEY,
            ot INTEGER NOT NULL,
            operario TEXT NOT NULL,
            telefono VARCHAR(20),
            anterior TEXT,
            creada TIMESTAMPTZ DEFAULT NOW(),
            aviso_operario TEXT,
            aviso_responsable TEXT,
            aplicada_at TIMESTAMPTZ,
            resultado TEXT
        )""")
    cur.execute("""CREATE TABLE IF NOT EXISTS agenda_meta (clave TEXT PRIMARY KEY, valor JSONB)""")


# ---------------------------------------------------------------- copia de la app (MCP)

CAMPOS = ('ot', 'centro', 'descripcion', 'prioridad', 'aviso', 'empresa', 'notas', 'operario', 'estado')


def sincronizar(ots, operarios):
    """ots: lista de OT de la app; operarios: {nombre: móvil}. Sustituye la copia del bot."""
    limpias = {}
    for o in ots or []:
        try:
            n = int(o.get('ot'))
        except (TypeError, ValueError, AttributeError):
            continue
        limpias[n] = {k: (o.get(k) if k != 'ot' else n) for k in CAMPOS if o.get(k) is not None}
    ops = {}
    for nombre, tel in (operarios or {}).items():
        t = R.limpiar_numero(tel)
        if str(nombre).strip() and t:
            ops[str(nombre).strip()[:80]] = t
    conn = R._db()
    try:
        cur = conn.cursor()
        asegurar_tabla(cur)
        cur.execute("DELETE FROM ot_fichas")
        for n, d in limpias.items():
            cur.execute("INSERT INTO ot_fichas (ot, datos) VALUES (%s, %s)", (n, json.dumps(d, ensure_ascii=False)))
        if operarios is not None:
            cur.execute("""INSERT INTO agenda_meta (clave, valor) VALUES ('ot_operarios', %s)
                           ON CONFLICT (clave) DO UPDATE SET valor = EXCLUDED.valor""",
                        (json.dumps(ops, ensure_ascii=False),))
        conn.commit()
    finally:
        conn.close()
    return {'ots': len(limpias), 'operarios': len(ops)}


def pendientes():
    conn = R._db()
    try:
        cur = conn.cursor()
        asegurar_tabla(cur)
        conn.commit()
        cur.execute("""SELECT id, ot, operario, telefono, anterior, creada, aviso_operario, aviso_responsable
                       FROM ot_asignaciones WHERE aplicada_at IS NULL ORDER BY id""")
        filas = cur.fetchall()
    finally:
        conn.close()
    return [{'id': r[0], 'ot': r[1], 'operario': r[2], 'telefono': ('+' + r[3]) if r[3] else '',
             'anterior': r[4] or '', 'creada': r[5].isoformat() if r[5] else None,
             'aviso_operario': r[6] or '', 'aviso_responsable': r[7] or '',
             'operario_avisado': (r[6] or '') == 'ok', 'responsable_avisado': (r[7] or '') == 'ok'} for r in filas]


def marcar(ids, resultado='aplicada'):
    ids = [int(i) for i in ids or []]
    if not ids:
        return 0
    conn = R._db()
    try:
        cur = conn.cursor()
        cur.execute("UPDATE ot_asignaciones SET aplicada_at = NOW(), resultado = %s "
                    "WHERE id = ANY(%s) AND aplicada_at IS NULL", (str(resultado or 'aplicada')[:200], ids))
        n = cur.rowcount
        conn.commit()
        return n
    finally:
        conn.close()


# ---------------------------------------------------------------- WhatsApp de Alberto

def _operarios(cur):
    cur.execute("SELECT valor FROM agenda_meta WHERE clave = 'ot_operarios'")
    r = cur.fetchone()
    ops = dict(r[0]) if r and r[0] else {}
    if not ops:          # sin copia de la app: los que ya recibieron avisos de OT
        cur.execute("SELECT DISTINCT ON (operario) operario, telefono FROM ot_avisos_operario "
                    "WHERE operario IS NOT NULL ORDER BY operario, id DESC")
        ops = {n: t for n, t in cur.fetchall()}
    return ops


def _buscar(ops, texto):
    """Operarios cuyo nombre encaja con lo escrito («toño», «toño guardia», «goyo h»)."""
    q = _norm(texto).split()
    if not q:
        return []
    exactos = [n for n in ops if _norm(n) == ' '.join(q)]
    if exactos:
        return exactos
    out = []
    for n in ops:
        palabras = _norm(n).split()
        if all(any(p.startswith(x) for p in palabras) for x in q):
            out.append(n)
    return out


def _ficha(cur, ot):
    cur.execute("SELECT datos FROM ot_fichas WHERE ot = %s", (ot,))
    r = cur.fetchone()
    return dict(r[0]) if r else None


def _orden_operarios(ops):
    return sorted((n for n in ops if _norm(n) != 'prueba'), key=_norm)


def _lista_operarios(ops):
    nombres = _orden_operarios(ops)
    if not nombres:
        return '(ninguno: abre la app de OT una vez)'
    return '\n' + '\n'.join(f'*{i}*. {n}' for i, n in enumerate(nombres, 1))


def orden(numero, original, t):
    """Órdenes de OT de Alberto. Devuelve el texto de respuesta o None si no es una de ellas."""
    if t in ('ots', 'ot', 'ot pendientes', 'ots pendientes', 'ot sin asignar', 'ots sin asignar'):
        return _sin_asignar()
    m = _PATRON.match(str(original or ''))
    if not m:
        return None
    ot = int(m.group(1))
    quien = m.group(2).strip(' .,:;')
    conn = R._db()
    try:
        cur = conn.cursor()
        asegurar_tabla(cur)
        ops = _operarios(cur)
        if not quien:
            conn.commit()
            f0 = _ficha(cur, ot)
            que = f"\n{f0.get('centro', '')}: {str(f0.get('descripcion', ''))[:120]}" if f0 else ''
            return (f"¿A quién asigno la *OT {ot}*?{que}\n\nOperarios:{_lista_operarios(ops)}\n\n"
                    f"Responde *asignar {ot} 1* (el número) o *asignar {ot} Toño* (el nombre).")
        nombres = _orden_operarios(ops)
        if re.fullmatch(r'\d{1,2}', quien):
            i = int(quien)
            if not 1 <= i <= len(nombres):
                conn.commit()
                return f"No hay operario {i}.\n\nOperarios:{_lista_operarios(ops)}"
            encaja = [nombres[i - 1]]
        else:
            encaja = _buscar(ops, quien)
        if not encaja:
            conn.commit()
            return (f"No encuentro al operario «{quien}».\n\nOperarios:{_lista_operarios(ops)}\n\n"
                    f"Responde *asignar {ot} <número>* o *asignar {ot} <nombre>*.")
        if len(encaja) > 1:
            conn.commit()
            return f"«{quien}» puede ser {', '.join(encaja)}. Escribe el nombre completo: *asignar {ot} {encaja[0]}*."
        nombre = encaja[0]
        tel = R.limpiar_numero(ops[nombre])
        f = _ficha(cur, ot)
        if f and f.get('estado') == 'terminada':
            conn.commit()
            return f"La *OT {ot}* ya está terminada en la app: no la asigno."
        anterior = (f or {}).get('operario') or ''
        cur.execute("SELECT operario FROM ot_asignaciones WHERE ot = %s AND aplicada_at IS NULL ORDER BY id DESC LIMIT 1",
                    (ot,))
        ult = cur.fetchone()
        if _norm(ult[0] if ult else anterior) == _norm(nombre):
            conn.commit()
            return (f"La *OT {ot}* ya está asignada a {nombre}. Si quieres que le vuelva a llegar el aviso, "
                    "usa el botón de WhatsApp en la app.")
        cur.execute("""INSERT INTO ot_asignaciones (ot, operario, telefono, anterior, aviso_operario, aviso_responsable)
                       VALUES (%s, %s, %s, %s, %s, %s) RETURNING id""",
                    (ot, nombre, tel, anterior, 'enviando' if f and tel else 'pendiente',
                     'enviando' if f else 'pendiente'))
        aid = cur.fetchone()[0]
        if f:   # que la copia del bot ya lo refleje
            f['operario'] = nombre
            if f.get('estado') in (None, '', 'pendiente'):
                f['estado'] = 'asignada'
            cur.execute("UPDATE ot_fichas SET datos = %s, actualizado = NOW() WHERE ot = %s",
                        (json.dumps(f, ensure_ascii=False), ot))
        conn.commit()
    finally:
        conn.close()

    if not f:
        return (f"📝 Anotado: *OT {ot}* → {nombre}.\n"
                "No tengo todavía los datos de esa OT, así que en la próxima revisión de la app "
                "(como mucho 1 h) se le asigna y se les avisa a él y al responsable.")
    threading.Thread(target=_avisar, args=(aid, ot, nombre, tel, f), daemon=True).start()
    resp = RESPONSABLES.get(f.get('empresa') or '', RESPONSABLE_TBSA)[0]
    cambio = f" (antes: {anterior})" if anterior and _norm(anterior) != _norm(nombre) else ''
    sin_tel = '' if tel else f"\n⚠️ No tengo el móvil de {nombre}: ponlo en Operarios de la app."
    return (f"✅ *OT {ot}* asignada a *{nombre}*{cambio}.\n{f.get('centro', '')}: {f.get('descripcion', '')[:160]}\n\n"
            f"Les aviso ahora a {nombre.split(' ')[0] if tel else 'nadie (sin móvil)'} y a {resp}; te llega la copia de cada aviso. "
            "En la app se pone en la próxima revisión (como mucho 1 h) y entonces sale el correo a TBSA."
            f"{sin_tel}")


def _avisar(aid, ot, nombre, tel, f):
    """En segundo plano: aviso al operario y al responsable; guarda cómo fue cada uno."""
    def resultado(res):
        if res.get('ventana_cerrada'):
            return 'error: ventana cerrada'
        if res.get('status') in ('failed', 'undelivered'):
            return 'error: ' + res['status']
        return 'ok'
    r_op = r_resp = 'pendiente'
    if tel:
        try:
            r_op = resultado(R.avisar_operario(ot, tel, nombre, f.get('centro', ''), f.get('descripcion', ''),
                                               f.get('prioridad', ''), f.get('aviso', ''), ''))
        except Exception as e:
            r_op = f'error: {e}'[:200]
    nresp, tresp = RESPONSABLES.get(f.get('empresa') or '', RESPONSABLE_TBSA)
    try:
        r_resp = resultado(R.avisar_responsable(ot, 'asignada', tresp, nresp, f.get('centro', ''),
                                                f.get('descripcion', ''), nombre, f.get('aviso', '')))
    except Exception as e:
        r_resp = f'error: {e}'[:200]
    conn = R._db()
    try:
        cur = conn.cursor()
        cur.execute("UPDATE ot_asignaciones SET aviso_operario = %s, aviso_responsable = %s WHERE id = %s",
                    (r_op, r_resp, aid))
        conn.commit()
    finally:
        conn.close()
    print(f'Asignación OT {ot} -> {nombre}: operario {r_op}, responsable {r_resp}', flush=True)


def _sin_asignar():
    conn = R._db()
    try:
        cur = conn.cursor()
        asegurar_tabla(cur)
        conn.commit()
        cur.execute("SELECT datos FROM ot_fichas ORDER BY ot")
        fichas = [dict(r[0]) for r in cur.fetchall()]
        ops = _operarios(cur)
    finally:
        conn.close()
    libres = [f for f in fichas if f.get('estado') != 'terminada' and not f.get('operario')]
    if not fichas:
        return "Aún no tengo las OT de la app. Se copian en cada revisión horaria o al abrir la app."
    if not libres:
        return "🔧 No hay OT abiertas sin asignar."
    lineas = [f"🔧 *OT sin asignar* ({len(libres)})"]
    for f in libres[:25]:
        alta = ' · ⚠️ alta' if f.get('prioridad') == 'Alta' else ''
        lineas.append(f"• *{f['ot']}* {f.get('centro', '')}: {str(f.get('descripcion', ''))[:70]}{alta}")
    lineas.append(f"\nOperarios:{_lista_operarios(ops)}")
    lineas.append(f"\nPara asignar: *asignar <OT> <número o nombre>*, p. ej. *asignar {libres[0]['ot']} 1*.")
    return '\n'.join(lineas)
