"""
Firma manual del cliente en un parte de trabajo.

Al hacer el parte por WhatsApp el operario elige si necesita firma del cliente.
Si la necesita, al confirmar el parte el bot le manda un enlace único
(https://<bot>/firma/<token>) que se abre en el móvil: el cliente ve el resumen del
parte, firma con el dedo y escribe su nombre (y su cargo, opcional).

  - La firma se guarda en la tabla partes_firmas (PNG) y sale en el PDF del parte.
  - El parte se guarda, pero no se envía (ni resumen ni PDF) hasta que el cliente firma;
    entonces se envía completo, con el PDF ya firmado, a los supervisores y al operario.
  - Si a las 24 h sigue sin firmar, se avisa una vez a los supervisores.
  - Cada enlace vale solo para su parte y deja de admitir firmas cuando ya está firmado.
"""
import base64
import html
import io
import os
import re
import secrets
import threading
import time
from datetime import datetime, timedelta

from flask import Blueprint, Response, request

MAX_PNG = 400 * 1024          # bytes de la imagen de la firma
HORAS_AVISO_PENDIENTE = 24


def _bot_url():
    return 'https://' + os.environ.get('RAILWAY_PUBLIC_DOMAIN', 'bot-production-66b8.up.railway.app')


def asegurar_tabla(conn):
    cur = conn.cursor()
    cur.execute("""
        CREATE TABLE IF NOT EXISTS partes_firmas (
            parte_id INTEGER PRIMARY KEY,
            token TEXT UNIQUE NOT NULL,
            creada TIMESTAMP DEFAULT NOW(),
            firmada_at TIMESTAMP,
            nombre TEXT,
            cargo TEXT,
            png BYTEA,
            ip TEXT,
            aviso_pendiente_at TIMESTAMP
        )""")
    cur.execute("ALTER TABLE partes_firmas ADD COLUMN IF NOT EXISTS cargo TEXT")
    conn.commit()
    cur.close()


def crear(conn, parte_id):
    """Registra que el parte necesita firma y devuelve la URL para firmar."""
    asegurar_tabla(conn)
    cur = conn.cursor()
    cur.execute("SELECT token FROM partes_firmas WHERE parte_id = %s", (parte_id,))
    r = cur.fetchone()
    token = r[0] if r else secrets.token_urlsafe(18)
    if not r:
        cur.execute("INSERT INTO partes_firmas (parte_id, token) VALUES (%s, %s)", (parte_id, token))
    conn.commit()
    cur.close()
    return f"{_bot_url()}/firma/{token}"


def para_pdf(conn, parte_id):
    """None si el parte no pide firma; si la pide, dict con estado y (si está) la imagen."""
    try:
        cur = conn.cursor()
        cur.execute("SELECT firmada_at, nombre, cargo, png FROM partes_firmas WHERE parte_id = %s", (parte_id,))
        r = cur.fetchone()
        cur.close()
    except Exception:
        try:
            conn.rollback()
        except Exception:
            pass
        return None
    if not r:
        return None
    if not r[0]:
        return {'estado': 'pendiente'}
    return {'estado': 'firmado', 'fecha': r[0].strftime('%d/%m/%Y %H:%M'), 'nombre': r[1] or '',
            'cargo': r[2] or '', 'png': bytes(r[3]) if r[3] else None}


def resumen_json(conn, ids):
    """{parte_id: {...}} para el listado JSON (sin la imagen; con su URL)."""
    if not ids:
        return {}
    try:
        cur = conn.cursor()
        cur.execute("SELECT parte_id, token, firmada_at, nombre, cargo FROM partes_firmas WHERE parte_id = ANY(%s)",
                    (list(ids),))
        filas = cur.fetchall()
        cur.close()
    except Exception:
        try:
            conn.rollback()
        except Exception:
            pass
        return {}
    out = {}
    for pid, token, at, nombre, cargo in filas:
        out[pid] = {'firma_estado': 'firmado' if at else 'pendiente',
                    'firma_nombre': nombre or None, 'firma_cargo': cargo or None,
                    'firma_fecha': at.strftime('%d/%m/%Y %H:%M') if at else None,
                    'firma_url': f"{_bot_url()}/firma/{token}/imagen.png" if at else None}
    return out


def flowable_pdf(info, ancho_cm=17):
    """Bloque para el PDF del parte (ReportLab)."""
    from reportlab.lib import colors
    from reportlab.lib.units import cm
    from reportlab.platypus import Image as RLImage, Paragraph, Table, TableStyle
    from reportlab.lib.styles import ParagraphStyle
    AZUL = colors.HexColor('#1a3a5c')
    est = ParagraphStyle('firma', fontSize=9, leading=12)
    if info.get('estado') != 'firmado' or not info.get('png'):
        t = Table([['FIRMA DEL CLIENTE'], ['Pendiente de firma del cliente']], colWidths=[ancho_cm * cm])
        t.setStyle(TableStyle([
            ('BACKGROUND', (0, 0), (-1, 0), AZUL), ('TEXTCOLOR', (0, 0), (-1, 0), colors.white),
            ('FONTNAME', (0, 0), (-1, 0), 'Helvetica-Bold'), ('FONTSIZE', (0, 0), (-1, -1), 9),
            ('TEXTCOLOR', (0, 1), (-1, 1), colors.HexColor('#e65100')),
            ('GRID', (0, 0), (-1, -1), 0.5, colors.lightgrey), ('PADDING', (0, 0), (-1, -1), 6),
        ]))
        return t
    from reportlab.lib.utils import ImageReader
    ir = ImageReader(io.BytesIO(info['png']))
    w, h = ir.getSize()
    max_w, max_h = 8 * cm, 3.2 * cm
    k = min(max_w / w, max_h / h)
    img = RLImage(io.BytesIO(info['png']), width=w * k, height=h * k)
    datos = (f"<b>Firmado por:</b> {html.escape(info.get('nombre') or '')}<br/>"
             + (f"<b>Cargo:</b> {html.escape(info['cargo'])}<br/>" if info.get('cargo') else '')
             + f"<b>Fecha y hora:</b> {html.escape(info.get('fecha') or '')}")
    t = Table([['FIRMA DEL CLIENTE', ''], [img, Paragraph(datos, est)]],
              colWidths=[9 * cm, (ancho_cm - 9) * cm])
    t.setStyle(TableStyle([
        ('SPAN', (0, 0), (-1, 0)),
        ('BACKGROUND', (0, 0), (-1, 0), AZUL), ('TEXTCOLOR', (0, 0), (-1, 0), colors.white),
        ('FONTNAME', (0, 0), (-1, 0), 'Helvetica-Bold'), ('FONTSIZE', (0, 0), (-1, 0), 9),
        ('VALIGN', (0, 1), (-1, 1), 'MIDDLE'),
        ('GRID', (0, 0), (-1, -1), 0.5, colors.lightgrey), ('PADDING', (0, 0), (-1, -1), 6),
    ]))
    return t


# ---------------------------------------------------------------- página de firma

_PAGINA = """<!DOCTYPE html><html lang="es"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1,maximum-scale=1,user-scalable=no">
<title>Firma del parte — Instapalma</title>
<style>
*{box-sizing:border-box}body{margin:0;font-family:-apple-system,BlinkMacSystemFont,'Segoe UI',sans-serif;background:#f0f2f5;color:#222}
header{background:#1a3a5c;color:#fff;padding:14px 16px}header h1{margin:0;font-size:18px}header p{margin:2px 0 0;font-size:12px;opacity:.8}
.wrap{max-width:640px;margin:0 auto;padding:14px 16px 32px}
.card{background:#fff;border-radius:10px;padding:14px;margin-bottom:12px;box-shadow:0 1px 3px rgba(0,0,0,.08)}
.card h2{font-size:13px;text-transform:uppercase;letter-spacing:.05em;color:#1a3a5c;margin:0 0 8px}
dl{margin:0;display:grid;grid-template-columns:110px 1fr;gap:4px 10px;font-size:14px}dt{color:#666}dd{margin:0;white-space:pre-wrap;overflow-wrap:anywhere}
#pad{width:100%;height:220px;border:2px dashed #9aa7b5;border-radius:8px;background:#fff;touch-action:none;display:block}
label{display:block;font-size:13px;color:#555;margin:10px 0 4px}
input{width:100%;font-size:16px;padding:10px;border:1px solid #c5ced8;border-radius:6px}
.row{display:flex;gap:8px;margin-top:12px}button{flex:1;font-size:16px;padding:12px;border-radius:8px;border:0;cursor:pointer}
.sec{background:#e4e8ee;color:#222}.pri{background:#1a3a5c;color:#fff;font-weight:600}.pri:disabled{opacity:.5}
.ok{background:#e3f3e9;color:#1d6b3c;padding:16px;border-radius:10px;font-size:16px;text-align:center}
.err{color:#b3261e;font-size:14px;margin-top:8px;min-height:1em}.hint{font-size:12px;color:#666;margin-top:6px}
</style></head><body>
<header><h1>Instapalma · Parte de trabajo</h1><p>Firma del cliente</p></header>
<div class="wrap">__CUERPO__</div>
__SCRIPT__
</body></html>"""

_SCRIPT = """<script>
const c=document.getElementById('pad'),x=c.getContext('2d');let dib=false,hay=false,ult=null;
function tam(){const r=c.getBoundingClientRect(),d=window.devicePixelRatio||1;const img=hay?c.toDataURL():null;
c.width=r.width*d;c.height=r.height*d;x.setTransform(d,0,0,d,0,0);x.lineWidth=2.4;x.lineCap='round';x.lineJoin='round';x.strokeStyle='#111';
if(img){const i=new Image();i.onload=()=>x.drawImage(i,0,0,r.width,r.height);i.src=img}}
tam();window.addEventListener('resize',tam);
function p(e){const r=c.getBoundingClientRect();return{x:e.clientX-r.left,y:e.clientY-r.top}}
c.addEventListener('pointerdown',e=>{dib=true;ult=p(e);c.setPointerCapture(e.pointerId);x.beginPath();x.arc(ult.x,ult.y,1.1,0,7);x.fillStyle='#111';x.fill();hay=true;chk()});
c.addEventListener('pointermove',e=>{if(!dib)return;const q=p(e);x.beginPath();x.moveTo(ult.x,ult.y);x.lineTo(q.x,q.y);x.stroke();ult=q;hay=true});
['pointerup','pointercancel','pointerleave'].forEach(t=>c.addEventListener(t,()=>{dib=false;chk()}));
const nom=document.getElementById('nombre'),btn=document.getElementById('enviar'),err=document.getElementById('err');
function chk(){btn.disabled=!(hay&&nom.value.trim().length>=2)}nom.addEventListener('input',chk);
document.getElementById('borrar').onclick=()=>{x.clearRect(0,0,c.width,c.height);hay=false;chk()};
btn.onclick=async()=>{btn.disabled=true;err.textContent='Enviando…';
try{const r=await fetch(location.pathname,{method:'POST',headers:{'Content-Type':'application/json'},
body:JSON.stringify({nombre:nom.value.trim(),cargo:document.getElementById('cargo').value.trim(),firma:c.toDataURL('image/png')})});
const j=await r.json().catch(()=>({}));if(r.ok&&j.ok){document.querySelector('.wrap').innerHTML='<div class="ok">✅ Firma guardada. ¡Gracias!<br><br>Ya puedes devolver el móvil al operario.</div>';return}
err.textContent=j.error||'No se ha podido guardar. Inténtalo otra vez.'}catch(e){err.textContent='Sin conexión. Inténtalo otra vez.'}
chk()};
</script>"""


def _h(v):
    return html.escape(str(v if v not in (None, '') else '—'))


def crear_bp(get_db, notify_supervisors=None, nombre_operario=None, texto_devolucion_material=None,
             al_firmar=None):
    """al_firmar(parte_id, nombre, cargo): se llama al firmar (envía el parte completo con el PDF)."""
    bp = Blueprint('firma_cliente', __name__)

    def _buscar(token):
        if not re.fullmatch(r'[A-Za-z0-9_-]{16,64}', token or ''):
            return None, None
        conn = get_db()
        asegurar_tabla(conn)
        cur = conn.cursor()
        cur.execute("""SELECT f.parte_id, f.firmada_at, f.nombre, p.fecha, p.cliente, p.obra, p.operarios,
                              p.descripcion, p.terminado, p.tiempo_restante, p.operario, f.png
                       FROM partes_firmas f JOIN partes p ON p.id = f.parte_id WHERE f.token = %s""", (token,))
        r = cur.fetchone()
        cur.close()
        return conn, r

    @bp.route('/firma/<token>', methods=['GET'])
    def pagina(token):
        conn, r = _buscar(token)
        if conn:
            conn.close()
        if not r:
            return Response(_PAGINA.replace('__CUERPO__', '<div class="card">Enlace no válido o caducado.</div>')
                            .replace('__SCRIPT__', ''), 404, mimetype='text/html')
        (pid, firmada, nombre, fecha, cliente, obra, ops, desc, term, trest, operario, _png) = r
        estado = 'Terminado' if str(term or '').strip().lower() in ('sí', 'si') else f"En curso — queda: {trest or '—'}"
        oper = nombre_operario(operario or '') if nombre_operario else (operario or '')
        ficha = (f'<div class="card"><h2>Parte de trabajo</h2><dl>'
                 f'<dt>Fecha</dt><dd>{_h(fecha)}</dd><dt>Cliente</dt><dd>{_h(cliente)}</dd>'
                 f'<dt>Obra</dt><dd>{_h(obra)}</dd><dt>Operario</dt><dd>{_h(oper)}</dd>'
                 f'<dt>Operarios y horas</dt><dd>{_h(ops)}</dd><dt>Trabajo</dt><dd>{_h(desc)}</dd>'
                 f'<dt>Estado</dt><dd>{_h(estado)}</dd></dl></div>')
        if firmada:
            cuerpo = ficha + (f'<div class="ok">✅ Este parte ya está firmado por {_h(nombre)} '
                              f'el {firmada.strftime("%d/%m/%Y %H:%M")}.</div>')
            return Response(_PAGINA.replace('__CUERPO__', cuerpo).replace('__SCRIPT__', ''), mimetype='text/html')
        cuerpo = ficha + (
            '<div class="card"><h2>Firma del cliente</h2>'
            '<canvas id="pad"></canvas><div class="hint">Firme con el dedo dentro del recuadro.</div>'
            '<label for="nombre">Nombre y apellidos de quien firma</label>'
            '<input id="nombre" autocomplete="name" maxlength="120">'
            '<label for="cargo">Cargo (opcional)</label><input id="cargo" maxlength="80" placeholder="Ej.: encargado, jefe de tienda">'
            '<div class="row"><button class="sec" id="borrar" type="button">Borrar</button>'
            '<button class="pri" id="enviar" type="button" disabled>Firmar</button></div>'
            '<div class="err" id="err"></div>'
            '<div class="hint">Al firmar confirma la conformidad con el trabajo descrito en este parte.</div></div>')
        return Response(_PAGINA.replace('__CUERPO__', cuerpo).replace('__SCRIPT__', _SCRIPT), mimetype='text/html',
                        headers={'Cache-Control': 'no-store', 'X-Robots-Tag': 'noindex'})

    @bp.route('/firma/<token>', methods=['POST'])
    def guardar(token):
        conn, r = _buscar(token)
        if not r:
            if conn:
                conn.close()
            return {'ok': False, 'error': 'Enlace no válido o caducado.'}, 404
        try:
            pid, firmada = r[0], r[1]
            if firmada:
                return {'ok': False, 'error': 'Este parte ya está firmado.'}, 409
            d = request.get_json(silent=True) or {}
            nombre = re.sub(r'\s+', ' ', str(d.get('nombre') or '')).strip()[:120]
            cargo = re.sub(r'\s+', ' ', str(d.get('cargo') or '')).strip()[:80]
            m = re.fullmatch(r'data:image/png;base64,([A-Za-z0-9+/=]+)', str(d.get('firma') or ''))
            if len(nombre) < 2:
                return {'ok': False, 'error': 'Escriba el nombre de quien firma.'}, 400
            if not m:
                return {'ok': False, 'error': 'Falta la firma.'}, 400
            png = base64.b64decode(m.group(1))
            if not png.startswith(b'\x89PNG') or len(png) > MAX_PNG:
                return {'ok': False, 'error': 'La firma no es válida.'}, 400
            ip = (request.headers.get('X-Forwarded-For') or request.remote_addr or '').split(',')[0].strip()[:64]
            cur = conn.cursor()
            cur.execute("""UPDATE partes_firmas SET firmada_at = (NOW() AT TIME ZONE 'Atlantic/Canary'),
                                  nombre = %s, cargo = %s, png = %s, ip = %s
                           WHERE token = %s AND firmada_at IS NULL""",
                        (nombre, cargo or None, png, ip, token))
            hecho = cur.rowcount
            conn.commit()
            cur.close()
            if not hecho:
                return {'ok': False, 'error': 'Este parte ya está firmado.'}, 409
        finally:
            conn.close()
        if al_firmar:
            threading.Thread(target=_llamar, args=(al_firmar, pid, nombre, cargo), daemon=True).start()
        elif notify_supervisors:
            fecha, cliente, obra = r[3], r[4], r[5]
            texto = (f"✍️ *Parte firmado por el cliente*\n📅 {fecha} · 🏢 {cliente} · 🔨 {obra}\n"
                     f"Firmado por: {nombre}{' (' + cargo + ')' if cargo else ''}")
            threading.Thread(target=_avisar, args=(notify_supervisors, texto,
                                                   f"{_bot_url()}/partes/{pid}/pdf.pdf"), daemon=True).start()
        return {'ok': True}

    @bp.route('/firma/<token>/imagen.png', methods=['GET'])
    def imagen(token):
        conn, r = _buscar(token)
        if conn:
            conn.close()
        if not r or not r[1] or not r[11]:
            return 'No encontrada', 404
        return Response(bytes(r[11]), mimetype='image/png', headers={'Cache-Control': 'private, max-age=3600'})

    return bp


def _llamar(fn, *args):
    try:
        fn(*args)
    except Exception as e:
        print(f'Firma: no se pudo enviar el parte firmado: {e}', flush=True)


def _avisar(notify, texto, media_url=None):
    try:
        notify(texto, media_url=media_url)
    except Exception as e:
        print(f'Firma: no se pudo avisar: {e}', flush=True)


# ---------------------------------------------------------------- aviso de pendientes

def avisar_pendientes(get_db, notify_supervisors, horas=HORAS_AVISO_PENDIENTE):
    """Una vez por parte: si lleva `horas` sin firmar, avisa a los supervisores."""
    conn = get_db()
    try:
        asegurar_tabla(conn)
        cur = conn.cursor()
        cur.execute("""UPDATE partes_firmas f SET aviso_pendiente_at = NOW()
                       FROM partes p
                       WHERE p.id = f.parte_id AND f.firmada_at IS NULL AND f.aviso_pendiente_at IS NULL
                         AND f.creada < NOW() - (%s || ' hours')::interval
                       RETURNING f.parte_id, f.token, p.fecha, p.cliente, p.obra""", (str(int(horas)),))
        filas = cur.fetchall()
        conn.commit()
        cur.close()
    finally:
        conn.close()
    for pid, token, fecha, cliente, obra in filas:
        _avisar(notify_supervisors,
                f"⏳ *Parte sin firmar por el cliente* (aún no enviado)\n📅 {fecha} · 🏢 {cliente} · 🔨 {obra}\n"
                f"Enlace para firmar: {_bot_url()}/firma/{token}")
    return len(filas)


_hilo = None


def iniciar(get_db, notify_supervisors, intervalo=900):
    global _hilo
    if _hilo is not None or os.environ.get('FIRMA_SIN_HILO'):
        return
    def bucle():
        while True:
            try:
                avisar_pendientes(get_db, notify_supervisors)
            except Exception as e:
                print(f'Firmas pendientes: {e}', flush=True)
            time.sleep(intervalo)
    _hilo = threading.Thread(target=bucle, daemon=True, name='firmas-pendientes')
    _hilo.start()
