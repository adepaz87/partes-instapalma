"""
Notas de Alberto: apuntes sueltos numerados (ideas, datos, cosas que contarle al asistente).

Cada nota lleva un número fijo (1, 2, 3…) que no cambia ni se reutiliza al borrar otras,
así «borrar nota 4» siempre es la misma nota.

Órdenes (funcionan aunque el asistente no esté activo):
  notas                      → lista las notas
  nota: texto / anota texto  → nueva nota
  ver nota 4                 → la nota completa
  borrar nota 4              → la borra
El asistente (asistente.py) también las crea, lista, cambia y borra hablando normal.
"""
import re

import agenda_bot as A


def asegurar_tabla(cur):
    cur.execute("""
        CREATE TABLE IF NOT EXISTS asistente_notas (
            num INTEGER PRIMARY KEY,
            texto TEXT NOT NULL,
            creada TIMESTAMPTZ DEFAULT NOW(),
            editada TIMESTAMPTZ,
            borrada TIMESTAMPTZ
        )""")


def crear(cur, texto):
    texto = str(texto or '').strip()[:2000]
    if not texto:
        raise ValueError('nota vacía')
    cur.execute("LOCK TABLE asistente_notas IN SHARE ROW EXCLUSIVE MODE")
    cur.execute("SELECT COALESCE(MAX(num), 0) + 1 FROM asistente_notas")
    num = cur.fetchone()[0]
    cur.execute("INSERT INTO asistente_notas (num, texto) VALUES (%s, %s)", (num, texto[0].upper() + texto[1:]))
    return num


def listar(cur, buscar=''):
    cur.execute("SELECT num, texto, creada FROM asistente_notas WHERE borrada IS NULL ORDER BY num")
    filas = cur.fetchall()
    q = A._norm(buscar)
    if q:
        filas = [f for f in filas if all(p in A._norm(f[1]) for p in q.split())]
    return filas


def obtener(cur, num):
    cur.execute("SELECT num, texto, creada FROM asistente_notas WHERE num = %s AND borrada IS NULL", (num,))
    return cur.fetchone()


def borrar(cur, num):
    cur.execute("UPDATE asistente_notas SET borrada = NOW() WHERE num = %s AND borrada IS NULL RETURNING texto", (num,))
    r = cur.fetchone()
    return r[0] if r else None


def editar(cur, num, texto=None, anadir=None):
    n = obtener(cur, num)
    if not n:
        return None
    nuevo = str(texto).strip() if texto else n[1]
    if anadir:
        nuevo = f"{nuevo}\n{A._ahora().strftime('%d/%m')}: {str(anadir).strip()}"
    cur.execute("UPDATE asistente_notas SET texto = %s, editada = NOW() WHERE num = %s", (nuevo[:4000], num))
    return nuevo


def _fecha(dt):
    try:
        return dt.astimezone(A._TZ).strftime('%d/%m') if A._TZ else dt.strftime('%d/%m')
    except Exception:
        return ''


def texto_lista(cur, buscar=''):
    filas = listar(cur, buscar)
    if not filas:
        return ("📝 No tienes notas" + (" con eso." if buscar else ".") +
                "\n\nCrea una con *nota: texto* o diciéndome «toma nota: …».")
    lineas = [f"📝 *Notas* ({len(filas)})"]
    for num, texto, creada in filas:
        lineas.append(f"*{num}.* {A._corta(texto, 110)} _({_fecha(creada)})_")
        if sum(len(x) + 1 for x in lineas) > A.MAX_CHARS - 80:
            lineas.append("…(hay más: *buscar nota palabra*)")
            break
    lineas.append("\n_ver nota N · borrar nota N · nota: texto_")
    return '\n'.join(lineas)


def orden(cur, original, t):
    """Órdenes fijas de notas. Devuelve la respuesta o None."""
    if t in ('notas', 'mis notas', 'ver notas', 'nota', 'lista notas', 'lista de notas'):
        return texto_lista(cur)
    m = re.fullmatch(r'(?:buscar|busca) notas? (.+)', t)
    if m:
        return texto_lista(cur, m.group(1))
    m = re.fullmatch(r'(?:ver|leer) nota (\d{1,4})', t)
    if m:
        n = obtener(cur, int(m.group(1)))
        return f"📝 *Nota {n[0]}* _({_fecha(n[2])})_\n{n[1][:1500]}" if n else f"No tengo la nota {m.group(1)}."
    m = re.fullmatch(r'(?:borrar|borra|quitar|quita|eliminar) (?:la )?nota (\d{1,4})', t)
    if m:
        texto = borrar(cur, int(m.group(1)))
        return f"🗑️ Nota {m.group(1)} borrada: {A._corta(texto, 100)}" if texto else f"No tengo la nota {m.group(1)}."
    m = re.match(r'^\s*(?:nota|anota|apunta nota|toma nota)\s*:\s*(.+)$', original, re.I | re.S) or \
        re.match(r'^\s*anota\s+(.+)$', original, re.I | re.S)
    if m:
        texto = re.sub(r'^(?:que|esto)\s*:?\s+', '', m.group(1).strip(), flags=re.I)
        num = crear(cur, texto)
        return f"📝 Nota *{num}* guardada: {A._corta(texto, 120)}"
    return None
