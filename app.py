#!/usr/bin/env python3
"""
Bot de Partes de Trabajo — Instapalma
Webhook para Twilio WhatsApp
"""

from flask import Flask, request
from twilio.twiml.messaging_response import MessagingResponse
from twilio.rest import Client
import json
import os
import smtplib
import base64
import io
import psycopg2
from email.mime.multipart import MIMEMultipart
from email.mime.text import MIMEText
from email.mime.application import MIMEApplication
from datetime import datetime

# PDF
from reportlab.lib.pagesizes import A4
from reportlab.lib import colors
from reportlab.lib.units import cm
from reportlab.platypus import SimpleDocTemplate, Table, TableStyle, Paragraph, Spacer, HRFlowable, Image as RLImage
from reportlab.lib.styles import ParagraphStyle
from reportlab.lib.enums import TA_CENTER

app = Flask(__name__)

def fmt_cant(v):
    """Formatea cantidades con coma decimal y 2 decimales."""
    try:
        f = float(v)
        return f"{f:.2f}".replace(".", ",")
    except:
        return str(v)


def fmt_unidades(v):
    """Muestra las unidades sin decimales cuando son cantidades enteras."""
    try:
        f = float(v)
        if abs(f - round(f)) < 1e-9:
            return str(int(round(f)))
        return f"{f:.3f}".rstrip('0').rstrip('.').replace('.', ',')
    except:
        return str(v)


# ── Base de datos ──────────────────────────────────────────────────────────────
def get_db():
    return psycopg2.connect(os.environ.get('DATABASE_URL', ''))

def init_db():
    try:
        conn = get_db()
        cur = conn.cursor()
        cur.execute("""
            CREATE TABLE IF NOT EXISTS partes (
                id SERIAL PRIMARY KEY,
                numero_parte VARCHAR(20),
                fecha VARCHAR(20),
                operario VARCHAR(100),
                cliente TEXT,
                obra TEXT,
                operarios TEXT,
                albaranes TEXT,
                material_stock TEXT,
                devolucion_almacen TEXT,
                descripcion TEXT,
                terminado TEXT,
                tiempo_restante TEXT,
                verificaciones_finalizacion TEXT,
                created_at TIMESTAMP DEFAULT NOW()
            )
        """)
        cur.execute("""
            CREATE TABLE IF NOT EXISTS pedidos_bot (
                id SERIAL PRIMARY KEY,
                tipo VARCHAR(20) NOT NULL,
                obra TEXT NOT NULL,
                detalle TEXT NOT NULL,
                creado_por_numero VARCHAR(50),
                creado_por_nombre VARCHAR(100),
                estado VARCHAR(30) NOT NULL DEFAULT 'pendiente_validacion',
                validado_por VARCHAR(100),
                validado_at TIMESTAMP,
                created_at TIMESTAMP DEFAULT NOW(),
                updated_at TIMESTAMP DEFAULT NOW()
            )
        """)
        cur.execute("""
            CREATE TABLE IF NOT EXISTS conversaciones_db (
                numero VARCHAR(50) PRIMARY KEY,
                paso VARCHAR(50),
                datos JSONB,
                updated_at TIMESTAMP DEFAULT NOW()
            )
        """)
        cur.execute("""
            CREATE TABLE IF NOT EXISTS vehiculos (
                id SERIAL PRIMARY KEY,
                matricula VARCHAR(20),
                marca_modelo VARCHAR(100),
                mes VARCHAR(20),
                km_inicio VARCHAR(20),
                km_fin VARCHAR(20),
                proximo_aceite VARCHAR(20),
                estado_neumaticos TEXT,
                conductores TEXT,
                mantenimientos TEXT,
                observaciones TEXT,
                golpes TEXT,
                operario VARCHAR(100),
                created_at TIMESTAMP DEFAULT NOW(),
                pdf_descargado BOOLEAN DEFAULT FALSE,
                pdf_descargado_at TIMESTAMP
            )
        """)
        cur.execute("""
            CREATE TABLE IF NOT EXISTS vacaciones (
                id SERIAL PRIMARY KEY,
                operario VARCHAR(100),
                nombre_operario VARCHAR(100),
                fecha_inicio VARCHAR(20),
                fecha_fin VARCHAR(20),
                dias_solicitados INTEGER DEFAULT 0,
                fecha_solicitud VARCHAR(20),
                estado VARCHAR(20) DEFAULT 'pendiente',
                created_at TIMESTAMP DEFAULT NOW()
            )
        """)
        cur.execute("""
            CREATE TABLE IF NOT EXISTS saldo_vacaciones (
                id SERIAL PRIMARY KEY,
                operario VARCHAR(100) UNIQUE,
                nombre VARCHAR(100),
                dias_totales INTEGER DEFAULT 23,
                dias_usados INTEGER DEFAULT 0,
                anio INTEGER DEFAULT 2026,
                updated_at TIMESTAMP DEFAULT NOW()
            )
        """)
        cur.execute("""
            CREATE TABLE IF NOT EXISTS resumen_mes (
                id SERIAL PRIMARY KEY,
                operario VARCHAR(100),
                nombre_operario VARCHAR(100),
                mes VARCHAR(30),
                horas_extra VARCHAR(20),
                dias_vacaciones VARCHAR(20),
                total_gastos VARCHAR(30),
                foto_url TEXT,
                created_at TIMESTAMP DEFAULT NOW()
            )
        """)
        cur.execute("""
            CREATE TABLE IF NOT EXISTS mantenimiento_ge (
                id SERIAL PRIMARY KEY,
                fecha VARCHAR(20),
                localizacion VARCHAR(100),
                marca VARCHAR(100),
                modelo VARCHAR(100),
                horas VARCHAR(50),
                checklist JSONB,
                mediciones JSONB,
                observaciones_generales TEXT,
                operario VARCHAR(100),
                created_at TIMESTAMP DEFAULT NOW()
            )
        """)
        cur.execute("""
            CREATE TABLE IF NOT EXISTS ots_tbsa (
                id SERIAL PRIMARY KEY, numero INTEGER UNIQUE NOT NULL,
                centro TEXT NOT NULL DEFAULT '', averia TEXT NOT NULL DEFAULT '',
                prioridad VARCHAR(20) NOT NULL DEFAULT 'pendiente',
                estado VARCHAR(30) NOT NULL DEFAULT 'pendiente',
                asignado_numero VARCHAR(50), asignado_nombre VARCHAR(100),
                fecha_limite VARCHAR(50), observaciones TEXT,
                created_at TIMESTAMP DEFAULT NOW(), updated_at TIMESTAMP DEFAULT NOW(),
                resuelta_at TIMESTAMP
            )
        """)
        ots_iniciales = [
            (3,'SPAR Triana','Tapar canaletas en cuarto grupo electrógeno','pendiente'),
            (6,'SPAR El Paso','Grupo electrógeno tarda en arrancar — bomba gasoil','pendiente'),
            (19,'SPAR Tagomago — Los Llanos de Aridane','Varias luminarias no encienden — coordinar con Fernando','pendiente'),
            (20,'TBSA — Breña Baja (Central Logística y Oficinas)','Instalación de tomas de corriente en zona PREVENTAS','pendiente'),
            (21,'TBSA — Local San Pedro','Dar de alta luz con la mínima potencia necesaria','pendiente'),
            (27,'TBSA — Breña Baja (Central Logística y Oficinas)','Batería de condensadores de la central en peligro','pendiente'),
            (29,'TBSA — Breña Baja (Central Logística y Oficinas)','Daño del equipo de fichar por apagones','pendiente'),
            (30,'TBSA — Breña Baja (Central Logística y Oficinas)','Fallo en luminaria de emergencia en zona de carga','pendiente'),
            (31,'SPAR El Paso','Luminaria fundida en zona de cajas','pendiente'),
            (32,'SPAR Triana — Los Llanos de Aridane','Luminaria fundida en zona de charcutería','pendiente'),
            (34,'SPAR Sauces','Avería en alumbrado exterior','pendiente'),
            (35,'SPAR Salinas','Fallo en cuadro eléctrico — disyuntor disparado','pendiente'),
            (36,'SPAR El Muelle','Luminaria parpadeando en zona de frescos','pendiente'),
            (37,'TBSA — Breña Baja (Central Logística y Oficinas)','Grupo electrógeno central — corte pendiente de coordinar','urgente'),
            (40,'TBSA — Breña Baja (Central Logística y Oficinas)','Revisión general tras apagones','pendiente'),
            (41,'SPAR Tagomago — Los Llanos de Aridane','Fallo de iluminación en zona de entrada','pendiente'),
            (50,'SPAR Triana — Los Llanos de Aridane','Colocación de exterminadores en zona queso, carnicería y cafetería','pendiente'),
            (56,'SPAR El Paso','Grupo eléctrico desconectado; subir automático y reconectar cuanto antes','pendiente'),
        ]
        for _ot in ots_iniciales:
            cur.execute("""
                INSERT INTO ots_tbsa (numero, centro, averia, prioridad)
                VALUES (%s,%s,%s,%s) ON CONFLICT (numero) DO NOTHING
            """, _ot)
        # Sincronización inicial con el dashboard real de OTs TBSA.
        # Se ejecuta una sola vez para incorporar las OTs 44/47 y actualizar
        # centros, averías, estados, asignaciones y prioridades del dashboard.
        cur.execute("""
            CREATE TABLE IF NOT EXISTS app_migrations (
                clave VARCHAR(100) PRIMARY KEY, aplicado_at TIMESTAMP DEFAULT NOW()
            )
        """)
        cur.execute("SELECT 1 FROM app_migrations WHERE clave='ots_dashboard_2026_08_08'")
        if not cur.fetchone():
            _ots_dashboard = [
                (37, 'TBSA — Central Logística y Oficinas', 'Grupo electrógeno no arranca tras cortes de luz. +7 cortes el 07/07. Corte CPF realizado 08/07 22:00h — sin resolver por incomparecencia del responsable de mantenimiento de TBSA.', 'urgente', 'pendiente', None, None, '06/07/2026 | Reprogramar'),
                (44, 'SPAR Triana — Los Llanos', 'Instalar foco con temporizador en puerta de salida/recepción — zona muy oscura por la noche.', 'alta', 'asignada', '34636606175', 'Jonathan', '20/07/2026 | Aviso 25668'),
                (47, 'SPAR El Muelle', 'Instalación toma de corriente para puerta eléctrica.', 'pendiente', 'asignada', '34616233640', 'Toño Guardia', '21/07/2026 | Aviso 26010'),
                (3, 'SPAR Triana', 'Tapar canaletas en cuarto grupo electrógeno.', 'pendiente', 'pendiente', None, None, '11/05/2026'),
                (6, 'SPAR El Paso', 'Grupo electrógeno tarda en arrancar — bomba gasoil.', 'pendiente', 'pendiente', None, None, '11/05/2026'),
                (19, 'SPAR Tagomago — Los Llanos', 'Varias luminarias no encienden — conjunto de prueba ya recibido en tienda. Coordinar con Fernando.', 'pendiente', 'pendiente', None, None, '01/06/2026 | Visita anulada 03/07'),
                (20, 'TBSA — Central (Breña Baja)', 'Instalación tomas de corriente zona PREVENTAS y Almacén Central. Ventiladores ya instalados — pasar a realizar instalación eléctrica.', 'pendiente', 'pendiente', None, None, '01/06/2026 | Aviso 25360 | Ventiladores listos ✓'),
                (21, 'TBSA — Local San Pedro', 'Dar de alta luz con mínima potencia necesaria.', 'pendiente', 'pendiente', None, None, '02/06/2026 | Aviso 25385'),
                (27, 'TBSA — Central (Breña Baja)', 'Batería condensadores de la central en peligro.', 'pendiente', 'pendiente', None, None, '18/06/2026'),
                (29, 'TBSA — Central (Breña Baja)', 'Daño del equipo de fichar por apagones de corriente.', 'pendiente', 'pendiente', None, None, '01/07/2026 | Aviso 25781'),
                (30, 'TBSA — Central (Breña Baja)', 'Fallo en luminaria de emergencia en zona de cámaras.', 'pendiente', 'pendiente', None, None, '01/07/2026 | Aviso 25782'),
                (31, 'TBSA — Almacén General', 'Enchufe averiado en zona de carga de carretillas.', 'pendiente', 'pendiente', None, None, '01/07/2026 | Aviso 25783'),
                (32, 'TBSA — Almacén General', 'Cuadro eléctrico con fusibles quemados.', 'pendiente', 'pendiente', None, None, '01/07/2026 | Aviso 25784'),
                (34, 'SPAR Salinas', 'Diferencial disparando en cuadro.', 'pendiente', 'pendiente', None, None, '01/07/2026 | Aviso 25786'),
                (35, 'TBSA — Almacén General', 'Independizar los inversores según presupuesto adjunto.', 'pendiente', 'pendiente', None, None, '16/06/2026 | Aviso 25577 · OT 4614'),
                (36, 'SPAR Triana — Los Llanos', 'Cambio de escape de grupo electrógeno — pasar lo antes posible para puesta en marcha.', 'pendiente', 'pendiente', None, None, '06/07/2026'),
                (40, 'TBSA — Central / Almacén', 'Revisar si enchufes de dispositivos de fichaje en oficinas y almacén central están con corriente estabilizada.', 'pendiente', 'pendiente', None, None, '13/07/2026 | Aviso 25931'),
                (41, 'TBSA — Almacén Central', 'Colocar interruptor de bypass y enganchar UPS para almacén central.', 'pendiente', 'pendiente', None, None, '13/07/2026 | Aviso 25930'),
            ]
            for _n, _c, _a, _prio, _estado, _num, _nom, _obs in _ots_dashboard:
                cur.execute("""
                    INSERT INTO ots_tbsa
                        (numero, centro, averia, prioridad, estado, asignado_numero, asignado_nombre, observaciones)
                    VALUES (%s,%s,%s,%s,%s,%s,%s,%s)
                    ON CONFLICT (numero) DO UPDATE SET
                        centro=EXCLUDED.centro, averia=EXCLUDED.averia,
                        prioridad=EXCLUDED.prioridad, estado=EXCLUDED.estado,
                        asignado_numero=EXCLUDED.asignado_numero,
                        asignado_nombre=EXCLUDED.asignado_nombre,
                        observaciones=EXCLUDED.observaciones,
                        updated_at=NOW()
                """, (_n, _c, _a, _prio, _estado, _num, _nom, _obs))
            cur.execute("INSERT INTO app_migrations (clave) VALUES ('ots_dashboard_2026_08_08')")

        # Migraciones de columnas
        cur.execute("ALTER TABLE partes ADD COLUMN IF NOT EXISTS verificaciones_finalizacion TEXT")
        try:
            cur.execute("ALTER TABLE vacaciones ALTER COLUMN fecha_inicio TYPE VARCHAR(50)")
            cur.execute("ALTER TABLE vacaciones ALTER COLUMN fecha_fin TYPE VARCHAR(50)")
            cur.execute("ALTER TABLE vacaciones ALTER COLUMN fecha_solicitud TYPE VARCHAR(50)")
        except Exception:
            pass
        conn.commit()
        cur.close()
        conn.close()
        print("DB inicializada OK")
    except Exception as e:
        print(f"Error init DB: {e}")

def guardar_parte(datos, numero_operario):
    try:
        import json as _json
        conn = get_db()
        cur = conn.cursor()
        cur.execute("""
            INSERT INTO partes (numero_parte, fecha, operario, cliente, obra, operarios, albaranes, material_stock, devolucion_almacen, descripcion, terminado, tiempo_restante, verificaciones_finalizacion)
            VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s)
            RETURNING id
        """, (
            datos.get('numero_parte'),
            datos.get('fecha'),
            numero_operario,
            datos.get('cliente'),
            datos.get('obra'),
            datos.get('operarios'),
            datos.get('albaranes'),
            datos.get('material_stock'),
            datos.get('devolucion_almacen', 'Ninguno'),
            datos.get('descripcion'),
            datos.get('terminado'),
            datos.get('tiempo_restante'),
            _json.dumps(datos.get('verificaciones_finalizacion', {}), ensure_ascii=False),
        ))
        parte_id = cur.fetchone()[0]
        conn.commit()
        cur.close()
        conn.close()
        print(f"Parte guardado en DB OK — id={parte_id}")
        return parte_id
    except Exception as e:
        print(f"Error guardando parte: {e}")
        return None

with app.app_context():
    init_db()

# ── Configuración ─────────────────────────────────────────────────────────────
TWILIO_ACCOUNT_SID = os.environ.get('TWILIO_ACCOUNT_SID', '')
TWILIO_AUTH_TOKEN  = os.environ.get('TWILIO_AUTH_TOKEN', '')
TWILIO_WA_NUMBER   = os.environ.get('TWILIO_WA_NUMBER', 'whatsapp:+19784402048')
SUPERVISOR_EMAIL_1 = 'alberto@adpb.es'
SUPERVISOR_EMAIL_2 = 'adm2@adpb.es'
SUPERVISOR_WA      = os.environ.get('SUPERVISOR_WA', 'whatsapp:+34690875940')
SUPERVISOR_WA_2    = 'whatsapp:+34663259208'
# Plantilla aprobada para enviar confirmaciones con PDF fuera de la ventana de 24 h.
TWILIO_PARTES_TEMPLATE_SID = 'HX7b385d2d921c7da2de5e745afdbd48cb'
# Plantilla aprobable para avisos de solicitudes de vacaciones.
TWILIO_VACACIONES_TEMPLATE_SID = 'HX3a34ab6b954d02641de2d22ad923bb67'

def notify_supervisors(texto, media_url=None):
    """Envía notificación WA a ambos supervisores, de forma independiente."""
    for _destino in (SUPERVISOR_WA, SUPERVISOR_WA_2):
        try:
            enviar_whatsapp(_destino, texto, media_url=media_url)
        except Exception as _e_notify:
            print(f"Error notificando supervisor {_destino}: {_e_notify}")

GMAIL_USER         = os.environ.get('GMAIL_USER', '')
GMAIL_APP_PASSWORD = os.environ.get('GMAIL_APP_PASSWORD', '')

# Directorio de operarios: número → nombre
OPERARIOS = {
    '34636606175': 'Jonathan Rodríguez',
    '34616233640': 'Toño Guardia',
    '34666123020': 'Antonio J. Pérez',
    '34689448068': 'Airam',
    '34616908968': 'Moisés',
    '34628380158': 'Petter',
    '34689069588': 'Iker',
    '34690875940': 'Alberto',
    '34606544007': 'Adolfo Castro',
    '34650318811': 'Aythami Lorenzo',
    '34624828409': 'Luigi',
    '34643007939': 'Junior',
    '34669198123': 'Adán Herrera',
    '34606669060': 'Rafa Hernández Cortés',
    '34618857256': 'Ricky',
    '34618110100': 'Jorge Corujo',
    '34639390172': 'Juan García',
    '34657610595': 'Jonathan Rafael González Guarino',
    '34636800150': 'Goyo Hernández',
    '34636606175': 'Carlos Jonathan Rodríguez Luis',
}

def nombre_operario(numero):
    """Devuelve únicamente el nombre del operario, nunca su teléfono.

    Algunas filas antiguas de herramienta guardan directamente el nombre,
    mientras que otras guardan el número. Aceptamos ambos formatos para que
    el dashboard no convierta un nombre válido en «Operario no identificado».
    """
    original = str(numero or '').strip()
    limpio = original.replace('whatsapp:', '').replace('+', '').strip()
    if limpio in OPERARIOS:
        return OPERARIOS[limpio]
    # Compatibilidad con registros que ya contienen el nombre.
    if any(c.isalpha() for c in original):
        return original
    return 'Operario no identificado'

# ── Estado de conversaciones (persistido en DB) ────────────────────────────────
def get_estado(numero):
    try:
        conn = get_db(); cur = conn.cursor()
        cur.execute("SELECT paso, datos FROM conversaciones_db WHERE numero=%s", (numero,))
        row = cur.fetchone()
        cur.close(); conn.close()
        if row:
            return {'paso': row[0], 'datos': row[1]}
        return None
    except:
        return None

def set_paso(numero, paso):
    try:
        conn = get_db(); cur = conn.cursor()
        cur.execute("""
            INSERT INTO conversaciones_db (numero, paso, datos, updated_at)
            VALUES (%s, %s, '{}'::jsonb, NOW())
            ON CONFLICT (numero) DO UPDATE SET paso=%s, updated_at=NOW()
        """, (numero, paso, paso))
        conn.commit(); cur.close(); conn.close()
    except Exception as e:
        print(f"Error set_paso: {e}")

def set_dato(numero, clave, valor):
    try:
        import json as _json
        # Siempre serializar a JSON válido para almacenamiento en jsonb
        valor_json = _json.dumps(valor, ensure_ascii=False)
        conn = get_db(); cur = conn.cursor()
        cur.execute("""
            INSERT INTO conversaciones_db (numero, paso, datos, updated_at)
            VALUES (%s, '', jsonb_build_object(%s, %s::jsonb), NOW())
            ON CONFLICT (numero) DO UPDATE
            SET datos = conversaciones_db.datos || jsonb_build_object(%s, %s::jsonb),
                updated_at = NOW()
        """, (numero, clave, valor_json, clave, valor_json))
        conn.commit(); cur.close(); conn.close()
    except Exception as e:
        print(f"Error set_dato: {e}")

def borrar_estado(numero):
    try:
        conn = get_db(); cur = conn.cursor()
        cur.execute("DELETE FROM conversaciones_db WHERE numero=%s", (numero,))
        conn.commit(); cur.close(); conn.close()
    except Exception as e:
        print(f"Error borrar_estado: {e}")

def iniciar_parte(numero):
    try:
        conn = get_db(); cur = conn.cursor()
        datos = json.dumps({
            'operario': numero,
            'cliente': '', 'obra': '', 'operarios': '',
            'albaranes': '', 'material_stock': '', 'descripcion': '',
            'terminado': '', 'tiempo_restante': '', 'verificaciones_finalizacion': {},
            'fecha': datetime.now().strftime('%d/%m/%Y')
        })
        cur.execute("""
            INSERT INTO conversaciones_db (numero, paso, datos, updated_at)
            VALUES (%s, 'fecha', %s::jsonb, NOW())
            ON CONFLICT (numero) DO UPDATE SET paso='fecha', datos=%s::jsonb, updated_at=NOW()
        """, (numero, datos, datos))
        conn.commit(); cur.close(); conn.close()
    except Exception as e:
        print(f"Error iniciar_parte: {e}")


# ── Gestión de OTs TBSA desde WhatsApp ────────────────────────────────────────
# Se genera desde el directorio completo del bot, no desde una lista cerrada de tres personas.
OT_OPERARIOS = {}
for _phone, _name in OPERARIOS.items():
    if _phone == '34690875940':  # Alberto no aparece como operario asignable.
        continue
    OT_OPERARIOS[_name.lower()] = (_name, _phone)
    OT_OPERARIOS.setdefault(_name.split()[0].lower(), (_name, _phone))
# Alias habituales y nombres con los que se identifica el equipo.
OT_OPERARIOS.update({
    'tono': ('Toño Guardia', '34616233640'),
    'toño': ('Toño Guardia', '34616233640'),
    'goyo': ('Goyo Hernández', '34636800150'),
    'jonathan': ('Carlos Jonathan Rodríguez Luis', '34636606175'),
})
def _ot_clean(n): return n.replace('whatsapp:','').replace('+','').strip()
def _ot_supervisor(n): return _ot_clean(n) == '34690875940'
def _ot_row(num):
    c=get_db(); q=c.cursor(); q.execute("""SELECT numero,centro,averia,prioridad,estado,COALESCE(asignado_nombre,'Sin asignar'),fecha_limite,COALESCE(observaciones,'') FROM ots_tbsa WHERE numero=%s""",(num,)); r=q.fetchone(); q.close(); c.close(); return r
def _ot_line(r):
    icon='🚨' if r[3]=='urgente' else ('✅' if r[4]=='resuelta' else '⏳')
    return f"{icon} *OT {r[0]}* — {r[1]}\n{r[2]}\n👷 {r[5]}"
def _ot_list(filtro='pendientes'):
    c=get_db(); q=c.cursor()
    base = "SELECT numero,centro,averia,prioridad,estado,COALESCE(asignado_nombre,'Sin asignar'),fecha_limite,COALESCE(observaciones,'') FROM ots_tbsa"
    if filtro == 'pendientes':
        # La categoría de pendientes del dashboard no duplica las urgentes.
        where, params = "estado='pendiente' AND prioridad<>'urgente'", ()
    elif filtro == 'asignadas':
        where, params = "estado='asignada'", ()
    elif filtro == 'urgentes':
        where, params = "prioridad='urgente' AND estado<>'resuelta'", ()
    elif filtro == 'resueltas':
        where, params = "estado='resuelta'", ()
    elif filtro == 'confirmacion':
        where, params = "estado IN ('pendiente_confirmacion','confirmacion_pendiente')", ()
    else:
        where, params = "estado<>'resuelta'", ()
    q.execute(base + " WHERE " + where + " ORDER BY CASE WHEN prioridad='urgente' THEN 0 ELSE 1 END,numero", params)
    rows=q.fetchall(); q.close(); c.close(); return rows

OT_MENU = (
    "🔧 *Órdenes de trabajo TBSA*\n\n"
    "¿Qué quieres consultar?\n\n"
    "1️⃣ OTs pendientes\n"
    "2️⃣ OTs asignadas\n"
    "3️⃣ OTs urgentes\n"
    "4️⃣ OTs resueltas\n"
    "5️⃣ Trabajos pendientes de confirmación\n\n"
    "También puedes escribir directamente: *OT número*, *OT número Toño* o *OT número resuelta*."
)

def _ot_consulta(numero, opcion, msg):
    nombres = {
        '1': ('OTs pendientes', 'pendientes'),
        '2': ('OTs asignadas', 'asignadas'),
        '3': ('OTs urgentes', 'urgentes'),
        '4': ('OTs resueltas', 'resueltas'),
        '5': ('Trabajos pendientes de confirmación', 'confirmacion'),
    }
    if opcion not in nombres:
        msg.body(OT_MENU); return True
    titulo, filtro = nombres[opcion]
    rows = _ot_list(filtro)
    cuerpo = '\n\n'.join(_ot_line(r) for r in rows) if rows else 'No hay registros en esta categoría.'
    msg.body(f"📋 *{titulo}*\n\n{cuerpo}\n\n_Escribe *OT* para volver al menú de OTs._")
    return True
def _ot_mail_done(num,center,job,worker,notes):
    try:
        e=MIMEMultipart(); e['From']=GMAIL_USER; e['To']='rbarrera@tomasbarretosa.com, fconcepcion@tomasbarretosa.com'; e['Subject']=f'OT {num} resuelta — {center}'
        e.attach(MIMEText(f'OT {num} resuelta.\n\nCentro: {center}\nTrabajo: {job}\nOperario: {worker}\nObservaciones: {notes or "Ninguna"}\n\nINSTAPALMA OBRAS Y SERVICIOS SLU','plain','utf-8'))
        with smtplib.SMTP_SSL('smtp.gmail.com',465) as srv: srv.login(GMAIL_USER,GMAIL_APP_PASSWORD); srv.sendmail(GMAIL_USER,['rbarrera@tomasbarretosa.com','fconcepcion@tomasbarretosa.com'],e.as_string())
    except Exception as exc: print(f'Error email OT {num}: {exc}')
def gestionar_ot_whatsapp(numero,texto,msg):
    import re
    t=normalizar(texto)
    if not (re.search(r'\bots?\b',t) or 'orden de trabajo' in t or 'ordenes de trabajo' in t): return False
    sup=_ot_supervisor(numero)
    if t in ('ots','ot tbsa','ots tbsa','ordenes','órdenes','ordenes tbsa','órdenes tbsa'):
        if sup:
            set_paso(numero, 'ot_consulta_menu')
            msg.body(OT_MENU)
        else:
            msg.body('🔧 *Gestión de OTs TBSA*\n\nCuando termines responde: *OT número resuelta*\nEjemplo: *OT 56 resuelta*')
        return True
    if t in ('ot','ot pendientes'):
        if sup:
            rows=_ot_list('pendientes'); msg.body('📋 *OTs pendientes*\n\n'+'\n\n'.join(_ot_line(r) for r in rows)+'\n\n_Comandos: OT número · OT número Toño · OT número resuelta_')
        else: msg.body('🔧 *Gestión de OTs TBSA*\n\nCuando termines responde: *OT número resuelta*\nEjemplo: *OT 56 resuelta*')
        return True
    # Formas naturales de alta/asignación usadas por Alberto.
    m_alta=re.match(r'^(?:alta|nueva)\s+ot\s+(\d+)\s*\|\s*(.+?)\s*\|\s*(.+)$',t,re.I)
    if sup and m_alta:
        num=int(m_alta.group(1)); center=m_alta.group(2).strip(); job=m_alta.group(3).strip()
        c=get_db(); q=c.cursor(); q.execute("""INSERT INTO ots_tbsa(numero,centro,averia) VALUES(%s,%s,%s) ON CONFLICT(numero) DO UPDATE SET centro=%s,averia=%s,updated_at=NOW()""", (num,center,job,center,job)); c.commit(); q.close(); c.close()
        msg.body(f'✅ OT {num} registrada.'); return True
    m_asig=re.match(r'^asignar\s+ot\s+(\d+)\s+(?:a\s+)?(.+)$',t,re.I)
    if sup and m_asig:
        num=int(m_asig.group(1)); action=m_asig.group(2).strip()
    else:
        m=re.match(r'^(?:ot|orden)\s*(\d+)\s*(.*)$',t,re.I)
        if not m: return False
        num=int(m.group(1)); action=m.group(2).strip()
    row=_ot_row(num)
    # Alta alternativa: OT 57 alta | centro | avería
    if sup and action.startswith(('alta ','nueva ')):
        parts=[x.strip() for x in re.split(r'\s*\|\s*',action,maxsplit=2)]
        if len(parts)<3: msg.body('Formato: *alta OT número | centro | avería*'); return True
        c=get_db(); q=c.cursor(); q.execute("""INSERT INTO ots_tbsa(numero,centro,averia) VALUES(%s,%s,%s) ON CONFLICT(numero) DO UPDATE SET centro=%s,averia=%s,updated_at=NOW()""",(num,parts[1],parts[2],parts[1],parts[2])); c.commit(); q.close(); c.close(); msg.body(f'✅ OT {num} registrada.'); return True
    # Asignación: OT 56 Toño / OT 56 asignar a Toño
    if sup:
        who=re.sub(r'^asignar\s*(?:a)?\s*','',action).strip(); op=OT_OPERARIOS.get(who)
        if op:
            if not row: msg.body(f'No encuentro la OT {num}.'); return True
            name,phone=op; c=get_db(); q=c.cursor(); q.execute("""UPDATE ots_tbsa SET asignado_numero=%s,asignado_nombre=%s,estado=CASE WHEN estado='resuelta' THEN estado ELSE 'asignada' END,updated_at=NOW() WHERE numero=%s""",(phone,name,num)); c.commit(); q.close(); c.close()
            enviar_whatsapp('whatsapp:+'+phone,f'🔧 *OT {num} asignada*\n\nCentro: {row[1]}\nTrabajo: {row[2]}\n\nCuando termines responde: *OT {num} resuelta*')
            msg.body(f'✅ OT {num} asignada a {name}.'); return True
    # Resolución por supervisor u operario conocido
    if any(x in action for x in ('resuelta','resuelto','hecha','hecho','terminada','terminado','cerrar')):
        if not row: msg.body(f'No encuentro la OT {num}.'); return True
        if not sup and _ot_clean(numero) not in ('34616233640','34636800150','34636606175','34666123020'):
            msg.body('Este número no está autorizado para cerrar OTs TBSA.'); return True
        notes=re.sub(r'^(?:resuelta|resuelto|hecha|hecho|terminada|terminado|cerrar)\s*','',action).strip(); worker=OPERARIOS.get(_ot_clean(numero),'Alberto' if sup else numero)
        c=get_db(); q=c.cursor(); q.execute("""UPDATE ots_tbsa SET estado='resuelta',asignado_numero=COALESCE(asignado_numero,%s),asignado_nombre=COALESCE(asignado_nombre,%s),observaciones=%s,updated_at=NOW(),resuelta_at=NOW() WHERE numero=%s""",(_ot_clean(numero),worker,notes,num)); c.commit(); q.close(); c.close()
        _ot_mail_done(num,row[1],row[2],worker,notes); enviar_whatsapp(SUPERVISOR_WA,f'✅ OT {num} resuelta\nCentro: {row[1]}\nOperario: {worker}')
        msg.body('✅ OT registrada como resuelta y notificada a TBSA.'); return True
    if not action or action in ('ver','consulta','detalle'):
        msg.body(_ot_line(row) if row else f'No encuentro la OT {num}.'); return True
    msg.body('Usa: *OT número*, *OT número Toño* u *OT número resuelta*.'); return True

MENSAJES_INICIO = ['parte', 'parte de trabajo', 'nuevo parte', 'abrir parte', 'crear parte']
MENSAJES_HOLA   = ['hola', 'menu', 'menú', 'inicio', 'ayuda']

MENU_PRINCIPAL = (
    "👋 *Hola! Soy el bot de Instapalma*\n\n"
    "¿Qué quieres hacer?\n\n"
    "1️⃣ Partes de trabajo\n"
    "2️⃣ Gestión de Pedidos\n"
    "3️⃣ Herramienta\n"
    "4️⃣ Vacaciones\n"
    "5️⃣ Resumen fin de mes\n"
    "6️⃣ Vehículos\n"
    "7️⃣ Mantenimiento\n"
    "8️⃣ Gestión de Almacén\n\n"
    "_Escribe el número o la palabra clave directamente_"
)

MENU_MANTENIMIENTO = (
    "🔧 *Mantenimiento*\n\n"
    "1️⃣ Mantenimiento GE (TBSA)\n"
    "2️⃣ Mantenimiento preventivo supermercado (TBSA)\n"
    "3️⃣ Mantenimiento de centros de transformación (CT)\n\n"
    "0️⃣ Volver al menú principal\n\n"
    "_Escribe el número o el nombre de la opción_"
)

MENU_ALMACEN = (
    "📦 *Gestión de Almacén*\n\n"
    "2️⃣1️⃣ Salida de almacén\n"
    "2️⃣2️⃣ Devolución almacén\n"
    "2️⃣3️⃣ Consulta\n\n"
    "_Escribe el número de la opción_"
)

def normalizar(texto):
    return texto.strip().lower()


def gestionar_pedidos(numero, texto, msg):
    """Flujo conversacional de pedidos e incidencias, con validación de Alberto."""
    import re
    limpio = normalizar(str(texto or '')).strip()
    numero_limpio = str(numero or '').replace('whatsapp:', '').replace('+', '').strip()
    es_alberto = numero_limpio == '34690875940'

    # Validación/cursado por Alberto: una única transición idempotente.
    m = re.match(r'^(?:validar pedido|pedido cursado|cursar pedido)\s*#?\s*(\d+)\s*$', limpio)
    if es_alberto and m:
        pedido_id = int(m.group(1))
        conn = get_db(); cur = conn.cursor()
        cur.execute("""UPDATE pedidos_bot SET estado='cursado', validado_por='Alberto',
                      validado_at=NOW(), updated_at=NOW()
                      WHERE id=%s AND tipo='pedido' AND estado='pendiente_validacion'
                      RETURNING obra, detalle""", (pedido_id,))
        row = cur.fetchone()
        if row:
            conn.commit(); cur.close(); conn.close()
            aviso = f"✅ Pedido #{pedido_id} validado y marcado como CURSADO\n🏗️ Obra: {row[0]}\n📦 Material: {row[1]}"
            enviar_whatsapp(SUPERVISOR_WA, aviso)
            msg.body(aviso)
        else:
            cur.execute("SELECT tipo, estado FROM pedidos_bot WHERE id=%s", (pedido_id,))
            existe = cur.fetchone(); cur.close(); conn.close()
            if not existe:
                msg.body(f"No encuentro el pedido #{pedido_id}.")
            elif existe[0] != 'pedido':
                msg.body(f"#{pedido_id} es una incidencia, no un pedido para validar.")
            else:
                msg.body(f"El pedido #{pedido_id} ya no está pendiente de validación (estado: {existe[1]}).")
        return True

    estado = get_estado(numero) or {}
    paso = str(estado.get('paso', ''))
    datos = estado.get('datos') or {}

    if paso.startswith('pedido_') and limpio in ('cancelar', 'cancel', 'salir'):
        borrar_estado(numero); msg.body('✅ Gestión de pedido cancelada.'); return True

    if paso == 'pedido_menu':
        if limpio in ('1', 'realizar pedido', 'pedido'):
            set_dato(numero, 'pedido_tipo', 'pedido')
            set_paso(numero, 'pedido_obra')
            msg.body('📦 *Realizar pedido*\n\n¿Para qué *obra* es?')
        elif limpio in ('2', 'incidencia', 'incidencia pedido'):
            set_dato(numero, 'pedido_tipo', 'incidencia')
            set_paso(numero, 'pedido_obra')
            msg.body('⚠️ *Incidencia de pedido*\n\n¿A qué *obra* corresponde?')
        elif limpio in ('0', 'menu', 'volver', 'atrás', 'atras'):
            borrar_estado(numero); set_paso(numero, 'menu_principal'); msg.body(MENU_PRINCIPAL)
        else:
            msg.body('Elige una opción:\n1️⃣ Realizar pedido\n2️⃣ Incidencia de pedido\n0️⃣ Volver')
        return True

    if paso == 'pedido_obra':
        if not str(texto or '').strip():
            msg.body('Indica el nombre o referencia de la obra.'); return True
        set_dato(numero, 'pedido_obra', str(texto).strip())
        tipo = datos.get('pedido_tipo', 'pedido')
        set_paso(numero, 'pedido_detalle')
        msg.body('¿Qué *material* necesitas? Puedes escribir varios materiales y cantidades.' if tipo == 'pedido' else 'Describe la *incidencia del pedido*.')
        return True

    if paso == 'pedido_detalle':
        if not str(texto or '').strip():
            msg.body('Escribe el material o describe la incidencia.'); return True
        set_dato(numero, 'pedido_detalle', str(texto).strip())
        set_paso(numero, 'pedido_confirmar')
        tipo = datos.get('pedido_tipo', 'pedido')
        obra = datos.get('pedido_obra', '—')
        etiqueta = 'Material' if tipo == 'pedido' else 'Incidencia'
        msg.body(f"📋 *Revisa los datos*\n\n🏗️ *Obra:* {obra}\n📝 *{etiqueta}:* {str(texto).strip()}\n\nResponde *OK* para registrar o *Cancelar* para salir.")
        return True

    if paso == 'pedido_confirmar':
        if limpio not in ('ok', 'sí', 'si', 'confirmar', 'confirmado', 'correcto', 'vale'):
            msg.body('Para registrar, responde *OK*. Si quieres abandonar, escribe *Cancelar*.'); return True
        # Volver a leer el estado por si el mensaje vino tras una actualización del registro.
        datos = (get_estado(numero) or {}).get('datos') or {}
        tipo = datos.get('pedido_tipo', 'pedido')
        obra = str(datos.get('pedido_obra') or '').strip()
        detalle = str(datos.get('pedido_detalle') or '').strip()
        if not obra or not detalle:
            borrar_estado(numero); msg.body('No pude recuperar todos los datos; inicia de nuevo escribiendo *pedido*.'); return True
        nombre = OPERARIOS.get(numero_limpio, 'Alberto' if es_alberto else 'Operario')
        estado_nuevo = 'pendiente_validacion' if tipo == 'pedido' else 'incidencia_registrada'
        conn = get_db(); cur = conn.cursor()
        cur.execute("""INSERT INTO pedidos_bot (tipo, obra, detalle, creado_por_numero,
                      creado_por_nombre, estado) VALUES (%s,%s,%s,%s,%s,%s) RETURNING id""",
                    (tipo, obra, detalle, numero_limpio, nombre, estado_nuevo))
        pedido_id = cur.fetchone()[0]; conn.commit(); cur.close(); conn.close()
        borrar_estado(numero)
        if tipo == 'pedido':
            aviso = f"📦 *Nuevo pedido #{pedido_id} — pendiente de validación*\n🏗️ Obra: {obra}\n📦 Material: {detalle}\n👷 Solicitante: {nombre}\n\nPara validarlo y marcarlo cursado, responde: *Validar pedido {pedido_id}*"
            msg.body(f"✅ Pedido #{pedido_id} registrado y enviado a Alberto para validar.")
        else:
            aviso = f"⚠️ *Nueva incidencia de pedido #{pedido_id}*\n🏗️ Obra: {obra}\n📝 Incidencia: {detalle}\n👷 Comunica: {nombre}"
            msg.body(f"✅ Incidencia #{pedido_id} registrada y notificada a Alberto.")
        enviar_whatsapp(SUPERVISOR_WA, aviso)
        return True

    # Entrada directa, desde menú o por palabra clave.
    if limpio in ('pedido', 'pedidos', 'gestión de pedidos', 'gestion de pedidos'):
        set_paso(numero, 'pedido_menu')
        msg.body('📦 *Gestión de Pedidos*\n\n1️⃣ Realizar pedido\n2️⃣ Incidencia de pedido\n0️⃣ Volver al menú principal')
        return True
    return False


COMPROBACIONES_CIERRE_PARTE = [
    {
        'paso': 'cierre_devoluciones',
        'clave': 'devoluciones_almacen_proveedores',
        'pregunta': '¿Se han realizado las devoluciones a almacén y a proveedores?',
        'obligacion': 'Es obligatorio realizar las devoluciones pendientes a almacén y a proveedores',
        'etiqueta': 'Devoluciones a almacén y proveedores',
    },
    {
        'paso': 'cierre_herramienta',
        'clave': 'herramienta_obra_devuelta',
        'pregunta': '¿Se ha devuelto a almacén la herramienta asignada a la obra?',
        'obligacion': 'Es obligatorio devolver a almacén la herramienta asignada a la obra',
        'etiqueta': 'Herramienta de obra devuelta a almacén',
    },
    {
        'paso': 'cierre_limpieza',
        'clave': 'obra_limpia_recogida',
        'pregunta': '¿La obra está totalmente limpia y recogida?',
        'obligacion': 'Es obligatorio dejar la obra totalmente limpia y recogida',
        'etiqueta': 'Obra limpia y recogida',
    },
    {
        'paso': 'cierre_fotos',
        'clave': 'fotos_trabajo_enviadas',
        'pregunta': '¿Has enviado las fotos del trabajo realizado al chat de Fotos?',
        'obligacion': 'Es obligatorio enviar las fotos del trabajo realizado al chat de Fotos',
        'etiqueta': 'Fotos del trabajo enviadas al chat de Fotos',
    },
]

def leer_verificaciones_cierre(datos):
    import json as _json
    valor = (datos or {}).get('verificaciones_finalizacion', {})
    if isinstance(valor, str):
        try:
            valor = _json.loads(valor) if valor else {}
        except (TypeError, ValueError):
            return {}
    return valor if isinstance(valor, dict) else {}

def texto_verificaciones_cierre(datos, prefijo='• '):
    verificaciones = leer_verificaciones_cierre(datos)
    if not verificaciones:
        return ''
    return '\n'.join(
        f"{prefijo}{item['etiqueta']}: {verificaciones.get(item['clave'], '—')}"
        for item in COMPROBACIONES_CIERRE_PARTE if item['clave'] in verificaciones
    )

def serializar_verificaciones_cierre(datos):
    return json.dumps(leer_verificaciones_cierre(datos), ensure_ascii=False)

def texto_devolucion_material(datos):
    datos = datos or {}
    devolucion = str(datos.get('devolucion_almacen') or '').strip()
    if normalizar(devolucion) in ('no', 'n', 'ninguno', ''):
        return 'Ninguno'
    obra = str(datos.get('obra') or '').strip() or 'sin indicar'
    return f"{devolucion} — Obra de procedencia: {obra}"

def es_confirmacion(texto):
    return normalizar(texto) in ['si', 'sí', 'ok', 'vale', 'correcto', 'confirmado', 's', 'yes']
def es_cancelacion(texto):
    return normalizar(texto) in ['no', 'cancelar', 'cancel']


def limpiar_nombre_archivo(texto):
    """Elimina caracteres especiales para nombres de archivo seguros."""
    import unicodedata
    texto = unicodedata.normalize('NFD', texto)
    texto = ''.join(c for c in texto if unicodedata.category(c) != 'Mn')
    texto = texto.replace(' ', '_').replace('/', '-').replace('\\', '-')
    texto = ''.join(c for c in texto if c.isalnum() or c in '_-.')
    return texto.upper()


def generar_pdf_diario(fecha_str=None):
    """Genera PDF resumen diario con todos los partes de una fecha. Formato tarjetas."""
    from reportlab.lib.pagesizes import A4
    from reportlab.lib import colors
    from reportlab.lib.units import cm
    from reportlab.platypus import SimpleDocTemplate, Table, TableStyle, Paragraph, Spacer, HRFlowable
    from reportlab.lib.styles import ParagraphStyle
    from reportlab.lib.enums import TA_CENTER, TA_LEFT
    import io as _io, os as _os
    from datetime import datetime as _dt, date as _date

    if not fecha_str:
        fecha_str = str(_date.today())

    conn = get_db(); cur = conn.cursor()
    # Normalizar fecha: aceptar YYYY-MM-DD y DD/MM/YYYY
    from datetime import datetime as _dtp
    if '-' in fecha_str:
        fecha_dmy = _dtp.strptime(fecha_str, '%Y-%m-%d').strftime('%d/%m/%Y')
        fecha_ymd = fecha_str
    else:
        fecha_dmy = fecha_str
        fecha_ymd = _dtp.strptime(fecha_str, '%d/%m/%Y').strftime('%Y-%m-%d')
    cur.execute(
        "SELECT cliente, obra, operarios, albaranes, material_stock, devolucion_almacen, descripcion, terminado, tiempo_restante, verificaciones_finalizacion "
        "FROM partes WHERE fecha IN (%s, %s) ORDER BY id ASC",
        (fecha_dmy, fecha_ymd)
    )
    partes = cur.fetchall()
    cur.close(); conn.close()

    AZUL       = colors.HexColor('#1a3a5c')
    AZUL_CLARO = colors.HexColor('#2e5c8a')
    VERDE      = colors.HexColor('#27ae60')
    NARANJA    = colors.HexColor('#e67e22')
    GRIS       = colors.HexColor('#f5f5f5')
    W          = 17 * cm   # ancho útil
    COL_L      = 3.5 * cm
    COL_R      = W - COL_L

    lbl_style = ParagraphStyle('lbl', fontName='Helvetica-Bold', fontSize=9,
        textColor=AZUL, leading=12)
    val_style  = ParagraphStyle('val', fontName='Helvetica', fontSize=9, leading=12)
    tit_style  = ParagraphStyle('tit', fontName='Helvetica-Bold', fontSize=10,
        textColor=colors.white, leading=13)
    est_style  = ParagraphStyle('est', fontName='Helvetica-Bold', fontSize=9,
        textColor=colors.white, alignment=TA_CENTER, leading=12)
    head_style = ParagraphStyle('head', fontName='Helvetica-Bold', fontSize=16,
        textColor=AZUL, alignment=TA_CENTER)
    sub_style  = ParagraphStyle('sub', fontName='Helvetica', fontSize=10,
        textColor=colors.grey, alignment=TA_CENTER)

    buffer = _io.BytesIO()
    doc = SimpleDocTemplate(buffer, pagesize=A4,
        rightMargin=2*cm, leftMargin=2*cm, topMargin=2*cm, bottomMargin=2*cm)
    elements = []

    # ── Cabecera documento ──────────────────────────────────────────────────
    LOGO_PATH = _os.path.join(_os.path.dirname(__file__), 'logo.jpg')
    from reportlab.platypus import Image as RLImage2
    if _os.path.exists(LOGO_PATH):
        _lw = 3.5 * cm
        _lh = _lw / (1024/219)
        logo = RLImage2(LOGO_PATH, width=_lw, height=_lh)
    else:
        logo = Paragraph('INSTAPALMA', head_style)

    fecha_fmt = fecha_dmy
    cab_tbl = Table([[logo, Paragraph('PARTE DIARIO', head_style)]], colWidths=[4.5*cm, 12.5*cm])
    cab_tbl.setStyle(TableStyle([('VALIGN',(0,0),(-1,-1),'MIDDLE'),
        ('LEFTPADDING',(0,0),(-1,-1),0),('RIGHTPADDING',(0,0),(-1,-1),0)]))
    elements.append(cab_tbl)
    elements.append(Paragraph(fecha_fmt, sub_style))
    elements.append(HRFlowable(width='100%', thickness=2, color=AZUL, spaceAfter=8))

    if not partes:
        elements.append(Spacer(1, 1*cm))
        elements.append(Paragraph('No hay partes registrados para esta fecha.', sub_style))
    else:
        for p in partes:
            cliente, obra, operarios, albaranes, material_stock, devolucion_almacen, descripcion, terminado, tiempo_restante, verificaciones_raw = p

            # Normalizar valores vacíos
            def _v(x): return (x or '').strip()
            cliente     = _v(cliente)
            obra        = _v(obra)
            operarios   = _v(operarios)
            albaranes   = _v(albaranes)
            mat_stock   = _v(material_stock)
            dev_alm     = _v(devolucion_almacen)
            descripcion = _v(descripcion)
            terminado   = _v(terminado).upper()
            t_restante  = _v(tiempo_restante)
            verificaciones_cierre = leer_verificaciones_cierre({'verificaciones_finalizacion': verificaciones_raw})

            # Título tarjeta: OBRA (CLIENTE)
            titulo_txt = obra.upper()
            if cliente:
                titulo_txt += f' ({cliente.upper()})'

            # Encabezado azul
            enc = Table([[Paragraph(titulo_txt, tit_style)]], colWidths=[W])
            enc.setStyle(TableStyle([
                ('BACKGROUND',(0,0),(-1,-1),AZUL),
                ('PADDING',(0,0),(-1,-1),7),
                ('TOPPADDING',(0,0),(-1,-1),5),
                ('BOTTOMPADDING',(0,0),(-1,-1),5),
            ]))
            elements.append(enc)

            # Filas de contenido
            filas = []
            if operarios:
                filas.append([Paragraph('OPERARIOS', lbl_style), Paragraph(operarios, val_style)])
            if descripcion:
                filas.append([Paragraph('TRABAJOS', lbl_style), Paragraph(descripcion, val_style)])
            if mat_stock and normalizar(mat_stock) not in ('ninguno','no',''):
                filas.append([Paragraph('MATERIAL STOCK', lbl_style), Paragraph(mat_stock, val_style)])
            if albaranes and normalizar(albaranes) not in ('ninguno','no',''):
                filas.append([Paragraph('ALBARANES', lbl_style), Paragraph(albaranes, val_style)])
            if dev_alm and normalizar(dev_alm) not in ('ninguno','no','n',''):
                dev_texto = f"{dev_alm}<br/>Obra de procedencia: {obra}"
                filas.append([Paragraph('DEV. ALMACÉN', lbl_style), Paragraph(dev_texto, val_style)])
            if verificaciones_cierre:
                cierre_html = '<br/>'.join(
                    f"{item['etiqueta']}: {verificaciones_cierre[item['clave']]}"
                    for item in COMPROBACIONES_CIERRE_PARTE if item['clave'] in verificaciones_cierre
                )
                filas.append([Paragraph('COMPROBACIONES FINALES', lbl_style), Paragraph(cierre_html, val_style)])

            if filas:
                t_body = Table(filas, colWidths=[COL_L, COL_R])
                t_body.setStyle(TableStyle([
                    ('GRID',(0,0),(-1,-1),0.5,colors.lightgrey),
                    ('PADDING',(0,0),(-1,-1),6),
                    ('VALIGN',(0,0),(-1,-1),'TOP'),
                    ('ROWBACKGROUNDS',(0,0),(-1,-1),[colors.white, GRIS]),
                    ('FONTSIZE',(0,0),(-1,-1),9),
                ]))
                elements.append(t_body)

            # Estado
            if terminado in ('SÍ','SI','S','YES','TERMINADO','TRUE','1'):
                est_color = VERDE
                est_texto = 'ESTADO: TERMINADO'
            else:
                est_color = AZUL_CLARO
                sufijo = f' — Tiempo restante: {t_restante}' if t_restante and normalizar(t_restante) not in ('ninguno','no','') else ''
                est_texto = f'ESTADO: EN CURSO{sufijo}'

            t_est = Table([[Paragraph(est_texto, est_style)]], colWidths=[W])
            t_est.setStyle(TableStyle([
                ('BACKGROUND',(0,0),(-1,-1),est_color),
                ('PADDING',(0,0),(-1,-1),5),
                ('ALIGN',(0,0),(-1,-1),'CENTER'),
            ]))
            elements.append(t_est)
            elements.append(Spacer(1, 0.5*cm))

    # Pie
    pie_style = ParagraphStyle('pie', fontSize=7, textColor=colors.grey, alignment=TA_CENTER)
    elements.append(HRFlowable(width='100%', thickness=0.5, color=colors.lightgrey, spaceAfter=4))
    elements.append(Paragraph(f'Instapalma · Parte Diario {fecha_fmt} · Generado {_dt.now().strftime("%d/%m/%Y %H:%M")}', pie_style))

    doc.build(elements)
    return buffer.getvalue()

def generar_pdf(datos):
    """Genera el PDF del parte y devuelve los bytes."""
    buffer = io.BytesIO()
    doc = SimpleDocTemplate(buffer, pagesize=A4,
        rightMargin=2*cm, leftMargin=2*cm, topMargin=2*cm, bottomMargin=2*cm)

    elements = []
    AZUL = colors.HexColor('#1a3a5c')
    GRIS = colors.HexColor('#f5f5f5')

    titulo_style = ParagraphStyle('titulo', fontSize=20, textColor=AZUL,
        alignment=TA_CENTER, spaceAfter=4, fontName='Helvetica-Bold')
    sub_style = ParagraphStyle('sub', fontSize=10, textColor=colors.grey,
        alignment=TA_CENTER, spaceAfter=16)
    sec_style = ParagraphStyle('sec', fontSize=9, textColor=colors.white,
        backColor=AZUL, fontName='Helvetica-Bold', spaceAfter=0, spaceBefore=6, borderPad=4)
    pie_style = ParagraphStyle('pie', fontSize=7, textColor=colors.grey, alignment=TA_CENTER)

    # Cabecera con logo
    import os as _os
    LOGO_PATH = _os.path.join(_os.path.dirname(__file__), 'logo.jpg')
    if _os.path.exists(LOGO_PATH):
        _logo_ratio = 1024 / 219
        _logo_w = 4 * cm
        _logo_h = _logo_w / _logo_ratio
        logo_img = RLImage(LOGO_PATH, width=_logo_w, height=_logo_h)
    else:
        logo_img = Paragraph("INSTAPALMA", titulo_style)
    cab_title = ParagraphStyle('cab_title', fontName='Helvetica-Bold', fontSize=16,
        textColor=AZUL, alignment=1, leading=20)
    cab = Table([[logo_img, Paragraph('PARTE DE TRABAJO', cab_title)]], colWidths=[5*cm, 12*cm])
    cab.setStyle(TableStyle([
        ('VALIGN', (0,0), (-1,-1), 'MIDDLE'),
        ('LEFTPADDING', (0,0), (-1,-1), 0),
        ('RIGHTPADDING', (0,0), (-1,-1), 0),
    ]))
    elements.append(cab)
    elements.append(HRFlowable(width="100%", thickness=2, color=AZUL, spaceAfter=6))
    elements.append(Spacer(1, 0.2*cm))

    # Cabecera — solo fecha
    t_cab = Table([['Fecha', datos['fecha']]],
        colWidths=[3*cm, 14*cm])
    t_cab.setStyle(TableStyle([
        ('BACKGROUND', (0,0), (0,-1), GRIS),
        ('FONTNAME', (0,0), (0,-1), 'Helvetica-Bold'),
        ('FONTSIZE', (0,0), (-1,-1), 9),
        ('TEXTCOLOR', (0,0), (0,-1), AZUL),
        ('GRID', (0,0), (-1,-1), 0.5, colors.lightgrey),
        ('PADDING', (0,0), (-1,-1), 6),
    ]))
    elements.append(t_cab)
    elements.append(Spacer(1, 0.3*cm))

    # Cliente y Obra
    t_obra = Table([
        ['Cliente', datos['cliente']],
        ['Obra', datos['obra']],
    ], colWidths=[3*cm, 14*cm])
    t_obra.setStyle(TableStyle([
        ('BACKGROUND', (0,0), (0,-1), AZUL),
        ('TEXTCOLOR', (0,0), (0,-1), colors.white),
        ('FONTNAME', (0,0), (0,-1), 'Helvetica-Bold'),
        ('FONTSIZE', (0,0), (-1,-1), 10),
        ('GRID', (0,0), (-1,-1), 0.5, colors.lightgrey),
        ('PADDING', (0,0), (-1,-1), 7),
        ('ROWBACKGROUNDS', (1,0), (1,-1), [colors.white, GRIS]),
    ]))
    elements.append(t_obra)
    elements.append(Spacer(1, 0.3*cm))

    # Operarios
    elements.append(Paragraph("OPERARIOS Y HORAS", sec_style))
    ops_rows = [['Operario', 'Horas']]
    for linea in datos['operarios'].split('\n'):
        linea = linea.strip()
        if not linea:
            continue
        # Separadores: —, -, :, o patrón "NOMBRE Xh" al final
        import re as _re
        m = _re.match(r'^(.+?)\s*[—\-:]\s*(\d[\d.,]*\s*h(?:oras?|rs?)?)$', linea, _re.IGNORECASE)
        if not m:
            m = _re.match(r'^(.+?)\s+(\d[\d.,]*\s*h(?:oras?|rs?)?)$', linea, _re.IGNORECASE)
        if m:
            ops_rows.append([m.group(1).strip(), m.group(2).strip()])
        else:
            ops_rows.append([linea, ''])
    t_ops = Table(ops_rows, colWidths=[13*cm, 4*cm])
    t_ops.setStyle(TableStyle([
        ('BACKGROUND', (0,0), (-1,0), AZUL),
        ('TEXTCOLOR', (0,0), (-1,0), colors.white),
        ('FONTNAME', (0,0), (-1,0), 'Helvetica-Bold'),
        ('FONTSIZE', (0,0), (-1,-1), 9),
        ('GRID', (0,0), (-1,-1), 0.5, colors.lightgrey),
        ('PADDING', (0,0), (-1,-1), 6),
        ('ROWBACKGROUNDS', (0,1), (-1,-1), [colors.white, GRIS]),
        ('ALIGN', (1,0), (1,-1), 'CENTER'),
    ]))
    elements.append(t_ops)
    elements.append(Spacer(1, 0.3*cm))

    # Albaranes — una sola columna
    elements.append(Paragraph("ALBARANES", sec_style))
    alb_texto = datos.get('albaranes', '')
    if normalizar(alb_texto) in ['ninguno', 'no', ''] or not alb_texto:
        alb_contenido = '—'
    else:
        alb_contenido = alb_texto.strip()
    t_alb = Table([['Albaranes'], [alb_contenido]], colWidths=[17*cm])
    t_alb.setStyle(TableStyle([
        ('BACKGROUND', (0,0), (-1,0), AZUL),
        ('TEXTCOLOR', (0,0), (-1,0), colors.white),
        ('FONTNAME', (0,0), (-1,0), 'Helvetica-Bold'),
        ('FONTSIZE', (0,0), (-1,-1), 9),
        ('GRID', (0,0), (-1,-1), 0.5, colors.lightgrey),
        ('PADDING', (0,0), (-1,-1), 6),
        ('BACKGROUND', (0,1), (-1,-1), colors.white),
    ]))
    elements.append(t_alb)
    elements.append(Spacer(1, 0.3*cm))

    # Material de stock
    elements.append(Paragraph("MATERIAL DE STOCK", sec_style))
    mat = datos.get('material_stock', 'Ninguno')
    if normalizar(mat) == 'ninguno' or not mat:
        mat_rows = [['Cantidad', 'Material / Concepto'], ['—', '—']]
    else:
        import re as _re
        def _parse_linea_mat(linea):
            linea = linea.strip().lstrip('•-–*').strip()
            if not linea:
                return None
            # Separador explícito — o -
            for sep in ['—', ' – ']:
                if sep in linea:
                    parts = linea.split(sep, 1)
                    a, b = parts[0].strip(), parts[1].strip()
                    # Decidir qué lado es cantidad
                    if _re.match(r'^[\d,.]+', a) and not _re.match(r'^[\d,.]+', b):
                        return (a, b)
                    elif _re.match(r'^[\d,.]+', b) and not _re.match(r'^[\d,.]+', a):
                        return (b, a)
                    return (a, b)
            # Cantidad al inicio: "5m cable", "2 ud pulsador", "1,5 kg tubo"
            m = _re.match(
                r'^([\d,.]+\s*(?:m|ml|cm|mm|kg|g|ud|uds|u|unid|unidades|pcs|piezas|bobinas|rollos|cajas|caja|l|litros|h|horas|sacos|barras|tubos|m²|m2|metros|rollo|bobina|juego|juegos|jgo)?)\.?\s+(?:de\s+)?(.+)',
                linea, _re.IGNORECASE)
            if m and m.group(2).strip():
                return (m.group(1).strip(), m.group(2).strip())
            # Cantidad al final: "cable 2.5mm² 20m"
            m2 = _re.search(
                r'^(.+?)\s+([\d,.]+\s*(?:m|ml|cm|mm|kg|g|ud|uds|u|unid|unidades|pcs|piezas|bobinas|rollos|cajas|caja|l|litros|h|horas|sacos|barras|tubos|m²|m2|metros)\.?)\s*$',
                linea, _re.IGNORECASE)
            if m2:
                return (m2.group(2).strip(), m2.group(1).strip())
            # Sin cantidad reconocible — concepto solo
            return ('', linea)
        # Admitir tanto saltos de línea como ; como separador
        lineas_raw = []
        for seg in mat.replace('\n', ';').split(';'):
            seg = seg.strip()
            if seg:
                lineas_raw.append(seg)
        mat_rows = [['Cantidad', 'Material / Concepto']]
        for linea in lineas_raw:
            parsed = _parse_linea_mat(linea)
            if parsed:
                mat_rows.append([parsed[0], parsed[1]])
    t_mat = Table(mat_rows, colWidths=[3*cm, 14*cm])
    t_mat.setStyle(TableStyle([
        ('BACKGROUND', (0,0), (-1,0), AZUL),
        ('TEXTCOLOR', (0,0), (-1,0), colors.white),
        ('FONTNAME', (0,0), (-1,0), 'Helvetica-Bold'),
        ('FONTSIZE', (0,0), (-1,-1), 9),
        ('GRID', (0,0), (-1,-1), 0.5, colors.lightgrey),
        ('PADDING', (0,0), (-1,-1), 6),
        ('ROWBACKGROUNDS', (0,1), (-1,-1), [colors.white, GRIS]),
    ]))
    elements.append(t_mat)
    elements.append(Spacer(1, 0.3*cm))

    # Devolución a almacén, asociada explícitamente a la obra del parte.
    elements.append(Paragraph("DEVOLUCION A ALMACEN", sec_style))
    dev = datos.get('devolucion_almacen', 'Ninguno')
    if normalizar(dev) not in ('ninguno','no','n',''):
        from xml.sax.saxutils import escape as _xml_escape
        obra_devolucion_style = ParagraphStyle('obra_devolucion', fontSize=9, textColor=AZUL, fontName='Helvetica-Bold', spaceAfter=4)
        elements.append(Paragraph(
            f"Obra de procedencia: {_xml_escape(str(datos.get('obra') or 'sin indicar'))}",
            obra_devolucion_style
        ))
    if normalizar(dev) in ('ninguno','no','n','') or not dev:
        dev_rows = [['Cantidad', 'Material / Concepto'], ['—', '—']]
    else:
        import re as _re
        def _parse_linea_mat(linea):
            linea = linea.strip().lstrip('•-–*').strip()
            if not linea:
                return None
            # Separador explícito — o -
            for sep in ['—', ' – ']:
                if sep in linea:
                    parts = linea.split(sep, 1)
                    a, b = parts[0].strip(), parts[1].strip()
                    # Decidir qué lado es cantidad
                    if _re.match(r'^[\d,.]+', a) and not _re.match(r'^[\d,.]+', b):
                        return (a, b)
                    elif _re.match(r'^[\d,.]+', b) and not _re.match(r'^[\d,.]+', a):
                        return (b, a)
                    return (a, b)
            # Cantidad al inicio: "5m cable", "2 ud pulsador", "1,5 kg tubo"
            m = _re.match(
                r'^([\d,.]+\s*(?:m|ml|cm|mm|kg|g|ud|uds|u|unid|unidades|pcs|piezas|bobinas|rollos|cajas|caja|l|litros|h|horas|sacos|barras|tubos|m²|m2|metros|rollo|bobina|juego|juegos|jgo)?)\.?\s+(?:de\s+)?(.+)',
                linea, _re.IGNORECASE)
            if m and m.group(2).strip():
                return (m.group(1).strip(), m.group(2).strip())
            # Cantidad al final: "cable 2.5mm² 20m"
            m2 = _re.search(
                r'^(.+?)\s+([\d,.]+\s*(?:m|ml|cm|mm|kg|g|ud|uds|u|unid|unidades|pcs|piezas|bobinas|rollos|cajas|caja|l|litros|h|horas|sacos|barras|tubos|m²|m2|metros)\.?)\s*$',
                linea, _re.IGNORECASE)
            if m2:
                return (m2.group(2).strip(), m2.group(1).strip())
            # Sin cantidad reconocible — concepto solo
            return ('', linea)
        # Admitir tanto saltos de línea como ; como separador
        lineas_raw = []
        for seg in dev.replace('\n', ';').split(';'):
            seg = seg.strip()
            if seg:
                lineas_raw.append(seg)
        dev_rows = [['Cantidad', 'Material / Concepto']]
        for linea in lineas_raw:
            parsed = _parse_linea_mat(linea)
            if parsed:
                dev_rows.append([parsed[0], parsed[1]])
    t_dev = Table(dev_rows, colWidths=[3*cm, 14*cm])
    t_dev.setStyle(TableStyle([
        ('BACKGROUND', (0,0), (-1,0), colors.HexColor('#e65100')),
        ('TEXTCOLOR', (0,0), (-1,0), colors.white),
        ('FONTNAME', (0,0), (-1,0), 'Helvetica-Bold'),
        ('FONTSIZE', (0,0), (-1,-1), 9),
        ('GRID', (0,0), (-1,-1), 0.5, colors.lightgrey),
        ('PADDING', (0,0), (-1,-1), 6),
        ('ROWBACKGROUNDS', (0,1), (-1,-1), [colors.white, GRIS]),
    ]))
    elements.append(t_dev)
    elements.append(Spacer(1, 0.3*cm))

    # Descripción
    elements.append(Paragraph("DESCRIPCION DE TRABAJOS", sec_style))
    t_desc = Table([[datos.get('descripcion', '')]], colWidths=[17*cm])
    t_desc.setStyle(TableStyle([
        ('FONTSIZE', (0,0), (-1,-1), 10),
        ('GRID', (0,0), (-1,-1), 0.5, colors.lightgrey),
        ('PADDING', (0,0), (-1,-1), 8),
        ('BACKGROUND', (0,0), (-1,-1), colors.white),
        ('MINROWHEIGHT', (0,0), (-1,-1), 60),
        ('VALIGN', (0,0), (-1,-1), 'TOP'),
    ]))
    elements.append(t_desc)
    elements.append(Spacer(1, 0.3*cm))

    # Comprobaciones de cierre, solo para trabajos marcados como terminados.
    verificaciones_cierre = leer_verificaciones_cierre(datos)
    if verificaciones_cierre:
        elements.append(Paragraph("COMPROBACIONES FINALES", sec_style))
        filas_cierre = [['Comprobación', 'Resultado']]
        filas_cierre.extend([
            [item['etiqueta'], verificaciones_cierre[item['clave']]]
            for item in COMPROBACIONES_CIERRE_PARTE if item['clave'] in verificaciones_cierre
        ])
        tabla_cierre = Table(filas_cierre, colWidths=[12*cm, 5*cm], repeatRows=1)
        tabla_cierre.setStyle(TableStyle([
            ('BACKGROUND', (0,0), (-1,0), AZUL),
            ('TEXTCOLOR', (0,0), (-1,0), colors.white),
            ('FONTNAME', (0,0), (-1,0), 'Helvetica-Bold'),
            ('FONTSIZE', (0,0), (-1,-1), 9),
            ('GRID', (0,0), (-1,-1), 0.5, colors.lightgrey),
            ('PADDING', (0,0), (-1,-1), 6),
            ('ROWBACKGROUNDS', (0,1), (-1,-1), [colors.white, GRIS]),
        ]))
        elements.append(tabla_cierre)
        elements.append(Spacer(1, 0.3*cm))

    # Estado del trabajo
    terminado = datos.get('terminado', '')
    tiempo_restante = datos.get('tiempo_restante', '')
    estado_texto = 'TERMINADO ✓' if normalizar(terminado) in ['sí','si'] else f'EN CURSO — Tiempo restante: {tiempo_restante}'
    VERDE = colors.HexColor('#2e7d32')
    NARANJA = colors.HexColor('#e65100')
    color_estado = VERDE if normalizar(terminado) in ['sí','si'] else NARANJA
    t_estado = Table([[f'ESTADO: {estado_texto}']], colWidths=[17*cm])
    t_estado.setStyle(TableStyle([
        ('BACKGROUND', (0,0), (-1,-1), color_estado),
        ('TEXTCOLOR', (0,0), (-1,-1), colors.white),
        ('FONTNAME', (0,0), (-1,-1), 'Helvetica-Bold'),
        ('FONTSIZE', (0,0), (-1,-1), 11),
        ('ALIGN', (0,0), (-1,-1), 'CENTER'),
        ('PADDING', (0,0), (-1,-1), 8),
    ]))
    elements.append(t_estado)

    if datos.get('_firma'):
        try:
            import firma_cliente as _firma
            elements.append(Spacer(1, 0.4*cm))
            elements.append(_firma.flowable_pdf(datos['_firma']))
        except Exception as _e_firma_pdf:
            print(f"Error añadiendo la firma al PDF: {_e_firma_pdf}", flush=True)

    elements.append(Spacer(1, 1*cm))
    elements.append(HRFlowable(width="100%", thickness=0.5, color=colors.lightgrey))
    elements.append(Paragraph(
        f"Generado el {datetime.now().strftime('%d/%m/%Y %H:%M')} — Instapalma",
        pie_style))

    doc.build(elements)
    buffer.seek(0)
    return buffer.read()

def enviar_email_gmail(datos, numero_operario, pdf_bytes=None):
    """Envía el parte por email con el PDF adjunto usando SMTP + Gmail App Password."""
    import smtplib
    from email.mime.multipart import MIMEMultipart
    from email.mime.text import MIMEText
    from email.mime.base import MIMEBase
    from email import encoders

    user     = os.environ.get('GMAIL_USER', '')
    password = os.environ.get('GMAIL_APP_PASSWORD', '')
    if not user or not password:
        print("GMAIL no configurado")
        return False
    try:
        destinatarios = ['alberto@adpb.es', 'adm2@adpb.es']
        ops   = datos.get('operarios', 'Ninguno')
        term  = datos.get('terminado', '-')
        trem  = datos.get('tiempo_restante', '')
        estado = f"✅ Terminado" if 'í' in term.lower() or term.lower()=='si' else f"🔄 No terminado — {trem}"
        cierre = texto_verificaciones_cierre(datos)
        bloque_cierre = f"Comprobaciones finales:\n{cierre}\n" if cierre else ''

        msg = MIMEMultipart()
        msg['From']    = user
        msg['To']      = ', '.join(destinatarios)
        msg['Subject'] = f"Parte {datos.get('numero_parte')} — {datos.get('cliente')} | {datos.get('obra')} | {datos.get('fecha')}"

        cuerpo = (
            f"Parte de trabajo confirmado.\n\n"
            f"Nº Parte: {datos.get('numero_parte')}\n"
            f"Fecha: {datos.get('fecha')}\n"
            f"Cliente: {datos.get('cliente')}\n"
            f"Obra: {datos.get('obra')}\n"
            f"Operarios:\n{ops}\n"
            f"Albaranes: {datos.get('albaranes','Ninguno')}\n"
            f"Material stock: {datos.get('material_stock','Ninguno')}\n"
            f"Devolución a almacén: {texto_devolucion_material(datos)}\n"
            f"Descripción: {datos.get('descripcion','-')}\n"
            f"Estado: {estado}\n"
            f"{bloque_cierre}\n"
            f"Adjunto el PDF del parte."
        )
        msg.attach(MIMEText(cuerpo, 'plain', 'utf-8'))

        if pdf_bytes:
            part = MIMEBase('application', 'pdf')
            part.set_payload(pdf_bytes)
            encoders.encode_base64(part)
            fecha_pdf = datos.get('fecha', '').replace('/', '-').replace(' ', '')
            obra_pdf = limpiar_nombre_archivo(datos.get('obra', 'obra'))
            ops_raw = datos.get('operarios', '')
            ops_lista = [limpiar_nombre_archivo(l.split('—')[0].split('-')[0].strip().split()[0]) for l in ops_raw.split('\n') if l.strip()]
            ops_pdf = '-'.join(ops_lista) if ops_lista else 'OPERARIOS'
            nombre_pdf = f"{fecha_pdf}-{obra_pdf}-{ops_pdf}.pdf"
            part.add_header('Content-Disposition', f'attachment; filename="{nombre_pdf}"')
            msg.attach(part)

        with smtplib.SMTP('smtp.gmail.com', 587, timeout=15) as server:
            server.ehlo()
            server.starttls()
            server.login(user, password)
            server.sendmail(user, destinatarios, msg.as_bytes())
        print("Email enviado OK")
        return True
    except Exception as e:
        print(f"Error enviando email: {e}")
        return False

def enviar_email_con_pdf(destinatario, asunto, cuerpo, pdf_bytes, nombre_pdf):
    """Envía un email con PDF adjunto vía Gmail SMTP."""
    import smtplib
    from email.mime.multipart import MIMEMultipart
    from email.mime.text import MIMEText
    from email.mime.base import MIMEBase
    from email import encoders
    GMAIL_USER_L = os.environ.get('GMAIL_USER', '')
    GMAIL_PASS_L = os.environ.get('GMAIL_APP_PASSWORD', '')
    if not GMAIL_USER_L or not GMAIL_PASS_L:
        print("Email no configurado")
        return
    msg_email = MIMEMultipart()
    msg_email['From'] = GMAIL_USER_L
    destinatarios = destinatario if isinstance(destinatario, (list, tuple, set)) else [destinatario]
    destinatarios = [str(d).strip() for d in destinatarios if str(d).strip()]
    msg_email['To'] = ', '.join(destinatarios)
    msg_email['Subject'] = asunto
    msg_email.attach(MIMEText(cuerpo, 'plain', 'utf-8'))
    part = MIMEBase('application', 'octet-stream')
    part.set_payload(pdf_bytes)
    encoders.encode_base64(part)
    part.add_header('Content-Disposition', f'attachment; filename="{nombre_pdf}"')
    msg_email.attach(part)
    with smtplib.SMTP_SSL('smtp.gmail.com', 465) as server:
        server.login(GMAIL_USER_L, GMAIL_PASS_L)
        server.sendmail(GMAIL_USER_L, destinatarios, msg_email.as_string())
    print(f"Email enviado OK a {', '.join(destinatarios)}: {asunto}")
    return True


def enviar_whatsapp(destino, mensaje, media_url=None):
    # Reintento único para evitar perder avisos por un fallo transitorio de
    # Twilio/WhatsApp. Si la ventana de 24 h está cerrada, usa la plantilla
    # aprobada de confirmación de partes con el PDF adjunto.
    import time as _time
    import json as _json
    import re as _re_wa
    from twilio.rest import Client
    destino = destino.strip()
    if destino.startswith('whatsapp:'):
        num = destino[len('whatsapp:'):].strip().lstrip('+')
        destino = f'whatsapp:+{num}'
    else:
        destino = 'whatsapp:+' + destino.strip().lstrip('+')
    kwargs = dict(from_=TWILIO_WA_NUMBER, to=destino, body=mensaje)
    if media_url:
        kwargs['media_url'] = [media_url]

    def _enviar_plantilla_parte(client):
        if not media_url or '/partes/' not in str(media_url):
            return False
        _id_match = _re_wa.search(r'/partes/(\d+)/pdf(?:\.pdf)?', str(media_url))
        if not _id_match:
            return False
        _fecha = 'Fecha no indicada'
        _m = _re_wa.search(r'(?:📄\s*\*?Parte\*?\s*[—-]\s*|📅\s*)([^\n]+)', str(mensaje))
        if _m: _fecha = _m.group(1).strip()
        _operario = 'Equipo Instapalma'
        _m = _re_wa.search(r'👷\s*([^\n]+)', str(mensaje))
        if _m: _operario = _m.group(1).strip()
        _obra = 'Instapalma'
        _m = _re_wa.search(r'🔨\s*([^\n]+)', str(mensaje))
        if _m: _obra = _m.group(1).strip()
        _estado = 'Ver PDF adjunto'
        _m = _re_wa.search(r'🏁\s*([^\n]+)', str(mensaje))
        if _m: _estado = _m.group(1).strip()
        _vars = _json.dumps({
            '1': _fecha, '2': _operario, '3': _obra,
            '4': _estado, '5': f'{_id_match.group(1)}/pdf.pdf'
        }, ensure_ascii=False)
        client.messages.create(
            from_=TWILIO_WA_NUMBER, to=destino,
            content_sid=TWILIO_PARTES_TEMPLATE_SID,
            content_variables=_vars
        )
        print(f"WA plantilla de parte enviada a {destino}")
        return True

    def _enviar_plantilla_vacaciones(client):
        _m_id = _re_wa.search(r'SOLICITUD DE VACACIONES\s*#(\d+)', str(mensaje), _re_wa.IGNORECASE)
        if not _m_id:
            return False
        _m_op = _re_wa.search(r'👷\s*([^\n]+)', str(mensaje))
        _m_fechas = _re_wa.search(r'Del\s+(.+?)\s+al\s+(.+?)(?:\n|$)', str(mensaje), _re_wa.IGNORECASE)
        _m_dias = _re_wa.search(r'📆\s*([^\n]+)', str(mensaje))
        _vars = _json.dumps({
            '1': _m_id.group(1),
            '2': (_m_op.group(1).strip() if _m_op else 'Operario'),
            '3': (_m_fechas.group(1).strip() if _m_fechas else 'Fecha no indicada'),
            '4': (_m_fechas.group(2).strip() if _m_fechas else 'Fecha no indicada'),
            '5': (_m_dias.group(1).replace('días laborables','').strip() if _m_dias else 'No indicado'),
        }, ensure_ascii=False)
        client.messages.create(
            from_=TWILIO_WA_NUMBER, to=destino,
            content_sid=TWILIO_VACACIONES_TEMPLATE_SID,
            content_variables=_vars
        )
        print(f"WA plantilla de vacaciones enviada a {destino}")
        return True

    _es_vacaciones = 'SOLICITUD DE VACACIONES' in str(mensaje).upper()

    for _intento in range(2):
        try:
            client = Client(TWILIO_ACCOUNT_SID, TWILIO_AUTH_TOKEN)
            _created = client.messages.create(**kwargs)
            # Twilio puede aceptar el envío como "queued" y marcarlo como
            # undelivered (63016) bastante después de crear el mensaje. No
            # bloqueamos el webhook: vigilamos el SID en segundo plano y
            # activamos la plantilla aprobada si el rechazo aparece después.
            if (media_url and '/partes/' in str(media_url)) or _es_vacaciones:
                def _usar_plantilla_fallback():
                    return _enviar_plantilla_parte(client) if (media_url and '/partes/' in str(media_url)) else _enviar_plantilla_vacaciones(client)
                def _vigilar_entrega():
                    try:
                        for _ in range(12):  # hasta 60 s
                            _time.sleep(5)
                            _latest = client.messages(_created.sid).fetch()
                            _estado = str(getattr(_latest, 'status', ''))
                            if _estado in ('delivered', 'read', 'failed'):
                                if _estado == 'failed' and str(getattr(_latest, 'error_code', '')) == '63016':
                                    _usar_plantilla_fallback()
                                return
                            if _estado == 'undelivered':
                                if str(getattr(_latest, 'error_code', '')) == '63016':
                                    _usar_plantilla_fallback()
                                return
                    except Exception as _watch_exc:
                        print(f"Error vigilando entrega WA {_created.sid}: {_watch_exc}", flush=True)
                import threading as _threading
                _threading.Thread(target=_vigilar_entrega, daemon=True).start()
            print(f"WA enviado OK a {destino}")
            return
        except Exception as e:
            # 63016 = ventana de atención de WhatsApp cerrada. En ese caso
            # enviamos la plantilla aprobada, que sí permite iniciar sesión.
            if str(getattr(e, 'code', '')) == '63016':
                try:
                    _client_tpl = Client(TWILIO_ACCOUNT_SID, TWILIO_AUTH_TOKEN)
                    _ok_tpl = (_enviar_plantilla_vacaciones(_client_tpl) if _es_vacaciones
                               else _enviar_plantilla_parte(_client_tpl))
                    if _ok_tpl:
                        return
                except Exception as _e_tpl:
                    print(f"Error plantilla WA fallback: {_e_tpl}", flush=True)
                print(f"Ventana WA cerrada para {destino}; no se pudo enviar plantilla", flush=True)
                return
            if _intento == 0:
                print(f"Error WA (reintentando): {e}", flush=True)
                _time.sleep(2)
            else:
                print(f"Error WA definitivo: {e}", flush=True)

PREGUNTA_FIRMA_CLIENTE = (
    "✍️ ¿Este parte necesita *firma del cliente*?\n\n"
    "Responde *SÍ* o *NO*.\n"
    "_Si dices SÍ, al enviar el parte te mando un enlace para que el cliente firme en tu móvil._"
)


def generar_resumen(datos):
    # WhatsApp limita el cuerpo de cada mensaje a 1600 caracteres. La vista
    # previa se compacta para que el bot siempre pueda continuar; el PDF y el
    # parte guardado conservan el contenido completo.
    def _corto(valor, limite):
        texto = str(valor if valor not in (None, '') else '-')
        return texto if len(texto) <= limite else texto[:limite - 1].rstrip() + '…'
    ops  = _corto(datos.get('operarios', 'Ninguno'), 180)
    albs = _corto(datos.get('albaranes', 'Ninguno'), 100)
    mat  = _corto(datos.get('material_stock', 'Ninguno'), 180)
    dev  = _corto(texto_devolucion_material(datos), 150)
    desc = _corto(datos.get('descripcion', '-'), 280)
    term = datos.get('terminado', '-')
    trem = _corto(datos.get('tiempo_restante', ''), 90)
    linea_term = f"✅ Sí" if normalizar(term) in ['si','sí'] else f"🔄 No — {trem}" if trem else f"🔄 No"
    cierre = texto_verificaciones_cierre(datos)
    bloque_cierre = f"🧾 *Comprobaciones finales:*\n{cierre}\n" if cierre else ''
    linea_firma = f"✍️ Firma del cliente: {datos['firma_cliente']}\n" if datos.get('firma_cliente') else ''
    return (
        f"📋 *RESUMEN DEL PARTE*\n"
        f"━━━━━━━━━━━━━━━━━━━━\n"
        f"📅 Fecha: {datos['fecha']}\n"
        f"🏢 Cliente: {_corto(datos['cliente'], 80)}\n"
        f"🔨 Obra: {_corto(datos['obra'], 80)}\n"
        f"👷 Operarios:\n{ops}\n"
        f"📦 Albaranes: {albs}\n"
        f"🏗️ Material stock: {mat}\n"
        f"📦 Devolución almacén: {dev}\n"
        f"📝 Descripción: {desc}\n"
        f"🏁 Terminado: {linea_term}\n"
        f"{bloque_cierre}"
        f"{linea_firma}"
        f"━━━━━━━━━━━━━━━━━━━━\n"
        f"¿Es correcto? Responde *SÍ* para enviar o *NO* para cancelar."
    )

def finalizar_parte(numero, datos):
    # Partes que el operario marca con firma del cliente: se guardan, pero no se
    # envían (ni resumen ni PDF) hasta que el cliente firma; solo va el enlace.
    if datos.get('firma_cliente') == 'Sí':
        parte_id = guardar_parte(datos, numero)
        if parte_id:
            try:
                import firma_cliente as _firma
                _conn_f = get_db()
                try:
                    _url_firma = _firma.crear(_conn_f, parte_id)
                finally:
                    _conn_f.close()
                operario_wa = f"whatsapp:{numero}" if not numero.startswith("whatsapp:") else numero
                enviar_whatsapp(operario_wa,
                                "📝 *Parte guardado — pendiente de firma del cliente*\n"
                                "No se enviará hasta que el cliente firme.\n\n"
                                f"✍️ Abre este enlace y pásale el móvil al cliente:\n{_url_firma}\n\n"
                                "_Cuando firme, te llegará el PDF ya firmado._")
                borrar_estado(numero)
                return
            except Exception as _e_firma:
                print(f"Error creando enlace de firma del parte {parte_id}: {_e_firma}", flush=True)
        # Si no se pudo guardar o crear el enlace, se envía como siempre para no perder el parte.
        _enviar_parte(numero, datos, parte_id)
        borrar_estado(numero)
        return

    # Guardar en base de datos y obtener el ID para la URL del PDF
    parte_id = guardar_parte(datos, numero)
    _enviar_parte(numero, datos, parte_id)
    borrar_estado(numero)


def enviar_parte_firmado(parte_id, nombre_firma='', cargo_firma=''):
    """Cuando el cliente firma: envía el parte completo con el PDF ya firmado."""
    r = get_parte_by_id(parte_id)
    if not r:
        return
    datos = {
        'numero_parte': r[1], 'fecha': r[2], 'cliente': r[4] or '', 'obra': r[5] or '',
        'operarios': r[6] or 'Ninguno', 'albaranes': r[7] or 'Ninguno', 'material_stock': r[8] or 'Ninguno',
        'devolucion_almacen': r[9] or 'Ninguno', 'descripcion': r[10] or '-', 'terminado': r[11] or '',
        'tiempo_restante': r[12] or '', 'verificaciones_finalizacion': r[14] or '{}',
    }
    firma = f"✍️ Firmado por el cliente: {nombre_firma}{' (' + cargo_firma + ')' if cargo_firma else ''}"
    _enviar_parte(r[3] or '', datos, parte_id, linea_firma=firma)


def _enviar_parte(numero, datos, parte_id, linea_firma=''):
    ops  = datos.get('operarios', 'Ninguno')
    albs = datos.get('albaranes', 'Ninguno')
    mat  = datos.get('material_stock', 'Ninguno')
    dev  = texto_devolucion_material(datos)
    desc = datos.get('descripcion', '-')
    term = datos.get('terminado', '-')
    trem = datos.get('tiempo_restante', '')
    linea_term = f"Sí" if normalizar(term) in ['si','sí'] else f"No — {trem}" if trem else "No"
    cierre = texto_verificaciones_cierre(datos)
    bloque_cierre = f"🧾 Comprobaciones finales:\n{cierre}\n" if cierre else ''

    msg_supervisor = (
        f"📋 *PARTE DE TRABAJO*\n"
        f"━━━━━━━━━━━━━━━━━━━━\n"
        f"📅 {datos['fecha']}\n"
        f"📱 Operario: {nombre_operario(numero)}\n"
        f"🏢 Cliente: {datos['cliente']}\n"
        f"🔨 Obra: {datos['obra']}\n"
        f"👷 Operarios:\n{ops}\n"
        f"📦 Albaranes: {albs}\n"
        f"🏗️ Material stock: {mat}\n"
        f"📦 Devolución almacén: {dev}\n"
        f"📝 {desc}\n"
        f"🏁 Terminado: {linea_term}\n"
        f"{bloque_cierre}"
        f"{linea_firma + chr(10) if linea_firma else ''}"
        f"━━━━━━━━━━━━━━━━━━━━"
    )
    notify_supervisors(msg_supervisor)

    # Enviar PDF a tu WhatsApp y al operario
    BOT_URL = os.environ.get('RAILWAY_PUBLIC_DOMAIN', 'bot-production-66b8.up.railway.app')
    if parte_id:
        # La extensión explícita evita rechazos de WhatsApp al adjuntar el PDF.
        pdf_url = f"https://{BOT_URL}/partes/{parte_id}/pdf.pdf"
        import unicodedata as _ud
        def _clean(t):
            t2 = _ud.normalize('NFD', str(t))
            return ''.join(c for c in t2 if _ud.category(c) != 'Mn')
        caption = (
            f"📄 *Parte* — {datos['fecha']}\n"
            f"👷 {nombre_operario(numero)}\n"
            f"🏢 {_clean(datos['cliente'])} | 🔨 {_clean(datos['obra'])}\n"
            f"🏁 {linea_term}"
        )
        if linea_firma:
            caption += "\n✍️ Firmado por el cliente"
        notify_supervisors(caption, media_url=pdf_url)
        if numero:
            operario_wa = f"whatsapp:{numero}" if not numero.startswith("whatsapp:") else numero
            enviar_whatsapp(operario_wa,
                            ("✅ *Parte firmado por el cliente y enviado*\nAquí tienes tu copia en PDF:"
                             if linea_firma else "✅ *Parte confirmado*\nAquí tienes tu copia en PDF:"),
                            media_url=pdf_url)


MENSAJES_VEHICULO         = ['vehiculo', 'vehículo', 'coche', 'camion', 'camión', 'furgoneta', 'mantenimiento vehiculo']
MENSAJES_MANTENIMIENTO_GE = ['mantenimiento ge', 'mantto ge', 'ge tbsa', 'grupo electrogeno', 'grupo electrógeno', 'tbsa ge']
MENSAJES_MANTTO     = ['mantenimiento', 'mantto', 'grupo electrogeno', 'grupo electrógeno', 'generador', 'ge tbsa', 'tbsa']
LOCALIZACIONES_GE   = ['Spar Mederos', 'Spar El Paso', 'Spar Triana', 'Central de Servicios', 'Grupo Móvil', 'GE Áridos El Riachuelo']
CHECKLIST_GE = [
    'Nivel aceite', 'Nivel refrigerante', 'Nivel combustible',
    'Estado batería', 'Tensión batería', 'Cargador batería',
    'Bornes', 'Fugas',
    'Alarmas', 'Arranque auto', 'Parada auto',
    'Conmutación por fallo red', 'Prueba carga',
]
MEDICIONES_GE = [
    'L1-L2 (V)', 'L2-L3 (V)', 'L3-L1 (V)',
    'L1-N (V)', 'L2-N (V)', 'L3-N (V)',
    'Frecuencia (Hz)', 'I L1 (A)', 'I L2 (A)', 'I L3 (A)',
    'Temp. motor',
]

# Mantenimiento preventivo de instalaciones de baja tensión en supermercados TBSA.
# El orden y la redacción proceden de la ficha de mantenimiento entregada.
CHECKLIST_SUPERMERCADO = [
    ("Seguridad y documentación", [
        ("Esquemas unifilares actualizados o accesibles.", "check"),
        ("Acceso a cuadros libre, seguro y sin almacenamiento delante.", "check"),
        ("Envolventes, puertas, cerraduras y tapas en buen estado Y PUESTAS A TIERRA.", "check"),
        ("Señalización de riesgo eléctrico y de maniobra visible.", "check"),
        ("No hay cables, empalmes ni partes activas accesibles.", "check"),
    ]),
    ("Cuadros eléctricos", [
        ("Limpieza y ausencia de polvo, humedad, corrosión o indicios de plagas.", "check"),
        ("Protecciones identificadas, accesibles y sin daños.", "check"),
        ("Sin protecciones puenteadas, anuladas o de calibre aparentemente inadecuado.", "check"),
        ("Bornes y conexiones sin señales visibles de aflojamiento o deterioro; canalizaciones, prensaestopas y entradas de cables correctamente cerrados; ventilación del cuadro adecuada, con filtros y ventiladores limpios si existen.", "check"),
        ("Apriete de conexiones comprobado cuando proceda, con instalación consignada y según fabricante.", "check"),
        ("Termografía realizada bajo condiciones representativas de carga, cuando esté prevista.", "check"),
    ]),
    ("Protecciones y maniobra", [
        ("Interruptores automáticos sin daños y con maniobra correcta.", "check"),
        ("Diferenciales identificados y en buen estado, sometidos a prueba según procedimiento del fabricante y con resultados registrados cuando se realicen.", "check"),
        ("Protecciones contra sobretensiones: indicador correcto y sin señal de fin de vida.", "check"),
        ("Contactores, relés y temporizadores sin ruidos o calentamientos anómalos.", "check"),
    ]),
    ("Medidas eléctricas", [
        ("Tensión entre fases y fase-neutro medida y registrada.", "value"),
        ("Corriente por fase en alimentaciones principales medida y registrada.", "value"),
        ("Resistencia de puesta a tierra medida según plan de mantenimiento.", "value"),
    ]),
    ("Puesta a tierra y equipotencialidad", [
        ("Conductores de protección identificados, continuos y sin daños visibles; conexiones de tierra accesibles y protegidas frente a corrosión o aflojamiento.", "check"),
        ("Elementos metálicos que deban estar unidos equipotencialmente conectados; sin modificaciones o desconexiones no documentadas; mediciones registradas y comparadas con valores de referencia de la instalación.", "check"),
    ]),
    ("Líneas, tomas y canalizaciones", [
        ("Cables y canalizaciones sin golpes, cortes, aplastamientos ni sobrecalentamiento; bandejas, tubos y soportes correctamente fijados.", "check"),
        ("Tomas, clavijas y cajas sin roturas, holguras o calentamiento.", "check"),
        ("Sin alargadores o adaptadores usados como instalación permanente.", "check"),
        ("Circuitos de zonas húmedas o de limpieza protegidos y en buen estado.", "check"),
        ("Cables de equipos móviles protegidos frente a golpes, humedad y tránsito.", "check"),
    ]),
    ("Alumbrado y emergencia", [
        ("Alumbrado de sala de ventas, almacenes, oficinas y zonas técnicas operativo; luminarias y difusores limpios, fijados y sin daños.", "check"),
        ("Alumbrado de emergencia y señalización de evacuación sin defectos visibles; pruebas funcionales y de autonomía realizadas conforme al plan y al fabricante.", "check"),
    ]),
    ("Equipos y zonas especiales", [
        ("Cuadros y circuitos de cámaras frigoríficas y congeladores revisados.", "check"),
        ("Alimentación de climatización y ventilación revisada.", "check"),
        ("Equipos de panadería, cocina o preparación de alimentos revisados.", "check"),
        ("Bombas, puertas automáticas, montacargas u otros receptores relevantes revisados.", "check"),
        ("Alimentación de cajas, comunicaciones y seguridad identificada y revisada. Revisar circuitos SAI.", "check"),
        ("Revisión de batería de condensadores.", "check"),
        ("Sin disparos repetidos, conexiones improvisadas ni signos de sobrecarga.", "check"),
    ]),
    ("Cierre de visita", [
        ("Cuadros cerrados y protecciones colocadas.", "check"),
        ("Equipos y circuitos devueltos a servicio de forma segura.", "check"),
    ]),
]
SUPERMERCADO_ITEMS = [(section, question, kind) for section, items in CHECKLIST_SUPERMERCADO for question, kind in items]
MENSAJES_VACACIONES = ['vacaciones', 'vacacion', 'solicitar vacaciones', 'pedir vacaciones', 'dias libres', 'días libres']
MENSAJES_RESUMEN_MES = ['resumen mes', 'resumen del mes', 'resumen mensual', 'cierre mes', 'cierre del mes', 'resumen fin de mes', 'fin de mes']
MENSAJES_STOCK_SALIDA   = ['salida']
MENSAJES_STOCK_DEVOL    = ['devolucion', 'devolución']
MENSAJES_STOCK_CONSULTA = ['consulta']

def _es_supervisor_mantenimiento_prueba(numero):
    sender = ''.join(ch for ch in str(numero) if ch.isdigit())
    supervisor = ''.join(ch for ch in str(SUPERVISOR_WA) if ch.isdigit())
    return bool(sender and supervisor and sender == supervisor)


def _start_supermercado(numero, msg, test_mode=False):
    num = numero.replace('whatsapp:','').replace('+','').strip()
    conocido = OPERARIOS.get(num, '')
    cliente = 'Tomás Barreto S.A. · PRUEBA' if test_mode else 'Tomás Barreto S.A.'
    datos = {'tipo':'mantenimiento_supermercado', 'cliente':cliente,
             'fecha':datetime.now().strftime('%d/%m/%Y'), 'operario':conocido,
             'checklist':{}, 'sup_idx':0, 'modo_prueba':bool(test_mode)}
    try:
        conn=get_db(); cur=conn.cursor(); raw=json.dumps(datos,ensure_ascii=False)
        cur.execute("""INSERT INTO conversaciones_db (numero,paso,datos,updated_at)
                      VALUES (%s,%s,%s::jsonb,NOW())
                      ON CONFLICT (numero) DO UPDATE SET paso=EXCLUDED.paso,datos=EXCLUDED.datos,updated_at=NOW()""",
                    (numero, 'sup_centro' if conocido else 'sup_operario', raw))
        conn.commit(); cur.close(); conn.close()
    except Exception as e:
        print(f'Error iniciando mantenimiento supermercado: {e}')
    aviso_prueba = ('🧪 *MODO PRUEBA* — usa datos ficticios. Al confirmar no se creará un mantenimiento real ni se enviará correo.\n\n' if test_mode else '')
    if conocido:
        msg.body(aviso_prueba+'⚡ *Mantenimiento preventivo · instalación de baja tensión*\nCliente: *'+cliente+'*\nOperario: *'+conocido+'*\n\n¿Cuál es el *centro / supermercado*?')
    else:
        msg.body(aviso_prueba+'⚡ *Mantenimiento preventivo · instalación de baja tensión*\nCliente: *'+cliente+'*\n\n¿Cuál es tu *nombre completo*?')


def _pregunta_supermercado(idx):
    section, question, kind = SUPERMERCADO_ITEMS[idx]
    prefix = f'📋 *{section}*\n🔍 *{idx+1}/{len(SUPERMERCADO_ITEMS)}* — {question}\n\n'
    if kind == 'value':
        return prefix + 'Escribe el *valor o medida registrada* (incluye unidades cuando corresponda).'
    return prefix + 'Responde únicamente *OK* o *NO*.'


def _guardar_y_avanzar_supermercado(numero, datos, idx, msg):
    next_idx = idx + 1
    if next_idx < len(SUPERMERCADO_ITEMS):
        set_dato(numero, 'sup_idx', next_idx)
        set_paso(numero, 'sup_checklist')
        msg.body(_pregunta_supermercado(next_idx))
    else:
        set_paso(numero, 'sup_observaciones')
        msg.body('✅ Checklist completado.\n\n📝 *OBSERVACIONES*\n\nEscribe las observaciones generales de la visita. Si no hay, escribe *ninguna*.')


# Revisión de Centros de Transformación (CT).
# Las comprobaciones se filtran por tipo de revisión y por disponibilidad de descargo.
CT_ITEMS = [
    ('seg_01','A. Seguridad antes de entrar','Orden de trabajo y permiso emitidos; personal cualificado (RD 614/2001).','check',('T','A','3A','C'),False),
    ('seg_02','A. Seguridad antes de entrar','Guantes aislantes dentro de fecha de ensayo; banqueta, pértiga y detector de tensión verificados; ropa ignífuga y pantalla facial frente al arco disponibles y utilizados.','check',('T','A','3A','C'),False),
    ('seg_04','A. Seguridad antes de entrar','Extintor accesible y en vigor.','check',('T','A','3A','C'),False),
    ('seg_05','A. Seguridad — con descargo','Corte visible de todas las fuentes, incluido retorno BT, grupo electrógeno o instalación FV.','check',('T','A','3A','C'),True),
    ('seg_06','A. Seguridad — con descargo','Bloqueo y señalización de los aparatos de corte.','check',('T','A','3A','C'),True),
    ('seg_07','A. Seguridad — con descargo','Verificación de ausencia de tensión.','check',('T','A','3A','C'),True),
    ('seg_08','A. Seguridad — con descargo','Puesta a tierra y en cortocircuito.','check',('T','A','3A','C'),True),
    ('seg_09','A. Seguridad — con descargo','Delimitación y señalización de la zona de trabajo.','check',('T','A','3A','C'),True),
    ('t_01','B. Envolvente y auxiliares','Puertas, cerraduras y rejillas de ventilación en buen estado y libres.','check',('T','A','3A'),False),
    ('t_02','B. Envolvente y auxiliares','Señalización de riesgo eléctrico legible: carteles de «Peligro de muerte», riesgos eléctricos y las 5 reglas de oro.','check',('T','A','3A'),False),
    ('t_03','B. Envolvente y auxiliares','Local seco y limpio, sin filtraciones ni animales.','check',('T','A','3A'),False),
    ('t_04','B. Envolvente y auxiliares','Alumbrado normal y de emergencia funcionan.','check',('T','A','3A'),False),
    ('t_06','C. Celdas MT','Indicadores de presencia de tensión y posición de aparatos coherentes con el esquema.','check',('T','A','3A'),False),
    ('t_07','C. Celdas MT','Presión de SF6 dentro de la zona verde.','check',('T','A','3A'),False),
    ('t_10','D. Transformador','Temperatura máxima arrastrada (°C); confirmar que la aguja del indicador quedó repuesta.','value',('T','A','3A'),False),
    ('t_12','D. Transformador','Nivel de aceite correcto, sin fugas en juntas, radiadores ni válvulas.','check',('T','A','3A'),False),
    ('t_14','D. Transformador','Sin ruido ni vibración anómalos.','check',('T','A','3A'),False),
    ('t_15','E. Cuadro BT','Intensidades por fase (A): L1, L2 y L3.','value',('T','A','3A'),False),
    ('t_17','E. Cuadro BT','Relé de protección sin alarmas ni disparos sin explicar.','check',('T','A','3A'),False),
    ('a_03','F. Comprobaciones en servicio','Ajustes del relé coinciden con el estudio de selectividad.','check',('A','3A'),False),
    ('a_06','F. Comprobaciones en servicio','Foso de recogida de aceite y grava cortafuegos sin agua ni restos.','check',('A','3A'),False),
    ('a_07','G. Comprobaciones con descargo','Limpieza del local, celdas (si son de aire) y aisladores pasatapas.','check',('A','3A'),True),
    ('a_08','G. Comprobaciones con descargo','Maniobra en vacío de interruptores y seccionadores.','check',('A','3A'),True),
    ('a_09','G. Comprobaciones con descargo','Enclavamientos mecánicos y por llave impiden maniobras incorrectas.','check',('A','3A'),True),
    ('a_11','G. Comprobaciones con descargo','Fusibles MT del calibre de proyecto y percutor operativo.','check',('A','3A'),True),
    ('a_12','G. Comprobaciones con descargo','Comprobar que el disparo por termómetro y el final de carrera de puerta actúan sobre el aparato de corte.','check',('A','3A'),True),
    ('a_13','G. Comprobaciones con descargo','Apriete de conexiones MT y BT del transformador y puentes.','check',('A','3A'),True),
    ('a_15','G. Comprobaciones con descargo','Apriete de bornes y embarrados del cuadro BT, sin decoloraciones.','check',('A','3A'),True),
    ('a_16','G. Comprobaciones con descargo','Disparo del interruptor general BT y diferenciales de auxiliares.','check',('A','3A'),True),
    ('3a_05','H. Ensayos y documentación ampliados','Aislamiento de cables MT de interconexión (MΩ).','value',('3A',),True),
    ('3a_06','H. Ensayos y documentación ampliados','Apriete de terminales de cable MT al par del fabricante.','check',('3A',),True),
    ('3a_07','H. Ensayos y documentación ampliados','Resistencia de tierra de protección (Ω; comparar con proyecto).','value',('3A',),True),
    ('3a_08','H. Ensayos y documentación ampliados','Resistencia de tierra de servicio (Ω; comparar con proyecto).','value',('3A',),True),
    ('3a_09','H. Ensayos y documentación ampliados','Independencia entre tierras de protección y servicio (si están separadas).','check_na',('3A',),True),
    ('a_01','I. Termografía','Termografía con carga ≥ 40 % en terminales, transformador, puentes y cuadro BT; informe adjunto.','check',('A','3A'),False),
    ('e_01','J. Cierre','Puestas a tierra, herramientas y señalización de la zona retiradas.','check_na',('T','A','3A','C'),False),
    ('e_02','J. Cierre','Servicio repuesto y tensiones en BT comprobadas.','check_na',('T','A','3A','C'),False),
    ('e_03','J. Cierre','CT cerrado con llave.','check',('T','A','3A','C'),False),
    ('e_04','J. Cierre','Defectos anotados con prioridad y plazo.','check',('C',),False),
    ('e_05','J. Cierre','Parte firmado por mantenedor y titular.','check',('C',),False),
]
CT_TIPO_LABELS={'P':'Preventivo','C':'Correctivo','T':'Preventivo','A':'Preventivo','3A':'Preventivo'}

def _fecha_hora_ct():
    try:
        from zoneinfo import ZoneInfo
        return datetime.now(ZoneInfo('Atlantic/Canary')).strftime('%d/%m/%Y %H:%M')
    except Exception:
        return datetime.now().strftime('%d/%m/%Y %H:%M')

def _ct_items(datos):
    tipo=str(datos.get('tipo_revision','T')).upper()
    try: version=int(datos.get('ct_form_version',1))
    except (TypeError,ValueError): version=1
    # Desde v8, el formulario presupone descargo en todas las revisiones y ya no lo pregunta ni registra.
    con_descargo=version>=8 or str(datos.get('descargo','')).lower() in ('sí','si','yes','true','1')
    tipos=('T','A','3A') if tipo=='P' else (tipo,)
    items=[(key,section,question,kind,requires_discharge) for key,section,question,kind,types,requires_discharge in CT_ITEMS
           if any(t in types for t in tipos) and (not requires_discharge or con_descargo)]
    if tipo in ('A','3A') and version<4:
        items=[item for item in items if not item[0].startswith('t_')]
    return items

def _ct_borrar_datos_descargo(numero, datos=None):
    if datos is not None:
        datos.pop('descargo',None); datos.pop('numero_descargo',None)
    try:
        conn=get_db(); cur=conn.cursor()
        cur.execute("UPDATE conversaciones_db SET datos=datos-'descargo'-'numero_descargo',updated_at=NOW() WHERE numero=%s",(numero,))
        conn.commit(); cur.close(); conn.close()
    except Exception as e:
        print(f'Error limpiando campos de descargo CT: {e}')
        try: conn.close()
        except Exception: pass

def _ct_migrar_sesion(numero, datos, paso):
    """Migra una sesión CT activa manteniendo sus respuestas y el punto pendiente."""
    data=dict(datos or {})
    try: version=int(data.get('ct_form_version',1))
    except (TypeError,ValueError): version=1
    version_inicial=version
    if version>=9: return data,False
    checklist=dict(data.get('ct_checklist',{}) or {})
    tipo=str(data.get('tipo_revision','')).upper()
    if tipo in ('T','A','3A','P'):
        for key in ('t_08','t_09','t_11','t_16','a_04','a_05','a_10','a_17','3a_01','3a_02','3a_03','3a_04','3a_10','e_04','e_05','seg_03'):
            checklist.pop(key,None)
    if paso in ('ct_checklist','ct_incidencia') and tipo in ('T','A','3A','P'):
        checklist.pop('t_05',None)
    descargo=str(data.get('descargo','')).lower() in ('sí','si','yes','true','1')
    skip_current=False
    if version<2:
        checklist.pop('t_13',None)
        if tipo=='T':
            if paso=='ct_checklist':
                idx=int(data.get('ct_idx',0))
                if idx>21: idx-=1
                elif idx==21: skip_current=True
                data['ct_idx']=idx
            elif paso=='ct_incidencia':
                inc_idx=int(data.get('ct_inc_idx',data.get('ct_idx',0))); idx=int(data.get('ct_idx',inc_idx))
                if inc_idx>21:
                    inc_idx-=1
                    if idx>21: idx-=1
                    data['ct_inc_idx']=inc_idx; data['ct_idx']=idx
                elif inc_idx==21:
                    data['ct_idx']=21; skip_current=True
        version=2
    if version<3:
        checklist.pop('a_14',None)
        if tipo in ('A','3A') and descargo:
            if paso=='ct_checklist':
                idx=int(data.get('ct_idx',0))
                if idx>21: idx-=1
                elif idx==21: skip_current=True
                data['ct_idx']=idx
            elif paso=='ct_incidencia':
                inc_idx=int(data.get('ct_inc_idx',data.get('ct_idx',0))); idx=int(data.get('ct_idx',inc_idx))
                if inc_idx>21:
                    inc_idx-=1
                    if idx>21: idx-=1
                    data['ct_inc_idx']=inc_idx; data['ct_idx']=idx
                elif inc_idx==21:
                    data['ct_idx']=21; skip_current=True
        version=3
    if version<4:
        if tipo in ('A','3A') and paso in ('ct_checklist','ct_incidencia'):
            inicio_trimestrales=9 if descargo else 4
            num_trimestrales=sum(1 for item in CT_ITEMS if item[0].startswith('t_') and tipo in item[4] and (not item[5] or descargo))
            if paso=='ct_checklist':
                idx=int(data.get('ct_idx',0))
                if idx>=inicio_trimestrales: idx+=num_trimestrales
                data['ct_idx']=idx
            else:
                inc_idx=int(data.get('ct_inc_idx',data.get('ct_idx',0))); idx=int(data.get('ct_idx',inc_idx))
                if inc_idx>=inicio_trimestrales: inc_idx+=num_trimestrales
                if idx>=inicio_trimestrales: idx+=num_trimestrales
                data['ct_inc_idx']=inc_idx; data['ct_idx']=idx
            version=4
        elif tipo not in ('A','3A'):
            version=4
        else:
            # Las revisiones ya completas conservan el checklist con el que se iniciaron.
            version=3
    if version<5:
        if tipo in ('T','A','3A') and paso in ('ct_checklist','ct_incidencia'):
            items_legacy=_ct_items(data)
            indice_actual=int(data.get('ct_idx',0))
            clave_actual=items_legacy[indice_actual][0] if 0<=indice_actual<len(items_legacy) else None
            indice_incidencia=int(data.get('ct_inc_idx',indice_actual))
            clave_incidencia=items_legacy[indice_incidencia][0] if 0<=indice_incidencia<len(items_legacy) else None
            data['tipo_revision']='P'; data['tipo_revision_label']='Preventivo'
            data['ct_form_version']=5
            items_unificados=_ct_items(data)
            indices={item[0]:i for i,item in enumerate(items_unificados)}
            if clave_actual in indices: data['ct_idx']=indices[clave_actual]
            if clave_incidencia in indices: data['ct_inc_idx']=indices[clave_incidencia]
            version=5
        elif tipo=='3A' and version>=4:
            data['tipo_revision']='P'; data['tipo_revision_label']='Preventivo'; version=5
        elif tipo not in ('T','A','3A'):
            version=5
    if version<7: version=7
    if version<8 and paso in ('ct_checklist','ct_incidencia'):
        _ct_borrar_datos_descargo(numero,data)
        version=8
    tipo_final=str(data.get('tipo_revision',tipo)).upper()
    if version_inicial in (7,8) and paso in ('ct_checklist','ct_incidencia') and tipo_final in ('P','T','A','3A'):
        if paso=='ct_checklist':
            idx=int(data.get('ct_idx',0))
            if idx>12: idx-=1
            elif idx==12: skip_current=True
            data['ct_idx']=idx
        else:
            inc_idx=int(data.get('ct_inc_idx',data.get('ct_idx',0))); idx=int(data.get('ct_idx',inc_idx))
            if inc_idx>12:
                inc_idx-=1
                if idx>12: idx-=1
            elif inc_idx==12:
                skip_current=True
                idx=12
            data['ct_inc_idx']=inc_idx; data['ct_idx']=idx
    if paso in ('ct_checklist','ct_incidencia') and version<9: version=9
    data['ct_checklist']=checklist; data['ct_form_version']=version
    set_dato(numero,'ct_checklist',checklist)
    set_dato(numero,'ct_form_version',version)
    set_dato(numero,'ct_idx',data.get('ct_idx',0))
    if 'ct_inc_idx' in data: set_dato(numero,'ct_inc_idx',data['ct_inc_idx'])
    if 'tipo_revision' in data: set_dato(numero,'tipo_revision',data['tipo_revision'])
    if 'tipo_revision_label' in data: set_dato(numero,'tipo_revision_label',data['tipo_revision_label'])
    if skip_current: set_paso(numero,'ct_checklist')
    return data,skip_current

def _pregunta_ct(idx, datos):
    items=_ct_items(datos)
    key,section,question,kind,_requires=items[idx]
    prefix=f'🔌 *{section}*\n📋 *{idx+1}/{len(items)}* — {question}\n\n'
    if kind=='value': return prefix+'Escribe la lectura con sus unidades. Si no se midió, indica *no medido*.'
    if kind=='check_na': return prefix+'Responde *OK*, *NO* o *N/A*.'
    return prefix+'Responde *OK* o *NO*.'

def _ct_avanzar(numero, datos, idx, msg):
    items=_ct_items(datos)
    if str(datos.get('tipo_revision','')).upper()=='P':
        checklist=datos.get('ct_checklist',{}) or {}
        siguiente=next((i for i,item in enumerate(items) if item[0] not in checklist),len(items))
    else:
        siguiente=idx+1
    if siguiente<len(items):
        set_dato(numero,'ct_idx',siguiente); set_paso(numero,'ct_checklist')
        msg.body(_pregunta_ct(siguiente,datos))
        return
    tipo=str(datos.get('tipo_revision','T')).upper()
    if tipo=='C':
        set_paso(numero,'ct_defecto')
        msg.body('Describe la *avería o defecto que motivó* la intervención correctiva.')
    else:
        set_paso(numero,'ct_observaciones')
        msg.body('✅ Checklist completado.\n\n📝 Escribe las *observaciones generales* y defectos adicionales. Si no hay, escribe *ninguna*.')

def _iniciar_checklist_ct(numero, datos, msg):
    _ct_borrar_datos_descargo(numero,datos)
    datos['ct_idx']=0; datos['ct_checklist']={}; datos['ct_form_version']=9
    set_dato(numero,'ct_idx',0); set_dato(numero,'ct_checklist',{}); set_dato(numero,'ct_form_version',9)
    set_paso(numero,'ct_checklist')
    items=_ct_items(datos)
    msg.body(f'🛡️ Datos registrados. Revisión: *{CT_TIPO_LABELS.get(str(datos.get("tipo_revision","T")).upper(),"CT")}*.\nSe registrarán {len(items)} comprobaciones y medidas.\n\n'+_pregunta_ct(0,datos))

def _start_ct(numero, msg):
    num=numero.replace('whatsapp:','').replace('+','').strip()
    operario=OPERARIOS.get(num,'')
    datos={'tipo':'mantenimiento_ct','operario':operario,'fecha_hora':_fecha_hora_ct(),
           'ct_checklist':{},'ct_idx':0,'ct_form_version':9}
    paso='ct_direccion' if operario else 'ct_operario'
    try:
        conn=get_db(); cur=conn.cursor(); raw=json.dumps(datos,ensure_ascii=False)
        cur.execute("""INSERT INTO conversaciones_db (numero,paso,datos,updated_at)
                      VALUES (%s,%s,%s::jsonb,NOW())
                      ON CONFLICT (numero) DO UPDATE SET paso=EXCLUDED.paso,datos=EXCLUDED.datos,updated_at=NOW()""",
                    (numero,paso,raw))
        conn.commit(); cur.close(); conn.close()
    except Exception as e:
        print(f'Error iniciando mantenimiento CT: {e}')
        msg.body('⚠️ No pude iniciar el formulario de CT ahora. Inténtalo de nuevo más tarde.')
        return
    encabezado=f'🔌 *MANTENIMIENTO DE CENTRO DE TRANSFORMACIÓN*\nFecha y hora: *{datos["fecha_hora"]}*\n'
    if operario:
        msg.body(encabezado+f'Operario: *{operario}*\n\nIndica el *CT y su dirección*.')
    else:
        msg.body(encabezado+'\nIndica tu *nombre completo*.')

def guardar_mantenimiento_ct(datos):
    conn=None
    try:
        conn=get_db(); cur=conn.cursor()
        cur.execute("""CREATE TABLE IF NOT EXISTS mantenimiento_ct (
            id SERIAL PRIMARY KEY, datos JSONB NOT NULL, created_at TIMESTAMP DEFAULT NOW())""")
        raw=json.dumps(datos,ensure_ascii=False)
        cur.execute("INSERT INTO mantenimiento_ct (datos) VALUES (%s::jsonb) RETURNING id",(raw,))
        mid=cur.fetchone()[0]; conn.commit(); cur.close(); conn.close(); return mid
    except Exception as e:
        print(f'Error guardando mantenimiento CT: {e}')
        if conn:
            try: conn.rollback()
            except Exception: pass
        return None
    finally:
        try:
            if conn: conn.close()
        except Exception: pass

def iniciar_vacaciones(numero):
    try:
        conn = get_db(); cur = conn.cursor()
        datos = json.dumps({
            'tipo': 'vacaciones',
            'operario': numero,
            'fecha_inicio': '', 'fecha_fin': '',
            'fecha_solicitud': datetime.now().strftime('%d/%m/%Y')
        })
        cur.execute("""
            INSERT INTO conversaciones_db (numero, paso, datos, updated_at)
            VALUES (%s, 'vac_inicio', %s::jsonb, NOW())
            ON CONFLICT (numero) DO UPDATE SET paso='vac_inicio', datos=%s::jsonb, updated_at=NOW()
        """, (numero, datos, datos))
        conn.commit(); cur.close(); conn.close()
    except Exception as e:
        print(f"Error iniciar_vacaciones: {e}")

def calcular_dias_laborables(fecha_inicio, fecha_fin):
    """Calcula días laborables (lun-vie) entre dos fechas en formato DD/MM/YYYY."""
    try:
        from datetime import datetime as dt, timedelta
        fi = dt.strptime(fecha_inicio, '%d/%m/%Y')
        ff = dt.strptime(fecha_fin, '%d/%m/%Y')
        dias = 0
        current = fi
        while current <= ff:
            if current.weekday() < 5:  # lun-vie
                dias += 1
            current += timedelta(days=1)
        return dias
    except:
        return 0

def get_saldo_vacaciones(numero_operario):
    conn = None
    try:
        conn = get_db()
        cur = conn.cursor()
        cur.execute("SELECT dias_totales, dias_usados, nombre FROM saldo_vacaciones WHERE operario=%s", (numero_operario,))
        row = cur.fetchone()
        return row  # (dias_totales, dias_usados, nombre) o None
    except:
        return None
    finally:
        try:
            if conn: conn.close()
        except: pass

def guardar_vacacion(datos, numero_operario):
    conn = None
    try:
        conn = get_db()
        cur = conn.cursor()
        dias = calcular_dias_laborables(datos.get('fecha_inicio',''), datos.get('fecha_fin',''))
        nombre = datos.get('nombre_operario', nombre_operario(numero_operario))
        cur.execute("""
            INSERT INTO vacaciones (operario, nombre_operario, fecha_inicio, fecha_fin, dias_solicitados, fecha_solicitud, estado)
            VALUES (%s, %s, %s, %s, %s, %s, 'pendiente')
            RETURNING id
        """, (
            numero_operario,
            nombre,
            datos.get('fecha_inicio',''),
            datos.get('fecha_fin',''),
            dias,
            datos.get('fecha_solicitud','')
        ))
        vid = cur.fetchone()[0]
        conn.commit()
        return vid, dias
    except Exception as e:
        print(f"Error guardar_vacacion: {e}")
        if conn: conn.rollback()
        return None, 0
    finally:
        try:
            if conn: conn.close()
        except: pass

def aprobar_rechazar_vacacion(vac_id, estado):
    conn = None
    try:
        conn = get_db()
        cur = conn.cursor()
        cur.execute("UPDATE vacaciones SET estado=%s WHERE id=%s AND estado='pendiente' RETURNING operario, nombre_operario, fecha_inicio, fecha_fin, dias_solicitados", (estado, vac_id))
        row = cur.fetchone()
        if row and estado == 'aprobada':
            # Descontar días del saldo
            operario, nombre, fi, ff, dias = row
            cur.execute("""
                UPDATE saldo_vacaciones SET dias_usados = dias_usados + %s, updated_at=NOW()
                WHERE operario=%s
            """, (dias or 0, operario))
        conn.commit()
        return row  # (operario, nombre, fecha_inicio, fecha_fin, dias)
    except Exception as e:
        print(f"Error aprobar_rechazar: {e}")
        if conn: conn.rollback()
        return None
    finally:
        try:
            if conn: conn.close()
        except: pass


INIT_VEHICULOS_SQL = """
    CREATE TABLE IF NOT EXISTS vehiculos (
        id SERIAL PRIMARY KEY,
        matricula VARCHAR(20),
        marca_modelo VARCHAR(100),
        mes VARCHAR(20),
        km_inicio VARCHAR(20),
        km_fin VARCHAR(20),
        proximo_aceite VARCHAR(20),
        estado_neumaticos TEXT,
        conductores TEXT,
        mantenimientos TEXT,
        observaciones TEXT,
        golpes TEXT,
        operario VARCHAR(100),
        created_at TIMESTAMP DEFAULT NOW(),
        pdf_descargado BOOLEAN DEFAULT FALSE,
        pdf_descargado_at TIMESTAMP
    )
"""

def iniciar_vehiculo(numero):
    try:
        conn = get_db(); cur = conn.cursor()
        datos = json.dumps({
            'tipo': 'vehiculo',
            'operario': numero,
            'matricula': '', 'marca_modelo': '', 'mes': '',
            'km_inicio': '', 'km_fin': '', 'proximo_aceite': '',
            'estado_neumaticos': '', 'conductores': '',
            'mantenimientos': '', 'observaciones': '', 'golpes': '',
            'fecha': datetime.now().strftime('%d/%m/%Y')
        })
        cur.execute("""
            INSERT INTO conversaciones_db (numero, paso, datos, updated_at)
            VALUES (%s, 'v_matricula', %s::jsonb, NOW())
            ON CONFLICT (numero) DO UPDATE SET paso='v_matricula', datos=%s::jsonb, updated_at=NOW()
        """, (numero, datos, datos))
        conn.commit(); cur.close(); conn.close()
    except Exception as e:
        print(f"Error iniciar_vehiculo: {e}")

def guardar_vehiculo(datos, numero_operario):
    conn = None
    try:
        conn = get_db()
        cur = conn.cursor()
        cur.execute("""
            INSERT INTO vehiculos (matricula, marca_modelo, mes, km_inicio, km_fin,
                proximo_aceite, estado_neumaticos, conductores, mantenimientos,
                observaciones, golpes, operario)
            VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s)
            RETURNING id
        """, (
            datos.get('matricula',''), datos.get('marca_modelo',''),
            datos.get('mes',''), datos.get('km_inicio',''), datos.get('km_fin',''),
            datos.get('proximo_aceite',''), datos.get('estado_neumaticos',''),
            datos.get('conductores',''), datos.get('mantenimientos',''),
            datos.get('observaciones',''), datos.get('golpes',''),
            numero_operario
        ))
        vid = cur.fetchone()[0]
        conn.commit()
        return vid
    except Exception as e:
        print(f"Error guardar_vehiculo: {e}")
        if conn:
            conn.rollback()
        return None
    finally:
        try:
            if conn:
                conn.close()
        except:
            pass

def guardar_mantenimiento_ge(datos, numero_operario):
    conn = None
    try:
        conn = get_db()
        cur = conn.cursor()
        cur.execute("""
            CREATE TABLE IF NOT EXISTS mantenimiento_ge (
                id SERIAL PRIMARY KEY,
                fecha VARCHAR(20),
                localizacion VARCHAR(100),
                marca VARCHAR(100),
                modelo VARCHAR(100),
                horas VARCHAR(50),
                checklist JSONB,
                mediciones JSONB,
                observaciones_generales TEXT,
                operario VARCHAR(100),
                created_at TIMESTAMP DEFAULT NOW()
            )
        """)
        conn.commit()
        checklist_json = json.dumps(datos.get('checklist', {}), ensure_ascii=False)
        mediciones_json = json.dumps(datos.get('mediciones', {}), ensure_ascii=False)
        cur.execute("""
            INSERT INTO mantenimiento_ge
                (fecha, localizacion, marca, modelo, horas, checklist, mediciones, observaciones_generales, operario)
            VALUES (%s,%s,%s,%s,%s,%s::jsonb,%s::jsonb,%s,%s)
            RETURNING id
        """, (
            datos.get('fecha', ''),
            datos.get('localizacion', ''),
            datos.get('marca', ''),
            datos.get('modelo', ''),
            datos.get('horas', ''),
            checklist_json,
            mediciones_json,
            datos.get('observaciones_generales', ''),
            nombre_operario(numero_operario),
        ))
        row = cur.fetchone()
        conn.commit()
        cur.close()
        conn.close()
        return row[0] if row else None
    except Exception as e:
        print(f"Error guardar_mantenimiento_ge: {e}")
        if conn:
            try: conn.rollback()
            except: pass
        return None


def generar_pdf_mantenimiento_ge(datos):
    buffer = io.BytesIO()
    doc = SimpleDocTemplate(buffer, pagesize=A4,
        rightMargin=1.5*cm, leftMargin=1.5*cm, topMargin=2*cm, bottomMargin=2*cm)
    elements = []
    AZUL  = colors.HexColor('#1a3a5c')
    VERDE = colors.HexColor('#2e7d32')
    ROJO  = colors.HexColor('#c62828')
    GRIS  = colors.HexColor('#f5f5f5')
    GRIS2 = colors.HexColor('#e0e0e0')

    titulo_style = ParagraphStyle('t', fontSize=14, textColor=AZUL, alignment=TA_CENTER, fontName='Helvetica-Bold')
    sec_style    = ParagraphStyle('s', fontSize=9, textColor=colors.white, backColor=AZUL,
                                  fontName='Helvetica-Bold', spaceAfter=0, spaceBefore=6, borderPad=4)
    pie_style    = ParagraphStyle('p', fontSize=7, textColor=colors.grey, alignment=TA_CENTER)
    normal_style = ParagraphStyle('n', fontSize=9, fontName='Helvetica')

    import os as _os
    LOGO_PATH = _os.path.join(_os.path.dirname(__file__), 'logo.jpg')
    if _os.path.exists(LOGO_PATH):
        _lw = 4*cm; _lh = _lw / (1024/219)
        logo_img = RLImage(LOGO_PATH, width=_lw, height=_lh)
    else:
        logo_img = Paragraph("INSTAPALMA", titulo_style)

    cab_t = ParagraphStyle('ct', fontName='Helvetica-Bold', fontSize=13, textColor=AZUL, alignment=1, leading=18)
    cab = Table([[logo_img, Paragraph('CHECK LIST MANTENIMIENTO\nGRUPO ELECTRÓGENO', cab_t)]], colWidths=[5*cm, 12*cm])
    cab.setStyle(TableStyle([('VALIGN',(0,0),(-1,-1),'MIDDLE')]))
    elements.append(cab)
    elements.append(HRFlowable(width="100%", thickness=2, color=AZUL, spaceAfter=6))
    elements.append(Spacer(1, 0.3*cm))

    # Cabecera datos generales
    t_gen = Table([
        ['Instalación', 'Instapalma SL', 'Ubicación', datos.get('localizacion','')],
        ['Marca', datos.get('marca',''), 'Modelo', datos.get('modelo','')],
        ['Fecha', datos.get('fecha',''), 'Horas', datos.get('horas','')],
        ['Técnico', datos.get('operario',''), '', ''],
    ], colWidths=[3*cm, 6*cm, 2.5*cm, 5.5*cm])
    t_gen.setStyle(TableStyle([
        ('BACKGROUND',(0,0),(0,-1),AZUL),('BACKGROUND',(2,0),(2,-1),AZUL),
        ('TEXTCOLOR',(0,0),(0,-1),colors.white),('TEXTCOLOR',(2,0),(2,-1),colors.white),
        ('FONTNAME',(0,0),(0,-1),'Helvetica-Bold'),('FONTNAME',(2,0),(2,-1),'Helvetica-Bold'),
        ('FONTSIZE',(0,0),(-1,-1),9),
        ('GRID',(0,0),(-1,-1),0.5,colors.grey),
        ('VALIGN',(0,0),(-1,-1),'MIDDLE'),
        ('ROWBACKGROUND',(0,0),(-1,-1),[colors.white, GRIS]),
    ]))
    elements.append(t_gen)
    elements.append(Spacer(1, 0.4*cm))

    # Encabezado checklist
    elements.append(Paragraph('COMPROBACIONES', sec_style))
    elements.append(Spacer(1, 0.1*cm))

    checklist = datos.get('checklist', {})
    filas_chk = [['Comprobación', 'OK', 'NO', 'N/A', 'Observaciones']]
    for item in CHECKLIST_GE:
        val = checklist.get(item, {})
        estado = val.get('estado', '')
        obs    = val.get('obs', '')
        ok_  = '✓' if estado == 'ok'  else ''
        no_  = '✓' if estado == 'no'  else ''
        na_  = '✓' if estado == 'na'  else ''
        filas_chk.append([item, ok_, no_, na_, obs])

    t_chk = Table(filas_chk, colWidths=[6*cm, 1.2*cm, 1.2*cm, 1.2*cm, 7.4*cm])
    estilo_chk = TableStyle([
        ('BACKGROUND',(0,0),(-1,0),AZUL),('TEXTCOLOR',(0,0),(-1,0),colors.white),
        ('FONTNAME',(0,0),(-1,0),'Helvetica-Bold'),('FONTSIZE',(0,0),(-1,-1),8),
        ('ALIGN',(1,0),(3,-1),'CENTER'),('VALIGN',(0,0),(-1,-1),'MIDDLE'),
        ('GRID',(0,0),(-1,-1),0.5,colors.grey),
        ('ROWBACKGROUND',(0,1),(-1,-1),[colors.white, GRIS]),
    ])
    # Colorear filas NO en rojo suave
    for i, item in enumerate(CHECKLIST_GE, start=1):
        val = checklist.get(item, {})
        if val.get('estado') == 'no':
            estilo_chk.add('BACKGROUND', (0,i), (-1,i), colors.HexColor('#ffebee'))
    t_chk.setStyle(estilo_chk)
    elements.append(t_chk)
    elements.append(Spacer(1, 0.4*cm))

    # Mediciones
    elements.append(Paragraph('MEDICIONES ELÉCTRICAS', sec_style))
    elements.append(Spacer(1, 0.1*cm))
    mediciones = datos.get('mediciones', {})
    filas_med = [['Parámetro', 'Valor', 'Parámetro', 'Valor']]
    med_list = [(k, mediciones.get(k, '-')) for k in MEDICIONES_GE]
    for i in range(0, len(med_list), 2):
        a = med_list[i]
        b = med_list[i+1] if i+1 < len(med_list) else ('', '')
        filas_med.append([a[0], a[1], b[0], b[1]])
    t_med = Table(filas_med, colWidths=[5*cm, 4*cm, 5*cm, 3*cm])
    t_med.setStyle(TableStyle([
        ('BACKGROUND',(0,0),(-1,0),AZUL),('TEXTCOLOR',(0,0),(-1,0),colors.white),
        ('FONTNAME',(0,0),(-1,0),'Helvetica-Bold'),('FONTSIZE',(0,0),(-1,-1),8),
        ('ALIGN',(1,0),(1,-1),'CENTER'),('ALIGN',(3,0),(3,-1),'CENTER'),
        ('VALIGN',(0,0),(-1,-1),'MIDDLE'),
        ('GRID',(0,0),(-1,-1),0.5,colors.grey),
        ('BACKGROUND',(2,1),(-1,-1),GRIS),
        ('ROWBACKGROUND',(0,1),(-1,-1),[colors.white, GRIS]),
    ]))
    elements.append(t_med)
    elements.append(Spacer(1, 0.4*cm))

    # Observaciones generales
    obs_gen = datos.get('observaciones_generales', '')
    if obs_gen:
        elements.append(Paragraph('OBSERVACIONES GENERALES', sec_style))
        elements.append(Spacer(1, 0.1*cm))
        elements.append(Paragraph(obs_gen, normal_style))
        elements.append(Spacer(1, 0.3*cm))

    # Pie
    elements.append(HRFlowable(width="100%", thickness=1, color=AZUL, spaceAfter=4))
    elements.append(Paragraph(
        f"Instapalma SL — Mantenimiento preventivo grupo electrógeno — {datos.get('fecha','')}",
        pie_style
    ))

    doc.build(elements)
    return buffer.getvalue()



def guardar_mantenimiento_supermercado(datos, numero_operario):
    """Persist a completed low-voltage supermarket maintenance checklist."""
    conn = None
    try:
        conn = get_db(); cur = conn.cursor()
        cur.execute("""
            CREATE TABLE IF NOT EXISTS mantenimiento_supermercado (
                id SERIAL PRIMARY KEY,
                cliente TEXT NOT NULL,
                centro TEXT NOT NULL,
                fecha VARCHAR(20) NOT NULL,
                operario TEXT NOT NULL,
                checklist JSONB NOT NULL,
                observaciones_generales TEXT,
                created_at TIMESTAMP DEFAULT NOW()
            )
        """)
        checklist_json = json.dumps(datos.get('checklist', {}), ensure_ascii=False)
        cur.execute("""
            INSERT INTO mantenimiento_supermercado
                (cliente, centro, fecha, operario, checklist, observaciones_generales)
            VALUES (%s,%s,%s,%s,%s::jsonb,%s) RETURNING id
        """, (datos.get('cliente','Tomás Barreto S.A.'), datos.get('centro',''),
              datos.get('fecha',''), datos.get('operario') or nombre_operario(numero_operario),
              checklist_json, datos.get('observaciones_generales','')))
        mid = cur.fetchone()[0]
        conn.commit(); cur.close(); conn.close()
        return mid
    except Exception as e:
        print(f"Error guardando mantenimiento supermercado: {e}")
        if conn:
            try: conn.rollback()
            except: pass
        return None
    finally:
        try:
            if conn: conn.close()
        except: pass


def generar_pdf_mantenimiento_supermercado(datos):
    """Create a GE-style, paginated PDF of the supermarket maintenance report."""
    from xml.sax.saxutils import escape
    buffer = io.BytesIO()
    doc = SimpleDocTemplate(buffer, pagesize=A4, rightMargin=1.3*cm, leftMargin=1.3*cm,
                            topMargin=1.6*cm, bottomMargin=1.5*cm)
    azul = colors.HexColor('#1a3a5c'); gris = colors.HexColor('#f5f5f5')
    gris2 = colors.HexColor('#e0e0e0'); rojo = colors.HexColor('#ffebee')
    styles = {
        'title': ParagraphStyle('sup_title', fontName='Helvetica-Bold', fontSize=12, leading=15,
                                textColor=azul, alignment=TA_CENTER),
        'section': ParagraphStyle('sup_sec', fontName='Helvetica-Bold', fontSize=8,
                                  leading=10, textColor=colors.white, backColor=azul,
                                  borderPad=4, spaceBefore=5, spaceAfter=3),
        'cell': ParagraphStyle('sup_cell', fontName='Helvetica', fontSize=7.2, leading=9),
        'small': ParagraphStyle('sup_small', fontName='Helvetica', fontSize=8, leading=11),
        'label': ParagraphStyle('sup_label', fontName='Helvetica-Bold', fontSize=8, leading=10,
                                textColor=colors.white),
    }
    logo_path = os.path.join(os.path.dirname(__file__), 'logo.jpg')
    logo = RLImage(logo_path, width=4.2*cm, height=4.2*cm/(1024/219)) if os.path.exists(logo_path) else Paragraph('INSTAPALMA', styles['title'])
    header = Table([[logo, Paragraph('MANTENIMIENTO PREVENTIVO<br/>INSTALACIÓN DE BAJA TENSIÓN', styles['title'])]],
                   colWidths=[5*cm, 13*cm])
    header.setStyle(TableStyle([('VALIGN',(0,0),(-1,-1),'MIDDLE'),('LEFTPADDING',(0,0),(-1,-1),0),('RIGHTPADDING',(0,0),(-1,-1),2)]))
    elements = [header, HRFlowable(width='100%', thickness=2, color=azul, spaceAfter=7)]
    meta = [
        [Paragraph('CLIENTE', styles['label']), Paragraph(escape(str(datos.get('cliente',''))), styles['small']),
         Paragraph('CENTRO', styles['label']), Paragraph(escape(str(datos.get('centro',''))), styles['small'])],
        [Paragraph('FECHA', styles['label']), Paragraph(escape(str(datos.get('fecha',''))), styles['small']),
         Paragraph('OPERARIO', styles['label']), Paragraph(escape(str(datos.get('operario',''))), styles['small'])],
    ]
    tmeta = Table(meta, colWidths=[2.0*cm, 6.7*cm, 2.0*cm, 7.3*cm])
    tmeta.setStyle(TableStyle([('BACKGROUND',(0,0),(0,-1),azul),('BACKGROUND',(2,0),(2,-1),azul),
        ('GRID',(0,0),(-1,-1),0.45,colors.grey),('VALIGN',(0,0),(-1,-1),'MIDDLE'),
        ('LEFTPADDING',(0,0),(-1,-1),5),('RIGHTPADDING',(0,0),(-1,-1),5),
        ('TOPPADDING',(0,0),(-1,-1),5),('BOTTOMPADDING',(0,0),(-1,-1),5),
        ('ROWBACKGROUNDS',(1,0),(1,-1),[colors.white,gris])]))
    elements += [tmeta, Spacer(1,0.25*cm)]
    checkdata = datos.get('checklist', {}) or {}
    # Use the stored one-based index, which is the stable identity of a prompt.
    count_ok = sum(1 for i, (_,_,kind) in enumerate(SUPERMERCADO_ITEMS,1) if kind=='check' and checkdata.get(str(i),{}).get('estado')=='OK')
    count_no = sum(1 for i, (_,_,kind) in enumerate(SUPERMERCADO_ITEMS,1) if kind=='check' and checkdata.get(str(i),{}).get('estado')=='NO')
    count_val = sum(1 for i, (_,_,kind) in enumerate(SUPERMERCADO_ITEMS,1) if kind=='value' and str(checkdata.get(str(i),{}).get('valor','')).strip())
    total_values = sum(1 for _,_,kind in SUPERMERCADO_ITEMS if kind=='value')
    elements.append(Paragraph(f'COMPROBACIONES · {count_ok} OK · {count_no} NO · {count_val}/{total_values} medidas registradas', styles['section']))
    for section, items in CHECKLIST_SUPERMERCADO:
        elements += [Spacer(1,0.1*cm), Paragraph(escape(section), styles['section'])]
        rows = [[Paragraph('COMPROBACIÓN',styles['label']), Paragraph('ESTADO',styles['label']),
                 Paragraph('RESPUESTA / VALOR',styles['label']), Paragraph('INCIDENCIA',styles['label'])]]
        row_indexes=[]
        for local_item, (question, kind) in enumerate(items):
            # Locate global one-based index without relying on translated labels.
            global_i = next(i for i, item in enumerate(SUPERMERCADO_ITEMS,1) if item == (section,question,kind))
            entry = checkdata.get(str(global_i), {}) or {}
            if kind == 'check':
                state = entry.get('estado','')
                response = '✓' if state == 'OK' else ('✗' if state == 'NO' else '')
                incident = entry.get('incidencia','')
            else:
                state, response, incident = 'VALOR', entry.get('valor',''), ''
            rows.append([Paragraph(f'{global_i}. {escape(question)}', styles['cell']),
                         Paragraph(escape(str(state)), styles['cell']),
                         Paragraph(escape(str(response)), styles['cell']),
                         Paragraph(escape(str(incident)), styles['cell'])])
            row_indexes.append((len(rows)-1,state))
        table = Table(rows, colWidths=[8.0*cm,1.6*cm,4.2*cm,4.2*cm], repeatRows=1, hAlign='LEFT')
        commands=[('BACKGROUND',(0,0),(-1,0),azul),('TEXTCOLOR',(0,0),(-1,0),colors.white),
                  ('GRID',(0,0),(-1,-1),0.35,colors.grey),('VALIGN',(0,0),(-1,-1),'TOP'),
                  ('ALIGN',(1,1),(1,-1),'CENTER'),('ROWBACKGROUNDS',(0,1),(-1,-1),[colors.white,gris]),
                  ('LEFTPADDING',(0,0),(-1,-1),4),('RIGHTPADDING',(0,0),(-1,-1),4),
                  ('TOPPADDING',(0,0),(-1,-1),4),('BOTTOMPADDING',(0,0),(-1,-1),4)]
        for rownum,state in row_indexes:
            if state=='NO': commands.append(('BACKGROUND',(0,rownum),(-1,rownum),rojo))
        table.setStyle(TableStyle(commands)); elements.append(table)
    observations = str(datos.get('observaciones_generales','') or '').strip()
    elements += [Spacer(1,0.2*cm), Paragraph('OBSERVACIONES', styles['section']), Spacer(1,0.08*cm),
                 Paragraph(escape(observations or 'Sin observaciones.'), styles['small']), Spacer(1,0.15*cm)]
    if count_no:
        conclusion = f'Hay {count_no} comprobación(es) marcada(s) NO; las incidencias consignadas requieren valoración y seguimiento.'
    else:
        conclusion = 'Registro de comprobaciones preventivas. Los valores y observaciones consignados reflejan los datos aportados durante la visita.'
    elements.append(Paragraph(escape(conclusion), styles['small']))
    def footer(canvas, doc_obj):
        canvas.saveState(); canvas.setStrokeColor(azul); canvas.setLineWidth(0.5)
        canvas.line(1.3*cm,1.05*cm,19.7*cm,1.05*cm)
        canvas.setFont('Helvetica',7); canvas.setFillColor(colors.grey)
        canvas.drawString(1.3*cm,0.7*cm,'Instapalma SL · Mantenimiento preventivo de baja tensión — Tomás Barreto')
        canvas.drawRightString(19.7*cm,0.7*cm,f'Página {doc_obj.page}')
        canvas.restoreState()
    doc.build(elements, onFirstPage=footer, onLaterPages=footer)
    return buffer.getvalue()


def generar_pdf_mantenimiento_ct(datos):
    from xml.sax.saxutils import escape
    buffer=io.BytesIO()
    azul=colors.HexColor('#1a3a5c'); gris=colors.HexColor('#f5f5f5'); rojo=colors.HexColor('#ffebee')
    doc=SimpleDocTemplate(buffer,pagesize=A4,rightMargin=1.3*cm,leftMargin=1.3*cm,topMargin=1.5*cm,bottomMargin=1.4*cm)
    title=ParagraphStyle('ct_title',fontName='Helvetica-Bold',fontSize=13,leading=16,textColor=azul,alignment=TA_CENTER)
    sec=ParagraphStyle('ct_section',fontName='Helvetica-Bold',fontSize=8,leading=10,textColor=colors.white,backColor=azul,borderPad=4,spaceBefore=5,spaceAfter=3)
    cell=ParagraphStyle('ct_cell',fontName='Helvetica',fontSize=7.2,leading=9)
    small=ParagraphStyle('ct_small',fontName='Helvetica',fontSize=8,leading=11)
    label=ParagraphStyle('ct_label',fontName='Helvetica-Bold',fontSize=7.5,leading=9,textColor=colors.white)
    logo_path=os.path.join(os.path.dirname(__file__),'logo.jpg')
    logo=RLImage(logo_path,width=4.2*cm,height=4.2*cm/(1024/219)) if os.path.exists(logo_path) else Paragraph('INSTAPALMA',title)
    header=Table([[logo,Paragraph('MANTENIMIENTO<br/>CENTRO DE TRANSFORMACIÓN',title)]],colWidths=[5*cm,13.4*cm])
    header.setStyle(TableStyle([('VALIGN',(0,0),(-1,-1),'MIDDLE'),('LEFTPADDING',(0,0),(-1,-1),0),('RIGHTPADDING',(0,0),(-1,-1),2)]))
    elements=[header,HRFlowable(width='100%',thickness=2,color=azul,spaceAfter=7)]
    meta_rows=[
        [Paragraph('CT / DIRECCIÓN',label),Paragraph(escape(str(datos.get('ct_direccion',''))),small),Paragraph('TITULAR',label),Paragraph(escape(str(datos.get('titular',''))),small)],
        [Paragraph('Nº CT',label),Paragraph(escape(str(datos.get('numero_ct',''))),small),Paragraph('FECHA Y HORA',label),Paragraph(escape(str(datos.get('fecha_hora',''))),small)],
        [Paragraph('TIPO',label),Paragraph(escape(str(datos.get('tipo_revision_label',datos.get('tipo_revision','')))),small),Paragraph('OPERARIO',label),Paragraph(escape(str(datos.get('operario',''))),small)],
        [Paragraph('JEFE / TÉCNICOS',label),Paragraph(escape(str(datos.get('jefe_tecnicos',''))),small),'',''],
    ]
    meta=Table(meta_rows,colWidths=[2.5*cm,6.7*cm,2.4*cm,6.8*cm])
    meta.setStyle(TableStyle([('BACKGROUND',(0,0),(0,-1),azul),('BACKGROUND',(2,0),(2,2),azul),('SPAN',(1,3),(3,3)),('GRID',(0,0),(-1,-1),0.4,colors.grey),('VALIGN',(0,0),(-1,-1),'TOP'),('LEFTPADDING',(0,0),(-1,-1),4),('RIGHTPADDING',(0,0),(-1,-1),4),('TOPPADDING',(0,0),(-1,-1),4),('BOTTOMPADDING',(0,0),(-1,-1),4),('ROWBACKGROUNDS',(1,0),(1,-1),[colors.white,gris])]))
    elements += [meta,Spacer(1,0.18*cm)]
    checklist=datos.get('ct_checklist',{}) or {}; items=_ct_items(datos)
    n_ok=sum(1 for k,_s,_q,kind,_r in items if kind.startswith('check') and checklist.get(k,{}).get('estado')=='OK')
    n_no=sum(1 for k,_s,_q,kind,_r in items if kind.startswith('check') and checklist.get(k,{}).get('estado')=='NO')
    n_val=sum(1 for k,_s,_q,kind,_r in items if kind=='value' and str(checklist.get(k,{}).get('valor','')).strip())
    elements.append(Paragraph(f'RESUMEN · {n_ok} OK · {n_no} NO · {n_val} medidas registradas',sec))
    grouped={}
    for item in items: grouped.setdefault(item[1],[]).append(item)
    for section,rows_items in grouped.items():
        elements += [Spacer(1,0.1*cm),Paragraph(escape(section),sec)]
        rows=[[Paragraph('COMPROBACIÓN / MEDIDA',label),Paragraph('RESULTADO',label),Paragraph('INCIDENCIA',label)]]
        no_rows=[]
        for key,_section,question,kind,_requires in rows_items:
            entry=checklist.get(key,{}) or {}
            if kind=='value': result='MEDIDA: '+str(entry.get('valor',''))
            else: result=str(entry.get('estado',''))
            incident=str(entry.get('incidencia',''))
            rows.append([Paragraph(escape(question),cell),Paragraph(escape(result),cell),Paragraph(escape(incident),cell)])
            if entry.get('estado')=='NO': no_rows.append(len(rows)-1)
        table=Table(rows,colWidths=[10.1*cm,3.0*cm,5.3*cm],repeatRows=1,hAlign='LEFT')
        cmds=[('BACKGROUND',(0,0),(-1,0),azul),('GRID',(0,0),(-1,-1),0.35,colors.grey),('VALIGN',(0,0),(-1,-1),'TOP'),('ROWBACKGROUNDS',(0,1),(-1,-1),[colors.white,gris]),('LEFTPADDING',(0,0),(-1,-1),4),('RIGHTPADDING',(0,0),(-1,-1),4),('TOPPADDING',(0,0),(-1,-1),4),('BOTTOMPADDING',(0,0),(-1,-1),4)]
        for rownum in no_rows: cmds.append(('BACKGROUND',(0,rownum),(-1,rownum),rojo))
        table.setStyle(TableStyle(cmds)); elements.append(table)
    try: ct_version=int(datos.get('ct_form_version',1))
    except (TypeError,ValueError): ct_version=1
    if ct_version<8 and str(datos.get('tipo_revision','')).upper() in ('P','A','3A') and str(datos.get('descargo','')).lower() not in ('sí','si','yes','true','1'):
        elements += [Spacer(1,0.15*cm),Paragraph('⚠️ REVISIÓN INCOMPLETA: no se coordinó el descargo; las actuaciones que lo requieren no se han realizado.',small)]
    if str(datos.get('tipo_revision','')).upper()=='C':
        elements += [Spacer(1,0.15*cm),Paragraph('AVERÍA / DEFECTO',sec),Paragraph(escape(str(datos.get('defecto','') or '—')),small),Spacer(1,0.1*cm),Paragraph('TRABAJOS REALIZADOS',sec),Paragraph(escape(str(datos.get('trabajos_realizados','') or '—')),small)]
    obs=str(datos.get('observaciones','') or '').strip()
    elements += [Spacer(1,0.15*cm),Paragraph('OBSERVACIONES Y DEFECTOS',sec),Paragraph(escape(obs or 'Sin observaciones.'),small)]
    seguridad_no=any(k.startswith('seg_') and checklist.get(k,{}).get('estado')=='NO' for k in checklist)
    conclusion='Revisión registrada con incidencias.' if n_no else 'Revisión registrada sin comprobaciones marcadas NO.'
    if seguridad_no: conclusion+=' No iniciar o continuar trabajos hasta corregir las condiciones de seguridad señaladas.'
    elements += [Spacer(1,0.12*cm),Paragraph(escape(conclusion),small)]
    def footer(canvas,doc_obj):
        canvas.saveState(); canvas.setStrokeColor(azul); canvas.setLineWidth(0.5); canvas.line(1.3*cm,1.0*cm,19.7*cm,1.0*cm)
        canvas.setFont('Helvetica',7); canvas.setFillColor(colors.grey); canvas.drawString(1.3*cm,0.65*cm,'Instapalma SL · Informe de mantenimiento de centro de transformación'); canvas.drawRightString(19.7*cm,0.65*cm,f'Página {doc_obj.page}'); canvas.restoreState()
    doc.build(elements,onFirstPage=footer,onLaterPages=footer)
    return buffer.getvalue()

def generar_pdf_vehiculo(datos):
    buffer = io.BytesIO()
    doc = SimpleDocTemplate(buffer, pagesize=A4,
        rightMargin=2*cm, leftMargin=2*cm, topMargin=2*cm, bottomMargin=2*cm)
    elements = []
    AZUL  = colors.HexColor('#1a3a5c')
    GRIS  = colors.HexColor('#f5f5f5')
    titulo_style = ParagraphStyle('t', fontSize=16, textColor=AZUL, alignment=TA_CENTER, fontName='Helvetica-Bold')
    sec_style    = ParagraphStyle('s', fontSize=9,  textColor=colors.white, backColor=AZUL,
                                  fontName='Helvetica-Bold', spaceAfter=0, spaceBefore=6, borderPad=4)
    pie_style    = ParagraphStyle('p', fontSize=7,  textColor=colors.grey, alignment=TA_CENTER)
    import os as _os
    LOGO_PATH = _os.path.join(_os.path.dirname(__file__), 'logo.jpg')
    if _os.path.exists(LOGO_PATH):
        _lw = 4*cm; _lh = _lw / (1024/219)
        logo_img = RLImage(LOGO_PATH, width=_lw, height=_lh)
    else:
        logo_img = Paragraph("INSTAPALMA", titulo_style)
    cab_t = ParagraphStyle('ct', fontName='Helvetica-Bold', fontSize=16, textColor=AZUL, alignment=1, leading=20)
    cab = Table([[logo_img, Paragraph('PARTE DE VEHÍCULO', cab_t)]], colWidths=[5*cm, 12*cm])
    cab.setStyle(TableStyle([('VALIGN',(0,0),(-1,-1),'MIDDLE'),('LEFTPADDING',(0,0),(-1,-1),0),('RIGHTPADDING',(0,0),(-1,-1),0)]))
    elements.append(cab)
    elements.append(HRFlowable(width="100%", thickness=2, color=AZUL, spaceAfter=6))
    elements.append(Spacer(1, 0.2*cm))

    t_gen = Table([
        ['Matrícula', datos.get('matricula',''), 'Mes', datos.get('mes','')],
        ['Marca/Modelo', datos.get('marca_modelo',''), 'Fecha', datos.get('fecha','')],
    ], colWidths=[3*cm, 6.5*cm, 2.5*cm, 5*cm])
    t_gen.setStyle(TableStyle([
        ('BACKGROUND',(0,0),(0,-1),AZUL),('BACKGROUND',(2,0),(2,-1),AZUL),
        ('TEXTCOLOR',(0,0),(0,-1),colors.white),('TEXTCOLOR',(2,0),(2,-1),colors.white),
        ('FONTNAME',(0,0),(0,-1),'Helvetica-Bold'),('FONTNAME',(2,0),(2,-1),'Helvetica-Bold'),
        ('FONTSIZE',(0,0),(-1,-1),9),
        ('GRID',(0,0),(-1,-1),0.5,colors.lightgrey),('PADDING',(0,0),(-1,-1),6),
    ]))
    elements.append(t_gen)
    elements.append(Spacer(1,0.3*cm))

    elements.append(Paragraph("KILÓMETROS", sec_style))
    t_km = Table([
        ['Km inicio mes', datos.get('km_inicio',''), 'Km fin mes', datos.get('km_fin','')],
        ['Próximo cambio aceite (km)', datos.get('proximo_aceite',''), '', ''],
    ], colWidths=[5*cm, 4.5*cm, 4*cm, 3.5*cm])
    t_km.setStyle(TableStyle([
        ('BACKGROUND',(0,0),(0,-1),GRIS),('BACKGROUND',(2,0),(2,-1),GRIS),
        ('FONTNAME',(0,0),(0,-1),'Helvetica-Bold'),('FONTNAME',(2,0),(2,-1),'Helvetica-Bold'),
        ('FONTSIZE',(0,0),(-1,-1),9),
        ('GRID',(0,0),(-1,-1),0.5,colors.lightgrey),('PADDING',(0,0),(-1,-1),6),
        ('SPAN',(1,1),(3,1)),
    ]))
    elements.append(t_km)
    elements.append(Spacer(1,0.3*cm))

    elements.append(Paragraph("ESTADO NEUMÁTICOS", sec_style))
    t_neum = Table([[datos.get('estado_neumaticos','Ninguno')]], colWidths=[17*cm])
    t_neum.setStyle(TableStyle([
        ('FONTSIZE',(0,0),(-1,-1),9),('GRID',(0,0),(-1,-1),0.5,colors.lightgrey),
        ('PADDING',(0,0),(-1,-1),6),('BACKGROUND',(0,0),(-1,-1),GRIS),
    ]))
    elements.append(t_neum)
    elements.append(Spacer(1,0.3*cm))

    elements.append(Paragraph("CONDUCTORES", sec_style))
    cond_rows = [['Conductor', 'Desde', 'Hasta']]
    for linea in (datos.get('conductores','') or '').split('\n'):
        linea = linea.strip()
        if not linea: continue
        partes = [p.strip() for p in linea.replace('—','-').split('-',2)]
        if len(partes) >= 3:
            cond_rows.append([partes[0], partes[1], partes[2]])
        elif len(partes) == 2:
            cond_rows.append([partes[0], partes[1], ''])
        else:
            cond_rows.append([linea, '', ''])
    t_cond = Table(cond_rows, colWidths=[8*cm, 4.5*cm, 4.5*cm])
    t_cond.setStyle(TableStyle([
        ('BACKGROUND',(0,0),(-1,0),AZUL),('TEXTCOLOR',(0,0),(-1,0),colors.white),
        ('FONTNAME',(0,0),(-1,0),'Helvetica-Bold'),('FONTSIZE',(0,0),(-1,-1),9),
        ('GRID',(0,0),(-1,-1),0.5,colors.lightgrey),('PADDING',(0,0),(-1,-1),6),
        ('ROWBACKGROUNDS',(0,1),(-1,-1),[colors.white,GRIS]),
    ]))
    elements.append(t_cond)
    elements.append(Spacer(1,0.3*cm))

    elements.append(Paragraph("MANTENIMIENTOS REALIZADOS", sec_style))
    mant_rows = [['Concepto', 'Fecha', 'Km']]
    for linea in (datos.get('mantenimientos','') or '').split('\n'):
        linea = linea.strip()
        if not linea: continue
        partes = [p.strip() for p in linea.replace('—','-').split('-',2)]
        if len(partes) >= 3:
            mant_rows.append([partes[0], partes[1], partes[2]])
        elif len(partes) == 2:
            mant_rows.append([partes[0], partes[1], ''])
        else:
            mant_rows.append([linea, '', ''])
    t_mant = Table(mant_rows, colWidths=[9*cm, 4*cm, 4*cm])
    t_mant.setStyle(TableStyle([
        ('BACKGROUND',(0,0),(-1,0),AZUL),('TEXTCOLOR',(0,0),(-1,0),colors.white),
        ('FONTNAME',(0,0),(-1,0),'Helvetica-Bold'),('FONTSIZE',(0,0),(-1,-1),9),
        ('GRID',(0,0),(-1,-1),0.5,colors.lightgrey),('PADDING',(0,0),(-1,-1),6),
        ('ROWBACKGROUNDS',(0,1),(-1,-1),[colors.white,GRIS]),
    ]))
    elements.append(t_mant)
    elements.append(Spacer(1,0.3*cm))

    elements.append(Paragraph("OBSERVACIONES / PRÓXIMOS MANTENIMIENTOS", sec_style))
    t_obs = Table([[datos.get('observaciones','Ninguna')]], colWidths=[17*cm])
    t_obs.setStyle(TableStyle([
        ('FONTSIZE',(0,0),(-1,-1),9),('GRID',(0,0),(-1,-1),0.5,colors.lightgrey),
        ('PADDING',(0,0),(-1,-1),6),
    ]))
    elements.append(t_obs)
    elements.append(Spacer(1,0.3*cm))

    elements.append(Paragraph("GOLPES Y DESPERFECTOS", sec_style))
    t_golp = Table([[datos.get('golpes','Ninguno')]], colWidths=[17*cm])
    t_golp.setStyle(TableStyle([
        ('FONTSIZE',(0,0),(-1,-1),9),('GRID',(0,0),(-1,-1),0.5,colors.lightgrey),
        ('PADDING',(0,0),(-1,-1),6),('BACKGROUND',(0,0),(-1,-1),GRIS),
    ]))
    elements.append(t_golp)
    elements.append(Spacer(1,0.5*cm))

    elements.append(HRFlowable(width="100%", thickness=1, color=colors.lightgrey, spaceAfter=4))
    elements.append(Paragraph("Instapalma — Parte de Vehículo generado automáticamente", pie_style))
    doc.build(elements)
    return buffer.getvalue()

def generar_resumen_vehiculo(datos):
    return (
        f"📋 *Resumen — Parte de Vehículo*\n"
        f"━━━━━━━━━━━━━━━━━━━━\n"
        f"🚗 {datos.get('matricula','')} | {datos.get('marca_modelo','')}\n"
        f"📅 Mes: {datos.get('mes','')}\n"
        f"📍 Km inicio: {datos.get('km_inicio','')} | Km fin: {datos.get('km_fin','')}\n"
        f"🔧 Próx. aceite: {datos.get('proximo_aceite','')} km\n"
        f"🔴 Neumáticos: {datos.get('estado_neumaticos','')}\n"
        f"👤 Conductores:\n{datos.get('conductores','')}\n"
        f"🛠️ Mantenimientos:\n{datos.get('mantenimientos','')}\n"
        f"📝 Observaciones: {datos.get('observaciones','')}\n"
        f"⚠️ Golpes: {datos.get('golpes','')}\n"
        f"━━━━━━━━━━━━━━━━━━━━\n"
        f"¿Es correcto? Responde *SÍ* para enviar o *NO* para cancelar."
    )

def finalizar_vehiculo(numero, datos):
    import threading
    mat = datos.get('matricula','').replace(' ','_').upper()
    mes = datos.get('mes','').replace('/','_').replace(' ','_')
    nombre_pdf = f"{mes}-{mat}-VEHICULO.pdf"
    pdf_bytes = generar_pdf_vehiculo(datos)

    # Guardar en DB y enviar WhatsApp primero (no bloquear)
    vid = guardar_vehiculo(datos, numero)
    BOT_URL = os.environ.get('RAILWAY_PUBLIC_DOMAIN', 'bot-production-66b8.up.railway.app')
    if vid:
        pdf_url = f"https://{BOT_URL}/vehiculos/{vid}/pdf"
        caption = f"Parte Vehiculo - {mat} - {mes}\nKm: {datos.get('km_inicio','')} a {datos.get('km_fin','')}"
        notify_supervisors(caption, media_url=pdf_url)
        op_wa = numero if numero.startswith("whatsapp:") else f"whatsapp:{numero}"
        enviar_whatsapp(op_wa, "Parte de vehiculo enviado. Aqui tienes tu copia:", media_url=pdf_url)

    borrar_estado(numero)

    # Email en hilo separado para no bloquear la respuesta
    def enviar_email_vehiculo():
        try:
            msg_email = MIMEMultipart()
            msg_email['From']    = GMAIL_USER
            msg_email['To']      = ', '.join([SUPERVISOR_EMAIL_1, SUPERVISOR_EMAIL_2])
            msg_email['Subject'] = f"[VEHICULO] Parte - {mat} - {mes}"
            body_txt = (
                f"Parte de vehiculo generado.\n\n"
                f"Matricula: {datos.get('matricula','')}\n"
                f"Modelo: {datos.get('marca_modelo','')}\n"
                f"Mes: {mes}\n"
                f"Km inicio: {datos.get('km_inicio','')} | Km fin: {datos.get('km_fin','')}\n"
            )
            msg_email.attach(MIMEText(body_txt, 'plain'))
            part = MIMEApplication(pdf_bytes, Name=nombre_pdf)
            part.add_header('Content-Disposition', f'attachment; filename="{nombre_pdf}"')
            msg_email.attach(part)
            with smtplib.SMTP_SSL('smtp.gmail.com', 465) as srv:
                srv.login(GMAIL_USER, GMAIL_APP_PASSWORD)
                srv.sendmail(GMAIL_USER, [SUPERVISOR_EMAIL_1, SUPERVISOR_EMAIL_2], msg_email.as_string())
            print("Email vehiculo OK")
        except Exception as e:
            print(f"Error email vehiculo: {e}")

    threading.Thread(target=enviar_email_vehiculo, daemon=True).start()


@app.route('/webhook', methods=['GET'])
def webhook_verify():
    mode = request.args.get('hub.mode')
    token = request.args.get('hub.verify_token')
    challenge = request.args.get('hub.challenge')
    if mode == 'subscribe' and token == 'instapalma2024':
        return challenge, 200
    return 'Forbidden', 403

@app.route('/webhook', methods=['POST'])
def webhook():
    # Detectar si es Meta Cloud API (JSON) o Twilio (form)
    if request.is_json:
        data = request.get_json()
        try:
            entry = data['entry'][0]['changes'][0]['value']
            msg_obj = entry['messages'][0]
            incoming_msg = msg_obj.get('text', {}).get('body', '').strip()
            numero = 'whatsapp:+' + msg_obj['from']
            media_url = ''
        except (KeyError, IndexError):
            print('Webhook JSON recibido sin mensaje de texto procesable', flush=True)
            return 'OK', 200
    else:
        incoming_msg = request.form.get('Body', '').strip()
        numero = request.form.get('From', '')
        # Capturar media adjunta (foto enviada por el operario)
        num_media = int(request.form.get('NumMedia', 0))
        media_url = request.form.get('MediaUrl0', '') if num_media > 0 else ''

    print(f'Webhook entrada: tipo={request.content_type} numero={numero!r} cuerpo={incoming_msg!r}', flush=True)
    use_meta = request.is_json

    class MetaMsg:
        def __init__(self):
            self._body = None
        def body(self, text):
            self._body = text
            enviar_whatsapp(numero, text)

    class MetaResp:
        def __init__(self):
            self._msg = MetaMsg()
        def message(self):
            return self._msg
        def __str__(self):
            return ''

    if use_meta:
        resp = MetaResp()
    else:
        resp = MessagingResponse()
    msg = resp.message()
    estado = get_estado(numero)

    # Comando reset en cualquier momento
    if normalizar(incoming_msg) in ['reset', 'reiniciar', 'restart']:
        borrar_estado(numero)
        msg.body("🔄 Conversación reiniciada. Escribe *parte* para comenzar de nuevo.")
        return str(resp)

    # Agenda de Alberto («agenda»): apartado aparte del menú, solo para su número.
    try:
        import agenda_bot as _agenda
        _en_flujo_agenda = bool(estado) and (estado or {}).get('paso') not in (None, '', 'menu_principal')
        _resp_agenda = _agenda.procesar(numero, incoming_msg, _en_flujo_agenda,
                                        destino=request.form.get('To', ''))
    except Exception as _e_agenda:
        print(f'Error en la agenda: {_e_agenda}', flush=True)
        _resp_agenda = None
    if isinstance(_resp_agenda, str) and _resp_agenda.startswith('\x00'):
        # El asistente contesta en un mensaje aparte (cuando termina); a Twilio, respuesta vacía.
        return str(MessagingResponse()) if not use_meta else ('OK', 200)
    if _resp_agenda:
        msg.body(_resp_agenda)
        return str(resp) if not use_meta else ('OK', 200)

    # Gestión prioritaria de aprobación por Alberto. Debe ejecutarse antes de
    # cualquier flujo activo (herramienta, vehículos, etc.).
    _numero_aprobador = numero.replace('whatsapp:', '').replace('+', '').strip()
    if _numero_aprobador == '34690875940':
        import re as _re_apr
        _m_apr = _re_apr.match(r'^(aprobar|rechazar)\s+(\d+)$', normalizar(incoming_msg))
        if _m_apr:
            _accion_apr = _m_apr.group(1)
            _vac_id_apr = int(_m_apr.group(2))
            _estado_apr = 'aprobada' if _accion_apr == 'aprobar' else 'rechazada'
            _row_apr = aprobar_rechazar_vacacion(_vac_id_apr, _estado_apr)
            if _row_apr:
                _op_num, _op_nombre_bd, _fi, _ff, _dias = _row_apr
                _op_nombre = _op_nombre_bd or nombre_operario(_op_num)
                _op_wa = _op_num if _op_num.startswith('whatsapp:') else f'whatsapp:{_op_num}'
                _num_op_limpio = _op_num.replace('whatsapp:', '').replace('+', '').strip()
                if _estado_apr == 'aprobada':
                    _saldo_apr = get_saldo_vacaciones(_num_op_limpio)
                    _saldo_txt_apr = f"\n📊 Te quedan *{_saldo_apr[0] - _saldo_apr[1]}* días de vacaciones." if _saldo_apr else ''
                    enviar_whatsapp(_op_wa, f"✅ *Vacaciones aprobadas*\nTus vacaciones del {_fi} al {_ff} ({_dias} días) han sido aprobadas por Alberto. ¡Disfrútalas! 🌴{_saldo_txt_apr}")
                    msg.body(f"✅ Vacaciones de {_op_nombre} ({_fi} – {_ff}, {_dias} días) aprobadas.")
                else:
                    enviar_whatsapp(_op_wa, f"❌ *Vacaciones no aprobadas*\nTu solicitud del {_fi} al {_ff} no ha sido aprobada. Contacta con Alberto.")
                    msg.body(f"❌ Vacaciones de {_op_nombre} rechazadas. El operario ha sido notificado.")
            else:
                msg.body(f"No encontré una solicitud pendiente #{_vac_id_apr}. Verifica el número.")
            return str(resp) if not use_meta else ('OK', 200)

    # Gestión de pedidos e incidencias; atiende comandos de validación de Alberto y estados activos.
    if gestionar_pedidos(numero, incoming_msg, msg):
        return str(resp) if not use_meta else ('OK', 200)

    # Submenú de consultas de OTs abierto escribiendo OT/OTS.
    if estado and estado.get('paso') == 'ot_consulta_menu':
        _op_ot = ''.join(c for c in incoming_msg if c.isdigit())
        if _op_ot in ('1', '2', '3', '4', '5'):
            borrar_estado(numero)
            try:
                _ot_consulta(numero, _op_ot, msg)
            except Exception as _ot_menu_exc:
                print(f'Error consultando categoría OT {_op_ot}: {_ot_menu_exc}', flush=True)
                msg.body('⚠️ No pude consultar esa categoría ahora. Escribe *8* para volver a intentarlo.')
            return str(resp) if not use_meta else ('OK', 200)
        msg.body(OT_MENU)
        return str(resp) if not use_meta else ('OK', 200)

    # Cierre de OT por el operario («OT 178 terminada ...»): se guarda para la app de OT de Claude.
    try:
        import ot_respuestas as _ot_resp
        _resp_cierre = _ot_resp.registrar_respuesta(numero, incoming_msg, media_url, OPERARIOS,
                                                    SUPERVISOR_WA, enviar_whatsapp)
    except Exception as _e_cierre:
        print(f'Error registrando cierre de OT: {_e_cierre}', flush=True)
        _resp_cierre = None
    if _resp_cierre:
        msg.body(_resp_cierre)
        return str(resp) if not use_meta else ('OK', 200)

    # Gestión de OTs TBSA desde el bot.
    if gestionar_ot_whatsapp(numero, incoming_msg, msg):
        return str(resp) if not use_meta else ('OK', 200)

    # Mantenimiento preventivo de supermercados TBSA (producción).
    _msg_sup_cmd = normalizar(incoming_msg).strip()
    _paso_sup_actual = str((estado or {}).get('paso',''))
    if _paso_sup_actual.startswith('sup_') and _msg_sup_cmd in ('cancelar','cancel','cancelar prueba'):
        borrar_estado(numero)
        msg.body('✅ Formulario de mantenimiento cancelado. No se guardó ni se envió ningún informe.')
        return str(resp) if not use_meta else ('OK', 200)
    if _msg_sup_cmd == 'prueba mantenimiento supermercado':
        msg.body('El modo de pruebas está desactivado. Para iniciar un mantenimiento, escribe *Mantenimiento supermercado*.')
        return str(resp) if not use_meta else ('OK', 200)
    if _msg_sup_cmd == 'mantenimiento supermercado':
        if _paso_sup_actual.startswith('sup_'):
            msg.body('Ya hay un formulario activo. Respóndelo o escribe *cancelar* antes de iniciar otro.')
        elif _paso_sup_actual and _paso_sup_actual != 'menu_principal':
            msg.body('Tienes otra gestión activa. Termínala o cancélala antes de iniciar el mantenimiento.')
        else:
            _start_supermercado(numero, msg, test_mode=False)
        return str(resp) if not use_meta else ('OK', 200)

    # Mantenimiento de centros de transformación (CT).
    _msg_ct_cmd=normalizar(incoming_msg).strip()
    _paso_ct_actual=str((estado or {}).get('paso',''))
    if _paso_ct_actual.startswith('ct_') and _msg_ct_cmd in ('cancelar','cancel'):
        borrar_estado(numero)
        msg.body('✅ Revisión de CT cancelada. No se guardó ningún registro ni se envió correo.')
        return str(resp) if not use_meta else ('OK', 200)
    if _msg_ct_cmd in ('mantenimiento ct','mantenimiento de ct','revision ct','revisión ct','mantenimiento centro de transformación','mantenimiento de centro de transformación'):
        if _paso_ct_actual.startswith('ct_'):
            msg.body('Ya hay una revisión de CT activa. Respóndela o escribe *cancelar* antes de iniciar otra.')
        elif _paso_ct_actual and _paso_ct_actual!='menu_principal':
            msg.body('Tienes otra gestión activa. Termínala o cancélala antes de iniciar la revisión de CT.')
        else:
            _start_ct(numero,msg)
        return str(resp) if not use_meta else ('OK', 200)

    # Detectar arranque mantenimiento GE
    _msg_inicio_ge = normalizar(incoming_msg)
    # El mantenimiento GE solo se inicia con el comando exacto.
    _comando_ge = (_msg_inicio_ge == 'mantenimiento ge')
    if not (estado and str(estado.get('paso', '')).startswith('herr_')) and _comando_ge:
        num_limpio_ge2 = numero.replace('whatsapp:','').replace('+','').strip()
        nombre_ge2 = OPERARIOS.get(num_limpio_ge2, '')
        if nombre_ge2:
            set_dato(numero, 'nombre_operario', nombre_ge2)
        set_dato(numero, 'fecha', datetime.now().strftime('%d/%m/%Y'))
        set_paso(numero, 'ge_localizacion')
        opciones = '\n'.join(f'{i+1}\ufe0f\u20e3 {l}' for i, l in enumerate(LOCALIZACIONES_GE))
        msg.body(f"🔧 *Mantenimiento GE — TBSA*\n\nFecha: {datetime.now().strftime('%d/%m/%Y')}\n\n¿Cuál es la *ubicación*?\n\n{opciones}")
        return str(resp) if not use_meta else ('OK', 200)

    # Detectar arranque mantenimiento GE
    if False and any(p in normalizar(incoming_msg) for p in MENSAJES_MANTENIMIENTO_GE):
        iniciar_mantenimiento_ge(numero)
        msg.body(
            "\U0001f527 *Mantenimiento GE \u2014 TBSA*\n\n"
            f"Fecha: {datetime.now().strftime('%d/%m/%Y')}\n\n"
            "1\ufe0f\u20e3 \u00bfCu\u00e1l es la *ubicaci\u00f3n*?\n\n"
            "1\ufe0f\u20e3 Spar Mederos\n"
            "2\ufe0f\u20e3 Spar El Paso\n"
            "3\ufe0f\u20e3 Spar Triana\n"
            "4\ufe0f\u20e3 Central de Servicios\n"
            "5\ufe0f\u20e3 Grupo M\u00f3vil"
        )
        return str(resp) if not use_meta else ('OK', 200)

    # Detectar arranque vehiculo
    if any(p in normalizar(incoming_msg) for p in MENSAJES_VEHICULO):
        iniciar_vehiculo(numero)
        msg.body(
            "🚗 *Bot de Vehículos — Instapalma*\n\n"
            "Vamos a registrar el parte mensual paso a paso.\n\n"
            "1️⃣ ¿Cuál es la *matrícula* del vehículo?"
        )
        return str(resp) if not use_meta else ('OK', 200)

    # ══════════════════════════════════════════════════════════════════════════
    # HERRAMIENTA — Flujo conversacional
    # ══════════════════════════════════════════════════════════════════════════
    msg_n_herr = normalizar(incoming_msg)
    num_limpio = numero.replace('whatsapp:','').replace('+','').strip()
    nombre_op = nombre_operario(numero)

    BOT_URL_H = os.environ.get('RAILWAY_PUBLIC_DOMAIN', 'bot-production-66b8.up.railway.app')

    def _enviar_pdf_herramienta(seccion):
        """Genera PDF, lo guarda en BD y devuelve la URL pública."""
        import time
        pdf_bytes = generar_pdf_herramienta(seccion)
        ts = int(time.time())
        ref = f"HERR-{seccion.upper()}-{ts}"
        # Guardar en BD (reutiliza tabla stock_albaranes con numero=ref)
        try:
            _c = get_db(); _cur = _c.cursor()
            _cur.execute("""
                INSERT INTO stock_albaranes (numero, pdf_bytes)
                VALUES (%s, %s)
                ON CONFLICT (numero) DO UPDATE SET pdf_bytes=%s
            """, (ref, psycopg2.Binary(pdf_bytes), psycopg2.Binary(pdf_bytes)))
            _c.commit(); _cur.close(); _c.close()
        except Exception as _e:
            print(f"Error guardando PDF herramienta: {_e}")
        return f"https://{BOT_URL_H}/albaran/{ref}.pdf"

    MENU_HERRAMIENTA = (
        "🔧 *Control de Herramienta*\n\n"
        "¿Qué quieres hacer?\n\n"
        "1️⃣ Alta en obra\n"
        "2️⃣ Baja / devolución a almacén\n"
        "3️⃣ Listado almacén (PDF)\n"
        "4️⃣ Listado en obra (PDF)\n"
        "5️⃣ Listado personal (PDF)\n"
        "6️⃣ Revisión de herramienta"
    )

    # ── Arranque: palabra "herramienta" ───────────────────────────────────────
    if msg_n_herr.strip() == 'herramienta':
        set_paso(numero, 'herr_menu')
        msg.body(MENU_HERRAMIENTA)
        return str(resp) if not use_meta else ('OK', 200)

    # ── Comando exclusivo supervisor: nueva herramienta <nombre> ─────────────
    import re as _re_herr
    if num_limpio == '34690875940' and _re_herr.match(r'^nueva herramienta\s+.+', msg_n_herr):
        nombre_nueva = _re_herr.sub(r'^nueva herramienta\s+', '', msg_n_herr).strip()
        set_dato(numero, 'herr_nueva_nombre', nombre_nueva)
        set_paso(numero, 'herr_nueva_cantidad')
        msg.body(f"🔧 *{nombre_nueva.capitalize()}*\n\n¿Cuántas unidades entran al almacén?")
        return str(resp) if not use_meta else ('OK', 200)

    # ── Flujo activo de herramienta ───────────────────────────────────────────
    paso_herr = estado['paso'] if estado else None

    if paso_herr == 'herr_menu':
        op = msg_n_herr.strip()
        if op == '1':
            set_paso(numero, 'herr_alta_nombre')
            msg.body("🔧 *Alta en obra*\n\n¿Qué herramienta vas a sacar?\n_(Escribe el nombre, ej: escalera 4 peldaños)_")
            return str(resp) if not use_meta else ('OK', 200)
        elif op == '2':
            set_paso(numero, 'herr_baja_nombre')
            msg.body("🔙 *Devolución a almacén*\n\n¿Qué herramienta devuelves?\n_(Escribe el nombre)_")
            return str(resp) if not use_meta else ('OK', 200)
        elif op == '3':
            borrar_estado(numero)
            try:
                url = _enviar_pdf_herramienta('almacen')
                msg.body(f"📋 *Listado Almacén:*\n{url}")
            except Exception as e:
                msg.body(f"❌ Error generando PDF: {e}")
            return str(resp) if not use_meta else ('OK', 200)
        elif op == '4':
            borrar_estado(numero)
            try:
                url = _enviar_pdf_herramienta('obra')
                msg.body(f"📋 *Herramienta en Obra:*\n{url}")
            except Exception as e:
                msg.body(f"❌ Error generando PDF: {e}")
            return str(resp) if not use_meta else ('OK', 200)
        elif op == '5':
            borrar_estado(numero)
            try:
                url = _enviar_pdf_herramienta('personal')
                msg.body(f"📋 *Herramienta Personal:*\n{url}")
            except Exception as e:
                msg.body(f"❌ Error generando PDF: {e}")
            return str(resp) if not use_meta else ('OK', 200)
        elif op == '6':
            import datetime as _dt
            _fecha = _dt.date.today().strftime('%d/%m/%Y')
            _nom = nombre_op
            set_paso(numero, 'herr_revision_espera')
            msg.body(
                f'*Revision mensual de herramienta - Instapalma*\n\n'
                f'Fecha: {_fecha}\n'
                f'Operario: {_nom}\n\n'
                'Por favor, confirma el estado de tu herramienta y EPIs asignados este mes:\n\n'
                '\u2705 Todo OK\n'
                '\u26a0\ufe0f Algun articulo deficiente o faltante\n\n'
                'Responde indicando que articulos estan bien y cuales tienen algun problema. Gracias.'
            )
            return str(resp) if not use_meta else ('OK', 200)
        else:
            msg.body(MENU_HERRAMIENTA)
            return str(resp) if not use_meta else ('OK', 200)

    elif paso_herr == 'herr_revision_espera':
        import datetime as _dt
        _fecha_hoy = str(_dt.date.today())
        _nom_rev = nombre_op
        _msg_low = msg_n_herr.strip().lower()
        # Detectar respuesta OK
        if any(k in _msg_low for k in ['todo ok', 'ok', '\u2705', 'todo bien', 'correcto', 'bien']):
            # Guardar en BD como resultado OK
            try:
                _conn = get_db(); _cur = _conn.cursor()
                _cur.execute(
                    'INSERT INTO herramienta_revisiones (fecha, trabajador, resultado, observaciones) VALUES (%s,%s,%s,%s)',
                    (_fecha_hoy, _nom_rev, 'ok', 'Todo correcto')
                )
                _conn.commit(); _cur.close(); _conn.close()
            except Exception as _e:
                print(f'Error guardando revision: {_e}')
            borrar_estado(numero)
            msg.body('\u2705 Revision registrada correctamente. Gracias ' + _nom_rev + '!')
            try:
                enviar_whatsapp(SUPERVISOR_WA, 
                    '\u2705 *Revision herramienta - OK*\n'
                    + '\U0001f477 Operario: ' + _nom_rev + '\n'
                    + '\U0001f4c5 Fecha: ' + _fecha_hoy)
            except Exception as _en:
                print('Error notif revision OK: ' + str(_en))
            return str(resp) if not use_meta else ('OK', 200)
        # Detectar incidencia
        elif any(k in _msg_low for k in ['\u26a0', 'incidencia', 'falta', 'deficiente', 'roto', 'mal', 'problema', 'faltante']):
            set_paso(numero, 'herr_revision_detalle')
            msg.body('\u26a0\ufe0f Entendido. Describe brevemente que articulos tienen problema o faltan:')
            return str(resp) if not use_meta else ('OK', 200)
        # El operario escribe directamente el detalle (sin poner OK ni ⚠️)
        else:
            # Guardar como incidencia con lo que haya escrito
            try:
                _conn = get_db(); _cur = _conn.cursor()
                _cur.execute(
                    'INSERT INTO herramienta_revisiones (fecha, trabajador, resultado, observaciones) VALUES (%s,%s,%s,%s)',
                    (_fecha_hoy, _nom_rev, 'incidencia', msg_n_herr.strip())
                )
                _conn.commit(); _cur.close(); _conn.close()
            except Exception as _e:
                print(f'Error guardando revision: {_e}')
            borrar_estado(numero)
            msg.body('\u26a0\ufe0f Revision con incidencia registrada. Gracias ' + _nom_rev + '. Alberto sera notificado.')
            # Notificar a ambos supervisores
            enviar_whatsapp(SUPERVISOR_WA, 
                f'\u26a0\ufe0f *Revision herramienta - Incidencia*\n\nOperario: {_nom_rev}\nFecha: {_fecha_hoy}\n\nDetalle:\n{msg_n_herr.strip()}'
            )
            return str(resp) if not use_meta else ('OK', 200)

    elif paso_herr == 'herr_revision_detalle':
        import datetime as _dt
        _fecha_hoy = str(_dt.date.today())
        _nom_rev = nombre_op
        _detalle = msg_n_herr.strip()
        try:
            _conn = get_db(); _cur = _conn.cursor()
            _cur.execute(
                'INSERT INTO herramienta_revisiones (fecha, trabajador, resultado, observaciones) VALUES (%s,%s,%s,%s)',
                (_fecha_hoy, _nom_rev, 'incidencia', _detalle)
            )
            _conn.commit(); _cur.close(); _conn.close()
        except Exception as _e:
            print(f'Error guardando revision detalle: {_e}')
        borrar_estado(numero)
        msg.body('\u26a0\ufe0f Revision con incidencia registrada. Gracias ' + _nom_rev + '. Alberto sera notificado.')
        enviar_whatsapp(SUPERVISOR_WA, 
            f'\u26a0\ufe0f *Revision herramienta - Incidencia*\n\nOperario: {_nom_rev}\nFecha: {_fecha_hoy}\n\nDetalle:\n{_detalle}'
        )
        return str(resp) if not use_meta else ('OK', 200)

    elif paso_herr == 'herr_alta_nombre':

        set_dato(numero, 'herr_nombre', incoming_msg.strip())
        set_paso(numero, 'herr_alta_obra')
        msg.body(f"📍 ¿En qué obra o lugar se va a usar?\n_(Escribe el nombre de la obra)_")
        return str(resp) if not use_meta else ('OK', 200)

    elif paso_herr == 'herr_alta_obra':
        datos_herr = estado.get('datos', {}) if estado else {}
        nombre_herr = datos_herr.get('herr_nombre', incoming_msg.strip())
        obra_herr = incoming_msg.strip()
        borrar_estado(numero)
        ok, respuesta = herramienta_alta_obra(nombre_herr, obra_herr, numero, nombre_op)
        msg.body(respuesta)
        if ok:
            enviar_whatsapp(SUPERVISOR_WA, f"🏗️ *Alta herramienta en obra*\n👷 {nombre_op}\n🔧 {nombre_herr}\n📍 {obra_herr}")
        return str(resp) if not use_meta else ('OK', 200)

    elif paso_herr == 'herr_baja_nombre':
        nombre_herr = incoming_msg.strip()
        set_dato(numero, 'herr_nombre', nombre_herr)
        set_paso(numero, 'herr_baja_obra')
        msg.body(f"📍 ¿De qué obra viene?\n_(Escribe el nombre de la obra)_")
        return str(resp) if not use_meta else ('OK', 200)

    elif paso_herr == 'herr_baja_obra':
        datos_herr = estado.get('datos', {}) if estado else {}
        nombre_herr = datos_herr.get('herr_nombre', '')
        obra_herr = incoming_msg.strip()
        borrar_estado(numero)
        ok, respuesta = herramienta_baja_obra(nombre_herr, None, numero, nombre_op)
        msg.body(respuesta)
        if ok:
            enviar_whatsapp(SUPERVISOR_WA, f"🔙 *Devolución herramienta → almacén*\n👷 {nombre_op}\n🔧 {nombre_herr}\n📍 Obra: {obra_herr}")
        return str(resp) if not use_meta else ('OK', 200)

    elif paso_herr == 'herr_nueva_cantidad':
        datos_herr = estado.get('datos', {}) if estado else {}
        nombre_nueva = datos_herr.get('herr_nueva_nombre', '')
        try:
            cantidad = int(incoming_msg.strip())
            if cantidad <= 0:
                raise ValueError
        except ValueError:
            msg.body("⚠️ Escribe un número válido de unidades.")
            return str(resp) if not use_meta else ('OK', 200)
        borrar_estado(numero)
        # Insertar o sumar al stock
        try:
            _c = get_db(); _cur = _c.cursor()
            _cur.execute("""
                INSERT INTO herramienta (nombre, tipo, stock_almacen)
                VALUES (%s, 'almacen', %s)
                ON CONFLICT (nombre) DO UPDATE
                  SET stock_almacen = herramienta.stock_almacen + EXCLUDED.stock_almacen
                RETURNING stock_almacen
            """, (nombre_nueva, cantidad))
            stock_total = _cur.fetchone()[0]
            _c.commit(); _cur.close(); _c.close()
            msg.body(f"✅ *{nombre_nueva.capitalize()}* añadida al almacén.\n📦 Stock actual: {int(stock_total)} ud.")
            enviar_whatsapp(SUPERVISOR_WA, f"📦 *Nueva herramienta en almacén*\n🔧 {nombre_nueva.capitalize()}\n➕ {cantidad} ud. añadidas\n📦 Total: {int(stock_total)} ud.")
        except Exception as _e:
            msg.body(f"❌ Error al guardar: {_e}")
        return str(resp) if not use_meta else ('OK', 200)

    # ── Almacén: Listado PDF de stock ─────────────────────────────────────────
    msg_n = normalizar(incoming_msg)
    if msg_n.startswith('listado stock') or msg_n.startswith('pdf stock') or msg_n == 'listado':
        import re as _re
        familia_filtro = None
        # Extraer familia si viene: "listado stock cables", "pdf stock tubos"
        m_fam = _re.search(r'(?:listado stock|pdf stock|listado)\s+(.+)', msg_n)
        if m_fam:
            f_raw = m_fam.group(1).strip()
            if f_raw and f_raw not in ['todo', 'todos', 'completo']:
                familia_filtro = f_raw
        import threading as _th
        def _gen_listado():
            try:
                titulo = f"LISTADO STOCK — {familia_filtro.upper()}" if familia_filtro else "LISTADO COMPLETO DE STOCK"
                pdf_bytes = generar_pdf_stock(titulo=titulo, familia_filtro=familia_filtro)
                import hashlib as _hs
                ts = datetime.now().strftime('%Y%m%d%H%M%S')
                ref = f"STOCK-{ts}"
                subir_pdf_albaran(pdf_bytes, ref)
                pdf_url = f"https://bot-production-66b8.up.railway.app/albaran/{ref}.pdf"
                texto = f"📊 *{titulo}*\n\nListado generado."
                # El PDF debe llegar al usuario que lo pidió por el bot.
                enviar_whatsapp(numero, texto, media_url=pdf_url)
            except Exception as e:
                notify_supervisors(f"❌ Error generando listado: {e}")
        _th.Thread(target=_gen_listado, daemon=True).start()
        msg.body("⏳ Generando PDF de stock, te lo envío en un momento...")
        return str(resp) if not use_meta else ('OK', 200)

    # ── Almacén: Salida ───────────────────────────────────────────────────────
    if normalizar(incoming_msg).strip() in MENSAJES_STOCK_SALIDA:
        num_limpio = numero.replace('whatsapp:','').replace('+','').strip()
        nombre_conocido = OPERARIOS.get(num_limpio, '')
        if nombre_conocido:
            set_dato(numero, 'nombre_operario', nombre_conocido)
        set_dato(numero, 'stock_lineas', [])
        set_paso(numero, 'stock_salida_obra')
        msg.body(
            "📤 *SALIDA DE ALMACÉN*\n\n"
            "¿Para qué *obra o cliente* es esta salida?\n"
            "_Ejemplo: Ayuntamiento Los Llanos — Calle Real_"
        )
        return str(resp) if not use_meta else ('OK', 200)

    # ── Almacén: Devolución ───────────────────────────────────────────────────
    if normalizar(incoming_msg).strip() in MENSAJES_STOCK_DEVOL:
        num_limpio = numero.replace('whatsapp:','').replace('+','').strip()
        nombre_conocido = OPERARIOS.get(num_limpio, '')
        if nombre_conocido:
            set_dato(numero, 'nombre_operario', nombre_conocido)
        set_dato(numero, 'stock_lineas', [])
        set_paso(numero, 'stock_devol_obra')
        msg.body(
            "📥 *DEVOLUCIÓN A ALMACÉN*\n\n"
            "¿De qué obra procede el material?\n"
            "_Escribe el nombre de la obra_"
        )
        return str(resp) if not use_meta else ('OK', 200)

    # ── Almacén: Consulta de stock ────────────────────────────────────────────
    # ── Paso: consulta_menu (qué consultar) ──────────────────────────────────
    if paso_herr == 'consulta_menu':
        op = msg_n_herr.strip()
        if op == '1':
            # Stock Almacén → submenu buscar/PDF
            set_paso(numero, 'consulta_stock_almacen')
            msg.body(
                "📦 *Stock Almacén*\n\n"
                "1️⃣ Buscar por artículo\n"
                "2️⃣ Listado completo en PDF"
            )
            return str(resp) if not use_meta else ('OK', 200)
        elif op == '2':
            # Stock Herramienta → PDF directo
            borrar_estado(numero)
            try:
                url = _enviar_pdf_herramienta('almacen')
                msg.body(f"🔧 *Stock de herramienta:*\n{url}")
            except Exception as e:
                msg.body(f"❌ Error generando PDF: {e}")
            return str(resp) if not use_meta else ('OK', 200)
        else:
            msg.body(
                "🔍 *CONSULTA*\n\n"
                "1️⃣ Stock Almacén\n"
                "2️⃣ Stock Herramienta"
            )
            return str(resp) if not use_meta else ('OK', 200)

    # ── Paso: consulta_stock_almacen (buscar artículo / PDF) ─────────────────
    if paso_herr == 'consulta_stock_almacen':
        op = msg_n_herr.strip()
        if op == '1':
            borrar_estado(numero)
            set_paso(numero, 'stock_consulta')
            msg.body("🔍 ¿Qué artículo quieres consultar?\n_Escribe el nombre o parte de él_")
            return str(resp) if not use_meta else ('OK', 200)
        elif op == '2':
            borrar_estado(numero)
            try:
                pdf_bytes = generar_pdf_stock(titulo='LISTADO COMPLETO DE STOCK')
                import uuid as _uuid
                fname = f"stock_almacen_{datetime.now().strftime('%Y%m%d_%H%M%S')}_{_uuid.uuid4().hex[:6]}"
                url = subir_pdf_albaran(pdf_bytes, fname)
                msg.body(f"📦 *Listado completo de almacén:*\n{url}")
            except Exception as e:
                msg.body(f"❌ Error generando PDF: {e}")
            return str(resp) if not use_meta else ('OK', 200)
        else:
            msg.body(
                "📦 *Stock Almacén*\n\n"
                "1️⃣ Buscar por artículo\n"
                "2️⃣ Listado completo en PDF"
            )
            return str(resp) if not use_meta else ('OK', 200)



    # ── Paso: herr_stock_familia (el usuario elige familia) ───────────────────
    if paso_herr == 'herr_stock_familia':
        datos_h = estado.get('datos', {}) if estado else {}
        familias = datos_h.get('herr_familias', [])
        entrada = msg_n_herr.strip()
        # Puede ser número o texto
        familia_sel = None
        if entrada.isdigit():
            idx = int(entrada) - 1
            if 0 <= idx < len(familias):
                familia_sel = familias[idx]
        else:
            # Buscar coincidencia parcial
            for f in familias:
                if entrada in f or f in entrada:
                    familia_sel = f
                    break
        if not familia_sel:
            borrar_estado(numero)
            msg.body("⚠️ Familia no reconocida. Escribe `consulta` para volver a intentarlo.")
            return str(resp) if not use_meta else ('OK', 200)
        borrar_estado(numero)
        # Generar listado de esa familia
        try:
            _c = get_db(); _cur = _c.cursor()
            _cur.execute("""
                SELECT nombre, stock_almacen, observaciones
                FROM herramienta
                WHERE LOWER(nombre) LIKE %s
                  AND tipo != 'personal'
                ORDER BY nombre
            """, (f"%{familia_sel}%",))
            rows = _cur.fetchall()
            _cur.close(); _c.close()
            if not rows:
                msg.body(f"⚠️ No hay herramienta de la familia *{familia_sel.capitalize()}* en almacén.")
            else:
                lineas = [f"🔧 *{r[0]}*: {r[1]} ud." + (f"\n   _{r[2]}_" if r[2] else "") for r in rows]
                msg.body(f"📦 *Familia: {familia_sel.capitalize()}*\n\n" + "\n".join(lineas))
        except Exception as e:
            msg.body(f"❌ Error: {e}")
        return str(resp) if not use_meta else ('OK', 200)

    if normalizar(incoming_msg).strip() in MENSAJES_STOCK_CONSULTA:
        # Mostrar menú de consulta
        set_paso(numero, 'consulta_menu')
        msg.body(
            "🔍 *CONSULTA*\n\n"
            "1️⃣ Material de almacén\n"
            "2️⃣ Stock de herramienta"
        )
        return str(resp) if not use_meta else ('OK', 200)

    if False and normalizar(incoming_msg).strip() in []:  # bloque original desactivado
        # Intentar extraer el material de la misma frase
        msg_norm = normalizar(incoming_msg)
        busqueda = msg_norm
        for p in MENSAJES_STOCK_CONSULTA:
            busqueda = busqueda.replace(p, '').strip()
        if busqueda:
            mat, err = buscar_material_msg(busqueda)
            if err:
                if isinstance(err, tuple) and err[0] == 'RETALES':
                    candidatos = err[1]
                    lineas = []
                    for c in candidatos:
                        precio = float(c[5]) if len(c) > 5 and c[5] else 0
                        precio_txt = f" — {precio:.2f} €/ud".replace(".",",") if precio > 0 else ""
                        lineas.append(f"• *{c[1]}*: {c[3]} {c[2]}{precio_txt}")
                    msg.body("🔍 *Resultados encontrados:*\n\n" + "\n".join(lineas))
                else:
                    msg.body(err if isinstance(err, str) else str(err))
            else:
                stock = mat[3]; minimo = mat[4]; unidad = mat[2]; nombre_mat = mat[1]
                precio = float(mat[5]) if len(mat) > 5 and mat[5] else 0
                alerta = "\n⚠️ *Stock por debajo del mínimo*" if stock <= minimo and minimo > 0 else ""
                precio_txt = f"\nPrecio unitario: *{precio:.2f} €*" if precio > 0 else ""
                msg.body(f"🔍 *{nombre_mat}*\nStock actual: *{stock} {unidad}*\nStock mínimo: {minimo} {unidad}{precio_txt}{alerta}")
        else:
            set_paso(numero, 'stock_consulta')
            msg.body("🔍 ¿Qué material quieres consultar?\n_Escribe el nombre o parte de él_")
        return str(resp) if not use_meta else ('OK', 200)

    # Detectar resumen fin de mes
    if any(p in normalizar(incoming_msg) for p in MENSAJES_RESUMEN_MES):
        num_limpio = numero.replace('whatsapp:','').replace('+','').strip()
        nombre_conocido = OPERARIOS.get(num_limpio, '')
        if nombre_conocido:
            set_dato(numero, 'nombre_operario', nombre_conocido)
            set_paso(numero, 'resumen_mes')
        else:
            set_paso(numero, 'resumen_nombre')
        msg.body(
            "📊 *RESUMEN FIN DE MES — Instapalma*\n\n"
            + (f"Hola {nombre_conocido}! 👷\n\n" if nombre_conocido else "")
            + "1️⃣ ¿De qué *mes* es el resumen?\n_Ejemplo: Junio 2026_"
            if nombre_conocido else
            "📊 *RESUMEN FIN DE MES — Instapalma*\n\n"
            "Para empezar, ¿cuál es tu *nombre completo*?"
        )
        return str(resp) if not use_meta else ('OK', 200)

    # Detectar solicitud de vacaciones solo fuera de un resumen mensual activo.
    # Dentro de las horas diarias, por ejemplo "15 vacaciones", es un registro
    # del resumen y no debe arrancar el formulario de solicitud de vacaciones.
    _paso_actual = str(estado.get('paso', '')) if estado else ''
    if not _paso_actual.startswith('resumen_') and any(p in normalizar(incoming_msg) for p in MENSAJES_VACACIONES):
        iniciar_vacaciones(numero)
        # Ver si el número está registrado
        num_limpio = numero.replace('whatsapp:','').replace('+','').strip()
        nombre_conocido = OPERARIOS.get(num_limpio, '')
        if nombre_conocido:
            set_dato(numero, 'nombre_operario', nombre_conocido)
            set_paso(numero, 'vac_inicio')
            saldo = get_saldo_vacaciones(numero.replace('whatsapp:','').replace('+','').strip())
            saldo_txt = f"\n📊 Días disponibles: *{saldo[0] - saldo[1]}* de {saldo[0]}" if saldo else ""
            msg.body(
                f"🌴 *Solicitud de Vacaciones — Instapalma*\n"
                f"Hola {nombre_conocido}!{saldo_txt}\n\n"
                f"1️⃣ ¿Cuál es la *fecha de inicio*?\n_Ejemplo: 14/07/2026_"
            )
        else:
            set_paso(numero, 'vac_nombre')
            msg.body(
                "🌴 *Solicitud de Vacaciones — Instapalma*\n\n"
                "Para continuar, ¿cuál es tu *nombre completo*?"
            )
        return str(resp) if not use_meta else ('OK', 200)

    # ── Menú principal: "hola" ────────────────────────────────────────────────
    if normalizar(incoming_msg).strip() in MENSAJES_HOLA:
        set_paso(numero, 'menu_principal')
        msg.body(MENU_PRINCIPAL)
        return str(resp) if not use_meta else ('OK', 200)

    # ── Selección del menú principal ──────────────────────────────────────────
    if estado and estado.get('paso') == 'menu_principal':
        op = msg_n_herr.strip()
        borrar_estado(numero)
        if op == '1':
            iniciar_parte(numero)
            msg.body("👷 *Bot de Partes de Trabajo — Instapalma*\n\nVamos a crear tu parte paso a paso.\n\n1️⃣ ¿Cuál es la *fecha* del parte?\n\n_Escribe en formato DD/MM/YYYY o escribe *hoy* para usar la fecha de hoy ({})_".format(datetime.now().strftime('%d/%m/%Y')))
        elif op == '2':
            set_paso(numero, 'pedido_menu')
            msg.body('📦 *Gestión de Pedidos*\n\n1️⃣ Realizar pedido\n2️⃣ Incidencia de pedido\n0️⃣ Volver al menú principal')
        elif op == '8' or normalizar(op) in ('almacen', 'almacén', 'gestión de almacén', 'gestion de almacen'):
            set_paso(numero, 'almacen_menu')
            msg.body(MENU_ALMACEN)
        elif op == '3':
            set_paso(numero, 'herr_menu')
            msg.body(MENU_HERRAMIENTA)
        elif op == '4':
            iniciar_vacaciones(numero)
            num_limpio2 = numero.replace('whatsapp:','').replace('+','').strip()
            nombre_conocido2 = OPERARIOS.get(num_limpio2, '')
            if nombre_conocido2:
                set_dato(numero, 'nombre_operario', nombre_conocido2)
                set_paso(numero, 'vac_inicio')
            else:
                set_paso(numero, 'vac_nombre')
            msg.body("🏖️ *Solicitud de Vacaciones*\n\n¿Cuál es tu nombre completo?" if not nombre_conocido2 else f"🏖️ *Solicitud de Vacaciones*\n\nHola {nombre_conocido2}! ¿Desde qué fecha?\n_Ejemplo: 01/08/2026_")
        elif op == '5':
            num_limpio2 = numero.replace('whatsapp:','').replace('+','').strip()
            nombre_conocido2 = OPERARIOS.get(num_limpio2, '')
            if nombre_conocido2:
                set_dato(numero, 'nombre_operario', nombre_conocido2)
                set_paso(numero, 'resumen_mes')
            else:
                set_paso(numero, 'resumen_nombre')
            msg.body("📊 *RESUMEN FIN DE MES*\n\n¿De qué mes es el resumen?\n_Ejemplo: Junio 2026_" if nombre_conocido2 else "📊 *RESUMEN FIN DE MES*\n\n¿Cuál es tu nombre completo?")
        elif op == '6':
            set_paso(numero, 'vehiculo_menu')
            msg.body("🚗 *Vehículos*\n\nEscribe *vehiculo* para acceder al módulo de mantenimiento.")
        elif op in ('7','mantenimiento'):
            set_paso(numero, 'mantenimiento_menu')
            msg.body(MENU_MANTENIMIENTO)
        else:
            msg.body(MENU_PRINCIPAL)
        return str(resp) if not use_meta else ('OK', 200)

    # ── Submenú Mantenimiento ────────────────────────────────────────────────
    if estado and estado.get('paso') == 'mantenimiento_menu':
        op_mant = normalizar(incoming_msg).strip().replace('(', '').replace(')', '')
        if op_mant in ('0','menu','volver','volver al menu','atras','cancelar','cancel'):
            set_paso(numero, 'menu_principal')
            msg.body(MENU_PRINCIPAL)
        elif op_mant in ('1','ge','mantenimiento ge','mantenimiento ge tbsa','grupo electrogeno','mantenimiento grupo electrogeno'):
            borrar_estado(numero)
            num_limpio_ge = numero.replace('whatsapp:','').replace('+','').strip()
            nombre_ge = OPERARIOS.get(num_limpio_ge, '')
            if nombre_ge:
                set_dato(numero, 'nombre_operario', nombre_ge)
            set_dato(numero, 'fecha', datetime.now().strftime('%d/%m/%Y'))
            set_paso(numero, 'ge_localizacion')
            opciones = '\n'.join(f'{i+1}\ufe0f\u20e3 {l}' for i, l in enumerate(LOCALIZACIONES_GE))
            msg.body(f"🔧 *Mantenimiento GE — TBSA*\n\nFecha: {datetime.now().strftime('%d/%m/%Y')}\n\n1️⃣ ¿Cuál es la *ubicación*?\n\n{opciones}")
        elif op_mant in ('2','supermercado','mantenimiento supermercado','mantenimiento preventivo supermercado','mantenimiento preventivo supermercado tbsa'):
            borrar_estado(numero)
            _start_supermercado(numero, msg, test_mode=False)
        elif op_mant in ('3','ct','mantenimiento ct','mantenimiento de ct','mantenimiento de centros de transformacion','mantenimiento de centros de transformacion ct','centros de transformacion'):
            borrar_estado(numero)
            _start_ct(numero,msg)
        else:
            set_paso(numero, 'mantenimiento_menu')
            msg.body('No reconocí esa opción.\n\n'+MENU_MANTENIMIENTO)
        return str(resp) if not use_meta else ('OK', 200)

    # ── Submenú Almacén ───────────────────────────────────────────────────────
    if estado and estado.get('paso') == 'almacen_menu':
        op = msg_n_herr.strip()
        borrar_estado(numero)
        num_limpio2 = numero.replace('whatsapp:','').replace('+','').strip()
        nombre_conocido2 = OPERARIOS.get(num_limpio2, '')
        if op == '21':
            if nombre_conocido2:
                set_dato(numero, 'nombre_operario', nombre_conocido2)
            set_dato(numero, 'stock_lineas', [])
            set_paso(numero, 'stock_salida_obra')
            msg.body("📤 *SALIDA DE ALMACÉN*\n\n¿Para qué *obra o cliente* es esta salida?\n_Ejemplo: Ayuntamiento Los Llanos — Calle Real_")
        elif op == '22':
            if nombre_conocido2:
                set_dato(numero, 'nombre_operario', nombre_conocido2)
            set_dato(numero, 'stock_lineas', [])
            set_paso(numero, 'stock_devol_obra')
            msg.body("📥 *DEVOLUCIÓN A ALMACÉN*\n\n¿De qué obra procede el material?\n_Escribe el nombre de la obra_")
        elif op == '23':
            set_paso(numero, 'consulta_menu')
            msg.body("🔍 *CONSULTA*\n\n1️⃣ Material de almacén\n2️⃣ Stock de herramienta")
        else:
            set_paso(numero, 'almacen_menu')
            msg.body(MENU_ALMACEN)
        return str(resp) if not use_meta else ('OK', 200)

    if not estado:
        if any(p in normalizar(incoming_msg) for p in MENSAJES_INICIO):
            iniciar_parte(numero)
            msg.body(
                "👷 *Bot de Partes de Trabajo — Instapalma*\n\n"
                "Vamos a crear tu parte paso a paso.\n\n"
                "1️⃣ ¿Cuál es la *fecha* del parte?\n\n"
                "_Escribe en formato DD/MM/YYYY o escribe *hoy* para usar la fecha de hoy ({})_".format(datetime.now().strftime('%d/%m/%Y'))
            )
        else:
            msg.body("Hola 👋 Escribe *hola* para ver el menú o *parte* para crear un parte de trabajo.")
        return str(resp)

    paso = estado['paso']
    datos = estado['datos']

    if paso == 'fecha':
        texto = incoming_msg.strip()
        if normalizar(texto) in ['hoy', 'today']:
            fecha_val = datetime.now().strftime('%d/%m/%Y')
        else:
            import re as _re
            # Acepta DD/MM/YYYY, DD-MM-YYYY, DD/MM/YY
            m = _re.match(r'^(\d{1,2})[/\-](\d{1,2})[/\-](\d{2,4})$', texto)
            if m:
                d, mo, y = m.group(1), m.group(2), m.group(3)
                if len(y) == 2:
                    y = '20' + y
                try:
                    datetime.strptime(f"{d.zfill(2)}/{mo.zfill(2)}/{y}", '%d/%m/%Y')
                    fecha_val = f"{d.zfill(2)}/{mo.zfill(2)}/{y}"
                except ValueError:
                    msg.body("⚠️ Fecha no válida. Escribe la fecha en formato *DD/MM/YYYY* o escribe *hoy*.")
                    return str(resp)
            else:
                msg.body(
                    f"1️⃣ ¿Cuál es la *fecha* del parte?\n\n"
                    f"Escribe la fecha en formato *DD/MM/YYYY*\n"
                    f"_(o escribe *hoy* para usar la fecha de hoy: {datetime.now().strftime('%d/%m/%Y')})_"
                )
                return str(resp)
        set_dato(numero, 'fecha', fecha_val)
        set_paso(numero, 'cliente')
        msg.body("2️⃣ ¿Cuál es el *cliente*?")

    elif paso == 'cliente':
        set_dato(numero, 'cliente', incoming_msg.upper())
        set_paso(numero, 'obra')
        msg.body("3️⃣ ¿Cuál es la *obra*?")

    elif paso == 'obra':
        set_dato(numero, 'obra', incoming_msg.upper())
        set_paso(numero, 'operarios')
        msg.body(
            "4️⃣ *Operarios y horas*\n\n"
            "Escribe cada operario en una línea:\n"
            "_Ejemplo:_\n"
            "JORGE GARCIA — 8h\n"
            "ANTONIO — 6h"
        )

    elif paso == 'operarios':
        import re
        lineas = [l.strip() for l in incoming_msg.strip().split('\n') if l.strip()]
        errores = []
        for linea in lineas:
            # Debe tener texto (nombre) Y número de horas
            tiene_nombre = bool(re.search(r'[a-záéíóúüñA-ZÁÉÍÓÚÜÑ]', linea))
            tiene_horas  = bool(re.search(r'\d+[\.,]?\d*\s*h(?:oras?|rs?)?', linea, re.IGNORECASE))
            if not tiene_nombre or not tiene_horas:
                errores.append(linea)
        if not lineas:
            msg.body(
                "⚠️ No has escrito ningún operario.\n\n"
                "Escribe uno por línea:\n"
                "_NOMBRE — 8h_"
            )
        elif errores:
            lista = '\n'.join(f'• {l}' for l in errores)
            msg.body(
                f"⚠️ Formato incorrecto en:\n{lista}\n\n"
                "Cada línea debe tener *nombre* y *horas*:\n"
                "_JUAN GARCÍA — 8h_\n"
                "_ANTONIO — 6.5h_\n\n"
                "Escribe de nuevo la lista completa:"
            )
        else:
            set_dato(numero, 'operarios', incoming_msg)
            set_paso(numero, 'albaranes')
            msg.body(
                "5️⃣ *Albaranes*\n\n"
                "Escribe los albaranes como quieras, uno por línea.\n"
                "_Ejemplo:_\n"
                "DIEXFE 012604\n"
                "COELCA 9981\n\n"
                "Si no hay, escribe: *ninguno*"
            )

    elif paso == 'albaranes':
        if normalizar(incoming_msg) in ['ninguno', 'no', 'n']:
            set_dato(numero, 'albaranes', 'Ninguno')
        else:
            set_dato(numero, 'albaranes', incoming_msg)
        set_paso(numero, 'material_stock')
        msg.body(
            "6️⃣ *Material de stock* utilizado\n\n"
            "Escribe cada material separado por *;*\n"
            "_Ejemplo:_\n"
            "5m cable 2.5mm²; 2ud pulsador; 1 caja superficie\n\n"
            "O uno por línea:\n"
            "5m cable 2.5mm²\n"
            "2ud pulsador\n\n"
            "Si no hay, escribe: *ninguno*"
        )

    elif paso == 'material_stock':
        val = incoming_msg if normalizar(incoming_msg) != 'ninguno' else 'Ninguno'
        set_dato(numero, 'material_stock', val)
        set_paso(numero, 'devolucion_almacen')
        msg.body(
            "7️⃣ *Devolución a Almacén*\n\n"
            f"¿Devuelves algún material al almacén? Si respondes que sí, quedará asociado a la obra *{datos.get('obra') or 'sin indicar'}*.\n"
            "Indica cada material y cantidad. Si alguno procede de otra obra, escribe esa obra junto al material.\n"
            "_Ejemplo: 10m cable 2.5mm²; 3ud pulsador_\n\n"
            "Si no hay, escribe: *ninguno*"
        )

    elif paso == 'devolucion_almacen':
        val = 'Ninguno' if normalizar(incoming_msg) in ('ninguno','no','n') else incoming_msg.strip()
        set_dato(numero, 'devolucion_almacen', val)
        set_paso(numero, 'descripcion')
        msg.body("8️⃣ *Descripción* de los trabajos realizados:")

    elif paso == 'descripcion':
        set_dato(numero, 'descripcion', incoming_msg)
        set_paso(numero, 'terminado')
        msg.body("9️⃣ ¿El trabajo está *terminado*?\n\nResponde *SÍ* o *NO*")

    elif paso == 'terminado':
        if normalizar(incoming_msg) in ['si', 'sí', 's', 'yes']:
            set_dato(numero, 'terminado', 'Sí')
            set_dato(numero, 'tiempo_restante', '')
            set_dato(numero, 'verificaciones_finalizacion', {})
            set_paso(numero, COMPROBACIONES_CIERRE_PARTE[0]['paso'])
            msg.body(
                '✅ Trabajo marcado como terminado. Completa estas comprobaciones finales; responde *SÍ* o *NO* a cada una.\n\n'
                f"1️⃣ {COMPROBACIONES_CIERRE_PARTE[0]['pregunta']}"
            )
        elif normalizar(incoming_msg) in ['no', 'n']:
            set_dato(numero, 'terminado', 'No')
            set_paso(numero, 'tiempo_restante')
            msg.body("🔟 ¿Cuánto tiempo queda para terminarlo?\n\n_Ejemplo: 2 días, media jornada, 3 horas..._")
        else:
            msg.body("Responde *SÍ* si está terminado o *NO* si falta trabajo.")

    elif paso in [item['paso'] for item in COMPROBACIONES_CIERRE_PARTE]:
        comprobacion = next(item for item in COMPROBACIONES_CIERRE_PARTE if item['paso'] == paso)
        respuesta = normalizar(incoming_msg)
        if respuesta in ('si', 'sí', 's', 'yes'):
            valor_respuesta = 'Sí'
        elif respuesta in ('no', 'n'):
            valor_respuesta = 'No'
        else:
            msg.body(f"Responde *SÍ* o *NO*.\n\n{comprobacion['pregunta']}")
            return str(resp) if not use_meta else ('OK', 200)

        verificaciones = leer_verificaciones_cierre(datos)
        verificaciones[comprobacion['clave']] = valor_respuesta
        set_dato(numero, 'verificaciones_finalizacion', verificaciones)
        aviso = (
            f"⚠️ {comprobacion['obligacion']} para cumplir las normas de la empresa."
            if valor_respuesta == 'No' else ''
        )
        indice = next(i for i, item in enumerate(COMPROBACIONES_CIERRE_PARTE) if item['paso'] == paso)
        if indice + 1 < len(COMPROBACIONES_CIERRE_PARTE):
            siguiente = COMPROBACIONES_CIERRE_PARTE[indice + 1]
            set_paso(numero, siguiente['paso'])
            prefijo_aviso = f"{aviso}\n\n" if aviso else ''
            msg.body(
                f"{prefijo_aviso}➡️ Siguiente comprobación:\n{indice + 2}️⃣ {siguiente['pregunta']}\n\n"
                "Responde *SÍ* o *NO*."
            )
        else:
            set_paso(numero, 'firma_cliente')
            prefijo_aviso = f"{aviso}\n\n" if aviso else ''
            msg.body(prefijo_aviso + PREGUNTA_FIRMA_CLIENTE)

    elif paso == 'tiempo_restante':
        set_dato(numero, 'tiempo_restante', incoming_msg)
        set_paso(numero, 'firma_cliente')
        msg.body(PREGUNTA_FIRMA_CLIENTE)

    elif paso == 'firma_cliente':
        _r_firma = normalizar(incoming_msg)
        if _r_firma in ('si', 'sí', 's', 'yes'):
            set_dato(numero, 'firma_cliente', 'Sí')
        elif _r_firma in ('no', 'n'):
            set_dato(numero, 'firma_cliente', 'No')
        else:
            msg.body("Responde *SÍ* si el cliente tiene que firmar el parte o *NO* si no hace falta.")
            return str(resp) if not use_meta else ('OK', 200)
        set_paso(numero, 'confirmar')
        msg.body(generar_resumen(get_estado(numero)['datos']))

    elif paso == 'confirmar':
        if es_confirmacion(incoming_msg):
            finalizar_parte(numero, datos)
            msg.body(
                "✅ *Parte enviado correctamente.*\n\n"
                "Se ha notificado al supervisor por WhatsApp y email con PDF. ¡Gracias!"
            )
        elif es_cancelacion(incoming_msg):
            borrar_estado(numero)
            msg.body("❌ Parte cancelado. Escribe *parte* para crear uno nuevo.")
        else:
            msg.body("Responde *SÍ* para confirmar y enviar, o *NO* para cancelar.")

    # ── Flujo Mantenimiento GE ─────────────────────────────────────────────
    elif paso == 'ge_localizacion':
        op = incoming_msg.strip()
        if op in [str(i) for i in range(1, len(LOCALIZACIONES_GE)+1)]:
            loc = LOCALIZACIONES_GE[int(op)-1]
        elif any(normalizar(op) in normalizar(l) for l in LOCALIZACIONES_GE):
            loc = next(l for l in LOCALIZACIONES_GE if normalizar(op) in normalizar(l))
        else:
            opciones = "\n".join(f"{i+1}️⃣ {l}" for i, l in enumerate(LOCALIZACIONES_GE))
            msg.body(f"⚠️ Elige una opción válida:\n\n{opciones}")
            return str(resp) if not use_meta else ('OK', 200)
        set_dato(numero, 'localizacion', loc)
        set_paso(numero, 'ge_marca')
        msg.body(f"✅ *{loc}*\n\n2️⃣ ¿Cuál es la *marca* del grupo electrógeno?\n_Ejemplo: Inmesol, Himoinsa, FG Wilson_")

    elif paso == 'ge_marca':
        set_dato(numero, 'marca', incoming_msg.strip().upper())
        set_paso(numero, 'ge_modelo')
        msg.body("3️⃣ ¿Cuál es el *modelo*?")

    elif paso == 'ge_modelo':
        set_dato(numero, 'modelo', incoming_msg.strip().upper())
        set_paso(numero, 'ge_horas')
        msg.body("4️⃣ ¿Cuántas *horas* marca el contador?\n_Ejemplo: 1250_")

    elif paso == 'ge_horas':
        set_dato(numero, 'horas', incoming_msg.strip())
        set_dato(numero, 'ge_idx', 0)
        set_dato(numero, 'checklist', {})
        set_paso(numero, 'ge_checklist')
        item = CHECKLIST_GE[0]
        msg.body(
            f"✅ Datos registrados. Ahora el *checklist* ({len(CHECKLIST_GE)} puntos).\n\n"
            f"━━━━━━━━━━━━━━━━━━━━\n"
            f"🔍 *1/{len(CHECKLIST_GE)}* — {item}\n\n"
            f"Responde: *OK*, *NO* o *NA*\n"
            f"_(Añade obs. tras una coma: NO, fuga visible)_"
        )

    elif paso == 'ge_checklist':
        idx_actual = datos.get('ge_idx', 0)
        raw = incoming_msg.strip()
        # Parsear: "OK", "NO, obs", "NA, obs"
        partes = raw.split(',', 1)
        estado_raw = normalizar(partes[0].strip())
        obs_item = partes[1].strip() if len(partes) > 1 else ''
        if estado_raw in ['ok', 'si', 'sí', 's', 'bien', 'correcto']:
            estado_val = 'ok'
        elif estado_raw in ['no', 'mal', 'fallo', 'falla', 'error']:
            estado_val = 'no'
        elif estado_raw in ['na', 'n/a', 'n.a.', 'no aplica', 'no procede', 'np']:
            estado_val = 'na'
        else:
            item = CHECKLIST_GE[idx_actual]
            msg.body(
                f"⚠️ No entendí. Responde *OK*, *NO* o *NA*\n\n"
                f"🔍 *{idx_actual+1}/{len(CHECKLIST_GE)}* — {item}"
            )
            return str(resp) if not use_meta else ('OK', 200)
        item = CHECKLIST_GE[idx_actual]
        checklist = datos.get('checklist', {})
        checklist[item] = {'estado': estado_val, 'obs': obs_item}
        set_dato(numero, 'checklist', checklist)
        idx_siguiente = idx_actual + 1
        if idx_siguiente < len(CHECKLIST_GE):
            set_dato(numero, 'ge_idx', idx_siguiente)
            item_sig = CHECKLIST_GE[idx_siguiente]
            msg.body(
                f"🔍 *{idx_siguiente+1}/{len(CHECKLIST_GE)}* — {item_sig}\n\n"
                f"Responde: *OK*, *NO* o *NA*\n"
                f"_(Añade obs. tras una coma: NO, fuga visible)_"
            )
        else:
            set_dato(numero, 'ge_med_idx', 0)
            set_dato(numero, 'mediciones', {})
            set_paso(numero, 'ge_mediciones')
            med = MEDICIONES_GE[0]
            msg.body(
                f"✅ Checklist completado.\n\n"
                f"Ahora las *mediciones* ({len(MEDICIONES_GE)} valores).\n\n"
                f"📊 *1/{len(MEDICIONES_GE)}* — {med}:\n"
                f"_(Escribe el valor numérico, o *-* si no aplica)_"
            )

    elif paso == 'ge_mediciones':
        med_idx = datos.get('ge_med_idx', 0)
        mediciones = datos.get('mediciones', {})
        med_key = MEDICIONES_GE[med_idx]
        mediciones[med_key] = incoming_msg.strip()
        set_dato(numero, 'mediciones', mediciones)
        med_siguiente = med_idx + 1
        if med_siguiente < len(MEDICIONES_GE):
            set_dato(numero, 'ge_med_idx', med_siguiente)
            med_sig = MEDICIONES_GE[med_siguiente]
            msg.body(
                f"📊 *{med_siguiente+1}/{len(MEDICIONES_GE)}* — {med_sig}:\n"
                f"_(Escribe el valor o *-* si no aplica)_"
            )
        else:
            set_paso(numero, 'ge_observaciones')
            msg.body(
                "✅ Mediciones completadas.\n\n"
                "📝 *Observaciones generales*\n\n"
                "Escribe cualquier incidencia, recomendación o nota.\n"
                "Si no hay, escribe *ninguno*."
            )

    elif paso == 'ge_observaciones':
        val = incoming_msg if normalizar(incoming_msg) != 'ninguno' else ''
        set_dato(numero, 'observaciones_generales', val)
        set_paso(numero, 'ge_confirmar')
        datos = get_estado(numero)['datos']
        checklist = datos.get('checklist', {})
        nok = sum(1 for v in checklist.values() if v.get('estado') == 'ok')
        nno = sum(1 for v in checklist.values() if v.get('estado') == 'no')
        nna = sum(1 for v in checklist.values() if v.get('estado') == 'na')
        resumen = (
            f"📋 *RESUMEN MANTENIMIENTO GE*\n"
            f"━━━━━━━━━━━━━━━━━━━━\n"
            f"📅 {datos.get('fecha','')}\n"
            f"📍 {datos.get('localizacion','')}\n"
            f"⚙️ {datos.get('marca','')} {datos.get('modelo','')} — {datos.get('horas','')} h\n"
            f"━━━━━━━━━━━━━━━━━━━━\n"
            f"✅ OK: {nok}  ❌ NO: {nno}  ➖ N/A: {nna}\n"
        )
        if nno > 0:
            resumen += "\n⚠️ *Puntos con incidencia:*\n"
            for item, v in checklist.items():
                if v.get('estado') == 'no':
                    obs_txt = f" — {v['obs']}" if v.get('obs') else ''
                    resumen += f"  • {item}{obs_txt}\n"
        resumen += f"━━━━━━━━━━━━━━━━━━━━\n¿Es correcto? Responde *SÍ* o *NO*"
        msg.body(resumen)

    elif paso == 'ge_confirmar':
        if es_confirmacion(incoming_msg):
            datos = get_estado(numero)['datos']
            mid = guardar_mantenimiento_ge(datos, numero)
            borrar_estado(numero)
            BOT_URL = os.environ.get('RAILWAY_PUBLIC_DOMAIN', 'bot-production-66b8.up.railway.app')
            pdf_url = f"https://{BOT_URL}/mantto_ge/{mid}/pdf" if mid else None
            checklist = datos.get('checklist', {})
            nno = sum(1 for v in checklist.values() if v.get('estado') == 'no')
            caption = (
                f"🔧 *Mantto GE — {datos.get('localizacion','')}*\n"
                f"📅 {datos.get('fecha','')} | ⚙️ {datos.get('marca','')} {datos.get('modelo','')}\n"
                f"⏱️ {datos.get('horas','')} h | {'⚠️ ' + str(nno) + ' incidencias' if nno > 0 else '✅ Sin incidencias'}"
            )
            if pdf_url:
                notify_supervisors(caption, media_url=pdf_url)
            else:
                notify_supervisors(caption)
            # Email con PDF (en thread para no bloquear)
            if mid:
                import threading as _th_ge
                _datos_ge = {**datos, 'operario': nombre_operario(numero)}
                def _enviar_email_ge():
                    try:
                        pdf_bytes = generar_pdf_mantenimiento_ge(_datos_ge)
                        loc_clean = _datos_ge.get('localizacion','GE').replace(' ','_')
                        fecha_clean = _datos_ge.get('fecha','').replace('/','')
                        fname = f"ManttoGE_{loc_clean}_{fecha_clean}.pdf"
                        enviar_email_con_pdf(
                            destinatario=GMAIL_USER,
                            asunto=f"Mantenimiento GE — {_datos_ge.get('localizacion','')} — {_datos_ge.get('fecha','')}",
                            cuerpo=f"Adjunto el informe de mantenimiento preventivo del grupo electrógeno.\n\nUbicación: {_datos_ge.get('localizacion','')}\nFecha: {_datos_ge.get('fecha','')}\nMarca/Modelo: {_datos_ge.get('marca','')} {_datos_ge.get('modelo','')}\nHoras: {_datos_ge.get('horas','')}",
                            pdf_bytes=pdf_bytes,
                            nombre_pdf=fname
                        )
                    except Exception as e:
                        print(f"Error email mantto GE: {e}")
                _th_ge.Thread(target=_enviar_email_ge, daemon=True).start()
            msg.body("✅ *Mantenimiento registrado.*\n\nEl informe se ha enviado al supervisor. ¡Gracias!")
        elif es_cancelacion(incoming_msg):
            borrar_estado(numero)
            msg.body("❌ Mantenimiento cancelado.")
        else:
            msg.body("Responde *SÍ* para confirmar o *NO* para cancelar.")


    # ── Flujo mantenimiento de centros de transformación (CT) ───────────────
    elif paso == 'ct_operario':
        if not incoming_msg.strip():
            msg.body('Indica tu *nombre completo* para registrar la revisión de CT.')
        else:
            set_dato(numero,'operario',incoming_msg.strip()); set_paso(numero,'ct_direccion')
            msg.body('Indica el *CT y su dirección*.')

    elif paso == 'ct_direccion':
        if not incoming_msg.strip(): msg.body('Indica el *CT y su dirección* para continuar.')
        else:
            set_dato(numero,'ct_direccion',incoming_msg.strip()); set_paso(numero,'ct_titular')
            msg.body('¿Quién es el *titular* del centro de transformación?')

    elif paso == 'ct_titular':
        if not incoming_msg.strip(): msg.body('Indica el *titular* del CT.')
        else:
            set_dato(numero,'titular',incoming_msg.strip()); set_paso(numero,'ct_numero')
            msg.body('Indica el *número de CT*.')

    elif paso == 'ct_numero':
        if not incoming_msg.strip(): msg.body('Indica el *número de CT*.')
        else:
            set_dato(numero,'numero_ct',incoming_msg.strip()); set_paso(numero,'ct_tipo')
            msg.body('Selecciona la *categoría del mantenimiento*:\n*P* — preventivo (lista unificada de todas las tareas preventivas)\n*C* — correctivo (flujo separado)')

    elif paso == 'ct_tipo':
        raw_tipo=normalizar(incoming_msg.strip()).replace(' ','')
        mapa_ct={'p':'P','preventivo':'P','t':'P','trimestral':'P','a':'P','anual':'P','3a':'P','trienal':'P','trienalampliada':'P','c':'C','correctivo':'C'}
        tipo_ct=mapa_ct.get(raw_tipo)
        if not tipo_ct:
            msg.body('Categoría no válida. Responde *P* (preventivo) o *C* (correctivo).')
        else:
            set_dato(numero,'tipo_revision',tipo_ct); set_dato(numero,'tipo_revision_label',CT_TIPO_LABELS[tipo_ct]); set_paso(numero,'ct_jefe')
            msg.body('Indica el *jefe de trabajo y técnicos* que participan.')

    elif paso == 'ct_jefe':
        if not incoming_msg.strip(): msg.body('Indica el *jefe de trabajo y técnicos*.')
        else:
            set_dato(numero,'jefe_tecnicos',incoming_msg.strip())
            latest=get_estado(numero)['datos']
            _iniciar_checklist_ct(numero,latest,msg)

    elif paso in ('ct_descargo','ct_descargo_numero'):
        # Compatibilidad con sesiones antiguas: se presupone descargo y no se registra respuesta ni referencia.
        latest=get_estado(numero)['datos']
        _iniciar_checklist_ct(numero,latest,msg)

    elif paso == 'ct_checklist':
        datos_ct,skip_ct=_ct_migrar_sesion(numero,datos or {},paso)
        idx_ct=int(datos_ct.get('ct_idx',0)); items_ct=_ct_items(datos_ct)
        if skip_ct:
            msg.body('La comprobación retirada ya no forma parte del formulario. Continúo con la siguiente:\n\n'+_pregunta_ct(idx_ct,datos_ct))
            return str(resp) if not use_meta else ('OK', 200)
        if idx_ct<0 or idx_ct>=len(items_ct):
            set_dato(numero,'ct_idx',0); set_paso(numero,'ct_checklist')
            msg.body(_pregunta_ct(0,datos_ct))
        else:
            key_ct,section_ct,question_ct,kind_ct,_req_ct=items_ct[idx_ct]
            raw_ct=incoming_msg.strip(); checklist_ct=datos_ct.get('ct_checklist',{}) or {}
            if kind_ct=='value':
                if not raw_ct:
                    msg.body('La lectura no puede quedar vacía. Escribe el valor y sus unidades o *no medido*.\n\n'+_pregunta_ct(idx_ct,datos_ct))
                else:
                    checklist_ct[key_ct]={'tipo':'valor','valor':raw_ct,'pregunta':question_ct,'seccion':section_ct}
                    set_dato(numero,'ct_checklist',checklist_ct); _ct_avanzar(numero,datos_ct,idx_ct,msg)
            else:
                answer_ct=normalizar(raw_ct)
                accepted=('ok','no','na','n/a','no aplica','no procede') if kind_ct=='check_na' else ('ok','no')
                if answer_ct not in accepted:
                    choices='*OK*, *NO* o *N/A*' if kind_ct=='check_na' else '*OK* o *NO*'
                    msg.body(f'Respuesta no válida. Responde {choices}.\n\n'+_pregunta_ct(idx_ct,datos_ct))
                elif answer_ct=='no':
                    set_dato(numero,'ct_inc_idx',idx_ct); set_paso(numero,'ct_incidencia')
                    msg.body('⚠️ Describe la *incidencia observada* para esta respuesta NO; indica qué y dónde, su *prioridad* y el *plazo* previsto. Es obligatorio antes de continuar.\n\n'+question_ct)
                else:
                    estado_ct='N/A' if answer_ct in ('na','n/a','no aplica','no procede') else 'OK'
                    checklist_ct[key_ct]={'tipo':'check','estado':estado_ct,'incidencia':'','pregunta':question_ct,'seccion':section_ct}
                    set_dato(numero,'ct_checklist',checklist_ct); _ct_avanzar(numero,datos_ct,idx_ct,msg)

    elif paso == 'ct_incidencia':
        datos_ct,skip_ct=_ct_migrar_sesion(numero,datos or {},paso)
        items_ct=_ct_items(datos_ct); idx_ct=int(datos_ct.get('ct_inc_idx',datos_ct.get('ct_idx',0)))
        if skip_ct:
            msg.body('La comprobación retirada ya no forma parte del formulario; no hace falta registrar esa incidencia. Continúo con:\n\n'+_pregunta_ct(int(datos_ct.get('ct_idx',0)),datos_ct))
            return str(resp) if not use_meta else ('OK', 200)
        incident_ct=incoming_msg.strip()
        if not incident_ct or normalizar(incident_ct) in ('no','ninguno','ninguna','n/a','na','-'):
            msg.body('La descripción de la incidencia es obligatoria. Indica qué se observó y dónde.')
        elif idx_ct<0 or idx_ct>=len(items_ct):
            borrar_estado(numero); msg.body('La sesión perdió su referencia y se canceló sin guardar ningún registro.')
        else:
            key_ct,section_ct,question_ct,_kind_ct,_req_ct=items_ct[idx_ct]
            checklist_ct=datos_ct.get('ct_checklist',{}) or {}
            checklist_ct[key_ct]={'tipo':'check','estado':'NO','incidencia':incident_ct,'pregunta':question_ct,'seccion':section_ct}
            set_dato(numero,'ct_checklist',checklist_ct); _ct_avanzar(numero,datos_ct,idx_ct,msg)

    elif paso == 'ct_defecto':
        if not incoming_msg.strip(): msg.body('Describe la *avería o defecto que motivó* la intervención, indicando prioridad y plazo previsto.')
        else:
            set_dato(numero,'defecto',incoming_msg.strip()); set_paso(numero,'ct_trabajos')
            msg.body('Describe los *trabajos correctivos realizados* y el resultado.')

    elif paso == 'ct_trabajos':
        if not incoming_msg.strip(): msg.body('Describe los *trabajos correctivos realizados* y el resultado.')
        else:
            set_dato(numero,'trabajos_realizados',incoming_msg.strip()); set_paso(numero,'ct_observaciones')
            msg.body('📝 Escribe las *observaciones adicionales*. Si no hay, escribe *ninguna*.')

    elif paso == 'ct_observaciones':
        obs_ct='' if normalizar(incoming_msg.strip()) in ('ninguna','ninguno','no','n/a','na') else incoming_msg.strip()
        set_dato(numero,'observaciones',obs_ct); set_paso(numero,'ct_confirmar')
        latest_ct,_skip_obs_ct=_ct_migrar_sesion(numero,get_estado(numero)['datos'],'ct_observaciones'); items_ct=_ct_items(latest_ct); checks_ct=latest_ct.get('ct_checklist',{}) or {}
        n_ok_ct=sum(1 for k,_s,_q,kind,_r in items_ct if kind.startswith('check') and checks_ct.get(k,{}).get('estado')=='OK')
        n_no_ct=sum(1 for k,_s,_q,kind,_r in items_ct if kind.startswith('check') and checks_ct.get(k,{}).get('estado')=='NO')
        n_na_ct=sum(1 for k,_s,_q,kind,_r in items_ct if kind.startswith('check') and checks_ct.get(k,{}).get('estado')=='N/A')
        n_val_ct=sum(1 for k,_s,_q,kind,_r in items_ct if kind=='value' and checks_ct.get(k,{}).get('valor'))
        summary_ct=(f'🔌 *RESUMEN MANTENIMIENTO CT*\n━━━━━━━━━━━━━━━━━━━━\n🏢 CT: {latest_ct.get("ct_direccion","")} · Nº {latest_ct.get("numero_ct","")}\n'
                    f'👤 Titular: {latest_ct.get("titular","")}\n📅 {latest_ct.get("fecha_hora","")} · {latest_ct.get("tipo_revision_label","")}\n'
                    f'👷 Operario: {latest_ct.get("operario","")}\n━━━━━━━━━━━━━━━━━━━━\n✅ OK: {n_ok_ct} · ❌ NO: {n_no_ct} · ➖ N/A: {n_na_ct} · 📏 Medidas: {n_val_ct}\n')
        try: ct_version_summary=int(latest_ct.get('ct_form_version',1))
        except (TypeError,ValueError): ct_version_summary=1
        if ct_version_summary<8 and latest_ct.get('tipo_revision') in ('P','A','3A') and latest_ct.get('descargo')!='Sí':
            summary_ct+='\n⚠️ *INCOMPLETO:* sin descargo coordinado; no se realizaron las operaciones que lo requieren.\n'
        if any(k.startswith('seg_') and v.get('estado')=='NO' for k,v in checks_ct.items()):
            summary_ct+='\n🚨 *ATENCIÓN:* hay requisitos de seguridad marcados NO; no iniciar o continuar los trabajos hasta corregirlos.\n'
        if latest_ct.get('tipo_revision')=='C':
            summary_ct+=f'\nAvería: {latest_ct.get("defecto","")}\nTrabajos: {latest_ct.get("trabajos_realizados","")}\n'
        summary_ct+=f'\n📝 Observaciones: {obs_ct or "Ninguna"}\n━━━━━━━━━━━━━━━━━━━━\n¿Confirmas *guardar la revisión* y generar el PDF? Responde *SÍ* o *NO*.'
        msg.body(summary_ct)

    elif paso == 'ct_confirmar':
        if es_confirmacion(incoming_msg):
            latest_ct,_skip_confirm_ct=_ct_migrar_sesion(numero,get_estado(numero)['datos'],'ct_confirmar'); latest_ct['operario']=latest_ct.get('operario') or nombre_operario(numero)
            mid_ct=guardar_mantenimiento_ct(latest_ct)
            if not mid_ct:
                msg.body('⚠️ No pude guardar el mantenimiento CT. Los datos siguen en el formulario; responde *SÍ* para reintentar o *NO* para cancelar.')
            else:
                BOT_URL=os.environ.get('RAILWAY_PUBLIC_DOMAIN','bot-production-66b8.up.railway.app')
                pdf_url_ct=f'https://{BOT_URL}/mantenimiento-ct/{mid_ct}/pdf'
                borrar_estado(numero)
                msg.body(f'✅ *Revisión de CT registrada* (n.º {mid_ct}).\n📄 PDF: {pdf_url_ct}\nNo se envió correo: no hay destinatarios configurados.')
        elif es_cancelacion(incoming_msg):
            borrar_estado(numero); msg.body('❌ Revisión de CT cancelada. No se guardó ningún registro.')
        else: msg.body('Responde *SÍ* para guardar la revisión y generar el PDF, o *NO* para cancelar.')

    # ── Flujo mantenimiento preventivo supermercado TBSA ────────────────────
    elif paso == 'sup_operario':
        if not incoming_msg.strip():
            msg.body('Indica tu *nombre completo* para registrar el mantenimiento.')
        else:
            set_dato(numero, 'operario', incoming_msg.strip())
            set_paso(numero, 'sup_centro')
            msg.body('Cliente: *Tomás Barreto S.A.*\n¿Cuál es el *centro / supermercado*?')

    elif paso == 'sup_centro':
        if not incoming_msg.strip():
            msg.body('Indica el *centro / supermercado* para continuar.')
        else:
            set_dato(numero, 'centro', incoming_msg.strip())
            set_paso(numero, 'sup_fecha')
            msg.body(f'Centro: *{incoming_msg.strip()}*\n¿Cuál es la *fecha del mantenimiento*?\nEscribe DD/MM/YYYY o *hoy* ({datetime.now().strftime("%d/%m/%Y")}).')

    elif paso == 'sup_fecha':
        import re as _re_sup
        raw_fecha = incoming_msg.strip()
        if normalizar(raw_fecha) in ('hoy','today'):
            fecha_sup = datetime.now().strftime('%d/%m/%Y')
        else:
            m_sup = _re_sup.match(r'^(\d{1,2})[/\-](\d{1,2})[/\-](\d{2,4})$',raw_fecha)
            if not m_sup:
                msg.body('Fecha no válida. Escribe DD/MM/YYYY o *hoy*.')
                return str(resp) if not use_meta else ('OK', 200)
            d,mo,y=m_sup.groups(); y=('20'+y) if len(y)==2 else y
            try:
                fecha_sup=datetime.strptime(f'{d.zfill(2)}/{mo.zfill(2)}/{y}','%d/%m/%Y').strftime('%d/%m/%Y')
            except ValueError:
                msg.body('Fecha no válida. Escribe DD/MM/YYYY o *hoy*.')
                return str(resp) if not use_meta else ('OK', 200)
        set_dato(numero,'fecha',fecha_sup); set_dato(numero,'sup_idx',0); set_dato(numero,'checklist',{})
        set_paso(numero,'sup_checklist')
        msg.body(f'✅ Datos registrados: *{datos.get("centro","")}* · {fecha_sup}.\nSe realizarán {len(SUPERMERCADO_ITEMS)} comprobaciones.\n\n'+_pregunta_supermercado(0))

    elif paso == 'sup_checklist':
        idx = int(datos.get('sup_idx',0)); section, question, kind = SUPERMERCADO_ITEMS[idx]
        raw = incoming_msg.strip(); checklist = datos.get('checklist',{}) or {}
        if kind == 'value':
            if not raw:
                msg.body('El valor no puede quedar vacío. Escribe la medida con sus unidades, o *no medido / no aplica* si procede.\n\n'+_pregunta_supermercado(idx))
                return str(resp) if not use_meta else ('OK', 200)
            checklist[str(idx+1)]={'tipo':'valor','valor':raw,'pregunta':question}
            set_dato(numero,'checklist',checklist)
            _guardar_y_avanzar_supermercado(numero,datos,idx,msg)
        else:
            answer = normalizar(raw)
            if answer == 'ok':
                checklist[str(idx+1)]={'tipo':'check','estado':'OK','incidencia':'','pregunta':question}
                set_dato(numero,'checklist',checklist)
                _guardar_y_avanzar_supermercado(numero,datos,idx,msg)
            elif answer == 'no':
                set_dato(numero,'sup_inc_idx',idx)
                set_paso(numero,'sup_incidencia')
                msg.body('⚠️ Indica la *incidencia observada* para esta respuesta NO. Es necesario describirla antes de continuar.\n\n'+question)
            else:
                msg.body('Respuesta no válida. Para esta comprobación responde únicamente *OK* o *NO*.\n\n'+_pregunta_supermercado(idx))

    elif paso == 'sup_incidencia':
        idx=int(datos.get('sup_inc_idx',datos.get('sup_idx',0))); _,question,_kind=SUPERMERCADO_ITEMS[idx]
        incident=incoming_msg.strip()
        if not incident or normalizar(incident) in ('no','ninguno','ninguna','n/a','na','-'):
            msg.body('La descripción de la incidencia es obligatoria y no puede ser solo «no» o «ninguna». Indica qué se ha observado para: '+question)
            return str(resp) if not use_meta else ('OK', 200)
        checklist=datos.get('checklist',{}) or {}
        checklist[str(idx+1)]={'tipo':'check','estado':'NO','incidencia':incident,'pregunta':question}
        set_dato(numero,'checklist',checklist)
        _guardar_y_avanzar_supermercado(numero,datos,idx,msg)

    elif paso == 'sup_observaciones':
        observations = '' if normalizar(incoming_msg.strip()) in ('ninguna','ninguno','no','n/a','na') else incoming_msg.strip()
        set_dato(numero,'observaciones_generales',observations)
        set_paso(numero,'sup_confirmar')
        latest=get_estado(numero)['datos']; checks=latest.get('checklist',{}) or {}
        n_ok=sum(1 for i,(_,_,k) in enumerate(SUPERMERCADO_ITEMS,1) if k=='check' and checks.get(str(i),{}).get('estado')=='OK')
        n_no=sum(1 for i,(_,_,k) in enumerate(SUPERMERCADO_ITEMS,1) if k=='check' and checks.get(str(i),{}).get('estado')=='NO')
        n_values=sum(1 for i,(_,_,k) in enumerate(SUPERMERCADO_ITEMS,1) if k=='value' and checks.get(str(i),{}).get('valor'))
        total_values=sum(1 for _,_,k in SUPERMERCADO_ITEMS if k=='value')
        summary=(f'📋 *RESUMEN MANTENIMIENTO PREVENTIVO BT*\n━━━━━━━━━━━━━━━━━━━━\n'
                 f'🏢 Cliente: {latest.get("cliente","Tomás Barreto S.A.")}\n📍 Centro: {latest.get("centro","")}\n'
                 f'📅 Fecha: {latest.get("fecha","")}\n👷 Operario: {latest.get("operario","")}\n'
                 f'━━━━━━━━━━━━━━━━━━━━\n✅ OK: {n_ok} · ❌ NO: {n_no} · 📏 Valores: {n_values}/{total_values}\n')
        if n_no:
            summary += '\n⚠️ *Incidencias:*\n'
            for i,(sec,q,k) in enumerate(SUPERMERCADO_ITEMS,1):
                entry=checks.get(str(i),{})
                if k=='check' and entry.get('estado')=='NO': summary += f'• {i}. {q} — {entry.get("incidencia","")}\n'
        confirm_prompt = '¿Confirmas la prueba ficticia? Responde *SÍ* o *NO*.' if latest.get('modo_prueba') else '¿Confirmas el registro? Responde *SÍ* o *NO*.'
        summary += f'\n📝 Observaciones: {observations or "Ninguna"}\n━━━━━━━━━━━━━━━━━━━━\n{confirm_prompt}'
        msg.body(summary)

    elif paso == 'sup_confirmar':
        if es_confirmacion(incoming_msg):
            latest=get_estado(numero)['datos']
            latest['operario']=latest.get('operario') or nombre_operario(numero)
            if latest.get('modo_prueba') is True:
                import tempfile as _tempfile, uuid as _uuid
                pdf=generar_pdf_mantenimiento_supermercado(latest)
                token=_uuid.uuid4().hex
                pdf_path=os.path.join(_tempfile.gettempdir(),f'mantto_sup_prueba_{token}.pdf')
                with open(pdf_path,'wb') as _pdf_file: _pdf_file.write(pdf)
                BOT_URL=os.environ.get('RAILWAY_PUBLIC_DOMAIN','bot-production-66b8.up.railway.app')
                pdf_url=f'https://{BOT_URL}/mantenimiento-supermercado-prueba/{token}.pdf'
                borrar_estado(numero)
                msg.body(f'🧪 *Prueba completada.* No se creó un mantenimiento real ni se envió ningún correo.\n📄 PDF ficticio: {pdf_url}')
                return str(resp) if not use_meta else ('OK', 200)
            if latest.get('modo_prueba') is not False:
                borrar_estado(numero)
                msg.body('⚠️ La sesión no es válida para un registro operativo. No se guardó ni se envió ningún informe.')
                return str(resp) if not use_meta else ('OK', 200)
            mid=guardar_mantenimiento_supermercado(latest,numero)
            if not mid:
                msg.body('⚠️ No se pudo guardar el mantenimiento por un error de base de datos. Los datos siguen en el flujo; inténtalo de nuevo con *SÍ*.')
                return str(resp) if not use_meta else ('OK', 200)
            # TBSA maintenance PDF recipients; preserve the configured Alberto copy.
            recipients=[]
            for address in [GMAIL_USER,'rbarrera@tomasbarretosa.com','fconcepcion@tomasbarretosa.com','jarodriguez@tomasbarretosa.com']:
                if address and address.lower() not in [x.lower() for x in recipients]: recipients.append(address)
            BOT_URL=os.environ.get('RAILWAY_PUBLIC_DOMAIN','bot-production-66b8.up.railway.app')
            pdf_url=f'https://{BOT_URL}/mantenimiento-supermercado/{mid}/pdf'
            import threading as _th_sup
            def _email_supermercado():
                try:
                    pdf=generar_pdf_mantenimiento_supermercado(latest)
                    # Copia del PDF al chat personal de Alberto, enviada desde el bot oficial.
                    wa_caption=(f'🔧 *Mantenimiento preventivo BT — {latest.get("centro","")}*\n'
                                f'📅 {latest.get("fecha","")} · 👷 {latest.get("operario","")}\n'
                                f'📄 Informe registrado n.º {mid}')
                    try:
                        enviar_whatsapp('whatsapp:+34690875940', wa_caption, media_url=pdf_url)
                    except Exception as _wa_sup_exc:
                        print(f'Error enviando informe supermercado por el bot a Alberto: {_wa_sup_exc}', flush=True)
                    safe_centro=limpiar_nombre_archivo(latest.get('centro','CENTRO'))[:50]
                    safe_fecha=limpiar_nombre_archivo(latest.get('fecha',''))
                    enviar_email_con_pdf(recipients,
                        f'Mantenimiento preventivo BT — {latest.get("centro","")} — {latest.get("fecha","")}',
                        f'Adjunto el informe de mantenimiento preventivo de baja tensión.\n\nCliente: {latest.get("cliente","")}\nCentro: {latest.get("centro","")}\nFecha: {latest.get("fecha","")}\nOperario: {latest.get("operario","")}\nPDF: {pdf_url}',
                        pdf, f'ManttoBT_{safe_centro}_{safe_fecha}.pdf')
                except Exception as e:
                    print(f'Error email mantenimiento supermercado: {e}')
            _th_sup.Thread(target=_email_supermercado,daemon=True).start()
            borrar_estado(numero)
            msg.body(f'✅ *Mantenimiento registrado* (n.º {mid}). Se generará el PDF y se enviará por correo a los contactos TBSA configurados.\n📄 PDF: {pdf_url}')
        elif es_cancelacion(incoming_msg):
            borrar_estado(numero)
            msg.body('❌ Mantenimiento cancelado.')
        else:
            msg.body('Responde *SÍ* para confirmar el registro o *NO* para cancelar.')

    # ── Flujo vehículos ────────────────────────────────────────────────────
    elif paso == 'v_matricula':
        set_dato(numero, 'matricula', incoming_msg.upper())
        set_paso(numero, 'v_modelo')
        msg.body("2️⃣ *Marca y modelo* del vehículo:\n_Ejemplo: Ford Transit 2020_")

    elif paso == 'v_modelo':
        set_dato(numero, 'marca_modelo', incoming_msg)
        set_paso(numero, 'v_mes')
        msg.body("3️⃣ ¿A qué *mes* corresponde este parte?\n_Ejemplo: Junio 2026_")

    elif paso == 'v_mes':
        set_dato(numero, 'mes', incoming_msg)
        set_paso(numero, 'v_km_inicio')
        msg.body("4️⃣ *Km al inicio del mes*:")

    elif paso == 'v_km_inicio':
        set_dato(numero, 'km_inicio', incoming_msg)
        set_paso(numero, 'v_km_fin')
        msg.body("5️⃣ *Km al final del mes*:")

    elif paso == 'v_km_fin':
        set_dato(numero, 'km_fin', incoming_msg)
        set_paso(numero, 'v_aceite')
        msg.body("6️⃣ ¿A cuántos km es el *próximo cambio de aceite*?\n_Ejemplo: 85000_")

    elif paso == 'v_aceite':
        set_dato(numero, 'proximo_aceite', incoming_msg)
        set_paso(numero, 'v_neumaticos')
        msg.body(
            "7️⃣ *Estado de los neumáticos*\n\n"
            "_Ejemplo: Delanteros OK, traseros con desgaste_\n"
            "Si están bien, escribe: *OK*"
        )

    elif paso == 'v_neumaticos':
        set_dato(numero, 'estado_neumaticos', incoming_msg)
        set_paso(numero, 'v_conductores')
        msg.body(
            "8️⃣ *Conductores del mes*\n\n"
            "Escribe uno por línea con fechas:\n"
            "_NOMBRE - desde - hasta_\n"
            "Ejemplo:\n"
            "JUAN GARCÍA - 01/06 - 15/06\n"
            "PEDRO MARTÍN - 16/06 - 30/06\n\n"
            "Si solo hay uno todo el mes escribe el nombre."
        )

    elif paso == 'v_conductores':
        set_dato(numero, 'conductores', incoming_msg)
        set_paso(numero, 'v_mantenimientos')
        msg.body(
            "9️⃣ *Mantenimientos realizados*\n\n"
            "Escribe uno por línea:\n"
            "_CONCEPTO - FECHA - KM_\n"
            "Ejemplo:\n"
            "Cambio aceite - 10/06/2026 - 82000\n"
            "Revisión frenos - 20/06/2026 - 82500\n\n"
            "Si no hay, escribe: *ninguno*"
        )

    elif paso == 'v_mantenimientos':
        val = incoming_msg if normalizar(incoming_msg) != 'ninguno' else 'Ninguno'
        set_dato(numero, 'mantenimientos', val)
        set_paso(numero, 'v_observaciones')
        msg.body(
            "🔟 *Observaciones y próximos mantenimientos*\n\n"
            "Escribe lo que necesites.\n"
            "Si no hay, escribe: *ninguno*"
        )

    elif paso == 'v_observaciones':
        val = incoming_msg if normalizar(incoming_msg) != 'ninguno' else 'Ninguno'
        set_dato(numero, 'observaciones', val)
        set_paso(numero, 'v_golpes')
        msg.body(
            "1️⃣1️⃣ *Golpes y desperfectos*\n\n"
            "Describe cualquier daño visible.\n"
            "Si no hay, escribe: *ninguno*"
        )

    elif paso == 'v_golpes':
        val = incoming_msg if normalizar(incoming_msg) != 'ninguno' else 'Ninguno'
        set_dato(numero, 'golpes', val)
        set_paso(numero, 'v_confirmar')
        msg.body(generar_resumen_vehiculo(get_estado(numero)['datos']))

    elif paso == 'v_confirmar':
        if es_confirmacion(incoming_msg):
            finalizar_vehiculo(numero, datos)
            msg.body("✅ *Parte de vehículo enviado.* Se ha notificado al supervisor por WhatsApp y email. ¡Gracias!")
        elif es_cancelacion(incoming_msg):
            borrar_estado(numero)
            msg.body("❌ Parte cancelado. Escribe *vehiculo* para crear uno nuevo.")
        else:
            msg.body("Responde *SÍ* para confirmar y enviar, o *NO* para cancelar.")

    # ── Flujo Resumen Fin de Mes ──────────────────────────────────────────────
    elif paso == 'resumen_nombre':
        set_dato(numero, 'nombre_operario', incoming_msg)
        set_paso(numero, 'resumen_mes')
        msg.body(f"👋 Hola *{incoming_msg}*!\n\n1️⃣ ¿De qué *mes* es el resumen?\n_Ejemplo: Junio 2026_")

    elif paso == 'resumen_mes':
        set_dato(numero, 'mes', incoming_msg)
        set_paso(numero, 'resumen_horas_diarias')
        msg.body(
            "2️⃣ Introduce las horas **totales trabajadas cada día**, una por línea:\n"
            "`Día Obra Horas`\n\n"
            "Ejemplo:\n"
            "1 Edificio Sabino 8h\n"
            "2 Taller Chopo 9h\n"
            "3 Edificio Domingo 9h\n\n"
            "Solo separa los datos con espacios. Envía todas las líneas juntas."
        )

    elif paso == 'resumen_horas_diarias':
        import re as _re_horas
        import datetime as _dt_horas
        _lineas_horas = []
        _errores_horas = []
        _mes_txt = get_estado(numero).get('datos', {}).get('mes', '')
        _meses_es = {'enero':1, 'febrero':2, 'marzo':3, 'abril':4, 'mayo':5, 'junio':6,
                     'julio':7, 'agosto':8, 'septiembre':9, 'setiembre':9, 'octubre':10,
                     'noviembre':11, 'diciembre':12}
        _m_match = _re_horas.search(r'(enero|febrero|marzo|abril|mayo|junio|julio|agosto|septiembre|setiembre|octubre|noviembre|diciembre)\s*(\d{4})?', _mes_txt.lower())
        _mes_num = _meses_es.get(_m_match.group(1)) if _m_match else None
        _anio_num = int(_m_match.group(2)) if _m_match and _m_match.group(2) else _dt_horas.date.today().year
        for _linea in incoming_msg.splitlines():
            _linea = _linea.strip()
            if not _linea:
                continue
            try:
                # Un día de vacaciones puede aparecer en el mismo listado diario:
                # "15 vacaciones". No debe iniciar la solicitud de vacaciones.
                _m_vac = _re_horas.match(r'^(\d{1,2})\s+vacaciones?$', _linea, _re_horas.I)
                if _m_vac and _mes_num:
                    _dia_vac = int(_m_vac.group(1))
                    _lineas_horas.append({
                        'fecha': f'{_dia_vac:02d}/{_mes_num:02d}/{_anio_num}',
                        'obra': 'Vacaciones', 'horas': 0, 'tipo': 'vacaciones'
                    })
                    continue
                if ';' in _linea:
                    _partes_h = [x.strip() for x in _linea.split(';')]
                    if len(_partes_h) != 3:
                        raise ValueError()
                    _fecha_h, _obra_h, _horas_h = _partes_h
                else:
                    # Formato corto: día + obra + horas; la obra puede tener varias palabras.
                    _m_h = _re_horas.match(r'^(\d{1,2})\s+(.+?)\s+([0-9]+(?:[.,][0-9]+)?)\s*h?$', _linea, _re_horas.I)
                    if not _m_h or not _mes_num:
                        raise ValueError()
                    _dia_h, _obra_h, _horas_h = _m_h.groups()
                    _fecha_h = f'{int(_dia_h):02d}/{_mes_num:02d}/{_anio_num}'
                _horas_num = float(_horas_h.lower().replace('h', '').replace(',', '.').strip())
                if _horas_num < 0 or _horas_num > 24:
                    raise ValueError()
                _lineas_horas.append({'fecha': _fecha_h, 'obra': _obra_h, 'horas': _horas_num})
            except Exception:
                _errores_horas.append(_linea)
        if not _lineas_horas or _errores_horas:
            msg.body(
                "⚠️ No he podido interpretar todas las líneas. Usa este formato, separando con espacios:\n"
                "`Día Obra Horas`\n"
                "Ejemplo: `1 Edificio Sabino 8h`\n\n"
                "Líneas con error:\n" + '\n'.join(_errores_horas[:5])
            )
        else:
            set_dato(numero, 'horas_diarias', _lineas_horas)
            set_paso(numero, 'resumen_horas_extra')
            _total_h = sum(x['horas'] for x in _lineas_horas)
            msg.body(
                f"✅ {_total_h:g} horas registradas en {len(_lineas_horas)} días.\n\n"
                "3️⃣ ¿Cuántas **horas extra** has realizado este mes?\n"
                "Si ninguna, escribe `0`."
            )

    elif paso == 'resumen_horas_extra':
        set_dato(numero, 'horas_extra', incoming_msg)
        set_paso(numero, 'resumen_vacaciones')
        msg.body("4️⃣ ¿Cuántos **días de vacaciones** has disfrutado este mes?\nSi ninguno, escribe `0`.")

    elif paso == 'resumen_vacaciones':
        set_dato(numero, 'dias_vacaciones', incoming_msg)
        set_paso(numero, 'resumen_gastos')
        msg.body("5️⃣ ¿Cuál es el **total de gastos** del mes? (en €)\nSi no hay, escribe `0`.")

    elif paso == 'resumen_gastos':
        set_dato(numero, 'total_gastos', incoming_msg)
        set_paso(numero, 'resumen_confirmar')
        datos_r = get_estado(numero)['datos']
        _total_h = sum(float(x.get('horas', 0)) for x in datos_r.get('horas_diarias', []))
        msg.body(
            f"📊 *RESUMEN FIN DE MES*\n"
            f"━━━━━━━━━━━━━━━━━━━━\n"
            f"📅 Mes: {datos_r.get('mes','')}\n"
            f"👷 {datos_r.get('nombre_operario','')}\n"
            f"⏱ Horas totales: {_total_h:g}\n"
            f"📋 Días registrados: {len(datos_r.get('horas_diarias', []))}\n"
            f"⏱ Horas extra: {datos_r.get('horas_extra','0')}\n"
            f"🌴 Días vacaciones: {datos_r.get('dias_vacaciones','0')}\n"
            f"💶 Total gastos: {datos_r.get('total_gastos','0')} €\n"
            f"━━━━━━━━━━━━━━━━━━━━\n"
            f"¿Es correcto? Responde *SÍ* o *NO*"
        )

    elif paso == 'resumen_confirmar':
        if es_confirmacion(incoming_msg):
            datos_r = get_estado(numero)['datos']
            borrar_estado(numero)
            finalizar_resumen_mes(numero, datos_r)
            msg.body("✅ Resumen enviado. Te llegará el PDF en un momento.")
        elif es_cancelacion(incoming_msg):
            borrar_estado(numero)
            msg.body("❌ Cancelado. Escribe *resumen mes* para empezar de nuevo.")
        else:
            msg.body("Responde *SÍ* para confirmar y enviar, o *NO* para cancelar.")

    # ── Flujo Almacén: Salida ─────────────────────────────────────────────────
    elif paso == 'stock_salida_obra':
        set_dato(numero, 'stock_obra', incoming_msg)
        set_paso(numero, 'stock_salida_material')
        msg.body(
            "📦 ¿Qué *material* retiras?\n"
            "_Escribe el nombre del material_"
        )

    elif paso == 'stock_salida_material':
        if normalizar(incoming_msg) in ['listo', 'fin', 'terminar', 'acabar', 'ya', 'eso es todo']:
            # Pasar a confirmación
            datos_s = get_estado(numero)['datos']
            lineas = datos_s.get('stock_lineas', [])
            if not lineas:
                msg.body("No has añadido ningún material. Dime qué material retiras.")
            else:
                set_paso(numero, 'stock_salida_confirmar')
                resumen = '\n'.join([f"• {l['material']} — {fmt_cant(l['cantidad'])} {l['unidad']}" for l in lineas])
                msg.body(
                    f"📤 *RESUMEN SALIDA*\n"
                    f"━━━━━━━━━━━━━━━━━━━━\n"
                    f"🏢 Obra: {datos_s.get('stock_obra','')}\n"
                    f"━━━━━━━━━━━━━━━━━━━━\n"
                    f"{resumen}\n"
                    f"━━━━━━━━━━━━━━━━━━━━\n"
                    f"¿Es correcto? Responde *SÍ* o *NO*"
                )
        else:
            # ── Selección por número si hay candidatos múltiples guardados ──
            datos_s = get_estado(numero)['datos']
            candidatos_prev = datos_s.get('stock_multiples_candidatos', [])
            mat = None; err = None
            if candidatos_prev and incoming_msg.strip().isdigit():
                idx = int(incoming_msg.strip()) - 1
                if 0 <= idx < len(candidatos_prev):
                    c = candidatos_prev[idx]
                    mat = tuple(c)
                    set_dato(numero, 'stock_multiples_candidatos', [])
                else:
                    err = f"❌ Número fuera de rango. Elige entre 1 y {len(candidatos_prev)}."
            else:
                set_dato(numero, 'stock_multiples_candidatos', [])
                mat, err = buscar_material_msg(incoming_msg)
            if err:
                if isinstance(err, tuple) and err[0] == 'RETALES':
                    # Es un grupo de retales — mostrar lista y elegir directamente
                    candidatos = err[1]
                    candidatos_serial = [[c[0], c[1], c[2], float(c[3]), float(c[4])] for c in candidatos]
                    set_dato(numero, 'stock_retales_candidatos', candidatos_serial)
                    set_dato(numero, 'stock_mat_busqueda', incoming_msg)
                    # Construir sugerencia con todos los metros disponibles
                    sugerencia_previa = sugerir_retales(candidatos, 9999)
                    set_dato(numero, 'stock_retales_sugerencia', sugerencia_previa)
                    set_paso(numero, 'stock_salida_retales_elegir')
                    retales_info = sugerencia_previa['retales']
                    total_m = sugerencia_previa['total_disponible']
                    lista_r = '\n'.join([f"  *{i}.* {r['nombre']} — {fmt_cant(r['metros'])} m" for i, r in enumerate(retales_info, 1)])
                    msg.body(
                        f"📏 *Retales disponibles de {incoming_msg}:*\n{lista_r}\n"
                        f"Total: *{fmt_cant(total_m)} m*\n\n"
                        f"¿Cuál coges? Responde el *número* o el nombre."
                    )
                elif isinstance(err, tuple) and err[0] == 'MULTIPLES':
                    candidatos = err[1]
                    texto = err[2]
                    candidatos_serial = [[c[0], c[1], c[2], float(c[3]), float(c[4]), float(c[5]) if len(c) > 5 and c[5] else 0] for c in candidatos]
                    set_dato(numero, 'stock_multiples_candidatos', candidatos_serial)
                    set_paso(numero, 'stock_salida_material')
                    msg.body(texto)
                else:
                    set_paso(numero, 'stock_salida_material')
                    msg.body(err if isinstance(err, str) else str(err))
            else:
                set_dato(numero, 'stock_mat_tmp', {'id': mat[0], 'nombre': mat[1], 'unidad': mat[2], 'stock': float(mat[3]), 'precio': float(mat[5]) if len(mat) > 5 and mat[5] else 0})
                set_paso(numero, 'stock_salida_cantidad')
                msg.body(
                    f"📦 *{mat[1]}*\n"
                    f"Stock disponible: *{mat[3]} {mat[2]}*\n\n"
                    f"¿Qué *cantidad* retiras?"
                )

    elif paso == 'stock_salida_retales_elegir':
        datos_s = get_estado(numero)['datos']
        sugerencia = datos_s.get('stock_retales_sugerencia', {})
        retales_disp = sugerencia.get('retales', [])
        print(f"[DEBUG retales_elegir] sugerencia keys={list(sugerencia.keys()) if sugerencia else 'VACIO'}, retales_disp len={len(retales_disp)}, datos_keys={list(datos_s.keys()) if datos_s else 'NONE'}")
        # Si no hay sugerencia guardada, reconstruirla desde candidatos
        if not retales_disp:
            candidatos_raw = datos_s.get('stock_retales_candidatos', [])
            if candidatos_raw:
                candidatos = [tuple(c) for c in candidatos_raw]
                sugerencia = sugerir_retales(candidatos, 9999)
                set_dato(numero, 'stock_retales_sugerencia', sugerencia)
                retales_disp = sugerencia.get('retales', [])
                print(f"[DEBUG retales_elegir] Reconstruido: retales_disp len={len(retales_disp)}")
        try:
            import re as _re
            txt_orig = incoming_msg.strip()

            # Detectar si viene con metros incluidos al final: "M20 15m", "1 20m"
            metros_inline = None
            patron_metros = _re.search(r'[,\s]+(\d+[.,]?\d*)\s*m(?:etros?)?\s*$', txt_orig, _re.IGNORECASE)
            if patron_metros:
                metros_inline = float(patron_metros.group(1).replace(',', '.'))
                txt_busq = txt_orig[:patron_metros.start()].strip().upper()
            else:
                txt_busq = txt_orig.upper()

            # Intentar selección por número de lista
            seleccionados_idx = []
            nums_str = _re.findall(r'\b(\d+)\b', txt_busq)
            seleccionados_idx = [int(n)-1 for n in nums_str if 0 < int(n) <= len(retales_disp)]

            # Si no, intentar por descripción textual
            if not seleccionados_idx:
                for i, r in enumerate(retales_disp):
                    nombre_norm = r['nombre'].upper()
                    palabras = [p for p in nombre_norm.split() if len(p) > 2]
                    if any(p in txt_busq for p in palabras):
                        seleccionados_idx.append(i)

            if not seleccionados_idx:
                lista_r = '\n'.join([f"  *{i+1}.* {r['nombre']} — {fmt_cant(r['metros'])} m" for i, r in enumerate(retales_disp)])
                msg.body(f"No encontré ese retal. Disponibles:\n{lista_r}\n\nResponde el *número* o escribe parte del nombre (ej: *M20*).")
            elif len(seleccionados_idx) == 1:
                idx = seleccionados_idx[0]
                r = retales_disp[idx]
                if metros_inline is not None:
                    # Ya viene con metros en el mensaje → procesar directamente
                    if metros_inline <= 0:
                        msg.body("Los metros deben ser mayor que 0.")
                    elif metros_inline > r['metros']:
                        msg.body(
                            f"⚠️ Solo hay *{fmt_cant(r['metros'])} m* de *{r['nombre']}*. "
                            f"¿Cuántos metros necesitas? (máx. {fmt_cant(r['metros'])})"
                        )
                        set_dato(numero, 'stock_retal_elegido_idx', idx)
                        set_paso(numero, 'stock_salida_retales_metros_usar')
                    else:
                        lineas = datos_s.get('stock_lineas', [])
                        lineas.append({
                            'material': r['nombre'],
                            'cantidad': metros_inline,
                            'unidad': r['unidad'],
                            'material_id': r['id'],
                            'delta_stock': -metros_inline,
                            'precio': r.get('precio', 0)
                        })
                        set_dato(numero, 'stock_lineas', lineas)
                        set_paso(numero, 'stock_salida_material')
                        msg.body(
                            f"✅ Añadido: *{r['nombre']}* — {fmt_cant(metros_inline)} m\n\n"
                            f"¿Otro material? Escribe el nombre o di *listo* para terminar."
                        )
                else:
                    # Preguntar metros
                    set_dato(numero, 'stock_retal_elegido_idx', idx)
                    set_paso(numero, 'stock_salida_retales_metros_usar')
                    msg.body(
                        f"📐 *{r['nombre']}* — {fmt_cant(r['metros'])} m disponibles\n\n"
                        f"¿Cuántos metros necesitas?"
                    )
            else:
                # Varios retales: preguntar metros para cada uno secuencialmente
                # Por ahora usar todos sus metros disponibles y añadir directamente
                lineas = datos_s.get('stock_lineas', [])
                for idx in seleccionados_idx:
                    r = retales_disp[idx]
                    lineas.append({
                        'material': r['nombre'],
                        'cantidad': r['metros'],
                        'unidad': r['unidad'],
                        'material_id': r['id'],
                        'delta_stock': -r['metros'],
                        'precio': r.get('precio', 0)
                    })
                set_dato(numero, 'stock_lineas', lineas)
                set_paso(numero, 'stock_salida_material')
                añadidos = ', '.join([retales_disp[i]['nombre'] for i in seleccionados_idx])
                msg.body(
                    f"✅ Añadido: *{añadidos}*\n\n"
                    f"¿Otro material? Escribe el nombre o di *listo* para terminar."
                )
        except:
            msg.body(f"Responde el número del retal. Ejemplo: *1* o *1,2*")

    elif paso == 'stock_salida_retales_metros_usar':
        try:
            import re as _re
            txt_mu = incoming_msg.strip().replace(',', '.')
            try:
                metros_usar = float(txt_mu)
            except:
                nums_e = _re.findall(r'\b(\d+(?:\.\d+)?)\b', txt_mu)
                metros_usar = float(nums_e[-1]) if nums_e else None
                if metros_usar is None:
                    raise ValueError("sin número")
            datos_s = get_estado(numero)['datos']
            sugerencia = datos_s.get('stock_retales_sugerencia', {})
            retales_disp = sugerencia.get('retales', [])
            idx = int(datos_s.get('stock_retal_elegido_idx', 0))
            r = retales_disp[idx]
            if metros_usar <= 0:
                msg.body("Los metros deben ser mayor que 0.")
            elif metros_usar > r['metros']:
                msg.body(
                    f"⚠️ Solo hay *{fmt_cant(r['metros'])} m* de este retal. "
                    f"¿Cuántos metros necesitas? (máx. {fmt_cant(r['metros'])})"
                )
            else:
                lineas = datos_s.get('stock_lineas', [])
                lineas.append({
                    'material': r['nombre'],
                    'cantidad': metros_usar,
                    'unidad': r['unidad'],
                    'material_id': r['id'],
                    'delta_stock': -metros_usar,
                    'precio': r.get('precio', 0)
                })
                set_dato(numero, 'stock_lineas', lineas)
                set_paso(numero, 'stock_salida_material')
                msg.body(
                    f"✅ Añadido: *{r['nombre']}* — {fmt_cant(metros_usar)} m\n\n"
                    f"¿Otro material? Escribe el nombre o di *listo* para terminar."
                )
        except:
            msg.body("Escribe los metros que necesitas. Ejemplo: *15* o *7,5*")

    elif paso == 'stock_salida_cantidad':
        try:
            cantidad = float(incoming_msg.replace(',','.'))
            datos_s = get_estado(numero)['datos']
            mat_tmp = datos_s.get('stock_mat_tmp', {})
            if cantidad <= 0:
                msg.body("La cantidad debe ser mayor que 0.")
            elif cantidad > mat_tmp.get('stock', 0):
                msg.body(f"⚠️ Solo hay *{mat_tmp.get('stock',0)} {mat_tmp.get('unidad','')}* disponibles. Indica una cantidad menor.")
            else:
                lineas = datos_s.get('stock_lineas', [])
                lineas.append({'material': mat_tmp['nombre'], 'cantidad': cantidad, 'unidad': mat_tmp['unidad'], 'material_id': mat_tmp['id'], 'precio': mat_tmp.get('precio', 0)})
                set_dato(numero, 'stock_lineas', lineas)
                set_paso(numero, 'stock_salida_material')
                msg.body(
                    f"✅ Añadido: *{mat_tmp['nombre']}* — {cantidad} {mat_tmp['unidad']}\n\n"
                    f"¿Otro material? Escribe el nombre o di *listo* para terminar."
                )
        except:
            msg.body("Escribe solo el número de la cantidad. Ejemplo: *25* o *0.5*")

    elif paso == 'stock_salida_confirmar':
        if es_confirmacion(incoming_msg):
            datos_s = get_estado(numero)['datos']
            lineas = datos_s.get('stock_lineas', [])
            obra = datos_s.get('stock_obra', '')
            nombre_op = datos_s.get('nombre_operario', nombre_operario(numero))
            borrar_estado(numero)
            import threading as _th
            def _procesar_salida():
                numero_alb = siguiente_numero_albaran()
                from datetime import datetime as dt
                fecha_str = dt.now().strftime('%d/%m/%Y %H:%M')
                # Crear albarán en DB
                aid = crear_albaran(numero_alb, numero, nombre_op, obra, lineas)
                # Ajustar stock y registrar movimientos
                alertas = []
                for l in lineas:
                    # Si es un retal, el delta de stock es -1 (sacar el retal entero); si no, -cantidad
                    delta = l.get('delta_stock', -l['cantidad'])
                    r = ajustar_stock(l['material_id'], delta)
                    registrar_movimiento('salida', l['material_id'], l['material'], l['cantidad'],
                        l['unidad'], numero, nombre_op, obra, aid)
                    if r and r[0] <= r[1] and r[1] > 0:
                        alertas.append(f"⚠️ {r[2]}: quedan {r[0]} {r[3]} (mínimo {r[1]})")
                # Generar PDF
                pdf_bytes_sal = generar_pdf_albaran({
                    'numero': numero_alb, 'nombre_operario': nombre_op,
                    'obra': obra, 'lineas': lineas, 'fecha': fecha_str
                })
                pdf_url = subir_pdf_albaran(pdf_bytes_sal, numero_alb)
                # Enviar al operario
                op_wa = numero if numero.startswith('whatsapp:') else f'whatsapp:+{numero.lstrip("+")}'
                resumen_txt = '\n'.join([f"• {l['material']} — {fmt_cant(l['cantidad'])} {l['unidad']}" for l in lineas])
                texto = (
                    f"✅ *Albarán {numero_alb}*\n"
                    f"━━━━━━━━━━━━━━━━━━━━\n"
                    f"🏢 {obra}\n{resumen_txt}\n"
                    f"━━━━━━━━━━━━━━━━━━━━"
                    + (f"\n📄 PDF: {pdf_url}" if pdf_url else "")
                )
                enviar_whatsapp(op_wa, texto)
                # Enviar al supervisor
                notify_supervisors(
                    f"📤 *Salida almacén — {numero_alb}*\n👷 {nombre_op}\n🏢 {obra}\n{resumen_txt}"
                    + (f"\n📄 PDF: {pdf_url}" if pdf_url else ""))
                # Email con PDF adjunto
                try:
                    nombre_pdf_sal = f"Albaran_Salida_{numero_alb.replace('/','_').replace('-','_')}.pdf"
                    msg_email_sal = MIMEMultipart()
                    msg_email_sal['From']    = GMAIL_USER
                    msg_email_sal['To']      = ', '.join([SUPERVISOR_EMAIL_1, SUPERVISOR_EMAIL_2])
                    msg_email_sal['Subject'] = f"[SALIDA ALMACÉN] {numero_alb} — {nombre_op} — {obra}"
                    body_sal = (
                        f"Salida de almacén registrada.\n\n"
                        f"Albarán: {numero_alb}\n"
                        f"Operario: {nombre_op}\n"
                        f"Obra: {obra}\n"
                        f"Fecha: {fecha_str}\n\n"
                        f"Materiales:\n" +
                        '\n'.join([f"  - {l['material']}: {fmt_cant(l['cantidad'])} {l['unidad']}" for l in lineas])
                    )
                    msg_email_sal.attach(MIMEText(body_sal, 'plain'))
                    part_sal = MIMEApplication(pdf_bytes_sal, Name=nombre_pdf_sal)
                    part_sal.add_header('Content-Disposition', f'attachment; filename="{nombre_pdf_sal}"')
                    msg_email_sal.attach(part_sal)
                    with smtplib.SMTP_SSL('smtp.gmail.com', 465) as srv:
                        srv.login(GMAIL_USER, GMAIL_APP_PASSWORD)
                        srv.sendmail(GMAIL_USER, [SUPERVISOR_EMAIL_1, SUPERVISOR_EMAIL_2], msg_email_sal.as_string())
                    print(f"Email salida almacén OK — {numero_alb}")
                except Exception as e_mail_sal:
                    print(f"Error email salida almacén: {e_mail_sal}")
                # Alertas de stock bajo
                for a in alertas:
                    notify_supervisors(a)
            _th.Thread(target=_procesar_salida, daemon=True).start()
            msg.body(f"✅ Salida registrada. Te envío el albarán en un momento.")
        elif es_cancelacion(incoming_msg):
            borrar_estado(numero)
            msg.body("❌ Cancelado.")
        else:
            msg.body("Responde *SÍ* para confirmar o *NO* para cancelar.")

    # ── Flujo Almacén: Devolución ─────────────────────────────────────────────
    elif paso == 'stock_devol_obra':
        # Guarda la obra de procedencia y pasa a pedir material
        set_dato(numero, 'stock_devol_obra_txt', incoming_msg.strip())
        set_paso(numero, 'stock_devol_material')
        msg.body(
            f"✅ Obra: *{incoming_msg.strip()}*\n\n"
            f"¿Qué material devuelves?\n"
            f"_Escribe nombre y cantidad. Ej: Cable RV-K 3x2.5 — 12 m_\n"
            f"_O escribe el nombre y te pido la cantidad_\n\n"
            f"Di *listo* cuando hayas añadido todo."
        )

    elif paso == 'stock_devol_material':
        # Flujo simplificado: texto libre, sin buscar en BD ni retales
        if normalizar(incoming_msg) in ['listo', 'fin', 'terminar', 'acabar', 'ya', 'eso es todo']:
            datos_d = get_estado(numero)['datos']
            lineas = datos_d.get('stock_lineas', [])
            if not lineas:
                msg.body("No has añadido ningún material. Dime qué devuelves.")
            else:
                set_paso(numero, 'stock_devol_confirmar')
                obra_proc = datos_d.get('stock_devol_obra_txt', 'Sin especificar')
                resumen = '\n'.join([f"• {l['material']} — {fmt_cant(l['cantidad'])} {l['unidad']}" for l in lineas])
                msg.body(
                    f"📥 *RESUMEN DEVOLUCIÓN*\n"
                    f"━━━━━━━━━━━━━━━━━━━━\n"
                    f"🏗️ Obra: {obra_proc}\n"
                    f"{resumen}\n"
                    f"━━━━━━━━━━━━━━━━━━━━\n"
                    f"¿Es correcto? Responde *SÍ* o *NO*"
                )
        else:
            # Intentar parsear "nombre — cantidad unidad" en una sola línea
            import re as _re
            texto_limpio = incoming_msg.strip()
            # Patrón: texto — número [unidad]  o  texto: número [unidad]
            m = _re.match(r'^(.+?)[\s\-–:]+(\d+[\.,]?\d*)\s*([a-zA-Záéíóúüñ²³/]+)?$', texto_limpio)
            if m:
                nombre_mat = m.group(1).strip()
                cantidad = float(m.group(2).replace(',','.'))
                unidad = m.group(3).strip() if m.group(3) else 'ud'
                datos_d = get_estado(numero)['datos']
                lineas = datos_d.get('stock_lineas', [])
                lineas.append({'material': nombre_mat, 'cantidad': cantidad, 'unidad': unidad, 'material_id': None})
                set_dato(numero, 'stock_lineas', lineas)
                msg.body(
                    f"✅ *{nombre_mat}* — {fmt_cant(cantidad)} {unidad}\n\n"
                    f"¿Otro material? Escribe nombre o di *listo*."
                )
            else:
                # Solo el nombre — pedir cantidad
                set_dato(numero, 'stock_mat_tmp', {'nombre': texto_limpio, 'unidad': 'ud'})
                set_paso(numero, 'stock_devol_cantidad')
                msg.body(f"📥 *{texto_limpio}*\n¿Qué *cantidad* devuelves? _(número y unidad, ej: 12 m)_")

    elif paso == 'stock_devol_cantidad':
        import re as _re
        texto_cant = incoming_msg.strip()
        m = _re.match(r'^(\d+[\.,]?\d*)\s*([a-zA-Záéíóúüñ²³/]+)?$', texto_cant)
        if m:
            cantidad = float(m.group(1).replace(',','.'))
            unidad = m.group(2).strip() if m.group(2) else 'ud'
            datos_d = get_estado(numero)['datos']
            mat_tmp = datos_d.get('stock_mat_tmp', {})
            lineas = datos_d.get('stock_lineas', [])
            lineas.append({'material': mat_tmp.get('nombre',''), 'cantidad': cantidad, 'unidad': unidad, 'material_id': None})
            set_dato(numero, 'stock_lineas', lineas)
            set_paso(numero, 'stock_devol_material')
            msg.body(
                f"✅ *{mat_tmp.get('nombre','')}* — {fmt_cant(cantidad)} {unidad}\n\n"
                f"¿Otro material? Escribe nombre o di *listo*."
            )
        else:
            msg.body("Escribe la cantidad. Ej: *12 m* o *5 ud*")

    elif paso == 'stock_devol_confirmar':
        if es_confirmacion(incoming_msg):
            datos_d = get_estado(numero)['datos']
            lineas = datos_d.get('stock_lineas', [])
            nombre_op = datos_d.get('nombre_operario', nombre_operario(numero))
            obra_proc = datos_d.get('stock_devol_obra_txt', 'Sin especificar')
            borrar_estado(numero)
            import threading as _th
            def _procesar_devolucion():
                numero_alb = siguiente_numero_albaran()
                from datetime import datetime as dt
                fecha_str = dt.now().strftime('%d/%m/%Y %H:%M')
                obra_label = f"DEVOLUCIÓN — {obra_proc}"
                aid = crear_albaran(numero_alb, numero, nombre_op, obra_label, lineas)
                for l in lineas:
                    mat_id = l.get('material_id')
                    # Si no tiene material_id, buscar en BD por nombre exacto/aproximado
                    if not mat_id:
                        r = get_material_by_nombre(l['material'])
                        if isinstance(r, tuple):
                            mat_id = r[0]
                        elif isinstance(r, list) and len(r) == 1:
                            mat_id = r[0][0]
                    # Si sigue sin encontrarse, crear el artículo en BD
                    if not mat_id:
                        try:
                            conn_c = get_db(); cur_c = conn_c.cursor()
                            cur_c.execute(
                                "INSERT INTO stock_materiales (nombre, unidad, stock_actual, stock_minimo) "
                                "VALUES (%s, %s, 0, 0) RETURNING id",
                                (l['material'], l['unidad'])
                            )
                            mat_id = cur_c.fetchone()[0]
                            conn_c.commit(); cur_c.close(); conn_c.close()
                            print(f"Artículo creado en BD: {l['material']} (id={mat_id})")
                        except Exception as e_ins:
                            print(f"Error creando artículo {l['material']}: {e_ins}")
                    # Ajustar stock y registrar movimiento
                    if mat_id:
                        ajustar_stock(mat_id, l['cantidad'])
                        registrar_movimiento('devolucion', mat_id, l['material'], l['cantidad'],
                            l['unidad'], numero, nombre_op, obra_label, aid)
                pdf_bytes_dev = generar_pdf_albaran({
                    'numero': numero_alb, 'nombre_operario': nombre_op,
                    'obra': obra_label, 'lineas': lineas, 'fecha': fecha_str, 'tipo': 'devolucion'
                })
                pdf_url = subir_pdf_albaran(pdf_bytes_dev, numero_alb)
                op_wa = numero if numero.startswith('whatsapp:') else f'whatsapp:+{numero.lstrip("+")}'
                resumen_txt = '\n'.join([f"• {l['material']} — {fmt_cant(l['cantidad'])} {l['unidad']}" for l in lineas])
                texto = (
                    f"✅ *Albarán devolución {numero_alb}*\n"
                    f"━━━━━━━━━━━━━━━━━━━━\n"
                    f"📥 Material devuelto al almacén\n"
                    f"🏗️ Obra: {obra_proc}\n"
                    f"{resumen_txt}\n"
                    f"━━━━━━━━━━━━━━━━━━━━"
                )
                enviar_whatsapp(op_wa, texto, media_url=pdf_url if pdf_url else None)
                notify_supervisors(f"📥 *Devolución almacén — {numero_alb}*\n👷 {nombre_op}\n🏗️ {obra_proc}\n{resumen_txt}", media_url=pdf_url if pdf_url else None)
                # Email con PDF adjunto
                try:
                    nombre_pdf_dev = f"Albaran_Devolucion_{numero_alb.replace('/','_').replace('-','_')}.pdf"
                    msg_email_dev = MIMEMultipart()
                    msg_email_dev['From']    = GMAIL_USER
                    msg_email_dev['To']      = ', '.join([SUPERVISOR_EMAIL_1, SUPERVISOR_EMAIL_2])
                    msg_email_dev['Subject'] = f"[DEVOLUCIÓN ALMACÉN] {numero_alb} — {nombre_op} — {obra_proc}"
                    body_dev = (
                        f"Devolución a almacén registrada.\n\n"
                        f"Albarán: {numero_alb}\n"
                        f"Operario: {nombre_op}\n"
                        f"Obra procedencia: {obra_proc}\n"
                        f"Fecha: {fecha_str}\n\n"
                        f"Materiales devueltos:\n" +
                        '\n'.join([f"  - {l['material']}: {fmt_cant(l['cantidad'])} {l['unidad']}" for l in lineas])
                    )
                    msg_email_dev.attach(MIMEText(body_dev, 'plain'))
                    part_dev = MIMEApplication(pdf_bytes_dev, Name=nombre_pdf_dev)
                    part_dev.add_header('Content-Disposition', f'attachment; filename="{nombre_pdf_dev}"')
                    msg_email_dev.attach(part_dev)
                    with smtplib.SMTP_SSL('smtp.gmail.com', 465) as srv:
                        srv.login(GMAIL_USER, GMAIL_APP_PASSWORD)
                        srv.sendmail(GMAIL_USER, [SUPERVISOR_EMAIL_1, SUPERVISOR_EMAIL_2], msg_email_dev.as_string())
                    print(f"Email devolución OK — {numero_alb}")
                except Exception as e_mail:
                    print(f"Error email devolución: {e_mail}")
            _th.Thread(target=_procesar_devolucion, daemon=True).start()
            msg.body("✅ Devolución registrada. Stock actualizado. Te envío el albarán en un momento.")
        elif es_cancelacion(incoming_msg):
            borrar_estado(numero)
            msg.body("❌ Cancelado.")
        else:
            msg.body("Responde *SÍ* para confirmar o *NO* para cancelar.")

    # ── Flujo Almacén: Consulta ───────────────────────────────────────────────
    elif paso == 'stock_consulta':
        mat, err = buscar_material_msg(incoming_msg)
        if err:
            # Caso retales: mostrar lista formateada
            if isinstance(err, tuple) and err[0] == 'RETALES':
                candidatos = err[1]
                borrar_estado(numero)
                lineas = []
                for c in candidatos:
                    precio = float(c[5]) if len(c) > 5 and c[5] else 0
                    precio_txt = f" — {precio:.2f} €/ud".replace(".",",") if precio > 0 else ""
                    def _fmt_r(v):
                        f2 = float(v)
                        return (f"{f2:.3f}".rstrip('0').rstrip('.')).replace('.', ',')
                    lineas.append(f"• *{c[1]}*: {_fmt_r(c[3])} {c[2]}{precio_txt}")
                msg.body("🔍 *Resultados encontrados:*\n\n" + "\n".join(lineas) + "\n\nEscribe el nombre más completo para más detalle.")
            # Varios resultados normales (ya formateados como string)
            elif isinstance(err, str) and err.startswith("🔍 Encontré varios"):
                borrar_estado(numero)
                msg.body(err + "\n\nEscribe *Consulta* para intentarlo de nuevo.")
            else:
                borrar_estado(numero)
                msg.body(f"{err}\n\nEscribe *Consulta* para intentarlo de nuevo.")
        else:
            borrar_estado(numero)
            stock = mat[3]; minimo = mat[4]; unidad = mat[2]; nombre_mat = mat[1]
            precio = float(mat[5]) if len(mat) > 5 and mat[5] else 0
            alerta = "\n⚠️ *Stock por debajo del mínimo*" if stock <= minimo and minimo > 0 else ""
            precio_txt = f"\nPrecio unitario: *{precio:.2f} €*".replace(".",",") if precio > 0 else ""
            msg.body(f"🔍 *{nombre_mat}*\nStock actual: *{fmt_unidades(stock)} {unidad}*\nStock mínimo: {fmt_unidades(minimo)} {unidad}{precio_txt}{alerta}")

    # ── Flujo vacaciones ──────────────────────────────────────────────────────
    elif paso == 'vac_nombre':
        set_dato(numero, 'nombre_operario', incoming_msg)
        set_paso(numero, 'vac_inicio')
        msg.body(
            f"👋 Hola *{incoming_msg}*\n\n"
            f"1️⃣ ¿Cuál es la *fecha de inicio* de tus vacaciones?\n_Ejemplo: 14/07/2026_"
        )

    elif paso == 'vac_inicio':
        set_dato(numero, 'fecha_inicio', incoming_msg)
        set_paso(numero, 'vac_fin')
        msg.body("2️⃣ ¿Cuál es la *fecha de fin*?\n_Ejemplo: 21/07/2026_")

    elif paso == 'vac_fin':
        set_dato(numero, 'fecha_fin', incoming_msg)
        set_paso(numero, 'vac_confirmar')
        datos_vac = get_estado(numero)['datos']
        fi = datos_vac.get('fecha_inicio','')
        ff = incoming_msg
        dias = calcular_dias_laborables(fi, ff)
        num_limpio = numero.replace('whatsapp:','').replace('+','').strip()
        saldo = get_saldo_vacaciones(num_limpio)
        saldo_txt = f"\n📊 Días disponibles tras solicitud: *{saldo[0] - saldo[1] - dias}* de {saldo[0]}" if saldo else ""
        op_nombre = datos_vac.get('nombre_operario', nombre_operario(numero))
        msg.body(
            f"🌴 *RESUMEN SOLICITUD DE VACACIONES*\n"
            f"━━━━━━━━━━━━━━━━━━━━\n"
            f"👷 {op_nombre}\n"
            f"📅 Inicio: {fi}\n"
            f"📅 Fin: {ff}\n"
            f"📆 Días laborables: *{dias}*{saldo_txt}\n"
            f"━━━━━━━━━━━━━━━━━━━━\n"
            f"¿Confirmas la solicitud? Responde *SÍ* o *NO*"
        )

    elif paso == 'vac_confirmar':
        if es_confirmacion(incoming_msg):
            datos_vac = get_estado(numero)['datos']
            vac_id, dias = guardar_vacacion(datos_vac, numero)
            borrar_estado(numero)
            fi = datos_vac.get('fecha_inicio','')
            ff = datos_vac.get('fecha_fin','')
            op_nombre = datos_vac.get('nombre_operario', nombre_operario(numero))
            # Notificar a Alberto
            if vac_id:
                notify_supervisors(
                    f"🌴 *SOLICITUD DE VACACIONES #{vac_id}*\n"
                    f"━━━━━━━━━━━━━━━━━━━━\n"
                    f"👷 {op_nombre}\n"
                    f"📅 Del {fi} al {ff}\n"
                    f"📆 {dias} días laborables\n"
                    f"━━━━━━━━━━━━━━━━━━━━\n"
                    f"✅ *APROBAR {vac_id}*\n"
                    f"❌ *RECHAZAR {vac_id}*"
                )
                msg.body(f"✅ Solicitud #{vac_id} enviada. Pendiente de aprobación por Alberto.")
            else:
                msg.body("✅ Solicitud enviada. Pendiente de aprobación por Alberto.")
        elif es_cancelacion(incoming_msg):
            borrar_estado(numero)
            msg.body("❌ Solicitud cancelada. Escribe *vacaciones* para empezar de nuevo.")
        else:
            msg.body("Responde *SÍ* para confirmar o *NO* para cancelar.")

    if use_meta:
        return 'OK', 200
    return str(resp)

CSS_BASE = """
  * { box-sizing: border-box; margin: 0; padding: 0; }
  body { font-family: -apple-system, BlinkMacSystemFont, 'Segoe UI', sans-serif; background: #f0f2f5; color: #333; }
  header { background: #1a3a5c; color: white; padding: 20px 30px; display: flex; align-items: center; justify-content: space-between; }
  header h1 { font-size: 22px; font-weight: 700; }
  header p { font-size: 13px; opacity: .75; margin-top: 2px; }
  .stats { display: flex; gap: 16px; padding: 20px 30px; flex-wrap: wrap; }
  .stat { background: white; border-radius: 10px; padding: 16px 24px; box-shadow: 0 1px 4px rgba(0,0,0,.08); }
  .stat .num { font-size: 28px; font-weight: 700; color: #1a3a5c; }
  .stat .lbl { font-size: 12px; color: #888; margin-top: 2px; }
  .wrap { padding: 0 30px 30px; overflow-x: auto; }
  table { width: 100%; border-collapse: collapse; background: white; border-radius: 10px; overflow: hidden; box-shadow: 0 1px 4px rgba(0,0,0,.08); font-size: 13px; }
  th { background: #1a3a5c; color: white; padding: 12px 10px; text-align: left; font-size: 11px; text-transform: uppercase; letter-spacing: .5px; white-space: nowrap; }
  td { padding: 10px; border-bottom: 1px solid #f0f0f0; vertical-align: top; }
  tr:last-child td { border-bottom: none; }
  tr.clickable:hover td { background: #eef3fa; cursor: pointer; }
  .badge-ok { background:#2e7d32; color:white; padding:3px 10px; border-radius:10px; font-size:11px; white-space:nowrap; }
  .badge-curso { background:#e65100; color:white; padding:3px 10px; border-radius:10px; font-size:11px; white-space:nowrap; }
  .empty { text-align: center; padding: 60px; color: #aaa; font-size: 15px; }
  .back { display:inline-block; margin:20px 30px 0; color:#1a3a5c; text-decoration:none; font-weight:600; font-size:14px; }
  .back:hover { text-decoration:underline; }
  .ficha { max-width: 800px; margin: 24px auto; background: white; border-radius: 12px; box-shadow: 0 2px 8px rgba(0,0,0,.1); overflow: hidden; }
  .ficha-header { background: #1a3a5c; color: white; padding: 20px 28px; }
  .ficha-header h2 { font-size: 20px; }
  .ficha-header p { font-size: 13px; opacity: .75; margin-top: 4px; }
  .ficha-body { padding: 28px; }
  .campo { margin-bottom: 18px; }
  .campo label { display:block; font-size:11px; text-transform:uppercase; letter-spacing:.5px; color:#888; margin-bottom:4px; }
  .campo .val { font-size:15px; color:#222; white-space:pre-line; }
  .grid2 { display:grid; grid-template-columns:1fr 1fr; gap:16px; }
  .estado-ok { background:#e8f5e9; border:1px solid #a5d6a7; border-radius:8px; padding:14px 20px; text-align:center; font-weight:700; color:#2e7d32; font-size:16px; }
  .estado-curso { background:#fff3e0; border:1px solid #ffcc80; border-radius:8px; padding:14px 20px; text-align:center; font-weight:700; color:#e65100; font-size:16px; }
  .btn-pdf { display:inline-block; margin-top:20px; background:#1a3a5c; color:white; padding:10px 22px; border-radius:8px; text-decoration:none; font-size:14px; font-weight:600; }
  .btn-pdf:hover { background:#14304f; }
  @media (max-width:600px) { .grid2 { grid-template-columns:1fr; } .wrap { padding:0 12px 20px; } header h1 { font-size:17px; } }
"""

def get_parte_by_id(parte_id):
    try:
        conn = get_db()
        cur = conn.cursor()
        cur.execute("SELECT id, numero_parte, fecha, operario, cliente, obra, operarios, albaranes, material_stock, devolucion_almacen, descripcion, terminado, tiempo_restante, created_at, verificaciones_finalizacion FROM partes WHERE id=%s", (parte_id,))
        r = cur.fetchone()
        cur.close(); conn.close()
        return r
    except:
        return None


@app.route('/partes/diario', methods=['GET'])
@app.route('/partes/diario/<fecha>', methods=['GET'])
def pdf_parte_diario(fecha=None):
    from flask import request as _req, Response
    from datetime import date as _date, datetime as _dtp2
    if not fecha:
        fecha = _req.args.get('fecha', str(_date.today()))
    # Normalizar: YYYY-MM-DD o DD-MM-YYYY (con guion, safe en URL) -> DD/MM/YYYY
    try:
        if len(fecha) == 10 and fecha[4] == '-':
            fecha = _dtp2.strptime(fecha, '%Y-%m-%d').strftime('%d/%m/%Y')
        elif len(fecha) == 10 and fecha[2] == '-':
            fecha = _dtp2.strptime(fecha, '%d-%m-%Y').strftime('%d/%m/%Y')
    except Exception:
        pass
    try:
        pdf_bytes = generar_pdf_diario(fecha)
    except Exception as e:
        return f"Error generando PDF: {e}", 500
    nombre = f"PARTE-DIARIO-{fecha.replace('/', '-')}.pdf"
    return Response(pdf_bytes, mimetype='application/pdf',
        headers={'Content-Disposition': f'inline; filename="{nombre}"'})

@app.route('/partes', methods=['GET'])
def listar_partes():
    if request.args.get('format') == 'json':
        try:
            conn = get_db()
            cur = conn.cursor()
            cur.execute("SELECT id, numero_parte, fecha, operario, cliente, obra, operarios, albaranes, material_stock, devolucion_almacen, descripcion, terminado, tiempo_restante, created_at, verificaciones_finalizacion FROM partes ORDER BY TO_DATE(fecha, 'DD/MM/YYYY') DESC, created_at DESC LIMIT 200")
            rows = cur.fetchall()
            try:
                import firma_cliente as _firma
                _firmas = _firma.resumen_json(conn, [r[0] for r in rows])
            except Exception:
                _firmas = {}
            cur.close(); conn.close()
            partes = [{**_firmas.get(r[0], {}), 'id':r[0],'numero_parte':r[1],'fecha':r[2],'operario':r[3],'cliente':r[4],'obra':r[5],'operarios':r[6],'albaranes':r[7],'material_stock':r[8],'devolucion_almacen':r[9],'devolucion_almacen_obra':r[5] if texto_devolucion_material({'devolucion_almacen':r[9],'obra':r[5]}) != 'Ninguno' else None,'descripcion':r[10],'terminado':r[11],'tiempo_restante':r[12],'created_at':str(r[13]),'verificaciones_finalizacion':r[14]} for r in rows]
            return {'partes': partes, 'total': len(partes)}, 200
        except Exception as e:
            return {'error': str(e)}, 500

    try:
        conn = get_db()
        cur = conn.cursor()
        cur.execute("SELECT id, numero_parte, fecha, operario, cliente, obra, terminado, tiempo_restante, created_at, pdf_descargado, pdf_descargado_at FROM partes ORDER BY TO_DATE(fecha, 'DD/MM/YYYY') DESC, created_at DESC LIMIT 200")
        rows = cur.fetchall()
        cur.close(); conn.close()
    except:
        rows = []

    filas = ""
    for r in rows:
        terminado = r[6] or ''
        es_ok = 'í' in terminado.lower() or terminado.lower() == 'si'
        badge = '<span class="badge-ok">✓ Terminado</span>' if es_ok else f'<span class="badge-curso">🔄 {r[7] or "En curso"}</span>'
        operario_limpio = nombre_operario(r[3] or '')
        descargado = r[9]
        desc_at = str(r[10])[:16].replace('T',' ') if r[10] else ''
        if descargado:
            pdf_badge = f'<span title="Descargado {desc_at}" style="color:#2e7d32;font-size:18px" title="{desc_at}">⬇️</span>'
        else:
            pdf_badge = '<span style="color:#ccc;font-size:18px">—</span>'
        filas += f'<tr class="clickable" onclick="window.location=\'/partes/{r[0]}\'">' \
                 f'<td>{r[2] or ""}</td>' \
                 f'<td style="font-size:11px;color:#666">{operario_limpio}</td>' \
                 f'<td><strong>{r[4] or ""}</strong></td>' \
                 f'<td>{r[5] or ""}</td>' \
                 f'<td>{badge}</td>' \
                 f'<td style="text-align:center">{pdf_badge}</td>' \
                 f'</tr>'

    total = len(rows)
    n_ok = sum(1 for r in rows if r[6] and ('í' in r[6].lower() or r[6].lower()=='si'))
    n_curso = sum(1 for r in rows if r[6] and 'no' in r[6].lower())
    n_pdf = sum(1 for r in rows if r[9])

    tabla = "<p class='empty'>No hay partes registrados aún.</p>" if not rows else f"""
  <table>
    <thead><tr>
      <th>Fecha</th><th>Operario</th><th>Cliente</th><th>Obra</th><th>Estado</th><th>PDF</th>
    </tr></thead>
    <tbody>{filas}</tbody>
  </table>"""

    html = f"""<!DOCTYPE html>
<html lang="es">
<head><meta charset="UTF-8"><meta name="viewport" content="width=device-width,initial-scale=1">
<title>Partes de Trabajo — Instapalma</title>
<style>{CSS_BASE}</style>
</head>
<body>
<header>
  <div><h1>⚡ Partes de Trabajo — Instapalma</h1><p>Panel de control · Haz clic en un parte para ver el detalle</p></div>
</header>
<div class="stats">
  <div class="stat"><div class="num">{total}</div><div class="lbl">Total partes</div></div>
  <div class="stat"><div class="num">{n_ok}</div><div class="lbl">Terminados</div></div>
  <div class="stat"><div class="num">{n_curso}</div><div class="lbl">En curso</div></div>
  <div class="stat"><div class="num">{n_pdf}</div><div class="lbl">PDFs descargados</div></div>
</div>
<div class="wrap">{tabla}</div>
<div style='padding:8px 30px 20px'><a href='/' class='back'>🏠 Dashboard</a></div>
</body></html>"""
    return html, 200, {'Content-Type': 'text/html; charset=utf-8'}


@app.route('/partes/<int:parte_id>', methods=['GET'])
def ver_parte(parte_id):
    r = get_parte_by_id(parte_id)
    if not r:
        return "<p style='padding:40px;font-family:sans-serif'>Parte no encontrado.</p>", 404

    terminado = r[11] or ''
    es_ok = 'í' in terminado.lower() or terminado.lower() == 'si'
    estado_html = f'<div class="estado-ok">✅ TRABAJO TERMINADO</div>' if es_ok \
        else f'<div class="estado-curso">🔄 EN CURSO — Tiempo restante: {r[12] or "no especificado"}</div>'
    operario_limpio = nombre_operario(r[3] or '')
    cierre_txt = texto_verificaciones_cierre({'verificaciones_finalizacion': r[14]})
    if cierre_txt:
        import html as _html
        cierre_html = '<div class="campo"><label>Comprobaciones finales</label><div class="val">' + _html.escape(cierre_txt).replace(chr(10), '<br>') + '</div></div>'
    else:
        cierre_html = ''

    html = f"""<!DOCTYPE html>
<html lang="es">
<head><meta charset="UTF-8"><meta name="viewport" content="width=device-width,initial-scale=1">
<title>Parte {r[1]} — Instapalma</title>
<style>{CSS_BASE}</style>
</head>
<body>
<header>
  <div><h1>⚡ Instapalma — Ficha de Parte</h1><p>Detalle completo del parte de trabajo</p></div>
</header>
<a class="back" href="/partes">← Volver al listado</a>
<div class="ficha">
  <div class="ficha-header">
    <h2>Parte — {r[2] or ''}</h2>
    <p>Fecha: {r[2] or '—'} &nbsp;·&nbsp; Registrado: {str(r[13])[:16] if r[13] else '—'}</p>
  </div>
  <div class="ficha-body">
    <div class="grid2">
      <div class="campo"><label>Cliente</label><div class="val">{r[4] or '—'}</div></div>
      <div class="campo"><label>Obra</label><div class="val">{r[5] or '—'}</div></div>
      <div class="campo"><label>Operario</label><div class="val">{operario_limpio}</div></div>
    </div>
    <div class="campo"><label>Operarios y horas</label><div class="val">{r[6] or '—'}</div></div>
    <div class="campo"><label>Albaranes</label><div class="val">{r[7] or '—'}</div></div>
    <div class="campo"><label>Material de stock</label><div class="val">{r[8] or '—'}</div></div>
    <div class="campo"><label>Devolución de material</label><div class="val">{texto_devolucion_material({'devolucion_almacen':r[9],'obra':r[5]})}</div></div>
    <div class="campo"><label>Descripción de trabajos</label><div class="val">{r[10] or '—'}</div></div>
    {cierre_html}
    {estado_html}
    <a class="btn-pdf" href="/partes/{parte_id}/pdf">⬇ Descargar PDF</a>
  </div>
</div>
<div style='padding:8px 30px 20px'><a href='/' class='back'>🏠 Dashboard</a></div>
</body></html>"""
    return html, 200, {'Content-Type': 'text/html; charset=utf-8'}


@app.route('/partes/<int:parte_id>/pdf', methods=['GET'])
@app.route('/partes/<int:parte_id>/pdf.pdf', methods=['GET'])
def descargar_pdf(parte_id):
    r = get_parte_by_id(parte_id)
    if not r:
        return "Parte no encontrado", 404
    datos = {
        'numero_parte': r[1], 'fecha': r[2], 'cliente': r[4], 'obra': r[5],
        'operarios': r[6] or '', 'albaranes': r[7] or '', 'material_stock': r[8] or '',
        'devolucion_almacen': r[9] or 'Ninguno',
        'descripcion': r[10] or '', 'terminado': r[11] or '', 'tiempo_restante': r[12] or '',
        'verificaciones_finalizacion': r[14] or '{}'
    }
    try:
        import firma_cliente as _firma
        _conn_f = get_db()
        try:
            datos['_firma'] = _firma.para_pdf(_conn_f, parte_id)
        finally:
            _conn_f.close()
    except Exception as _e_firma:
        print(f"Error leyendo la firma del parte {parte_id}: {_e_firma}", flush=True)
    pdf_bytes = generar_pdf(datos)
    fecha_pdf2 = (r[2] or '').replace('/', '-').replace(' ', '')
    obra_pdf2 = limpiar_nombre_archivo(r[5] or 'obra')
    ops_raw2 = r[6] or ''
    ops_lista2 = [limpiar_nombre_archivo(l.split('—')[0].split('-')[0].strip().split()[0]) for l in ops_raw2.split('\n') if l.strip()]
    ops_pdf2 = '-'.join(ops_lista2) if ops_lista2 else 'OPERARIOS'
    nombre = f"{fecha_pdf2}-{obra_pdf2}-{ops_pdf2}.pdf"
    # Marcar como descargado
    try:
        from datetime import datetime as dt
        conn2 = get_db(); cur2 = conn2.cursor()
        cur2.execute("UPDATE partes SET pdf_descargado=TRUE, pdf_descargado_at=%s WHERE id=%s",
                    (dt.utcnow(), parte_id))
        conn2.commit(); cur2.close(); conn2.close()
    except Exception:
        pass
    from flask import Response
    return Response(pdf_bytes, mimetype='application/pdf',
        headers={'Content-Disposition': f'attachment; filename="{nombre}"'})

@app.route('/albaran/<numero_pdf>', methods=['GET'])
def servir_albaran_pdf(numero_pdf):
    """Sirve el PDF de un albarán almacenado en BD."""
    from flask import Response
    try:
        # Quitar extensión .pdf si viene en la URL
        clave = numero_pdf
        if clave.endswith('.pdf'):
            clave = clave[:-4]
        conn = get_db()
        cur = conn.cursor()
        # Intentar búsqueda exacta primero, luego con _ reemplazado por /
        cur.execute("""
            SELECT pdf_bytes, numero FROM stock_albaranes
            WHERE numero = %s
               OR numero = REPLACE(%s, '_', '/')
               OR REPLACE(numero, '/', '_') = %s
            LIMIT 1
        """, (clave, clave, clave))
        row = cur.fetchone()
        cur.close(); conn.close()
        if not row or not row[0]:
            return "Albarán no encontrado", 404
        pdf_data = bytes(row[0])
        nombre = f"Albaran_{row[1].replace('/','_')}.pdf"
        return Response(pdf_data, mimetype='application/pdf',
            headers={'Content-Disposition': f'attachment; filename="{nombre}"',
                     'Content-Type': 'application/pdf'})
    except Exception as e:
        print(f"Error servir albaran PDF: {e}")
        return "Error interno", 500


    try:
        datos = request.get_json()
        conn = get_db()
        cur = conn.cursor()
        cur.execute("""
            INSERT INTO partes (numero_parte, fecha, operario, cliente, obra, operarios, albaranes, material_stock, devolucion_almacen, descripcion, terminado, tiempo_restante, verificaciones_finalizacion)
            VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s)
        """, (
            datos.get('numero_parte'), datos.get('fecha'), datos.get('operario'),
            datos.get('cliente'), datos.get('obra'), datos.get('operarios'),
            datos.get('albaranes'), datos.get('material_stock'), datos.get('devolucion_almacen','Ninguno'),
            datos.get('descripcion'), datos.get('terminado'), datos.get('tiempo_restante'),
            serializar_verificaciones_cierre(datos)
        ))
        conn.commit(); cur.close(); conn.close()
        return {'status': 'ok'}, 200
    except Exception as e:
        return {'error': str(e)}, 500

@app.route('/admin/reset-conversacion', methods=['POST'])
def admin_reset_conv():
    try:
        datos = request.get_json()
        numero = datos.get('numero', '')
        conn = get_db(); cur = conn.cursor()
        cur.execute("DELETE FROM conversaciones_db WHERE numero=%s", (numero,))
        conn.commit(); cur.close(); conn.close()
        return {'status': 'ok', 'msg': f'Conversación {numero} borrada'}, 200
    except Exception as e:
        return {'error': str(e)}, 500

@app.route('/admin/reset-herramienta', methods=['POST'])
def admin_reset_herramienta():
    """Vacía herramienta_obra y herramienta para recarga limpia."""
    try:
        conn = get_db(); cur = conn.cursor()
        cur.execute("DELETE FROM herramienta_obra")
        cur.execute("DELETE FROM herramienta")
        conn.commit(); cur.close(); conn.close()
        return {'status': 'ok', 'msg': 'Tablas herramienta vaciadas'}, 200
    except Exception as e:
        return {'error': str(e)}, 500

@app.route('/admin/fix-herramienta-nombre', methods=['POST'])
def admin_fix_herramienta_nombre():
    """Rellena herramienta_nombre en herramienta_obra donde sea NULL, usando la tabla herramienta."""
    try:
        conn = get_db(); cur = conn.cursor()
        cur.execute("""
            UPDATE herramienta_obra ho
            SET herramienta_nombre = h.nombre
            FROM herramienta h
            WHERE ho.herramienta_id = h.id
              AND (ho.herramienta_nombre IS NULL OR ho.herramienta_nombre = '')
        """)
        rows = cur.rowcount
        conn.commit(); cur.close(); conn.close()
        return {'status': 'ok', 'reparados': rows}, 200
    except Exception as e:
        return {'error': str(e)}, 500

@app.route('/admin/carga-almacen-herramienta', methods=['POST'])
def admin_carga_almacen_herramienta():
    """Carga stock de almacén. Body: lista de {nombre, stock, observaciones}
    Si la herramienta ya existe (viene de herramienta_obra), actualiza solo el stock.
    Si no existe, la crea."""
    try:
        items = request.get_json()
        conn = get_db(); cur = conn.cursor()
        actualizadas = 0
        for item in items:
            nombre = item['nombre']
            stock  = int(item.get('stock', 0))
            obs    = item.get('observaciones', '')
            cur.execute("""
                INSERT INTO herramienta (nombre, tipo, stock_almacen, observaciones)
                VALUES (%s, 'almacen', %s, %s)
                ON CONFLICT (nombre) DO UPDATE
                  SET stock_almacen = EXCLUDED.stock_almacen,
                      observaciones = EXCLUDED.observaciones
            """, (nombre, stock, obs))
            actualizadas += 1
        conn.commit(); cur.close(); conn.close()
        return {'status': 'ok', 'actualizadas': actualizadas}, 200
    except Exception as e:
        return {'error': str(e)}, 500

@app.route('/admin/carga-personal-herramienta', methods=['POST'])
def admin_carga_personal_herramienta():
    """Carga herramienta personal. Body: lista de {propietario, articulo, tipo}
    tipo: 'herramienta' | 'epi'
    """
    try:
        items = request.get_json()
        conn = get_db(); cur = conn.cursor()
        insertadas = 0
        for item in items:
            propietario = item['propietario']
            articulo    = item['articulo']
            tipo        = item.get('tipo', 'herramienta').lower()
            cur.execute("""
                INSERT INTO herramienta_personal (propietario, articulo, tipo, fecha_alta)
                VALUES (%s, %s, %s, NOW())
            """, (propietario, articulo, tipo))
            insertadas += 1
        conn.commit(); cur.close(); conn.close()
        return {'status': 'ok', 'insertadas': insertadas}, 200
    except Exception as e:
        return {'error': str(e)}, 500

@app.route('/admin/sync-obra', methods=['POST'])
def admin_sync_obra():
    """Sincroniza herramienta en obra. Cierra activos y abre los indicados."""
    try:
        items = request.get_json()
        conn = get_db(); cur = conn.cursor()
        # Restaurar stock de los activos que se van a cerrar
        cur.execute('SELECT herramienta_id FROM herramienta_obra WHERE activo=true')
        for (hid,) in cur.fetchall():
            cur.execute('UPDATE herramienta SET stock_almacen = stock_almacen + 1, updated_at=NOW() WHERE id=%s', (hid,))
        cur.execute('UPDATE herramienta_obra SET activo=false WHERE activo=true')
        insertadas = 0
        for item in items:
            nombre = item['nombre']
            obra   = item.get('obra', '')
            resp_  = item.get('responsable') or ''
            fecha  = item.get('fecha_alta', '2026-07-20')
            cur.execute(
                'INSERT INTO herramienta (nombre, tipo, stock_almacen) VALUES (%s,%s,%s) ON CONFLICT (nombre) DO NOTHING',
                (nombre, 'almacen', 0)
            )
            cur.execute('SELECT id, stock_almacen FROM herramienta WHERE nombre=%s', (nombre,))
            row = cur.fetchone()
            if row:
                hid, hstock = row
                if hstock < 1:
                    continue  # sin stock, no asignar
                cur.execute('UPDATE herramienta SET stock_almacen = stock_almacen - 1, updated_at=NOW() WHERE id=%s', (hid,))
                cur.execute(
                    'INSERT INTO herramienta_obra (herramienta_id, herramienta_nombre, nombre_operario, obra, fecha_alta, activo) VALUES (%s,%s,%s,%s,%s,true)',
                    (hid, nombre, resp_, obra, fecha)
                )
                insertadas += 1
        conn.commit(); cur.close(); conn.close()
        return {'status': 'ok', 'insertadas': insertadas}, 200
    except Exception as e:
        return {'status': 'error', 'msg': str(e)}, 500

@app.route('/admin/carga-herramienta', methods=['POST'])
def admin_carga_herramienta():
    """Carga masiva de herramienta. Body: lista de {nombre, obra, responsable, fecha_alta, cantidad}"""
    try:
        items = request.get_json()
        conn = get_db(); cur = conn.cursor()
        insertadas = 0
        for item in items:
            nombre   = item['nombre']
            obra     = item.get('obra', '')
            resp     = item.get('responsable') or ''
            fecha    = item.get('fecha_alta', '2026-01-01')
            cantidad = int(item.get('cantidad', 1))
            cur.execute("""
                INSERT INTO herramienta (nombre, tipo, stock_almacen)
                VALUES (%s, 'almacen', 0)
                ON CONFLICT (nombre) DO NOTHING
            """, (nombre,))
            cur.execute("SELECT id FROM herramienta WHERE nombre=%s", (nombre,))
            herr_id = cur.fetchone()[0]
            for _ in range(cantidad):
                cur.execute("""
                    INSERT INTO herramienta_obra (herramienta_id, herramienta_nombre, operario, nombre_operario, obra, fecha_alta)
                    VALUES (%s, %s, %s, %s, %s, %s)
                """, (herr_id, nombre, resp, resp or '—', obra, fecha))
                insertadas += 1
        conn.commit(); cur.close(); conn.close()
        return {'status': 'ok', 'insertadas': insertadas}, 200
    except Exception as e:
        return {'error': str(e)}, 500

@app.route('/admin/truncate-partes', methods=['POST'])
def admin_truncate():
    try:
        conn = get_db(); cur = conn.cursor()
        cur.execute("TRUNCATE TABLE partes RESTART IDENTITY")
        conn.commit(); cur.close(); conn.close()
        return {'status': 'ok', 'msg': 'Tabla partes vaciada'}, 200
    except Exception as e:
        return {'error': str(e)}, 500

@app.route('/admin/insert-partes', methods=['POST'])
def admin_insert_partes():
    try:
        datos = request.json  # lista de partes
        conn = get_db(); cur = conn.cursor()
        count = 0
        for p in datos:
            cur.execute(
                """INSERT INTO partes (numero_parte, fecha, operario, cliente, obra, operarios,
                    albaranes, material_stock, devolucion_almacen, descripcion, terminado, tiempo_restante, verificaciones_finalizacion)
                    VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s)""",
                (
                    p.get('numero_parte',''),
                    p.get('fecha',''),
                    p.get('operario',''),
                    p.get('cliente',''),
                    p.get('obra',''),
                    p.get('operarios',''),
                    p.get('albaranes',''),
                    p.get('material_stock',''),
                    p.get('devolucion_almacen',''),
                    p.get('descripcion',''),
                    p.get('terminado',''),
                    p.get('tiempo_restante',''),
                    serializar_verificaciones_cierre(p)
                )
            )
            count += 1
        conn.commit(); cur.close(); conn.close()
        return {'status': 'ok', 'insertados': count}, 200
    except Exception as e:
        return {'error': str(e)}, 500

@app.route('/admin/truncate-albaranes', methods=['POST'])
def admin_truncate_albaranes():
    try:
        conn = get_db(); cur = conn.cursor()
        cur.execute("TRUNCATE TABLE stock_albaranes RESTART IDENTITY")
        cur.execute("TRUNCATE TABLE stock_movimientos RESTART IDENTITY")
        conn.commit(); cur.close(); conn.close()
        return {'status': 'ok', 'msg': 'Albaranes y movimientos borrados'}, 200
    except Exception as e:
        return {'error': str(e)}, 500

@app.route('/admin/truncate-resumenes', methods=['POST'])
def admin_truncate_resumenes():
    try:
        conn = get_db(); cur = conn.cursor()
        cur.execute("TRUNCATE TABLE resumen_mes RESTART IDENTITY")
        conn.commit(); cur.close(); conn.close()
        return {'status': 'ok', 'msg': 'Resúmenes de fin de mes borrados'}, 200
    except Exception as e:
        return {'error': str(e)}, 500

@app.route('/admin/truncate-vehiculos', methods=['POST'])
def admin_truncate_vehiculos():
    try:
        conn = get_db(); cur = conn.cursor()
        cur.execute("TRUNCATE TABLE vehiculos RESTART IDENTITY CASCADE")
        conn.commit(); cur.close(); conn.close()
        return {'status': 'ok', 'msg': 'Registros de vehículos borrados'}, 200
    except Exception as e:
        return {'error': str(e)}, 500

@app.route('/admin/schema', methods=['GET'])
def admin_schema():
    try:
        conn = get_db(); cur = conn.cursor()
        cur.execute("""
            SELECT table_name, column_name, data_type
            FROM information_schema.columns
            WHERE table_name IN ('herramienta','herramienta_obra','herramienta_personal','herramienta_epis','stock_materiales')
            ORDER BY table_name, ordinal_position
        """)
        rows = cur.fetchall()
        cur.close(); conn.close()
        result = {}
        for t, c, d in rows:
            result.setdefault(t, []).append(f"{c} ({d})")
        return result, 200
    except Exception as e:
        return {'error': str(e)}, 500

@app.route('/admin/stock-materiales', methods=['GET'])
def admin_stock_materiales():
    try:
        conn = get_db(); cur = conn.cursor()
        cur.execute("SELECT id, nombre, unidad, stock_actual, stock_minimo, familia FROM stock_materiales ORDER BY familia, nombre")
        rows = cur.fetchall()
        cur.close(); conn.close()
        return {'count': len(rows), 'items': [{'id':r[0],'nombre':r[1],'unidad':r[2],'stock':float(r[3]) if r[3] else 0,'minimo':float(r[4]) if r[4] else 0,'familia':r[5]} for r in rows]}, 200
    except Exception as e:
        return {'error': str(e)}, 500

@app.route('/admin/herr-debug', methods=['GET'])
def admin_herr_debug():
    try:
        conn = get_db(); cur = conn.cursor()
        cur.execute("SELECT nombre, tipo, stock_almacen FROM herramienta ORDER BY nombre")
        stock = [{'nombre': r[0], 'tipo': r[1], 'stock_almacen': r[2]} for r in cur.fetchall()]
        cur.execute("SELECT herramienta_nombre, obra, nombre_operario, activo, fecha_alta FROM herramienta_obra ORDER BY fecha_alta DESC LIMIT 30")
        obra = [{'herramienta': r[0], 'obra': r[1], 'operario': r[2], 'activo': r[3], 'fecha': str(r[4])} for r in cur.fetchall()]
        cur.close(); conn.close()
        return {'stock': stock, 'obra': obra}, 200
    except Exception as e:
        return {'error': str(e)}, 500

@app.route('/admin/unificar-herramienta', methods=['POST'])
def admin_unificar_herramienta():
    """Fusiona dos nombres de herramienta conservando stock e historial."""
    conn = None
    try:
        datos = request.get_json(silent=True) or {}
        origen = (datos.get('origen') or '').strip()
        destino = (datos.get('destino') or '').strip()
        if not origen or not destino or origen.lower() == destino.lower():
            return {'error': 'Indica origen y destino diferentes'}, 400
        conn = get_db(); cur = conn.cursor()
        cur.execute('SELECT id, nombre, stock_almacen FROM herramienta WHERE LOWER(nombre)=LOWER(%s)', (origen,))
        src = cur.fetchone()
        cur.execute('SELECT id, nombre, stock_almacen FROM herramienta WHERE LOWER(nombre)=LOWER(%s)', (destino,))
        dst = cur.fetchone()
        if not src or not dst:
            conn.rollback(); cur.close(); conn.close()
            return {'error': 'No se encontró el elemento de origen o destino', 'origen': bool(src), 'destino': bool(dst)}, 404
        src_id, src_name, src_stock = src
        dst_id, dst_name, dst_stock = dst
        # Reasignar también las unidades históricas/en obra antes de borrar el origen.
        cur.execute('''UPDATE herramienta_obra
                       SET herramienta_id=%s, herramienta_nombre=%s
                       WHERE herramienta_id=%s''', (dst_id, dst_name, src_id))
        movidas = cur.rowcount
        cur.execute('''UPDATE herramienta_personal
                       SET articulo=%s
                       WHERE LOWER(articulo)=LOWER(%s)''', (dst_name, src_name))
        cur.execute('''UPDATE herramienta
                       SET stock_almacen=%s, updated_at=NOW()
                       WHERE id=%s''', ((dst_stock or 0) + (src_stock or 0), dst_id))
        cur.execute('DELETE FROM herramienta WHERE id=%s', (src_id,))
        conn.commit(); cur.close(); conn.close()
        return {'status': 'ok', 'destino': dst_name, 'stock_almacen': (dst_stock or 0) + (src_stock or 0), 'asignaciones_unificadas': movidas}, 200
    except Exception as e:
        if conn:
            try: conn.rollback()
            except Exception: pass
        return {'error': str(e)}, 500

@app.route('/admin/eliminar-herramienta', methods=['POST'])
def admin_eliminar_herramienta():
    """Elimina un elemento del inventario, conservando su historial de obra."""
    conn = None
    try:
        datos = request.get_json(silent=True) or {}
        nombre = (datos.get('nombre') or '').strip()
        if not nombre:
            return {'error': 'Falta el nombre'}, 400
        conn = get_db(); cur = conn.cursor()
        cur.execute('SELECT id FROM herramienta WHERE LOWER(nombre)=LOWER(%s)', (nombre,))
        row = cur.fetchone()
        if not row:
            conn.rollback(); cur.close(); conn.close()
            return {'status': 'not_found', 'nombre': nombre}, 404
        hid = row[0]
        cur.execute('SELECT COUNT(*) FROM herramienta_obra WHERE herramienta_id=%s AND activo=TRUE', (hid,))
        activas = cur.fetchone()[0]
        if activas:
            conn.rollback(); cur.close(); conn.close()
            return {'error': 'Tiene unidades activas en obra', 'activas': activas}, 409
        # El historial se conserva, pero sin referencia a un elemento eliminado.
        cur.execute('UPDATE herramienta_obra SET herramienta_id=NULL WHERE herramienta_id=%s', (hid,))
        historicas = cur.rowcount
        cur.execute('DELETE FROM herramienta WHERE id=%s', (hid,))
        conn.commit(); cur.close(); conn.close()
        return {'status': 'ok', 'eliminado': nombre, 'registros_historicos_conservados': historicas}, 200
    except Exception as e:
        if conn:
            try: conn.rollback()
            except Exception: pass
        return {'error': str(e)}, 500

@app.route('/admin/albaranes-lista', methods=['GET'])
def admin_albaranes_lista():
    try:
        conn = get_db(); cur = conn.cursor()
        # Estructura de la tabla
        cur.execute("""
            SELECT column_name, data_type, column_default
            FROM information_schema.columns
            WHERE table_name='stock_albaranes'
            ORDER BY ordinal_position
        """)
        cols = cur.fetchall()
        cur.execute("SELECT numero, length(pdf_bytes), created_at FROM stock_albaranes ORDER BY created_at DESC LIMIT 20")
        rows = cur.fetchall()
        cur.close(); conn.close()
        return {
            'columns': [{'name': c[0], 'type': c[1], 'default': c[2]} for c in cols],
            'count': len(rows),
            'items': [{'numero': r[0], 'bytes': r[1], 'created_at': str(r[2])} for r in rows]
        }, 200
    except Exception as e:
        return {'error': str(e)}, 500

@app.route('/migrate', methods=['GET'])
def migrate():
    try:
        conn = get_db()
        cur = conn.cursor()
        # Columnas tabla partes
        for col, tipo in [('material_stock','TEXT'), ('devolucion_almacen','TEXT'), ('terminado','TEXT'), ('tiempo_restante','TEXT'), ('verificaciones_finalizacion','TEXT'), ('pdf_descargado','BOOLEAN DEFAULT FALSE'), ('pdf_descargado_at','TIMESTAMP')]:
            try:
                cur.execute(f"ALTER TABLE partes ADD COLUMN IF NOT EXISTS {col} {tipo}")
                conn.commit()
            except Exception:
                conn.rollback()
        # Crear tabla vehiculos si no existe
        cur.execute("""
            CREATE TABLE IF NOT EXISTS vehiculos (
                id SERIAL PRIMARY KEY,
                matricula VARCHAR(20),
                marca_modelo VARCHAR(100),
                mes VARCHAR(20),
                km_inicio VARCHAR(20),
                km_fin VARCHAR(20),
                proximo_aceite VARCHAR(20),
                estado_neumaticos TEXT,
                conductores TEXT,
                mantenimientos TEXT,
                observaciones TEXT,
                golpes TEXT,
                operario VARCHAR(100),
                created_at TIMESTAMP DEFAULT NOW(),
                pdf_descargado BOOLEAN DEFAULT FALSE,
                pdf_descargado_at TIMESTAMP
            )
        """)
        cur.execute("""
            CREATE TABLE IF NOT EXISTS vacaciones (
                id SERIAL PRIMARY KEY,
                operario VARCHAR(100),
                nombre_operario VARCHAR(100),
                fecha_inicio VARCHAR(20),
                fecha_fin VARCHAR(20),
                dias_solicitados INTEGER DEFAULT 0,
                fecha_solicitud VARCHAR(20),
                estado VARCHAR(20) DEFAULT 'pendiente',
                created_at TIMESTAMP DEFAULT NOW()
            )
        """)
        # Añadir columnas si la tabla ya existía sin ellas
        for col, tipo in [('nombre_operario','VARCHAR(100)'), ('dias_solicitados','INTEGER DEFAULT 0')]:
            try:
                cur.execute(f"ALTER TABLE vacaciones ADD COLUMN IF NOT EXISTS {col} {tipo}")
                conn.commit()
            except Exception:
                conn.rollback()
        cur.execute("""
            CREATE TABLE IF NOT EXISTS saldo_vacaciones (
                id SERIAL PRIMARY KEY,
                operario VARCHAR(100) UNIQUE,
                nombre VARCHAR(100),
                dias_totales INTEGER DEFAULT 23,
                dias_usados INTEGER DEFAULT 0,
                anio INTEGER DEFAULT 2026,
                updated_at TIMESTAMP DEFAULT NOW()
            )
        """)
        cur.execute("""
            CREATE TABLE IF NOT EXISTS resumen_mes (
                id SERIAL PRIMARY KEY,
                operario VARCHAR(100),
                nombre_operario VARCHAR(100),
                mes VARCHAR(30),
                horas_extra VARCHAR(20),
                dias_vacaciones VARCHAR(20),
                total_gastos VARCHAR(30),
                foto_url TEXT,
                created_at TIMESTAMP DEFAULT NOW()
            )
        """)
        conn.commit()
        cur.close()
        conn.close()
        return {'status': 'migración OK, tablas vehiculos, vacaciones, saldo_vacaciones y resumen_mes creadas'}, 200
    except Exception as e:
        return {'error': str(e)}, 500

@app.route('/tutorial')
def tutorial():
    return """<!doctype html>
<html lang='es'>
<head>
<meta charset='utf-8'>
<meta name='viewport' content='width=device-width,initial-scale=1'>
<title>Tutorial del chat — Instapalma</title>
<style>
body{font-family:Arial,sans-serif;max-width:820px;margin:0 auto;padding:22px;color:#243447;line-height:1.55;background:#f7f9fb}
main{background:#fff;padding:28px;border-radius:14px;box-shadow:0 2px 10px #d9e1e8}h1{color:#1a3a5c;margin-top:0;border-bottom:3px solid #1a3a5c;padding-bottom:12px}
h2{color:#1a3a5c;margin-top:28px;border-bottom:1px solid #dbe3ea;padding-bottom:5px}h3{color:#315d80;margin-bottom:5px}
pre,code{font-family:monospace;background:#eef3f7;border-radius:7px}pre{padding:13px;white-space:pre-wrap}code{padding:2px 5px}.box{background:#eef6fb;border-left:4px solid #1a6b9b;padding:12px 15px;border-radius:5px;margin:14px 0}.warning{background:#fff7e6;border-left:4px solid #e19a00;padding:12px 15px;border-radius:5px;margin:14px 0}li{margin:7px 0}.tag{display:inline-block;background:#1a3a5c;color:#fff;border-radius:12px;padding:3px 9px;font-size:12px;margin-right:5px}
</style>
</head>
<body><main>
<h1>📘 Tutorial del chat de Instapalma</h1>
<p>Este chat sirve para enviar partes de trabajo, gestionar almacén y herramienta, pedir vacaciones y completar los resúmenes mensuales.</p>

<h2>1. Cómo empezar</h2>
<p>Escribe <code>hola</code>, <code>menú</code> o <code>ayuda</code>. También puedes escribir directamente el comando que necesites.</p>
<div class='box'><b>Importante:</b> responde a cada pregunta del bot y no envíes la siguiente respuesta hasta que el bot la solicite.</div>

<h2>2. Parte de trabajo</h2>
<p>Escribe <code>parte</code>, <code>parte de trabajo</code> o <code>nuevo parte</code>. El bot te pedirá paso a paso:</p>
<ol><li>Fecha del parte: <code>hoy</code> o formato <code>DD/MM/AAAA</code>.</li><li>Operario y cliente/obra.</li><li>Trabajos realizados y operarios participantes.</li><li>Materiales, albaranes y si el trabajo está terminado.</li><li>Revisión final: responde <b>SÍ</b> para enviarlo o <b>NO</b> para cancelarlo.</li></ol>

<h2>3. Gestión de almacén</h2>
<p>Escribe <code>almacén</code> o elige la opción 2 del menú:</p>
<ul><li><b>Salida de almacén:</b> indica la obra y después cada material con su cantidad.</li><li><b>Devolución:</b> indica la obra de procedencia y los materiales que vuelven.</li><li><b>Consulta:</b> busca material o consulta el stock de herramienta.</li></ul>

<h2>4. Herramienta</h2>
<p>Escribe <code>herramienta</code> o elige la opción 3:</p>
<ul><li><b>Alta en obra:</b> escribe el nombre de la herramienta y la obra.</li><li><b>Baja/devolución:</b> escribe la herramienta que devuelves y la obra.</li><li><b>Listados:</b> puedes pedir el listado del almacén, de la obra o por trabajador.</li><li><b>Revisión:</b> indica si todo está correcto o describe qué falta o está defectuoso.</li></ul>
<div class='warning'>Si la herramienta se llama <b>Grupo electrógeno Honda</b>, escríbela dentro del menú de herramienta. El mantenimiento solo se inicia con el comando exacto <code>Mantenimiento GE</code>.</div>

<h2>5. Vacaciones</h2>
<p>Escribe <code>vacaciones</code>, <code>solicitar vacaciones</code> o <code>días libres</code>. Indica las fechas que te pida el bot y confirma la solicitud.</p>

<h2>6. Resumen de fin de mes</h2>
<p>Escribe <code>resumen mes</code>. Indica el mes y las horas totales trabajadas, una línea por día:</p>
<pre>1 Edificio Sabino 8h
2 Taller Chopo 9h
3 Edificio Domingo 9h</pre>
<p>Usa espacios entre el día, la obra y las horas. El último dato es siempre el número de horas. Se admiten decimales, por ejemplo <code>4 Obra Ejemplo 7,5h</code>. Después indica horas extra, vacaciones y gastos, revisa el resumen y responde <b>SÍ</b> para confirmarlo.</p>

<h2>7. Vehículos</h2>
<p>Escribe <code>vehículo</code> o <code>mantenimiento vehículo</code> y sigue las preguntas del bot.</p>

<h2>8. Mantenimiento</h2>
<p>En el menú principal, elige <b>Mantenimiento</b> y después selecciona una opción:</p>
<ul><li><b>Mantenimiento GE (TBSA):</b> completa ubicación, marca, modelo, horas y comprobaciones.</li><li><b>Mantenimiento preventivo supermercado (TBSA):</b> completa los datos del centro y la lista de comprobaciones.</li><li><b>Mantenimiento de centros de transformación (CT):</b> elige Preventivo o Correctivo y sigue el formulario correspondiente.</li></ul>
<p>También puedes iniciar los formularios con sus comandos directos.</p>

<h2>Si te equivocas</h2>
<p>Escribe <code>cancelar</code> cuando el bot te ofrezca cancelar. Para reiniciar completamente una conversación, escribe <code>reset</code> o <code>reiniciar</code>.</p>
<div class='box'><b>Antes de confirmar:</b> revisa siempre la obra, las cantidades, las horas y la fecha. Si todo está correcto, responde <b>SÍ</b>.</div>
</main></body></html>"""

@app.route('/pedidos', methods=['GET'])
def pedidos_dashboard():
    # Renderiza la tabla principal de pedidos e incidencias.
    from html import escape
    try:
        conn = get_db(); cur = conn.cursor()
        cur.execute("SELECT id, tipo, obra, detalle, creado_por_nombre, estado, created_at, validado_por, validado_at FROM pedidos_bot ORDER BY created_at DESC LIMIT 500")
        rows = cur.fetchall()
        cur.close(); conn.close()
    except Exception as e:
        return f"<h1>Error al consultar pedidos</h1><p>{escape(str(e))}</p>", 500

    pedidos = [r for r in rows if r[1] == 'pedido']
    pendientes = sum(1 for r in pedidos if r[5] == 'pendiente_validacion')
    cursados = sum(1 for r in pedidos if r[5] == 'cursado')
    incidencias = sum(1 for r in rows if r[1] == 'incidencia')
    filas = ''
    for r in rows:
        pid, tipo, obra, detalle, creador, estado, fecha, validador, validado_at = r
        if tipo == 'incidencia':
            badge = '<span style="background:#fff3e0;color:#a84300;padding:4px 9px;border-radius:12px;font-weight:700">⚠️ Incidencia</span>'
        elif estado == 'cursado':
            badge = '<span style="background:#e8f5e9;color:#23702a;padding:4px 9px;border-radius:12px;font-weight:700">✅ Cursado</span>'
        else:
            badge = '<span style="background:#fff3e0;color:#a84300;padding:4px 9px;border-radius:12px;font-weight:700">🕐 Pendiente de validar</span>'
        fecha_txt = fecha.strftime('%d/%m/%Y %H:%M') if fecha else '—'
        val_txt = (f"Validado por {escape(str(validador or 'Alberto'))}" + (f" el {validado_at.strftime('%d/%m/%Y %H:%M')}" if validado_at else '')) if estado == 'cursado' else '—'
        detalle_txt = escape(str(detalle or '')).replace('\n','<br>')
        filas += (f'<tr><td><b>#{pid}</b></td><td>{"Pedido" if tipo == "pedido" else "Incidencia"}</td>'
                  f'<td>{escape(str(obra or "—"))}</td><td style="white-space:pre-line">{detalle_txt}</td>'
                  f'<td>{escape(str(creador or "—"))}</td><td>{badge}</td>'
                  f'<td>{fecha_txt}</td><td>{val_txt}</td></tr>')
    if not filas:
        filas = '<tr><td colspan="8" style="text-align:center;padding:40px;color:#777">Todavía no hay pedidos ni incidencias registrados.</td></tr>'
    return f'''<!doctype html><html lang="es"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1"><title>Pedidos — Instapalma</title>
<style>body{{margin:0;font:14px -apple-system,BlinkMacSystemFont,'Segoe UI',sans-serif;background:#f0f2f5;color:#333}}header{{background:#1a3a5c;color:white;padding:20px 28px}}header h1{{margin:0 0 5px;font-size:22px}}header a{{color:white}}.wrap{{padding:20px 28px;overflow-x:auto}}.stats{{display:flex;gap:14px;flex-wrap:wrap;margin-bottom:18px}}.stat{{background:white;border-radius:10px;padding:14px 20px;box-shadow:0 1px 4px #0001;min-width:120px}}.stat b{{display:block;font-size:26px;color:#1a3a5c}}.stat span{{font-size:12px;color:#777}}table{{width:100%;border-collapse:collapse;background:white;border-radius:10px;overflow:hidden;box-shadow:0 1px 4px #0001}}th{{background:#1a3a5c;color:white;text-align:left;padding:11px 9px;font-size:11px;text-transform:uppercase}}td{{padding:10px 9px;border-bottom:1px solid #eee;vertical-align:top}}tr:last-child td{{border:0}}.back{{display:inline-block;margin:16px 28px;color:#1a3a5c;text-decoration:none;font-weight:600}}@media(max-width:700px){{.wrap{{padding:14px}}header{{padding:16px}}}}</style></head><body>
<header><h1>📦 Gestión de Pedidos</h1><div>Pedidos, validaciones, pedidos cursados e incidencias</div></header><a class="back" href="/">← Volver al dashboard</a><main class="wrap"><div class="stats"><div class="stat"><b>{len(pedidos)}</b><span>Pedidos totales</span></div><div class="stat"><b>{pendientes}</b><span>Pendientes de validar</span></div><div class="stat"><b>{cursados}</b><span>Cursados</span></div><div class="stat"><b>{incidencias}</b><span>Incidencias</span></div></div>
<table><thead><tr><th>N.º</th><th>Tipo</th><th>Obra</th><th>Material / incidencia</th><th>Solicitante</th><th>Estado</th><th>Fecha</th><th>Validación</th></tr></thead><tbody>{filas}</tbody></table></main></body></html>'''

@app.route('/')
def dashboard():
    try:
        conn = get_db(); cur = conn.cursor()
        # Partes
        cur.execute("SELECT COUNT(*) FROM partes")
        total_partes = cur.fetchone()[0]
        cur.execute("SELECT COUNT(*) FROM partes WHERE terminado IN ('SÍ','SI','S','YES','TERMINADO','TRUE','1')")
        partes_terminados = cur.fetchone()[0]
        cur.execute("SELECT COUNT(*) FROM partes WHERE DATE(created_at) = CURRENT_DATE")
        partes_hoy = cur.fetchone()[0]
        cur.execute("SELECT numero_parte, operario, obra, terminado, created_at FROM partes ORDER BY created_at DESC LIMIT 8")
        ultimos_partes = cur.fetchall()
        # Stock almacén
        cur.execute("SELECT COUNT(*) FROM stock_materiales")
        total_mat = cur.fetchone()[0]
        cur.execute("SELECT COUNT(*) FROM stock_materiales WHERE stock_actual <= stock_minimo AND stock_minimo > 0")
        mat_bajos = cur.fetchone()[0]
        cur.execute("SELECT nombre, stock_actual, unidad, stock_minimo FROM stock_materiales WHERE stock_actual <= stock_minimo AND stock_minimo > 0 ORDER BY nombre LIMIT 6")
        mat_alerta = cur.fetchall()
        # Herramienta
        cur.execute("SELECT COUNT(*) FROM herramienta_obra WHERE activo=TRUE")
        herr_obra = cur.fetchone()[0]
        cur.execute("SELECT COUNT(*) FROM herramienta WHERE tipo='almacen' AND stock_almacen > 0")
        herr_almacen = cur.fetchone()[0]
        cur.execute("SELECT herramienta_nombre, nombre_operario, obra, fecha_alta FROM herramienta_obra WHERE activo=TRUE ORDER BY fecha_alta DESC LIMIT 8")
        herr_en_obra = cur.fetchall()
        # Vacaciones
        cur.execute("SELECT COUNT(*) FROM vacaciones WHERE estado='pendiente'")
        vac_pendientes = (cur.fetchone() or [0])[0]
        # Vacaciones próximas
        cur.execute("SELECT nombre_operario, fecha_inicio, fecha_fin, dias_solicitados, estado FROM vacaciones ORDER BY created_at DESC LIMIT 6")
        ultimas_vacaciones = cur.fetchall()
        cur.close(); conn.close()
    except Exception as e:
        return f"<h1>Error: {e}</h1>", 500

    filas_partes = ''
    for p in ultimos_partes:
        num, op, obra, term, cat = p
        terminado = str(term or '').upper() in ('SÍ','SI','S','YES','TERMINADO','TRUE','1')
        badge = '<span style="background:#2e7d32;color:white;padding:2px 8px;border-radius:8px;font-size:11px">✓ Terminado</span>' if terminado else '<span style="background:#e65100;color:white;padding:2px 8px;border-radius:8px;font-size:11px">🔄 En curso</span>'
        fecha = cat.strftime('%d/%m %H:%M') if cat else '—'
        filas_partes += f'<tr><td><b>{num or "—"}</b></td><td style="font-size:12px;color:#666">{nombre_operario(op) if op else "—"}</td><td>{obra or "—"}</td><td>{badge}</td><td style="font-size:12px;color:#888">{fecha}</td></tr>'

    filas_herr = ''
    for h in herr_en_obra:
        nombre, op, obra, falta = h
        fecha = falta.strftime('%d/%m/%Y') if falta else '—'
        filas_herr += f'<tr><td><b>{nombre}</b></td><td style="font-size:12px;color:#666">{nombre_operario(op) if op else "—"}</td><td>{obra or "—"}</td><td style="font-size:12px;color:#888">{fecha}</td></tr>'



    filas_vacaciones = ''
    for v in ultimas_vacaciones:
        nombre, fi, ff, dias, estado = v
        color_estado = {'pendiente': '#fff3e0', 'aprobada': '#e8f5e9', 'denegada': '#ffebee'}.get(estado or 'pendiente', '#f5f5f5')
        badge_est = {'pendiente': '🕐 Pendiente', 'aprobada': '✅ Aprobada', 'denegada': '❌ Denegada'}.get(estado or 'pendiente', estado)
        filas_vacaciones += f'<tr><td><b>{nombre or "—"}</b></td><td style="font-size:12px">{fi or "—"}</td><td style="font-size:12px">{ff or "—"}</td><td style="text-align:center">{dias or "—"}</td><td><span style="background:{color_estado};padding:2px 8px;border-radius:8px;font-size:11px">{badge_est}</span></td></tr>'

    warn_stock = 'warn' if mat_bajos > 0 else 'ok'
    warn_vac = 'warn' if vac_pendientes > 0 else ''

    return f'''<!DOCTYPE html>
<html lang="es">
<head>
<meta charset="UTF-8"><meta name="viewport" content="width=device-width,initial-scale=1">
<title>Dashboard — Instapalma</title>
<style>
  *{{box-sizing:border-box;margin:0;padding:0}}
  body{{font-family:-apple-system,BlinkMacSystemFont,'Segoe UI',sans-serif;background:#f0f2f5;color:#333}}
  header{{background:#1a3a5c;color:white;padding:18px 28px;display:flex;align-items:center;justify-content:space-between;flex-wrap:wrap;gap:12px}}
  header h1{{font-size:20px;font-weight:700}} header p{{font-size:12px;opacity:.7;margin-top:2px}}
  .nav{{display:flex;gap:8px;flex-wrap:wrap}}
  .nav a{{background:rgba(255,255,255,.15);color:white;padding:7px 14px;border-radius:20px;text-decoration:none;font-size:12px;font-weight:600;transition:.2s}}
  .nav a:hover{{background:rgba(255,255,255,.3)}}
  .kpis{{display:grid;grid-template-columns:repeat(auto-fit,minmax(130px,1fr));gap:14px;padding:20px 28px}}
  .kpi{{background:white;border-radius:12px;padding:16px 20px;box-shadow:0 1px 4px rgba(0,0,0,.08);border-top:3px solid #1a3a5c}}
  .kpi.warn{{border-top-color:#e65100}} .kpi.ok{{border-top-color:#2e7d32}}
  .kpi .num{{font-size:30px;font-weight:800;color:#1a3a5c}}
  .kpi.warn .num{{color:#e65100}} .kpi.ok .num{{color:#2e7d32}}
  .kpi .lbl{{font-size:11px;color:#888;margin-top:3px;text-transform:uppercase;letter-spacing:.4px}}
  .grid{{display:grid;grid-template-columns:1fr 1fr;gap:18px;padding:0 28px 28px}}
  .card{{background:white;border-radius:12px;box-shadow:0 1px 4px rgba(0,0,0,.08);overflow:hidden}}
  .card-full{{grid-column:1/-1}}
  .card-head{{background:#1a3a5c;color:white;padding:12px 18px;display:flex;align-items:center;justify-content:space-between}}
  .card-head h2{{font-size:14px;font-weight:700}}
  .card-head a{{color:rgba(255,255,255,.8);font-size:12px;text-decoration:none}} .card-head a:hover{{color:white}}
  table{{width:100%;border-collapse:collapse;font-size:13px}}
  th{{background:#f7f8fa;color:#888;padding:9px 12px;text-align:left;font-size:11px;text-transform:uppercase;letter-spacing:.4px;border-bottom:1px solid #eee}}
  td{{padding:9px 12px;border-bottom:1px solid #f5f5f5;vertical-align:middle}}
  tr:last-child td{{border-bottom:none}} tr:hover td{{background:#fafbff}}
  .alertas{{padding:12px 18px}}
  @media(max-width:700px){{.grid{{grid-template-columns:1fr}}.card-full{{grid-column:1}}.kpis{{padding:14px}}.grid{{padding:0 14px 14px}}header{{padding:14px}}}}
</style>
</head>
<body>
<header>
  <div><h1>⚡ Instapalma — Dashboard</h1><p>Panel de control general</p></div>
  <nav class="nav">
    <a href="/partes">📋 Partes</a>
    <a href="/pedidos">📦 Pedidos</a>
    <a href="/almacen">📦 Almacén</a>
    <a href="/herramienta">🔧 Herramienta</a>
    <a href="/vacaciones">🏖️ Vacaciones</a>
    <a href="/vehiculos">🚐 Vehículos</a>
    <a href="/mantenimientos-ge">⚡ GE TBSA</a>
    <a href="/resumenes">📊 Resúmenes</a>
    <a href="https://site.zapia.com/mfhkvqzy" target="_blank">🛠️ OT TBSA</a>
    <a href="https://drive.google.com/file/d/12U4pynCU_Ob7DxrNA5qKtpxxVFdtYDb5/view?usp=drivesdk" target="_blank">🦺 PRL</a>
    <a href="https://site.zapia.com/15h2rnqs" target="_blank">📅 Agenda</a>
  </nav>
</header>

<div class="kpis">
  <div class="kpi"><div class="num">{partes_hoy}</div><div class="lbl">Partes hoy</div></div>
  <div class="kpi"><div class="num">{total_partes}</div><div class="lbl">Total partes</div></div>
  <div class="kpi ok"><div class="num">{partes_terminados}</div><div class="lbl">Terminados</div></div>
  <div class="kpi"><div class="num">{total_mat}</div><div class="lbl">Artículos almacén</div></div>
  <div class="kpi {warn_stock}"><div class="num">{mat_bajos}</div><div class="lbl">Stock bajo mínimo</div></div>
  <div class="kpi"><div class="num">{herr_obra}</div><div class="lbl">Herramienta en obra</div></div>
  <div class="kpi ok"><div class="num">{herr_almacen}</div><div class="lbl">Herramienta almacén</div></div>
  <div class="kpi {warn_vac}"><div class="num">{vac_pendientes}</div><div class="lbl">Vacaciones pendientes</div></div>
</div>

<div class="grid">

  <div class="card">
    <div class="card-head"><h2>📋 Últimos partes</h2><a href="/partes">Ver todos →</a></div>
    <table>
      <thead><tr><th>Nº</th><th>Operario</th><th>Obra</th><th>Estado</th><th>Fecha</th></tr></thead>
      <tbody>{filas_partes or "<tr><td colspan='6' style='text-align:center;color:#aaa;padding:24px'>Sin partes</td></tr>"}</tbody>
    </table>
  </div>

  <div class="card">
    <div class="card-head"><h2>🔧 Herramienta en obra</h2><a href="/herramienta">Ver todo →</a></div>
    <table>
      <thead><tr><th>Herramienta</th><th>Operario</th><th>Obra</th><th>Desde</th></tr></thead>
      <tbody>{filas_herr or "<tr><td colspan='4' style='text-align:center;color:#aaa;padding:24px'>Nada en obra</td></tr>"}</tbody>
    </table>
  </div>

  <div class="card card-full">
    <div class="card-head"><h2>🌴 Vacaciones</h2><a href="/vacaciones">Ver todas →</a></div>
    <table>
      <thead><tr><th>Operario</th><th>Desde</th><th>Hasta</th><th>Días</th><th>Estado</th></tr></thead>
      <tbody>{filas_vacaciones or "<tr><td colspan='5' style='text-align:center;color:#aaa;padding:24px'>Sin solicitudes</td></tr>"}</tbody>
    </table>
  </div>



  <div class="card card-full">
    <div class="card-head"><h2>🛠️ OT TBSA</h2><a href="https://site.zapia.com/mfhkvqzy" target="_blank">Abrir en nueva pestaña →</a></div>
    <div style="padding:0">
      <iframe src="https://site.zapia.com/mfhkvqzy"
              width="100%" height="700" frameborder="0"
              style="display:block"></iframe>
    </div>
  </div>
  <div class="card card-full">
    <div class="card-head"><h2>🦺 Informe PRL</h2><a href="https://drive.google.com/file/d/12U4pynCU_Ob7DxrNA5qKtpxxVFdtYDb5/view?usp=drivesdk" target="_blank">Abrir en Drive →</a></div>
    <div style="padding:0">
      <iframe src="https://drive.google.com/file/d/12U4pynCU_Ob7DxrNA5qKtpxxVFdtYDb5/preview"
              width="100%" height="700" frameborder="0" allow="autoplay"
              style="display:block"></iframe>
    </div>
  </div>
</div>
</body></html>'''

@app.route('/admin/send-sales-report', methods=['POST'])
def admin_send_sales_report():
    """Send a sales-report PDF from the official Instapalma bot to Alberto."""
    try:
        data = request.get_json(force=True) or {}
        media_url = str(data.get('media_url', '')).strip()
        message = str(data.get('message', '📊 Informe de ventas — El Café de Don Manuel')).strip()
        if not media_url.startswith(('https://', 'http://')):
            return {'error': 'media_url required'}, 400
        enviar_whatsapp('whatsapp:+34690875940', message, media_url=media_url)
        return {'status': 'sent', 'to': 'whatsapp:+34690875940'}, 200
    except Exception as e:
        return {'error': str(e)}, 500

@app.route('/health', methods=['GET'])
def health():
    return {
        'status': 'ok',
        'service': 'partes-instapalma',
        'zapia_notify_url': 'SET' if os.environ.get('ZAPIA_NOTIFY_URL') else 'NOT SET',
        'zapia_notify_token': 'SET' if os.environ.get('ZAPIA_NOTIFY_TOKEN') else 'NOT SET',
        'supervisor_wa': os.environ.get('SUPERVISOR_WA', 'default'),
        'gmail_user': os.environ.get('GMAIL_USER', 'NOT SET'),
        'gmail_password': 'SET' if os.environ.get('GMAIL_APP_PASSWORD') else 'NOT SET'
    }, 200

@app.route('/vehiculos')
def panel_vehiculos():
    try:
        conn = get_db(); cur = conn.cursor()
        cur.execute("SELECT id, matricula, marca_modelo, mes, km_inicio, km_fin, operario, created_at FROM vehiculos ORDER BY created_at DESC")
        rows = cur.fetchall(); cur.close(); conn.close()
    except Exception as e:
        rows = []
    filas = ""
    for r in rows:
        filas += f"""<tr class="clickable" onclick="window.location='/vehiculos/{r[0]}'">
            <td>{r[0]}</td><td><b>{r[1]}</b></td><td>{r[2]}</td><td>{r[3]}</td>
            <td>{r[4]}</td><td>{r[5]}</td><td>{nombre_operario(r[6] or '')}</td>
            <td>{str(r[7])[:10]}</td>
            <td><a href='/vehiculos/{r[0]}/pdf' onclick='event.stopPropagation()'>📄 PDF</a></td>
        </tr>"""
    html = f"""<!DOCTYPE html><html><head><meta charset='utf-8'>
    <title>Vehículos — Instapalma</title>
    <style>{CSS_BASE}</style></head><body>
    <header><div><h1>🚗 Partes de Vehículos</h1><p>Instapalma</p></div></header>
    <div class='wrap'><table>
    <thead><tr><th>#</th><th>Matrícula</th><th>Modelo</th><th>Mes</th>
    <th>Km inicio</th><th>Km fin</th><th>Operario</th><th>Fecha</th><th>PDF</th></tr></thead>
    <tbody>{''.join([filas]) if rows else "<tr><td colspan=9 class='empty'>Sin registros</td></tr>"}</tbody>
    </table></div>
    <div style='padding:8px 30px 20px'><a href='/partes' class='back'>← Partes</a> &nbsp; <a href='/' class='back'>🏠 Dashboard</a></div>
    </body></html>"""
    from flask import Response
    return Response(html, mimetype='text/html')

@app.route('/vehiculos/<int:v_id>/pdf')
def descargar_pdf_vehiculo(v_id):
    try:
        conn = get_db(); cur = conn.cursor()
        cur.execute("SELECT * FROM vehiculos WHERE id=%s", (v_id,))
        r = cur.fetchone(); cur.close(); conn.close()
    except Exception as e:
        return f"Error: {e}", 500
    if not r:
        return "Vehículo no encontrado", 404
    datos = {
        'matricula': r[1], 'marca_modelo': r[2], 'mes': r[3],
        'km_inicio': r[4], 'km_fin': r[5], 'proximo_aceite': r[6],
        'estado_neumaticos': r[7], 'conductores': r[8], 'mantenimientos': r[9],
        'observaciones': r[10], 'golpes': r[11],
        'fecha': str(r[13])[:10] if r[13] else ''
    }
    pdf_bytes = generar_pdf_vehiculo(datos)
    mat = (r[1] or 'VEHICULO').replace(' ','_').upper()
    mes = (r[3] or '').replace('/','_').replace(' ','_')
    nombre = f"{mes}-{mat}-VEHICULO.pdf"
    try:
        from datetime import datetime as dt
        conn2 = get_db(); cur2 = conn2.cursor()
        cur2.execute("UPDATE vehiculos SET pdf_descargado=TRUE, pdf_descargado_at=%s WHERE id=%s", (dt.utcnow(), v_id))
        conn2.commit(); cur2.close(); conn2.close()
    except Exception:
        pass
    from flask import Response
    return Response(pdf_bytes, mimetype='application/pdf',
        headers={'Content-Disposition': f'attachment; filename="{nombre}"'})



# ── Panel Mantenimientos ──────────────────────────────────────────────────────
@app.route('/mantenimientos')
def panel_mantenimientos():
    try:
        conn = get_db(); cur = conn.cursor()
        cur.execute("""
            SELECT id, matricula, marca_modelo, mes, km_inicio, km_fin,
                   proximo_aceite, estado_neumaticos, mantenimientos,
                   observaciones, operario, created_at
            FROM vehiculos
            WHERE mantenimientos IS NOT NULL AND TRIM(mantenimientos) != ''
            ORDER BY created_at DESC
        """)
        rows = cur.fetchall(); cur.close(); conn.close()
    except Exception as e:
        rows = []

    filas = ""
    for r in rows:
        vid, mat, modelo, mes, km_i, km_f, prox_aceite, neu, manttos, obs, op, cat = r
        filas += f"""<tr class="clickable" onclick="window.location='/vehiculos/{vid}'">
            <td><b>{mat or "&mdash;"}</b></td>
            <td>{modelo or "&mdash;"}</td>
            <td>{mes or "&mdash;"}</td>
            <td>{km_i or "&mdash;"} &rarr; {km_f or "&mdash;"}</td>
            <td>{prox_aceite or "&mdash;"}</td>
            <td>{neu or "&mdash;"}</td>
            <td style="max-width:300px;white-space:pre-wrap">{manttos or "&mdash;"}</td>
            <td>{obs or "&mdash;"}</td>
            <td>{nombre_operario(op or "")}</td>
            <td>{str(cat)[:10] if cat else "&mdash;"}</td>
            <td><a href='/vehiculos/{vid}/pdf' onclick='event.stopPropagation()'>PDF</a></td>
        </tr>"""

    sin_registros = "<tr><td colspan=11 class='empty'>Sin mantenimientos registrados</td></tr>"

    html = (
        "<!DOCTYPE html><html><head><meta charset='utf-8'>"
        "<meta name='viewport' content='width=device-width,initial-scale=1'>"
        "<title>Mantenimientos - Instapalma</title>"
        "<style>"
        "* { box-sizing:border-box; margin:0; padding:0 }"
        "body { font-family:-apple-system,BlinkMacSystemFont,'Segoe UI',sans-serif; background:#f0f2f5; color:#333 }"
        "header { background:#1a3a5c; color:white; padding:20px 30px; display:flex; align-items:center; justify-content:space-between }"
        "header h1 { font-size:22px; font-weight:700 }"
        "header p { font-size:13px; opacity:.75; margin-top:2px }"
        ".wrap { padding:20px 30px 30px; overflow-x:auto }"
        "table { width:100%; border-collapse:collapse; background:white; border-radius:10px; overflow:hidden; box-shadow:0 1px 4px rgba(0,0,0,.08); font-size:13px }"
        "th { background:#1a3a5c; color:white; padding:12px 10px; text-align:left; font-size:11px; text-transform:uppercase; letter-spacing:.5px; white-space:nowrap }"
        "td { padding:10px; border-bottom:1px solid #f0f0f0; vertical-align:top }"
        "tr:last-child td { border-bottom:none }"
        "tr.clickable:hover td { background:#eef3fa; cursor:pointer }"
        ".empty { text-align:center; padding:60px; color:#aaa; font-size:15px }"
        ".back { display:inline-block; margin:20px 30px 10px; color:#1a3a5c; text-decoration:none; font-weight:600; font-size:14px }"
        ".back:hover { text-decoration:underline }"
        "</style></head><body>"
        "<header><div><h1>Mantenimientos Realizados</h1><p>Instapalma - Historial por vehiculo</p></div></header>"
        "<div class='wrap'><table>"
        "<thead><tr>"
        "<th>Matricula</th><th>Modelo</th><th>Mes</th><th>Km</th>"
        "<th>Prox. aceite</th><th>Neumaticos</th><th>Mantenimientos</th>"
        "<th>Observaciones</th><th>Operario</th><th>Fecha</th><th>PDF</th>"
        "</tr></thead>"
        "<tbody>"
        + (filas if rows else sin_registros) +
        "</tbody></table></div>"
        "<div><a href='/vehiculos' class='back'>&larr; Ver Vehiculos</a> &nbsp; <a href='/' class='back'>Dashboard</a></div>"
        "</body></html>"
    )

    from flask import Response
    return Response(html, mimetype='text/html')


@app.route('/mantenimientos-ge/<int:mid>/borrar', methods=['POST'])
def borrar_mantenimiento_ge(mid):
    from flask import redirect
    try:
        conn = get_db(); cur = conn.cursor()
        cur.execute("DELETE FROM mantenimiento_ge WHERE id=%s", (mid,))
        conn.commit(); cur.close(); conn.close()
    except Exception as e:
        return f"Error: {e}", 500
    return redirect('/mantenimientos-ge')

# ── Panel Vacaciones ──────────────────────────────────────────────────────────
@app.route('/vacaciones')
def panel_vacaciones():
    try:
        conn = get_db(); cur = conn.cursor()
        cur.execute("SELECT id, nombre_operario, operario, fecha_inicio, fecha_fin, dias_solicitados, fecha_solicitud, estado, created_at FROM vacaciones ORDER BY created_at DESC")
        rows = cur.fetchall()
        cur.execute("SELECT operario, nombre, dias_totales, dias_usados FROM saldo_vacaciones ORDER BY nombre")
        saldos = cur.fetchall()
        cur.close(); conn.close()
    except Exception as e:
        return f"Error: {e}", 500

    filas_vac = ''
    for r in rows:
        vid, nombre, op, fi, ff, dias, fsol, estado, cat = r
        badge = {'aprobada':'badge-ok','rechazada':'badge-no','pendiente':'badge-pend'}.get(estado,'badge-pend')
        filas_vac += f"<tr><td>{vid}</td><td>{nombre or op}</td><td>{fi}</td><td>{ff}</td><td>{dias or '-'}</td><td>{fsol}</td><td><span class='{badge}'>{estado.upper()}</span></td><td><form method='POST' action='/vacaciones/{vid}/borrar' onsubmit=\"return confirm('¿Borrar?')\" style='margin:0'><button type='submit' style='background:#c62828;color:white;border:none;border-radius:6px;padding:3px 10px;cursor:pointer;font-size:11px'>🗑️</button></form></td></tr>"
    if not filas_vac:
        filas_vac = "<tr><td colspan=7 class='empty'>Sin solicitudes</td></tr>"

    filas_saldo = ''
    for s in saldos:
        op, nombre, tot, usados = s
        restantes = tot - usados
        color = 'color:#c62828' if restantes < 5 else 'color:#2e7d32'
        filas_saldo += f"<tr><td>{nombre}</td><td>{tot}</td><td>{usados}</td><td style='{color};font-weight:700'>{restantes}</td><td><a href='/vacaciones/saldo/{op}/editar' style='color:#1a3a5c;font-size:12px'>✏️ Editar</a></td></tr>"
    if not filas_saldo:
        filas_saldo = "<tr><td colspan=5 class='empty'>Sin saldos configurados</td></tr>"

    return f"""<!DOCTYPE html><html><head><meta charset='utf-8'><title>Vacaciones — Instapalma</title>
    <style>{CSS_BASE}
    .badge-ok{{background:#2e7d32;color:white;padding:3px 10px;border-radius:10px;font-size:11px}}
    .badge-no{{background:#c62828;color:white;padding:3px 10px;border-radius:10px;font-size:11px}}
    .badge-pend{{background:#e65100;color:white;padding:3px 10px;border-radius:10px;font-size:11px}}
    </style></head><body>
    <header><div><h1>🌴 Vacaciones</h1><p>Instapalma</p></div>
    <a href='/vacaciones/saldo/nuevo' style='background:white;color:#1a3a5c;padding:8px 16px;border-radius:8px;font-weight:700;text-decoration:none;font-size:13px'>+ Añadir saldo</a>
    </header>
    <div class='wrap' style='padding-top:20px'>
    <h3 style='color:#1a3a5c;margin-bottom:12px'>Saldo de Vacaciones por Operario</h3>
    <table><thead><tr><th>Operario</th><th>Total días</th><th>Usados</th><th>Restantes</th><th></th></tr></thead>
    <tbody>{filas_saldo}</tbody></table>
    <h3 style='color:#1a3a5c;margin:24px 0 12px'>Solicitudes</h3>
    <table><thead><tr><th>#</th><th>Operario</th><th>Inicio</th><th>Fin</th><th>Días</th><th>Solicitado</th><th>Estado</th><th></th></tr></thead>
    <tbody>{filas_vac}</tbody></table>
    </div>
    <div style='padding:8px 30px 20px'><a href='/partes' class='back'>← Partes</a> &nbsp; <a href='/' class='back'>🏠 Dashboard</a></div>
    </body></html>"""


@app.route('/vacaciones/<int:vid>/borrar', methods=['POST'])
def borrar_vacacion(vid):
    from flask import redirect
    try:
        conn = get_db(); cur = conn.cursor()
        cur.execute("DELETE FROM vacaciones WHERE id=%s", (vid,))
        conn.commit(); cur.close(); conn.close()
    except Exception as e:
        return f"Error: {e}", 500
    return redirect('/vacaciones')

@app.route('/vacaciones/saldo/nuevo', methods=['GET','POST'])
@app.route('/vacaciones/saldo/<path:op>/editar', methods=['GET','POST'])
def editar_saldo(op=None):
    from flask import request as req
    if req.method == 'POST':
        nombre = req.form.get('nombre','')
        operario = req.form.get('operario','')
        dias_totales = int(req.form.get('dias_totales', 23))
        dias_usados = int(req.form.get('dias_usados', 0))
        try:
            conn = get_db(); cur = conn.cursor()
            cur.execute("""
                INSERT INTO saldo_vacaciones (operario, nombre, dias_totales, dias_usados, anio, updated_at)
                VALUES (%s, %s, %s, %s, 2026, NOW())
                ON CONFLICT (operario) DO UPDATE SET nombre=%s, dias_totales=%s, dias_usados=%s, updated_at=NOW()
            """, (operario, nombre, dias_totales, dias_usados, nombre, dias_totales, dias_usados))
            conn.commit(); cur.close(); conn.close()
        except Exception as e:
            return f"Error: {e}", 500
        from flask import redirect
        return redirect('/vacaciones')

    # GET — cargar datos si es edición
    datos = {'operario': op or '', 'nombre': '', 'dias_totales': 23, 'dias_usados': 0}
    if op:
        try:
            conn = get_db(); cur = conn.cursor()
            cur.execute("SELECT operario, nombre, dias_totales, dias_usados FROM saldo_vacaciones WHERE operario=%s", (op,))
            r = cur.fetchone()
            cur.close(); conn.close()
            if r:
                datos = {'operario': r[0], 'nombre': r[1], 'dias_totales': r[2], 'dias_usados': r[3]}
        except: pass
    titulo = 'Editar saldo' if op else 'Nuevo saldo'
    return f"""<!DOCTYPE html><html><head><meta charset='utf-8'><title>{titulo} — Instapalma</title>
    <style>{CSS_BASE} label{{display:block;margin-bottom:4px;font-size:13px;font-weight:600;color:#555}}
    input{{width:100%;padding:10px;border:1px solid #ddd;border-radius:8px;font-size:14px;margin-bottom:16px;box-sizing:border-box}}
    .btn{{background:#1a3a5c;color:white;padding:12px 28px;border:none;border-radius:8px;font-size:15px;font-weight:700;cursor:pointer}}</style></head><body>
    <header><div><h1>🌴 {titulo}</h1><p>Instapalma</p></div></header>
    <div style='max-width:500px;margin:30px auto;background:white;padding:28px;border-radius:12px;box-shadow:0 2px 8px rgba(0,0,0,.1)'>
    <form method='POST'>
    <label>Número operario (ej: 34636606175)</label><input name='operario' value='{datos["operario"]}' required>
    <label>Nombre</label><input name='nombre' value='{datos["nombre"]}' required>
    <label>Días totales 2026</label><input name='dias_totales' type='number' value='{datos["dias_totales"]}' required>
    <label>Días ya usados</label><input name='dias_usados' type='number' value='{datos["dias_usados"]}' required>
    <button class='btn' type='submit'>Guardar</button>
    </form>
    </div>
    <div style='padding:8px 30px 20px'><a href='/vacaciones' class='back'>← Vacaciones</a> &nbsp; <a href='/' class='back'>🏠 Dashboard</a></div>
    </body></html>"""


# ── Resumen Fin de Mes ────────────────────────────────────────────────────────

def guardar_resumen_mes(datos, numero_operario):
    conn = None
    try:
        conn = get_db()
        cur = conn.cursor()
        nombre = datos.get('nombre_operario', nombre_operario(numero_operario))
        # Compatible con instalaciones existentes: guardar el detalle diario en JSONB.
        cur.execute("ALTER TABLE resumen_mes ADD COLUMN IF NOT EXISTS horas_diarias JSONB")
        cur.execute("""
            INSERT INTO resumen_mes (operario, nombre_operario, mes, horas_extra, dias_vacaciones, total_gastos, foto_url, horas_diarias, created_at)
            VALUES (%s, %s, %s, %s, %s, %s, %s, %s::jsonb, NOW())
            RETURNING id
        """, (
            numero_operario,
            nombre,
            datos.get('mes', ''),
            datos.get('horas_extra', '0'),
            datos.get('dias_vacaciones', '0'),
            datos.get('total_gastos', '0'),
            datos.get('foto_url', ''),
            json.dumps(datos.get('horas_diarias', []), ensure_ascii=False),
        ))
        rid = cur.fetchone()[0]
        conn.commit()
        return rid
    except Exception as e:
        print(f"Error guardar_resumen_mes: {e}")
        if conn: conn.rollback()
        return None
    finally:
        try:
            if conn: conn.close()
        except: pass


def generar_pdf_resumen_mes(datos):
    """Genera PDF del resumen de fin de mes y devuelve bytes."""
    buffer = io.BytesIO()
    doc = SimpleDocTemplate(buffer, pagesize=A4,
        rightMargin=2*cm, leftMargin=2*cm, topMargin=2*cm, bottomMargin=2*cm)
    elements = []
    AZUL = colors.HexColor('#1a3a5c')
    GRIS = colors.HexColor('#f5f5f5')

    titulo_style = ParagraphStyle('titulo', fontSize=20, textColor=AZUL,
        alignment=TA_CENTER, spaceAfter=4, fontName='Helvetica-Bold')
    pie_style = ParagraphStyle('pie', fontSize=7, textColor=colors.grey, alignment=TA_CENTER)

    import os as _os
    LOGO_PATH = _os.path.join(_os.path.dirname(__file__), 'logo.jpg')
    if _os.path.exists(LOGO_PATH):
        _logo_ratio = 1024 / 219
        _logo_w = 4 * cm
        _logo_h = _logo_w / _logo_ratio
        logo_img = RLImage(LOGO_PATH, width=_logo_w, height=_logo_h)
    else:
        logo_img = Paragraph("INSTAPALMA", titulo_style)

    cab_title_style = ParagraphStyle('cab_title', fontName='Helvetica-Bold', fontSize=16,
        textColor=AZUL, alignment=1, leading=20)
    cab = Table([[logo_img, Paragraph('RESUMEN FIN DE MES', cab_title_style)]], colWidths=[5*cm, 12*cm])
    cab.setStyle(TableStyle([
        ('VALIGN', (0,0), (-1,-1), 'MIDDLE'),
        ('LEFTPADDING', (0,0), (-1,-1), 0),
        ('RIGHTPADDING', (0,0), (-1,-1), 0),
    ]))
    elements.append(cab)
    elements.append(HRFlowable(width="100%", thickness=2, color=AZUL, spaceAfter=10))
    elements.append(Spacer(1, 0.3*cm))

    filas = [
        ['Mes',                   datos.get('mes','')],
        ['Operario',              datos.get('nombre_operario','')],
        ['Horas extra',           datos.get('horas_extra','0')],
        ['Días vacaciones',       datos.get('dias_vacaciones','0')],
        ['Total gastos',          f"{datos.get('total_gastos','0')} €"],
    ]
    t = Table(filas, colWidths=[5*cm, 12*cm])
    t.setStyle(TableStyle([
        ('BACKGROUND', (0,0), (0,-1), AZUL),
        ('TEXTCOLOR', (0,0), (0,-1), colors.white),
        ('FONTNAME', (0,0), (0,-1), 'Helvetica-Bold'),
        ('FONTSIZE', (0,0), (-1,-1), 11),
        ('GRID', (0,0), (-1,-1), 0.5, colors.lightgrey),
        ('PADDING', (0,0), (-1,-1), 8),
        ('ROWBACKGROUNDS', (1,0), (1,-1), [colors.white, GRIS]),
    ]))
    elements.append(t)

    # Detalle diario de horas totales
    _horas_diarias = datos.get('horas_diarias', []) or []
    if _horas_diarias:
        elements.append(Spacer(1, 0.5*cm))
        elements.append(Paragraph('DETALLE DIARIO DE HORAS TOTALES', ParagraphStyle(
            'sec_horas', fontSize=10, textColor=colors.white, backColor=AZUL,
            fontName='Helvetica-Bold', spaceAfter=4, spaceBefore=6, borderPad=4)))
        _filas_h = [['Fecha', 'Obra', 'Horas']]
        _total_h_pdf = 0
        for _h in _horas_diarias:
            _es_vac = str(_h.get('tipo', '')).lower() == 'vacaciones' or normalizar(str(_h.get('obra', ''))) == 'vacaciones'
            _valor_h = float(_h.get('horas', 0))
            _total_h_pdf += _valor_h
            _filas_h.append([str(_h.get('fecha', '')), 'VACACIONES' if _es_vac else str(_h.get('obra', '')), '—' if _es_vac else f'{_valor_h:g}'])
        _filas_h.append(['', 'TOTAL HORAS', f'{_total_h_pdf:g}'])
        _th = Table(_filas_h, colWidths=[3.2*cm, 10.5*cm, 3.3*cm], repeatRows=1)
        _th.setStyle(TableStyle([
            ('BACKGROUND', (0,0), (-1,0), AZUL),
            ('TEXTCOLOR', (0,0), (-1,0), colors.white),
            ('FONTNAME', (0,0), (-1,0), 'Helvetica-Bold'),
            ('FONTNAME', (0,-1), (-1,-1), 'Helvetica-Bold'),
            ('BACKGROUND', (0,-1), (-1,-1), GRIS),
            ('GRID', (0,0), (-1,-1), 0.5, colors.lightgrey),
            ('FONTSIZE', (0,0), (-1,-1), 9),
            ('PADDING', (0,0), (-1,-1), 6),
        ]))
        elements.append(_th)
    elements.append(Spacer(1, 0.5*cm))

    # Foto si existe
    foto_url = datos.get('foto_url', '')
    foto_ref = datos.get('foto_ref', '')
    if foto_url or foto_ref:
        try:
            import tempfile, os as _os
            suffix = '.jpg'
            if foto_url and '.png' in foto_url.lower(): suffix = '.png'
            tmp = tempfile.NamedTemporaryFile(delete=False, suffix=suffix)

            foto_bytes = None
            # Intentar primero desde BD (bytes pre-descargados)
            if foto_ref:
                try:
                    _conn_pdf = get_db(); _cur_pdf = _conn_pdf.cursor()
                    _cur_pdf.execute("SELECT pdf_bytes FROM stock_albaranes WHERE numero = %s", (foto_ref,))
                    row_foto = _cur_pdf.fetchone()
                    _cur_pdf.close(); _conn_pdf.close()
                    if row_foto and row_foto[0]:
                        foto_bytes = bytes(row_foto[0])
                except Exception as _e_bd:
                    print(f"Aviso: no se pudo leer foto desde BD: {_e_bd}")

            # Fallback: descargar de Twilio
            if not foto_bytes and foto_url:
                try:
                    import requests as _req
                    _r = _req.get(foto_url, auth=(TWILIO_SID, TWILIO_TOKEN), timeout=15)
                    foto_bytes = _r.content
                except Exception as _e_tw:
                    print(f"Aviso: no se pudo descargar foto de Twilio: {_e_tw}")

            if foto_bytes:
                with open(tmp.name, 'wb') as _tf:
                    _tf.write(foto_bytes)
                sec_style = ParagraphStyle('sec', fontSize=10, textColor=colors.white,
                    backColor=AZUL, fontName='Helvetica-Bold', spaceAfter=4, spaceBefore=6, borderPad=4)
                elements.append(Paragraph('JUSTIFICANTE / FOTO', sec_style))
                elements.append(Spacer(1, 0.2*cm))
                img_w = 14*cm
                from PIL import Image as PILImg
                with PILImg.open(tmp.name) as im:
                    w, h = im.size
                    img_h = img_w * h / w
                    if img_h > 18*cm:
                        img_h = 18*cm
                        img_w = img_h * w / h
                foto_img = RLImage(tmp.name, width=img_w, height=img_h)
                elements.append(foto_img)
            _os.unlink(tmp.name)
        except Exception as e:
            print(f"Error foto PDF: {e}")

    elements.append(Spacer(1, 1*cm))
    elements.append(Paragraph("Instapalma · Resumen generado automáticamente", pie_style))

    doc.build(elements)
    return buffer.getvalue()


def subir_pdf_resumen_mes(pdf_bytes, rid):
    """Guarda el PDF en la BD y devuelve la URL pública del bot (sin Cloudinary)."""
    try:
        BOT_URL = os.environ.get('RAILWAY_PUBLIC_DOMAIN', 'bot-production-66b8.up.railway.app')
        ref = f"RESUMEN-MES-{rid}"
        conn = get_db(); cur = conn.cursor()
        cur.execute("""
            INSERT INTO stock_albaranes (numero, pdf_bytes)
            VALUES (%s, %s)
            ON CONFLICT (numero) DO UPDATE SET pdf_bytes = %s
        """, (ref, psycopg2.Binary(pdf_bytes), psycopg2.Binary(pdf_bytes)))
        conn.commit(); cur.close(); conn.close()
        return f"https://{BOT_URL}/albaran/{ref}.pdf"
    except Exception as e:
        print(f"Error guardar PDF resumen mes: {e}")
        return ''


def finalizar_resumen_mes(numero, datos):
    """Guarda, genera PDF, envía por WhatsApp (URL) y por email con adjunto."""
    import threading
    def _enviar():
        rid = guardar_resumen_mes(datos, numero)
        nombre_op = datos.get('nombre_operario', nombre_operario(numero))
        mes = datos.get('mes','')
        horas = datos.get('horas_extra','0')
        dias_vac = datos.get('dias_vacaciones','0')
        gastos = datos.get('total_gastos','0')

        texto_wa = (
            f"📊 *RESUMEN FIN DE MES #{rid}*\n"
            f"━━━━━━━━━━━━━━━━━━━━\n"
            f"📅 Mes: {mes}\n"
            f"👷 {nombre_op}\n"
            f"⏱ Horas extra: {horas}\n"
            f"🌴 Días vacaciones: {dias_vac}\n"
            f"💶 Total gastos: {gastos} €\n"
            f"━━━━━━━━━━━━━━━━━━━━"
        )

        # Generar PDF
        pdf_bytes_data = generar_pdf_resumen_mes(datos)
        pdf_url = subir_pdf_resumen_mes(pdf_bytes_data, rid)

        # Enviar por WhatsApp al supervisor con PDF adjunto
        notify_supervisors(texto_wa, media_url=pdf_url if pdf_url else None)
        # Enviar al operario
        op_wa = numero if numero.startswith('whatsapp:') else f'whatsapp:+{numero.lstrip("+")}'
        enviar_whatsapp(op_wa, f"✅ Resumen de {mes} enviado correctamente.", media_url=pdf_url if pdf_url else None)

        # Enviar por email con PDF adjunto
        try:
            nombre_pdf = f"Resumen_Mes_{nombre_op.replace(' ','_')}_{mes.replace(' ','_')}.pdf"
            msg_email = MIMEMultipart()
            msg_email['From']    = GMAIL_USER
            msg_email['To']      = ', '.join([SUPERVISOR_EMAIL_1, SUPERVISOR_EMAIL_2])
            msg_email['Subject'] = f"[RESUMEN MES] {nombre_op} — {mes}"
            body_txt = (
                f"Resumen de fin de mes recibido.\n\n"
                f"Operario: {nombre_op}\n"
                f"Mes: {mes}\n"
                f"Horas extra: {horas}\n"
                f"Días vacaciones: {dias_vac}\n"
                f"Total gastos: {gastos} €\n"
            )
            msg_email.attach(MIMEText(body_txt, 'plain'))
            part = MIMEApplication(pdf_bytes_data, Name=nombre_pdf)
            part.add_header('Content-Disposition', f'attachment; filename="{nombre_pdf}"')
            msg_email.attach(part)
            with smtplib.SMTP_SSL('smtp.gmail.com', 465) as srv:
                srv.login(GMAIL_USER, GMAIL_APP_PASSWORD)
                srv.sendmail(GMAIL_USER, [SUPERVISOR_EMAIL_1, SUPERVISOR_EMAIL_2], msg_email.as_string())
            print(f"Email resumen mes OK — {nombre_op} {mes}")
        except Exception as e:
            print(f"Error email resumen mes: {e}")

    t = threading.Thread(target=_enviar, daemon=True)
    t.start()


# ── Panel web Resumen Fin de Mes ──────────────────────────────────────────────
@app.route('/resumenes')
def panel_resumenes():
    try:
        conn = get_db(); cur = conn.cursor()
        cur.execute("""
            SELECT id, nombre_operario, operario, mes, horas_extra, dias_vacaciones, total_gastos, foto_url, created_at
            FROM resumen_mes ORDER BY created_at DESC
        """)
        rows = cur.fetchall()
        cur.close(); conn.close()
    except Exception as e:
        return f"Error: {e}", 500

    filas = ''
    for r in rows:
        rid, nombre, op, mes, horas, dias_vac, gastos, foto_url, cat = r
        foto_link = f"<a href='{foto_url}' target='_blank'>📎 Ver</a>" if foto_url else '-'
        fecha = str(cat)[:10] if cat else ''
        filas += (
            f"<tr>"
            f"<td>{rid}</td>"
            f"<td>{nombre or op}</td>"
            f"<td>{mes}</td>"
            f"<td>{horas}</td>"
            f"<td>{dias_vac}</td>"
            f"<td>{gastos} €</td>"
            f"<td>{foto_link}</td>"
            f"<td>{fecha}</td>"
            f"<td><a href='/resumenes/{rid}/pdf' style='color:#1a3a5c;font-size:12px'>⬇ PDF</a></td>"
            f"</tr>"
        )
    if not filas:
        filas = "<tr><td colspan=9 class='empty'>Sin resúmenes aún</td></tr>"

    return f"""<!DOCTYPE html><html><head><meta charset='utf-8'>
    <title>Resumen Fin de Mes — Instapalma</title>
    <style>{CSS_BASE}</style></head><body>
    <header><div><h1>📊 Resumen Fin de Mes</h1><p>Instapalma</p></div></header>
    <div class='wrap' style='padding-top:20px'>
    <table><thead><tr>
    <th>#</th><th>Operario</th><th>Mes</th><th>H. Extra</th><th>Días Vac.</th><th>Gastos</th><th>Foto</th><th>Fecha</th><th>PDF</th>
    </tr></thead><tbody>{filas}</tbody></table>
    </div>
    <div style='padding:8px 30px 20px'><a href='/partes' class='back'>← Partes</a> &nbsp; <a href='/' class='back'>🏠 Dashboard</a></div>
    </body></html>"""


@app.route('/resumenes/<int:rid>/pdf')
def pdf_resumen(rid):
    try:
        conn = get_db(); cur = conn.cursor()
        cur.execute("SELECT nombre_operario, operario, mes, horas_extra, dias_vacaciones, total_gastos, foto_url, horas_diarias FROM resumen_mes WHERE id=%s", (rid,))
        r = cur.fetchone(); cur.close(); conn.close()
    except Exception as e:
        return f"Error: {e}", 500
    if not r:
        return "No encontrado", 404
    _horas_diarias_pdf = r[7] or []
    if isinstance(_horas_diarias_pdf, str):
        try:
            _horas_diarias_pdf = json.loads(_horas_diarias_pdf)
        except Exception:
            _horas_diarias_pdf = []
    datos = {
        'nombre_operario': r[0] or r[1],
        'mes': r[2], 'horas_extra': r[3],
        'dias_vacaciones': r[4], 'total_gastos': r[5],
        'foto_url': r[6] or '', 'horas_diarias': _horas_diarias_pdf
    }
    pdf_bytes = generar_pdf_resumen_mes(datos)
    nombre_fichero = f"RESUMEN-{(r[2] or 'MES').replace(' ','_').upper()}-{(r[0] or '').replace(' ','_').upper()}.pdf"
    from flask import Response
    return Response(pdf_bytes, mimetype='application/pdf',
        headers={'Content-Disposition': f'attachment; filename="{nombre_fichero}"'})


    return Response(pdf_bytes, mimetype='application/pdf',
        headers={'Content-Disposition': f'attachment; filename="{nombre_fichero}"'})


# ══════════════════════════════════════════════════════════════════════════════
# GESTIÓN DE STOCK DE ALMACÉN
# ══════════════════════════════════════════════════════════════════════════════

MENSAJES_STOCK_SALIDA    = ['salida']
MENSAJES_STOCK_DEVOL     = ['devolucion', 'devolución']
MENSAJES_STOCK_CONSULTA  = ['consulta']

# ── DB ────────────────────────────────────────────────────────────────────────

def init_stock_db():
    conn = None
    try:
        conn = get_db()
        cur = conn.cursor()
        cur.execute("""
            CREATE TABLE IF NOT EXISTS stock_materiales (
                id SERIAL PRIMARY KEY,
                nombre VARCHAR(200) UNIQUE,
                unidad VARCHAR(30) DEFAULT 'ud',
                stock_actual NUMERIC(12,3) DEFAULT 0,
                stock_minimo NUMERIC(12,3) DEFAULT 0,
                precio_unitario NUMERIC(12,4) DEFAULT 0,
                created_at TIMESTAMP DEFAULT NOW(),
                updated_at TIMESTAMP DEFAULT NOW()
            )
        """)
        # Migración: añadir columna precio_unitario si no existe
        cur.execute("""
            DO $$ BEGIN
                IF NOT EXISTS (
                    SELECT 1 FROM information_schema.columns
                    WHERE table_name='stock_materiales' AND column_name='precio_unitario'
                ) THEN
                    ALTER TABLE stock_materiales ADD COLUMN precio_unitario NUMERIC(12,4) DEFAULT 0;
                END IF;
            END $$;
        """)
        # Migración: añadir columna familia si no existe
        cur.execute("""
            DO $$ BEGIN
                IF NOT EXISTS (
                    SELECT 1 FROM information_schema.columns
                    WHERE table_name='stock_materiales' AND column_name='familia'
                ) THEN
                    ALTER TABLE stock_materiales ADD COLUMN familia VARCHAR(100) DEFAULT 'General';
                END IF;
            END $$;
        """)
        cur.execute("""
            CREATE TABLE IF NOT EXISTS stock_movimientos (
                id SERIAL PRIMARY KEY,
                tipo VARCHAR(20),
                material_id INTEGER REFERENCES stock_materiales(id),
                material_nombre VARCHAR(200),
                cantidad NUMERIC(12,3),
                unidad VARCHAR(30),
                operario VARCHAR(100),
                nombre_operario VARCHAR(100),
                obra VARCHAR(200),
                albaran_id INTEGER,
                notas TEXT,
                created_at TIMESTAMP DEFAULT NOW()
            )
        """)
        cur.execute("""
            CREATE TABLE IF NOT EXISTS stock_albaranes (
                id SERIAL PRIMARY KEY,
                numero VARCHAR(100) UNIQUE,
                operario VARCHAR(100),
                nombre_operario VARCHAR(100),
                obra VARCHAR(200),
                lineas JSONB,
                pdf_url TEXT,
                pdf_bytes BYTEA,
                created_at TIMESTAMP DEFAULT NOW()
            )
        """)
        # Migración: añadir columna pdf_bytes si no existe
        cur.execute("""
            ALTER TABLE stock_albaranes ADD COLUMN IF NOT EXISTS pdf_bytes BYTEA
        """)
        # Migración: ampliar numero de VARCHAR(30) a VARCHAR(100)
        cur.execute("""
            ALTER TABLE stock_albaranes ALTER COLUMN numero TYPE VARCHAR(100)
        """)
        conn.commit(); cur.close(); conn.close()
        print("Stock DB OK")
    except Exception as e:
        print(f"Error init_stock_db: {e}")
        if conn:
            try: conn.rollback()
            except: pass
    finally:
        try:
            if conn: conn.close()
        except: pass

init_stock_db()

# ═══════════════════════════════════════════════════════════════════════════════
# MÓDULO HERRAMIENTA — Control de herramienta, EPIs y asignaciones de obra
# ═══════════════════════════════════════════════════════════════════════════════

def init_herramienta_db():
    conn = None
    try:
        conn = get_db(); cur = conn.cursor()
        # Tabla maestra de herramienta
        cur.execute("""
            CREATE TABLE IF NOT EXISTS herramienta (
                id SERIAL PRIMARY KEY,
                nombre VARCHAR(200) UNIQUE NOT NULL,
                tipo VARCHAR(30) DEFAULT 'general',  -- general | personal | epi
                stock_almacen INTEGER DEFAULT 0,
                propietario VARCHAR(100) DEFAULT NULL,  -- para tipo=personal
                observaciones TEXT DEFAULT '',
                created_at TIMESTAMP DEFAULT NOW(),
                updated_at TIMESTAMP DEFAULT NOW()
            )
        """)
        # Herramienta en obra (asignaciones activas)
        cur.execute("""
            CREATE TABLE IF NOT EXISTS herramienta_obra (
                id SERIAL PRIMARY KEY,
                herramienta_id INTEGER REFERENCES herramienta(id),
                herramienta_nombre VARCHAR(200),
                operario VARCHAR(100),
                nombre_operario VARCHAR(100),
                obra VARCHAR(200),
                fecha_alta TIMESTAMP DEFAULT NOW(),
                fecha_baja TIMESTAMP DEFAULT NULL,
                activo BOOLEAN DEFAULT TRUE
            )
        """)
        # EPIs por persona
        cur.execute("""
            CREATE TABLE IF NOT EXISTS herramienta_epis (
                id SERIAL PRIMARY KEY,
                operario VARCHAR(100),
                nombre_operario VARCHAR(100),
                epi VARCHAR(200),
                talla VARCHAR(30) DEFAULT '',
                fecha_entrega DATE DEFAULT NOW(),
                observaciones TEXT DEFAULT ''
            )
        """)
        # Herramienta y EPIs asignados a operario (tabla unificada personal)
        cur.execute("""
            CREATE TABLE IF NOT EXISTS herramienta_personal (
                id SERIAL PRIMARY KEY,
                propietario VARCHAR(150) NOT NULL,
                articulo VARCHAR(300) NOT NULL,
                tipo VARCHAR(20) DEFAULT 'herramienta',  -- herramienta | epi
                fecha_alta TIMESTAMP DEFAULT NOW()
            )
        """)
        cur.execute("""
            CREATE TABLE IF NOT EXISTS herramienta_revisiones (
                id SERIAL PRIMARY KEY,
                fecha DATE NOT NULL,
                trabajador VARCHAR(150) NOT NULL,
                resultado VARCHAR(20) DEFAULT 'ok',
                observaciones TEXT DEFAULT '',
                created_at TIMESTAMP DEFAULT NOW()
            )
        """)
        conn.commit(); cur.close(); conn.close()
        print("Herramienta DB OK")
    except Exception as e:
        print(f"Error init_herramienta_db: {e}")
        if conn:
            try: conn.rollback()
            except: pass

init_herramienta_db()

def buscar_herramienta(nombre_buscado):
    """Busca herramienta por nombre (coincidencia parcial). Devuelve (id, nombre, tipo, stock_almacen) o None."""
    import unicodedata as _ud
    def _norm(t):
        return ''.join(c for c in _ud.normalize('NFD', t.lower()) if _ud.category(c) != 'Mn')
    nb = _norm(nombre_buscado)
    try:
        conn = get_db(); cur = conn.cursor()
        cur.execute("SELECT id, nombre, tipo, stock_almacen, propietario FROM herramienta ORDER BY nombre")
        rows = cur.fetchall(); cur.close(); conn.close()
        # Primero exact match
        for r in rows:
            if _norm(r[1]) == nb:
                return r
        # Luego substring
        for r in rows:
            if nb in _norm(r[1]) or _norm(r[1]) in nb:
                return r
        return None
    except Exception as e:
        print(f"Error buscar_herramienta: {e}")
        return None

def herramienta_alta_obra(nombre_herr, obra, operario, nombre_op):
    """Mueve 1 unidad de almacén → obra. Devuelve (ok, mensaje)."""
    herr = buscar_herramienta(nombre_herr)
    if not herr:
        return False, f"❌ No encuentro *{nombre_herr}* en el inventario.\n_Escribe *herramienta almacen* para ver el listado._"
    hid, hnombre, htipo, hstock, _ = herr
    if htipo == 'personal':
        return False, f"⚠️ *{hnombre}* es herramienta personal, no se puede asignar a obra desde aquí."
    if hstock < 1:
        return False, f"⚠️ No hay stock de *{hnombre}* en almacén (disponible: {hstock})."
    try:
        conn = get_db(); cur = conn.cursor()
        # Descontar almacén
        cur.execute("UPDATE herramienta SET stock_almacen = stock_almacen - 1, updated_at=NOW() WHERE id=%s", (hid,))
        # Registrar en obra
        cur.execute("""
            INSERT INTO herramienta_obra (herramienta_id, herramienta_nombre, operario, nombre_operario, obra, activo)
            VALUES (%s,%s,%s,%s,%s,TRUE)
        """, (hid, hnombre, operario, nombre_op, obra))
        conn.commit(); cur.close(); conn.close()
        return True, f"✅ *{hnombre}* asignada a obra *{obra}*\nStock almacén: {hstock-1} ud."
    except Exception as e:
        return False, f"❌ Error: {e}"

def herramienta_baja_obra(nombre_herr, obra, operario, nombre_op):
    """Devuelve herramienta de obra → almacén. Devuelve (ok, mensaje)."""
    herr = buscar_herramienta(nombre_herr)
    if not herr:
        return False, f"❌ No encuentro *{nombre_herr}* en el inventario."
    hid, hnombre, htipo, hstock, _ = herr
    try:
        conn = get_db(); cur = conn.cursor()
        # Buscar asignación activa (por herramienta y obra, o solo herramienta si obra no especificada)
        if obra:
            import unicodedata as _ud
            def _norm(t): return ''.join(c for c in _ud.normalize('NFD', t.lower()) if _ud.category(c) != 'Mn')
            cur.execute("""
                SELECT id FROM herramienta_obra
                WHERE herramienta_id=%s AND activo=TRUE AND LOWER(obra) LIKE %s
                ORDER BY fecha_alta DESC LIMIT 1
            """, (hid, f'%{_norm(obra)}%'))
        else:
            cur.execute("""
                SELECT id FROM herramienta_obra
                WHERE herramienta_id=%s AND activo=TRUE
                ORDER BY fecha_alta DESC LIMIT 1
            """, (hid,))
        row = cur.fetchone()
        if not row:
            cur.close(); conn.close()
            return False, f"⚠️ No hay ninguna *{hnombre}* activa en obra *{obra or 'ninguna'}*."
        # Cerrar asignación
        cur.execute("UPDATE herramienta_obra SET activo=FALSE, fecha_baja=NOW() WHERE id=%s", (row[0],))
        # Sumar al almacén
        cur.execute("UPDATE herramienta SET stock_almacen = stock_almacen + 1, updated_at=NOW() WHERE id=%s", (hid,))
        conn.commit(); cur.close(); conn.close()
        return True, f"✅ *{hnombre}* devuelta de obra *{obra or ''}* al almacén\nStock almacén: {hstock+1} ud."
    except Exception as e:
        return False, f"❌ Error: {e}"

def generar_pdf_herramienta(seccion='todo'):
    """Genera PDF de herramienta. seccion: 'almacen'|'obra'|'personal'|'epis'|'todo'"""
    from reportlab.lib.pagesizes import A4
    from reportlab.lib import colors
    from reportlab.lib.units import cm
    from reportlab.platypus import SimpleDocTemplate, Table, TableStyle, Paragraph, Spacer, HRFlowable
    from reportlab.lib.styles import ParagraphStyle
    from reportlab.lib.enums import TA_CENTER, TA_LEFT
    import io as _io
    from datetime import datetime as _dt

    AZUL = colors.HexColor('#1a3a5c')
    GRIS = colors.HexColor('#f5f5f5')
    NARANJA = colors.HexColor('#e67e22')
    VERDE = colors.HexColor('#27ae60')

    buffer = _io.BytesIO()
    doc = SimpleDocTemplate(buffer, pagesize=A4,
        rightMargin=2*cm, leftMargin=2*cm, topMargin=2*cm, bottomMargin=2*cm)
    elements = []

    titulo_style = ParagraphStyle('T', fontSize=16, textColor=AZUL, fontName='Helvetica-Bold', alignment=TA_CENTER, spaceAfter=4)
    sec_style = ParagraphStyle('S', fontSize=10, textColor=colors.white, backColor=AZUL,
        fontName='Helvetica-Bold', spaceAfter=2, spaceBefore=8, borderPad=4)
    pie_style = ParagraphStyle('P', fontSize=7, textColor=colors.grey, alignment=TA_CENTER)
    normal = ParagraphStyle('N', fontSize=9)

    fecha_str = _dt.now().strftime('%d/%m/%Y %H:%M')
    titulos_map = {
        'almacen': 'HERRAMIENTA EN ALMACÉN',
        'obra': 'HERRAMIENTA EN OBRA',
        'personal': 'HERRAMIENTA PERSONAL',
        'epis': 'EPIs POR TRABAJADOR',
        'todo': 'INVENTARIO COMPLETO DE HERRAMIENTA',
    }
    elements.append(Paragraph(f"INSTAPALMA — {titulos_map.get(seccion,'HERRAMIENTA')}", titulo_style))
    elements.append(Paragraph(f"Generado: {fecha_str}", ParagraphStyle('f', fontSize=8, alignment=TA_CENTER, textColor=colors.grey)))
    elements.append(Spacer(1, 0.4*cm))

    try:
        conn = get_db(); cur = conn.cursor()

        # ── ALMACÉN ───────────────────────────────────────────────────────────
        if seccion in ('almacen', 'todo'):
            cur.execute("""
                SELECT nombre, tipo, stock_almacen, observaciones
                FROM herramienta WHERE tipo != 'personal'
                ORDER BY tipo, nombre
            """)
            rows = cur.fetchall()
            elements.append(Paragraph("📦 ALMACÉN", sec_style))
            elements.append(Spacer(1, 0.1*cm))
            if rows:
                filas = [['Herramienta', 'Tipo', 'Stock', 'Obs.']]
                for r in rows:
                    filas.append([r[0], r[1].capitalize(), str(r[2]), r[3] or ''])
                t = Table(filas, colWidths=[8*cm, 3*cm, 2*cm, 4*cm])
                t.setStyle(TableStyle([
                    ('BACKGROUND',(0,0),(-1,0),AZUL), ('TEXTCOLOR',(0,0),(-1,0),colors.white),
                    ('FONTNAME',(0,0),(-1,0),'Helvetica-Bold'), ('FONTSIZE',(0,0),(-1,-1),8),
                    ('GRID',(0,0),(-1,-1),0.5,colors.lightgrey), ('PADDING',(0,0),(-1,-1),5),
                    ('ROWBACKGROUNDS',(0,1),(-1,-1),[colors.white, GRIS]),
                    ('ALIGN',(2,0),(2,-1),'CENTER'),
                ]))
                elements.append(t)
            else:
                elements.append(Paragraph("Sin herramienta en almacén.", normal))
            elements.append(Spacer(1, 0.3*cm))

        # ── EN OBRA ───────────────────────────────────────────────────────────
        if seccion in ('obra', 'todo'):
            cur.execute("""
                SELECT herramienta_nombre, nombre_operario, obra, fecha_alta
                FROM herramienta_obra WHERE activo=TRUE
                ORDER BY obra, herramienta_nombre
            """)
            rows = cur.fetchall()
            elements.append(Paragraph("🏗️ EN OBRA", sec_style))
            elements.append(Spacer(1, 0.1*cm))
            if rows:
                filas = [['Herramienta', 'Operario', 'Obra', 'Desde']]
                for r in rows:
                    fecha = r[3].strftime('%d/%m/%Y') if r[3] else ''
                    filas.append([r[0], r[1] or '', r[2] or '', fecha])
                t = Table(filas, colWidths=[6*cm, 4*cm, 4*cm, 3*cm])
                t.setStyle(TableStyle([
                    ('BACKGROUND',(0,0),(-1,0),NARANJA), ('TEXTCOLOR',(0,0),(-1,0),colors.white),
                    ('FONTNAME',(0,0),(-1,0),'Helvetica-Bold'), ('FONTSIZE',(0,0),(-1,-1),8),
                    ('GRID',(0,0),(-1,-1),0.5,colors.lightgrey), ('PADDING',(0,0),(-1,-1),5),
                    ('ROWBACKGROUNDS',(0,1),(-1,-1),[colors.white, GRIS]),
                ]))
                elements.append(t)
            else:
                elements.append(Paragraph("No hay herramienta actualmente en obra.", normal))
            elements.append(Spacer(1, 0.3*cm))

        # ── PERSONAL ──────────────────────────────────────────────────────────
        if seccion in ('personal', 'todo'):
            cur.execute("""
                SELECT articulo, propietario, tipo
                FROM herramienta_personal
                ORDER BY propietario, articulo
            """)
            rows = cur.fetchall()
            elements.append(Paragraph("👷 HERRAMIENTA PERSONAL", sec_style))
            elements.append(Spacer(1, 0.1*cm))
            if rows:
                filas = [['Herramienta / EPI', 'Operario', 'Tipo']]
                for r in rows:
                    filas.append([r[0], r[1] or '', r[2] or ''])
                t = Table(filas, colWidths=[7*cm, 5*cm, 5*cm])
                t.setStyle(TableStyle([
                    ('BACKGROUND',(0,0),(-1,0),VERDE), ('TEXTCOLOR',(0,0),(-1,0),colors.white),
                    ('FONTNAME',(0,0),(-1,0),'Helvetica-Bold'), ('FONTSIZE',(0,0),(-1,-1),8),
                    ('GRID',(0,0),(-1,-1),0.5,colors.lightgrey), ('PADDING',(0,0),(-1,-1),5),
                    ('ROWBACKGROUNDS',(0,1),(-1,-1),[colors.white, GRIS]),
                ]))
                elements.append(t)
            else:
                elements.append(Paragraph("Sin registros de herramienta personal.", normal))
            elements.append(Spacer(1, 0.3*cm))

        # ── EPIs ──────────────────────────────────────────────────────────────
        if seccion in ('epis', 'todo'):
            cur.execute("""
                SELECT nombre_operario, epi, talla, fecha_entrega, observaciones
                FROM herramienta_epis
                ORDER BY nombre_operario, epi
            """)
            rows = cur.fetchall()
            elements.append(Paragraph("🦺 EPIs", sec_style))
            elements.append(Spacer(1, 0.1*cm))
            if rows:
                filas = [['Trabajador', 'EPI', 'Talla', 'Entrega', 'Obs.']]
                for r in rows:
                    fecha = r[3].strftime('%d/%m/%Y') if r[3] else ''
                    filas.append([r[0] or '', r[1], r[2] or '', fecha, r[4] or ''])
                t = Table(filas, colWidths=[4.5*cm, 4*cm, 2*cm, 3*cm, 3.5*cm])
                t.setStyle(TableStyle([
                    ('BACKGROUND',(0,0),(-1,0),colors.HexColor('#6c3483')), ('TEXTCOLOR',(0,0),(-1,0),colors.white),
                    ('FONTNAME',(0,0),(-1,0),'Helvetica-Bold'), ('FONTSIZE',(0,0),(-1,-1),8),
                    ('GRID',(0,0),(-1,-1),0.5,colors.lightgrey), ('PADDING',(0,0),(-1,-1),5),
                    ('ROWBACKGROUNDS',(0,1),(-1,-1),[colors.white, GRIS]),
                ]))
                elements.append(t)
            else:
                elements.append(Paragraph("Sin registros de EPIs.", normal))

        cur.close(); conn.close()
    except Exception as e:
        elements.append(Paragraph(f"Error generando listado: {e}", normal))

    elements.append(Spacer(1, 0.5*cm))
    elements.append(HRFlowable(width="100%", thickness=0.5, color=colors.lightgrey))
    elements.append(Paragraph(f"Instapalma · Control de Herramienta — {fecha_str}", pie_style))
    doc.build(elements)
    return buffer.getvalue()


def get_material_by_nombre(nombre):
    """Busca material por nombre exacto o aproximado. Devuelve (id, nombre, unidad, stock_actual, stock_minimo)."""
    import unicodedata as _ud
    def _norm(t):
        # Quitar tildes y pasar a minúsculas para comparación tolerante
        return ''.join(c for c in _ud.normalize('NFD', t.lower()) if _ud.category(c) != 'Mn')

    conn = None
    try:
        conn = get_db(); cur = conn.cursor()
        # Exacto (sin tildes)
        cur.execute("SELECT id, nombre, unidad, stock_actual, stock_minimo, precio_unitario FROM stock_materiales WHERE LOWER(nombre)=LOWER(%s)", (nombre,))
        r = cur.fetchone()
        if r:
            return r
        # Aproximado con ILIKE sobre cada palabra del texto buscado (tolerante a tildes)
        palabras = [p for p in _norm(nombre).split() if len(p) > 1]
        # Buscar todos y filtrar en Python para tolerancia de tildes
        cur.execute("SELECT id, nombre, unidad, stock_actual, stock_minimo, precio_unitario FROM stock_materiales ORDER BY nombre")
        todos = cur.fetchall()
        cur.close(); conn.close()
        resultados = []
        for row in todos:
            nombre_norm = _norm(row[1])
            if all(p in nombre_norm for p in palabras):
                resultados.append(row)
        if resultados:
            return resultados[:5]
        # Fallback: cualquier palabra coincide (búsqueda laxa)
        resultados_laxa = []
        for row in todos:
            nombre_norm = _norm(row[1])
            if any(p in nombre_norm for p in palabras if len(p) > 2):
                resultados_laxa.append(row)
        return resultados_laxa[:5]
    except Exception as e:
        print(f"Error get_material: {e}")
        return None
    finally:
        try:
            if conn: conn.close()
        except: pass

def ajustar_stock(material_id, delta):
    """Suma delta al stock (delta negativo = salida)."""
    conn = None
    try:
        conn = get_db(); cur = conn.cursor()
        cur.execute("""
            UPDATE stock_materiales SET stock_actual = stock_actual + %s, updated_at=NOW()
            WHERE id=%s RETURNING stock_actual, stock_minimo, nombre, unidad
        """, (delta, material_id))
        r = cur.fetchone()
        conn.commit(); cur.close(); conn.close()
        return r  # (stock_actual, stock_minimo, nombre, unidad)
    except Exception as e:
        print(f"Error ajustar_stock: {e}")
        if conn: conn.rollback()
        return None
    finally:
        try:
            if conn: conn.close()
        except: pass

def registrar_movimiento(tipo, material_id, material_nombre, cantidad, unidad, operario, nombre_op, obra='', albaran_id=None, notas=''):
    conn = None
    try:
        conn = get_db(); cur = conn.cursor()
        cur.execute("""
            INSERT INTO stock_movimientos (tipo, material_id, material_nombre, cantidad, unidad, operario, nombre_operario, obra, albaran_id, notas)
            VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s,%s)
        """, (tipo, material_id, material_nombre, cantidad, unidad, operario, nombre_op, obra, albaran_id, notas))
        conn.commit(); cur.close(); conn.close()
    except Exception as e:
        print(f"Error registrar_movimiento: {e}")
        if conn: conn.rollback()
    finally:
        try:
            if conn: conn.close()
        except: pass

def crear_albaran(numero, operario, nombre_op, obra, lineas):
    """Crea albarán y devuelve su id."""
    conn = None
    try:
        conn = get_db(); cur = conn.cursor()
        cur.execute("""
            INSERT INTO stock_albaranes (numero, operario, nombre_operario, obra, lineas)
            VALUES (%s,%s,%s,%s,%s) RETURNING id
        """, (numero, operario, nombre_op, obra, json.dumps(lineas)))
        aid = cur.fetchone()[0]
        conn.commit(); cur.close(); conn.close()
        return aid
    except Exception as e:
        print(f"Error crear_albaran: {e}")
        if conn: conn.rollback()
        return None
    finally:
        try:
            if conn: conn.close()
        except: pass

def siguiente_numero_albaran():
    conn = None
    try:
        conn = get_db(); cur = conn.cursor()
        cur.execute("SELECT COUNT(*) FROM stock_albaranes")
        n = cur.fetchone()[0] + 1
        cur.close(); conn.close()
        from datetime import datetime as dt
        return f"ALB-{dt.now().strftime('%Y%m')}-{n:04d}"
    except:
        from datetime import datetime as dt
        return f"ALB-{dt.now().strftime('%Y%m%d%H%M%S')}"
    finally:
        try:
            if conn: conn.close()
        except: pass

# ── PDF albarán interno ───────────────────────────────────────────────────────

def generar_pdf_stock(titulo="LISTADO DE STOCK", familia_filtro=None, busqueda=None):
    """Genera un PDF con el listado de stock, opcionalmente filtrado por familia o artículo."""
    from reportlab.lib.pagesizes import A4
    from reportlab.lib import colors
    from reportlab.lib.units import cm
    from reportlab.platypus import SimpleDocTemplate, Table, TableStyle, Paragraph, Spacer, HRFlowable
    from reportlab.lib.styles import ParagraphStyle
    from reportlab.lib.enums import TA_CENTER
    import io as _io
    from datetime import datetime as _dt

    AZUL = colors.HexColor('#1a3a5c')
    GRIS = colors.HexColor('#f5f5f5')
    ROJO = colors.HexColor('#c0392b')

    buffer = _io.BytesIO()
    doc = SimpleDocTemplate(buffer, pagesize=A4,
        rightMargin=1.5*cm, leftMargin=1.5*cm, topMargin=2*cm, bottomMargin=1.5*cm)
    elements = []

    # Estilos
    titulo_style = ParagraphStyle('t', fontSize=16, textColor=AZUL, alignment=TA_CENTER,
        fontName='Helvetica-Bold', spaceAfter=4)
    sub_style   = ParagraphStyle('s', fontSize=9, textColor=colors.grey, alignment=TA_CENTER, spaceAfter=10)
    sec_style   = ParagraphStyle('fam', fontSize=10, textColor=colors.white, backColor=AZUL,
        fontName='Helvetica-Bold', spaceBefore=8, spaceAfter=2, borderPad=4)
    pie_style   = ParagraphStyle('p', fontSize=7, textColor=colors.grey, alignment=TA_CENTER)

    fecha_str = _dt.now().strftime('%d/%m/%Y %H:%M')
    _filtros = []
    if familia_filtro:
        _filtros.append(f"Familia: {familia_filtro}")
    if busqueda:
        _filtros.append(f"Artículo: {busqueda}")
    filtro_txt = " — " + " · ".join(_filtros) if _filtros else " — Todo el stock"
    elements.append(Paragraph(titulo, titulo_style))
    elements.append(Paragraph(f"Generado: {fecha_str}{filtro_txt}", sub_style))
    elements.append(HRFlowable(width="100%", thickness=1, color=AZUL))
    elements.append(Spacer(1, 0.3*cm))

    # Obtener materiales de BD
    try:
        conn = get_db(); cur = conn.cursor()
        _where = ["stock_actual >= 0"]
        _params = []
        if familia_filtro:
            _where.append("LOWER(COALESCE(familia,'General')) = LOWER(%s)")
            _params.append(familia_filtro)
        if busqueda:
            _where.append("nombre ILIKE %s")
            _params.append(f"%{busqueda}%")
        cur.execute(f"""
            SELECT nombre, unidad, stock_actual, stock_minimo, precio_unitario,
                   COALESCE(familia, 'General') as familia
            FROM stock_materiales
            WHERE {' AND '.join(_where)}
            ORDER BY COALESCE(familia,'General'), nombre
        """, tuple(_params))
        rows = cur.fetchall()
        cur.close(); conn.close()
    except Exception as e:
        rows = []

    if not rows:
        elements.append(Paragraph("No hay artículos en stock.", sub_style))
    else:
        # Agrupar por familia
        from collections import OrderedDict
        familias = OrderedDict()
        for r in rows:
            fam = r[5] or 'General'
            if fam not in familias:
                familias[fam] = []
            familias[fam].append(r)

        total_valorado = 0.0
        for fam, arts in familias.items():
            elements.append(Paragraph(f"  {fam.upper()}", sec_style))
            filas = [['Artículo', 'Stock', 'Ud.', 'Mín.', 'P.Unit (€)', 'Valor (€)']]
            subtotal_fam = 0.0
            for art in arts:
                nombre, unidad, stock, minimo, precio = art[0], art[1], float(art[2]), float(art[3]), float(art[4] or 0)
                valor = stock * precio
                subtotal_fam += valor
                alerta = ' ⚠️' if stock <= minimo and minimo > 0 else ''
                filas.append([
                    nombre + alerta,
                    fmt_unidades(stock),
                    unidad,
                    fmt_unidades(minimo) if minimo > 0 else '—',
                    fmt_cant(precio) if precio > 0 else '—',
                    fmt_cant(valor) if precio > 0 else '—',
                ])
            total_valorado += subtotal_fam
            sub_txt = fmt_cant(subtotal_fam) + ' €' if subtotal_fam > 0 else '—'
            filas.append(['', '', '', '', 'Subtotal', sub_txt])

            col_w = [6.5*cm, 2*cm, 1.5*cm, 1.5*cm, 2.5*cm, 2.5*cm]
            t = Table(filas, colWidths=col_w)
            estilo = [
                ('BACKGROUND',(0,0),(-1,0),AZUL),
                ('TEXTCOLOR',(0,0),(-1,0),colors.white),
                ('FONTNAME',(0,0),(-1,0),'Helvetica-Bold'),
                ('FONTSIZE',(0,0),(-1,-1),8),
                ('GRID',(0,0),(-1,-1),0.3,colors.lightgrey),
                ('PADDING',(0,0),(-1,-1),5),
                ('ROWBACKGROUNDS',(0,1),(-1,-2),[colors.white, GRIS]),
                ('ALIGN',(1,0),(-1,-1),'CENTER'),
                ('FONTNAME',(0,-1),(-1,-1),'Helvetica-Bold'),
                ('BACKGROUND',(0,-1),(-1,-1),GRIS),
            ]
            t.setStyle(TableStyle(estilo))
            elements.append(t)
            elements.append(Spacer(1, 0.2*cm))

        # Total general
        elements.append(Spacer(1, 0.3*cm))
        t_total = Table([['', '', '', '', 'TOTAL STOCK', fmt_cant(total_valorado) + ' €']], colWidths=[6.5*cm, 2*cm, 1.5*cm, 1.5*cm, 2.5*cm, 2.5*cm])
        t_total.setStyle(TableStyle([
            ('BACKGROUND',(0,0),(-1,-1),AZUL),
            ('TEXTCOLOR',(0,0),(-1,-1),colors.white),
            ('FONTNAME',(0,0),(-1,-1),'Helvetica-Bold'),
            ('FONTSIZE',(0,0),(-1,-1),10),
            ('PADDING',(0,0),(-1,-1),7),
            ('ALIGN',(0,0),(-1,-1),'CENTER'),
        ]))
        elements.append(t_total)

    elements.append(Spacer(1, 0.5*cm))
    elements.append(HRFlowable(width="100%", thickness=0.5, color=colors.lightgrey))
    elements.append(Paragraph(f"Generado el {fecha_str} — Instapalma · Almacén", pie_style))
    doc.build(elements)
    return buffer.getvalue()


def generar_pdf_albaran(albaran):
    """albaran: dict con numero, nombre_operario, obra, lineas, fecha, tipo ('salida'|'devolucion')."""
    buffer = io.BytesIO()
    doc = SimpleDocTemplate(buffer, pagesize=A4,
        rightMargin=2*cm, leftMargin=2*cm, topMargin=2*cm, bottomMargin=2*cm)
    elements = []
    AZUL = colors.HexColor('#1a3a5c')
    GRIS = colors.HexColor('#f5f5f5')

    titulo_style = ParagraphStyle('t', fontSize=20, textColor=AZUL,
        alignment=TA_CENTER, fontName='Helvetica-Bold')
    pie_style = ParagraphStyle('p', fontSize=7, textColor=colors.grey, alignment=TA_CENTER)

    import os as _os
    LOGO_PATH = _os.path.join(_os.path.dirname(__file__), 'logo.jpg')
    if _os.path.exists(LOGO_PATH):
        _lw = 4*cm; _lh = _lw / (1024/219)
        logo = RLImage(LOGO_PATH, width=_lw, height=_lh)
    else:
        logo = Paragraph("INSTAPALMA", titulo_style)

    es_devol = albaran.get('tipo','') == 'devolucion' or 'DEVOLUCI' in albaran.get('obra','').upper()
    titulo_alb = '📥 ALBARÁN DEVOLUCIÓN A ALMACÉN' if es_devol else '📤 ALBARÁN INTERNO DE ALMACÉN'
    titulo_sec = 'MATERIALES DEVUELTOS' if es_devol else 'MATERIALES RETIRADOS'

    cab_style = ParagraphStyle('c', fontName='Helvetica-Bold', fontSize=16,
        textColor=AZUL, alignment=1, leading=20)
    cab = Table([[logo, Paragraph(titulo_alb, cab_style)]], colWidths=[5*cm, 12*cm])
    cab.setStyle(TableStyle([('VALIGN',(0,0),(-1,-1),'MIDDLE'),('LEFTPADDING',(0,0),(-1,-1),0),('RIGHTPADDING',(0,0),(-1,-1),0)]))
    elements.append(cab)
    elements.append(HRFlowable(width="100%", thickness=2, color=AZUL, spaceAfter=8))
    elements.append(Spacer(1, 0.2*cm))

    from datetime import datetime as dt
    fecha_str = albaran.get('fecha', dt.now().strftime('%d/%m/%Y %H:%M'))
    obra = str(albaran.get('obra') or '').strip()
    nombre_operario = albaran.get('nombre_operario','')
    if es_devol:
        import re as _re
        obra_procedencia = _re.sub(r'^\s*DEVOLUCI[ÓO]N\s*(?:[—–-]\s*)?', '', obra, flags=_re.IGNORECASE).strip() or obra or 'No indicada'
        filas_cabecera = [
            ['Nº Albarán', albaran.get('numero','')],
            ['Fecha', fecha_str],
            ['Operario', nombre_operario],
            ['Obra de procedencia', obra_procedencia],
            ['Devuelto por', nombre_operario],
        ]
    else:
        filas_cabecera = [
            ['Nº Albarán', albaran.get('numero','')],
            ['Fecha', fecha_str],
            ['Operario', nombre_operario],
            ['Obra / Cliente', obra],
        ]
    t_cab = Table(filas_cabecera, colWidths=[4*cm, 13*cm])
    t_cab.setStyle(TableStyle([
        ('BACKGROUND',(0,0),(0,-1),AZUL),
        ('TEXTCOLOR',(0,0),(0,-1),colors.white),
        ('FONTNAME',(0,0),(0,-1),'Helvetica-Bold'),
        ('FONTSIZE',(0,0),(-1,-1),10),
        ('GRID',(0,0),(-1,-1),0.5,colors.lightgrey),
        ('PADDING',(0,0),(-1,-1),7),
        ('ROWBACKGROUNDS',(1,0),(1,-1),[colors.white, GRIS]),
    ]))
    elements.append(t_cab)
    elements.append(Spacer(1, 0.5*cm))

    # Líneas de material
    sec_style = ParagraphStyle('s', fontSize=9, textColor=colors.white,
        backColor=AZUL, fontName='Helvetica-Bold', spaceAfter=0, spaceBefore=4, borderPad=4)
    elements.append(Paragraph(titulo_sec, sec_style))
    elements.append(Spacer(1, 0.1*cm))

    lineas = albaran.get('lineas', [])
    # Signo negativo en devoluciones
    signo = -1 if es_devol else 1

    # Albarán SIEMPRE valorado
    filas = [['Material', 'Cant.', 'Ud.', 'P.Unit (€)', 'Total (€)']]
    total_general = 0
    for l in lineas:
        cant = float(l.get('cantidad', 0) or 0)
        precio = float(l.get('precio', 0) or 0)
        subtotal = cant * precio * signo
        total_general += subtotal
        cant_str = ('-' if es_devol else '') + fmt_cant(abs(cant))
        precio_str = fmt_cant(precio) if precio > 0 else '—'
        subtotal_str = ('-' if es_devol else '') + fmt_cant(abs(subtotal)) if precio > 0 else '—'
        filas.append([
            l.get('material',''),
            cant_str,
            l.get('unidad',''),
            precio_str,
            subtotal_str
        ])
    total_str = ('-' if es_devol else '') + fmt_cant(abs(total_general)) + ' €'
    filas.append(['', '', '', 'TOTAL', total_str])
    col_widths = [7.5*cm, 2.5*cm, 1.5*cm, 3*cm, 2.5*cm]

    t_lin = Table(filas, colWidths=col_widths)
    estilo_tabla = [
        ('BACKGROUND',(0,0),(-1,0),AZUL),
        ('TEXTCOLOR',(0,0),(-1,0),colors.white),
        ('FONTNAME',(0,0),(-1,0),'Helvetica-Bold'),
        ('FONTSIZE',(0,0),(-1,-1),9),
        ('GRID',(0,0),(-1,-1),0.5,colors.lightgrey),
        ('PADDING',(0,0),(-1,-1),7),
        ('ROWBACKGROUNDS',(0,1),(-1,-2),[colors.white, GRIS]),
        ('ALIGN',(1,0),(-1,-1),'CENTER'),
        ('BACKGROUND',(0,-1),(-1,-1),AZUL),
        ('TEXTCOLOR',(0,-1),(-1,-1),colors.white),
        ('FONTNAME',(0,-1),(-1,-1),'Helvetica-Bold'),
        ('SPAN',(0,-1),(2,-1)),
    ]
    t_lin.setStyle(TableStyle(estilo_tabla))
    elements.append(t_lin)
    elements.append(Spacer(1, 1*cm))

    # Firma
    if not es_devol:
        firma_table = Table([
            ['Firma del operario:', ''],
            ['', ''],
        ], colWidths=[8*cm, 9*cm])
        firma_table.setStyle(TableStyle([
            ('FONTNAME',(0,0),(0,0),'Helvetica-Bold'),
            ('FONTSIZE',(0,0),(-1,-1),9),
            ('LINEBELOW',(1,1),(1,1),1,colors.black),
            ('BOTTOMPADDING',(0,0),(-1,-1),18),
        ]))
        elements.append(firma_table)
        elements.append(Spacer(1, 0.3*cm))

    elements.append(HRFlowable(width="100%", thickness=0.5, color=colors.lightgrey))
    elements.append(Paragraph(f"Generado el {fecha_str} — Instapalma · Almacén", pie_style))
    doc.build(elements)
    return buffer.getvalue()

def subir_pdf_albaran(pdf_bytes, numero):
    """Guarda el PDF en la BD (upsert) y devuelve la URL pública del bot."""
    try:
        BOT_URL = os.environ.get('RAILWAY_PUBLIC_DOMAIN', 'bot-production-66b8.up.railway.app')
        numero_safe = numero.replace('/', '_').replace(' ', '_')
        conn = get_db()
        cur = conn.cursor()
        cur.execute("""
            INSERT INTO stock_albaranes (numero, pdf_bytes)
            VALUES (%s, %s)
            ON CONFLICT (numero) DO UPDATE SET pdf_bytes = EXCLUDED.pdf_bytes
        """, (numero, psycopg2.Binary(pdf_bytes)))
        conn.commit(); cur.close(); conn.close()
        return f"https://{BOT_URL}/albaran/{numero_safe}.pdf"
    except Exception as e:
        print(f"Error guardar PDF albarán en BD: {e}")
        return ''

# ── Flujo conversacional stock ────────────────────────────────────────────────
# Pasos salida: stock_salida_obra → stock_salida_material → stock_salida_cantidad → (loop) → stock_salida_confirmar
# Pasos devol:  stock_devol_material → stock_devol_cantidad → (loop) → stock_devol_confirmar
# Consulta:     directa, sin pasos

def buscar_material_msg(texto):
    """Devuelve (material_row, mensaje_error_o_None)."""
    r = get_material_by_nombre(texto)
    if r is None:
        return None, "❌ Error al consultar el almacén. Intenta de nuevo."
    if isinstance(r, tuple):
        return r, None  # exacto
    if len(r) == 0:
        return None, f"❌ No encontré *{texto}* en el catálogo. Escribe el nombre exacto o parte de él."
    if len(r) == 1:
        return r[0], None  # único resultado aproximado
    # Varios candidatos — detectar si son retales del mismo cable
    if detectar_retales(r):
        return None, ('RETALES', r)  # señal especial: es un grupo de retales
    lista = '\n'.join([f"*{i}.* {x[1]} ({fmt_unidades(x[3])} {x[2]})" for i, x in enumerate(r, 1)])
    return None, ('MULTIPLES', r, f"🔍 Encontré varios materiales:\n{lista}\n\nResponde con el *número* o escribe el nombre más completo.")


def detectar_retales(candidatos):
    """
    Detecta si una lista de candidatos son retales del mismo material
    (misma raíz de nombre, unidad m/ml/metros, o stock=1 en todos).
    """
    if len(candidatos) < 2:
        return False
    unidades_longitud = {'m', 'ml', 'metros', 'metro'}
    for c in candidatos:
        if str(c[2]).lower() in unidades_longitud:
            return True
    if all(c[3] == 1 for c in candidatos):
        return True
    return False


def sugerir_retales(retales, metros_necesarios):
    """
    Dado un listado de retales (id, nombre, unidad, stock, minimo)
    y los metros necesarios, devuelve sugerencias de combinación óptima.
    """
    import re
    def extraer_metros(r):
        nombre = r[1]
        m = re.search(r'(\d+[.,]?\d*)\s*(ml?|metros?)\b', nombre.lower())
        if m:
            return float(m.group(1).replace(',', '.'))
        m2 = re.search(r'(\d+[.,]?\d*)$', nombre.strip())
        if m2:
            return float(m2.group(1).replace(',', '.'))
        return float(r[3])  # fallback: stock_actual como longitud

    retales_con_m = []
    for r in retales:
        if r[3] <= 0:
            continue
        metros = extraer_metros(r)
        retales_con_m.append({
            'id': r[0], 'nombre': r[1], 'unidad': r[2],
            'metros': metros, 'stock': r[3],
            'precio': float(r[5]) if len(r) > 5 and r[5] else 0
        })

    total_disponible = sum(x['metros'] for x in retales_con_m)

    # Retales individuales que cubren solos (ordenados de menor a mayor desperdicio)
    individuales = sorted(
        [r for r in retales_con_m if r['metros'] >= metros_necesarios],
        key=lambda x: x['metros']
    )

    # Combinación greedy: los más grandes hasta cubrir
    combinacion = []
    if not individuales:
        disponibles = sorted(retales_con_m, key=lambda x: -x['metros'])
        acumulado = 0
        for r in disponibles:
            combinacion.append(r)
            acumulado += r['metros']
            if acumulado >= metros_necesarios:
                break

    return {
        'individuales': individuales,
        'combinacion': combinacion,
        'total_disponible': total_disponible,
        'retales': retales_con_m
    }



# ── Panel web Almacén ─────────────────────────────────────────────────────────

@app.route('/almacen/stock.pdf')
def pdf_stock_almacen():
    from flask import request as req, Response
    busqueda = req.args.get('q', '').strip()
    titulo = 'LISTADO DE STOCK' if not busqueda else f'STOCK — {busqueda.upper()}'
    pdf_bytes = generar_pdf_stock(titulo=titulo, busqueda=busqueda or None)
    nombre = 'listado_stock' + (f'_{limpiar_nombre_archivo(busqueda)}' if busqueda else '') + '.pdf'
    return Response(pdf_bytes, mimetype='application/pdf',
                    headers={'Content-Disposition': f'inline; filename="{nombre}"'})

@app.route('/almacen')
def panel_almacen():
    from flask import request as req
    busqueda = req.args.get('q', '').strip()
    try:
        conn = get_db(); cur = conn.cursor()
        if busqueda:
            cur.execute("SELECT id, nombre, unidad, stock_actual, stock_minimo, updated_at FROM stock_materiales WHERE nombre ILIKE %s ORDER BY nombre", (f"%{busqueda}%",))
        else:
            cur.execute("SELECT id, nombre, unidad, stock_actual, stock_minimo, updated_at FROM stock_materiales ORDER BY nombre")
        materiales = cur.fetchall()
        cur.execute("SELECT tipo, material_nombre, cantidad, unidad, nombre_operario, obra, created_at FROM stock_movimientos ORDER BY created_at DESC LIMIT 100")
        movimientos = cur.fetchall()
        cur.close(); conn.close()
    except Exception as e:
        return f"Error: {e}", 500

    filas_mat = ''
    for m in materiales:
        mid, nombre, unidad, stock, minimo, upd = m
        alerta = ' style="background:#fff3e0"' if minimo > 0 and stock <= minimo else ''
        badge = f'<span style="background:#e65100;color:white;padding:2px 8px;border-radius:8px;font-size:11px">⚠️ Bajo mínimo</span>' if minimo > 0 and stock <= minimo else ''
        filas_mat += (
            f"<tr{alerta}>"
            f"<td>{nombre}</td><td style='text-align:center'>{fmt_unidades(stock)}</td>"
            f"<td style='text-align:center'>{unidad}</td>"
            f"<td style='text-align:center'>{fmt_unidades(minimo)}</td>"
            f"<td>{badge}</td>"
            f"<td><a href='/almacen/material/{mid}/editar' style='color:#1a3a5c;font-size:12px'>✏️</a></td>"
            f"</tr>"
        )
    if not filas_mat:
        filas_mat = "<tr><td colspan=6 class='empty'>Sin materiales — sube tu Excel para cargar el catálogo</td></tr>"

    filas_mov = ''
    iconos = {'salida': '📤', 'devolucion': '📥', 'entrada': '➕'}
    for mv in movimientos:
        tipo, mat, cant, unidad, op, obra, fecha = mv
        icono = iconos.get(tipo, '•')
        filas_mov += (
            f"<tr><td>{icono} {tipo.upper()}</td><td>{mat}</td>"
            f"<td style='text-align:center'>{fmt_unidades(cant)} {unidad}</td>"
            f"<td>{op or ''}</td><td>{obra or ''}</td><td>{str(fecha)[:16]}</td></tr>"
        )
    if not filas_mov:
        filas_mov = "<tr><td colspan=6 class='empty'>Sin movimientos</td></tr>"

    return f"""<!DOCTYPE html><html><head><meta charset='utf-8'>
    <title>Almacén — Instapalma</title>
    <style>{CSS_BASE}
    .upload-box{{background:white;border:2px dashed #1a3a5c;border-radius:10px;padding:24px;margin:0 0 20px;text-align:center}}
    .upload-box input[type=file]{{margin:10px 0}}
    .btn-up{{background:#1a3a5c;color:white;padding:10px 24px;border:none;border-radius:8px;font-weight:700;cursor:pointer;font-size:14px}}
    </style></head><body>
    <header>
      <div><h1>📦 Almacén</h1><p>Instapalma</p></div>
      <a href='/almacen/material/nuevo' style='background:white;color:#1a3a5c;padding:8px 16px;border-radius:8px;font-weight:700;text-decoration:none;font-size:13px'>+ Añadir material</a>
    </header>
    <div class='wrap' style='padding-top:20px'>

    <div class='upload-box'>
      <b style='color:#1a3a5c'>📂 Carga masiva desde Excel</b><br>
      <small>Columnas requeridas: <b>nombre</b>, <b>unidad</b>, <b>stock_actual</b>, <b>stock_minimo</b></small><br>
      <form method='POST' action='/almacen/importar' enctype='multipart/form-data'>
        <input type='file' name='archivo' accept='.xlsx,.xls,.csv' required>
        <button class='btn-up' type='submit'>⬆ Importar</button>
      </form>
    </div>

    <h3 style='color:#1a3a5c;margin-bottom:12px'>Stock de Materiales</h3>
    <form method='GET' action='/almacen' style='display:flex;gap:8px;align-items:center;margin-bottom:12px;flex-wrap:wrap'>
      <input name='q' value='{busqueda}' placeholder='🔍 Buscar artículo...' style='flex:1;min-width:230px;padding:10px;border:1px solid #ccd5df;border-radius:8px;font-size:14px'>
      <button class='btn-up' type='submit'>Buscar</button>
      <a href='/almacen' style='padding:10px 14px;border-radius:8px;background:#eef2f6;color:#1a3a5c;text-decoration:none;font-weight:600'>Limpiar</a>
      <a href='/almacen/stock.pdf?q={busqueda}' target='_blank' class='btn-up' style='text-decoration:none'>📄 PDF listado</a>
    </form>
    <table><thead><tr><th>Material</th><th>Stock</th><th>Unidad</th><th>Mínimo</th><th>Estado</th><th></th></tr></thead>
    <tbody>{filas_mat}</tbody></table>

    <h3 style='color:#1a3a5c;margin:24px 0 12px'>Últimos Movimientos</h3>
    <table><thead><tr><th>Tipo</th><th>Material</th><th>Cantidad</th><th>Operario</th><th>Obra</th><th>Fecha</th></tr></thead>
    <tbody>{filas_mov}</tbody></table>

    <div style='margin-top:16px'><a href='/almacen/albaranes' style='color:#1a3a5c;font-weight:700'>📋 Ver albaranes →</a></div>
    </div>
    <div style='padding:8px 30px 20px'><a href='/partes' class='back'>← Partes</a> &nbsp; <a href='/' class='back'>🏠 Dashboard</a></div>
    </body></html>"""


@app.route('/almacen/material/nuevo', methods=['GET','POST'])
@app.route('/almacen/material/<int:mid>/editar', methods=['GET','POST'])
def editar_material(mid=None):
    from flask import request as req
    if req.method == 'POST':
        nombre = req.form.get('nombre','').strip()
        unidad = req.form.get('unidad','ud').strip()
        stock  = float(req.form.get('stock_actual', 0) or 0)
        minimo = float(req.form.get('stock_minimo', 0) or 0)
        precio = float(req.form.get('precio_unitario', 0) or 0)
        familia = req.form.get('familia', 'General').strip() or 'General'
        try:
            conn = get_db(); cur = conn.cursor()
            if mid:
                cur.execute("UPDATE stock_materiales SET nombre=%s, unidad=%s, stock_actual=%s, stock_minimo=%s, precio_unitario=%s, familia=%s, updated_at=NOW() WHERE id=%s",
                    (nombre, unidad, stock, minimo, precio, familia, mid))
            else:
                cur.execute("INSERT INTO stock_materiales (nombre, unidad, stock_actual, stock_minimo, precio_unitario, familia) VALUES (%s,%s,%s,%s,%s,%s) ON CONFLICT (nombre) DO UPDATE SET unidad=%s, stock_actual=%s, stock_minimo=%s, precio_unitario=%s, familia=%s, updated_at=NOW()",
                    (nombre, unidad, stock, minimo, precio, familia, unidad, stock, minimo, precio, familia))
            conn.commit(); cur.close(); conn.close()
        except Exception as e:
            return f"Error: {e}", 500
        from flask import redirect
        return redirect('/almacen')

    datos = {'nombre':'','unidad':'ud','stock_actual':0,'stock_minimo':0,'precio_unitario':0,'familia':'General'}
    if mid:
        try:
            conn = get_db(); cur = conn.cursor()
            cur.execute("SELECT nombre, unidad, stock_actual, stock_minimo, precio_unitario, familia FROM stock_materiales WHERE id=%s", (mid,))
            r = cur.fetchone(); cur.close(); conn.close()
            if r: datos = {'nombre':r[0],'unidad':r[1],'stock_actual':r[2],'stock_minimo':r[3],'precio_unitario':r[4] or 0,'familia':r[5] or 'General'}
        except: pass
    titulo = 'Editar material' if mid else 'Nuevo material'
    return f"""<!DOCTYPE html><html><head><meta charset='utf-8'><title>{titulo}</title>
    <style>{CSS_BASE} label{{display:block;margin-bottom:4px;font-size:13px;font-weight:600;color:#555}}
    input{{width:100%;padding:10px;border:1px solid #ddd;border-radius:8px;font-size:14px;margin-bottom:16px;box-sizing:border-box}}
    .btn{{background:#1a3a5c;color:white;padding:12px 28px;border:none;border-radius:8px;font-size:15px;font-weight:700;cursor:pointer}}</style></head><body>
    <header><div><h1>📦 {titulo}</h1><p>Instapalma</p></div></header>
    <div style='max-width:500px;margin:30px auto;background:white;padding:28px;border-radius:12px;box-shadow:0 2px 8px rgba(0,0,0,.1)'>
    <form method='POST'>
    <label>Nombre del material</label><input name='nombre' value='{datos["nombre"]}' required>
    <label>Familia / Categoría</label><input name='familia' value='{datos["familia"]}' placeholder='Ej: Cables, Tubos, Herramientas...'>
    <label>Unidad (ud, m, ml, kg, rollo...)</label><input name='unidad' value='{datos["unidad"]}' required>
    <label>Stock actual</label><input name='stock_actual' type='number' step='0.001' value='{datos["stock_actual"]}' required>
    <label>Stock mínimo (alerta)</label><input name='stock_minimo' type='number' step='0.001' value='{datos["stock_minimo"]}'>
    <label>Precio unitario (€)</label><input name='precio_unitario' type='number' step='0.0001' value='{datos["precio_unitario"]}'>
    <button class='btn' type='submit'>Guardar</button>
    </form></div>
    <div style='padding:8px 30px 20px'><a href='/almacen' class='back'>← Almacén</a> &nbsp; <a href='/' class='back'>🏠 Dashboard</a></div>
    </body></html>"""


@app.route('/almacen/importar', methods=['POST'])
def importar_excel():
    from flask import request as req
    archivo = req.files.get('archivo')
    if not archivo:
        return "No se recibió archivo", 400
    try:
        import openpyxl, io as _io, csv
        content = archivo.read()
        nombre_arch = archivo.filename.lower()
        filas = []
        if nombre_arch.endswith('.csv'):
            reader = csv.DictReader(_io.StringIO(content.decode('utf-8-sig')))
            for row in reader:
                filas.append(row)
        else:
            wb = openpyxl.load_workbook(_io.BytesIO(content))
            ws = wb.active
            headers = [str(c.value).strip().lower() if c.value else '' for c in ws[1]]
            for row in ws.iter_rows(min_row=2, values_only=True):
                filas.append(dict(zip(headers, row)))

        conn = get_db(); cur = conn.cursor()
        importados = 0
        for f in filas:
            nombre = str(f.get('nombre',f.get('material',''))).strip()
            if not nombre or nombre.lower() in ['none','nan','']: continue
            unidad = str(f.get('unidad','ud')).strip() or 'ud'
            try: stock = float(str(f.get('stock_actual', f.get('stock',0))).replace(',','.'))
            except: stock = 0
            try: minimo = float(str(f.get('stock_minimo', f.get('minimo',0))).replace(',','.'))
            except: minimo = 0
            try: precio = float(str(f.get('precio_unitario', f.get('precio', f.get('pvp',0)))).replace(',','.'))
            except: precio = 0
            cur.execute("""
                INSERT INTO stock_materiales (nombre, unidad, stock_actual, stock_minimo, precio_unitario)
                VALUES (%s,%s,%s,%s,%s)
                ON CONFLICT (nombre) DO UPDATE SET unidad=%s, stock_actual=%s, stock_minimo=%s, precio_unitario=%s, updated_at=NOW()
            """, (nombre, unidad, stock, minimo, precio, unidad, stock, minimo, precio))
            importados += 1
        conn.commit(); cur.close(); conn.close()
        from flask import redirect
        return redirect(f'/almacen?importados={importados}')
    except Exception as e:
        return f"Error importando: {e}", 500


@app.route('/almacen/albaranes')
def panel_albaranes():
    try:
        conn = get_db(); cur = conn.cursor()
        cur.execute("SELECT id, numero, nombre_operario, obra, created_at FROM stock_albaranes ORDER BY created_at DESC LIMIT 200")
        rows = cur.fetchall(); cur.close(); conn.close()
    except Exception as e:
        return f"Error: {e}", 500

    filas = ''
    for r in rows:
        aid, num, op, obra, fecha = r
        filas += (
            f"<tr><td>{num}</td><td>{op or ''}</td><td>{obra or ''}</td>"
            f"<td>{str(fecha)[:16]}</td>"
            f"<td><a href='/almacen/albaranes/{aid}/pdf' style='color:#1a3a5c;font-size:12px'>⬇ PDF</a></td></tr>"
        )
    if not filas:
        filas = "<tr><td colspan=5 class='empty'>Sin albaranes</td></tr>"

    return f"""<!DOCTYPE html><html><head><meta charset='utf-8'><title>Albaranes — Instapalma</title>
    <style>{CSS_BASE}</style></head><body>
    <header><div><h1>📋 Albaranes de Almacén</h1><p>Instapalma</p></div></header>
    <div class='wrap' style='padding-top:20px'>
    <table><thead><tr><th>Nº Albarán</th><th>Operario</th><th>Obra</th><th>Fecha</th><th>PDF</th></tr></thead>
    <tbody>{filas}</tbody></table>
    </div>
    <div style='padding:8px 30px 20px'><a href='/almacen' class='back'>← Almacén</a> &nbsp; <a href='/' class='back'>🏠 Dashboard</a></div>
    </body></html>"""


@app.route('/almacen/albaranes/<int:aid>/pdf')
def pdf_albaran(aid):
    try:
        conn = get_db(); cur = conn.cursor()
        cur.execute("SELECT numero, nombre_operario, obra, lineas, created_at FROM stock_albaranes WHERE id=%s", (aid,))
        r = cur.fetchone(); cur.close(); conn.close()
    except Exception as e:
        return f"Error: {e}", 500
    if not r:
        return "No encontrado", 404
    import json as _json
    lineas = r[3] if isinstance(r[3], list) else _json.loads(r[3] or '[]')
    from datetime import datetime as dt
    fecha_str = str(r[4])[:16] if r[4] else dt.now().strftime('%d/%m/%Y %H:%M')
    pdf_bytes = generar_pdf_albaran({'numero': r[0], 'nombre_operario': r[1], 'obra': r[2], 'lineas': lineas, 'fecha': fecha_str})
    nombre_f = f"{r[0]}-{(r[2] or 'OBRA').replace(' ','_')[:30].upper()}.pdf"
    from flask import Response
    return Response(pdf_bytes, mimetype='application/pdf',
        headers={'Content-Disposition': f'attachment; filename="{nombre_f}"'})


@app.route('/mantenimiento-supermercado-prueba/<token>.pdf')
def pdf_mantenimiento_supermercado_prueba(token):
    import re as _re_test, tempfile as _tempfile, time as _time
    if not _re_test.fullmatch(r'[0-9a-f]{32}', token):
        return 'No encontrado',404
    pdf_path=os.path.join(_tempfile.gettempdir(),f'mantto_sup_prueba_{token}.pdf')
    if not os.path.isfile(pdf_path):
        return 'No encontrado',404
    if _time.time()-os.path.getmtime(pdf_path)>86400:
        try: os.remove(pdf_path)
        except OSError: pass
        return 'No encontrado',404
    from flask import Response
    with open(pdf_path,'rb') as _pdf_file: pdf_bytes=_pdf_file.read()
    return Response(pdf_bytes,mimetype='application/pdf',headers={
        'Content-Disposition':'attachment; filename="Mantenimiento_supermercado_PRUEBA.pdf"',
        'Cache-Control':'no-store'})


@app.route('/mantenimiento-supermercado/<int:mid>/pdf')
def pdf_mantenimiento_supermercado(mid):
    try:
        conn=get_db(); cur=conn.cursor()
        cur.execute("SELECT cliente,centro,fecha,operario,checklist,observaciones_generales FROM mantenimiento_supermercado WHERE id=%s",(mid,))
        row=cur.fetchone(); cur.close(); conn.close()
        if not row: return 'No encontrado',404
        checklist=row[4] if isinstance(row[4],dict) else (json.loads(row[4]) if row[4] else {})
        datos={'cliente':row[0] or 'Tomás Barreto S.A.','centro':row[1] or '', 'fecha':row[2] or '',
               'operario':row[3] or '', 'checklist':checklist,'observaciones_generales':row[5] or ''}
        pdf=generar_pdf_mantenimiento_supermercado(datos)
        from flask import Response
        name=limpiar_nombre_archivo(f'ManttoBT_{datos["centro"]}_{datos["fecha"]}.pdf')
        return Response(pdf,mimetype='application/pdf',headers={'Content-Disposition':f'inline; filename="{name}"'})
    except Exception as e:
        print(f'Error generando PDF mantenimiento supermercado: {e}')
        return 'Error generando el informe',500


@app.route('/mantenimiento-ct/<int:mid>/pdf')
def pdf_mantenimiento_ct(mid):
    try:
        conn=get_db(); cur=conn.cursor()
        cur.execute('SELECT datos FROM mantenimiento_ct WHERE id=%s',(mid,))
        row=cur.fetchone(); cur.close(); conn.close()
        if not row: return 'No encontrado',404
        datos_ct=row[0] if isinstance(row[0],dict) else (json.loads(row[0]) if row[0] else {})
        pdf=generar_pdf_mantenimiento_ct(datos_ct)
        from flask import Response
        filename=limpiar_nombre_archivo(f'Mantenimiento_CT_{datos_ct.get("numero_ct","CT")}_{datos_ct.get("fecha_hora","")}.pdf')
        return Response(pdf,mimetype='application/pdf',headers={'Content-Disposition':f'inline; filename="{filename}"'})
    except Exception as e:
        print(f'Error generando el PDF de mantenimiento CT: {e}')
        return 'Error generando el informe',500

@app.route('/mantenimientos-supermercado')
def panel_mantenimientos_supermercado():
    try:
        conn=get_db(); cur=conn.cursor()
        cur.execute("SELECT id,fecha,centro,operario,checklist FROM mantenimiento_supermercado ORDER BY created_at DESC")
        rows=cur.fetchall(); cur.close(); conn.close()
    except Exception as e:
        print(f'Error listando mantenimientos supermercado: {e}')
        rows=[]
    import html as _html
    html_rows=[]
    for mid,fecha,centro,operario,checklist in rows:
        data=checklist if isinstance(checklist,dict) else (json.loads(checklist) if checklist else {})
        nno=sum(1 for entry in data.values() if entry.get('estado')=='NO')
        badge=f'<span style="color:#c62828">⚠️ {nno} incidencias</span>' if nno else '<span style="color:#2e7d32">✅ Sin incidencias</span>'
        html_rows.append(f'<tr><td>{_html.escape(str(fecha or "—"))}</td><td>{_html.escape(str(centro or "—"))}</td><td>{_html.escape(str(operario or "—"))}</td><td>{badge}</td><td><a href="/mantenimiento-supermercado/{mid}/pdf">📄 PDF</a></td></tr>')
    body=''.join(html_rows) or '<tr><td colspan="5">Sin mantenimientos registrados</td></tr>'
    return f"""<!doctype html><html lang="es"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1"><title>Mantenimiento preventivo BT</title><style>{CSS_BASE}</style></head><body><header><div><h1>⚡ Mantenimiento preventivo BT · Supermercados TBSA</h1><p>Instalaciones de baja tensión</p></div></header><div class="wrap" style="padding-top:20px"><table><thead><tr><th>Fecha</th><th>Centro</th><th>Operario</th><th>Resultado</th><th>Informe</th></tr></thead><tbody>{body}</tbody></table><p style="margin-top:20px"><a href="/mantenimientos-ge">⚡ Mantenimientos GE</a> · <a href="/">Inicio</a></p></div></body></html>"""


@app.route('/mantto_ge/<int:mid>/pdf')
def pdf_mantto_ge(mid):
    try:
        conn = get_db(); cur = conn.cursor()
        cur.execute("SELECT fecha,localizacion,marca,modelo,horas,checklist,mediciones,observaciones_generales,operario FROM mantenimiento_ge WHERE id=%s", (mid,))
        row = cur.fetchone()
        cur.close(); conn.close()
        if not row:
            return "No encontrado", 404
        datos = {
            'fecha': row[0], 'localizacion': row[1], 'marca': row[2],
            'modelo': row[3], 'horas': row[4],
            'checklist': row[5] if row[5] else {},
            'mediciones': row[6] if row[6] else {},
            'observaciones_generales': row[7] or '',
            'operario': row[8] or '',
        }
        pdf_bytes = generar_pdf_mantenimiento_ge(datos)
        from flask import Response
        return Response(pdf_bytes, mimetype='application/pdf',
            headers={'Content-Disposition': f'inline; filename="mantto_ge_{mid}.pdf"'})
    except Exception as e:
        return f"Error: {e}", 500



@app.route('/mantto_ge/<int:ge_id>/pdf')
def web_mantenimiento_ge_pdf(ge_id):
    """Sirve el PDF de un mantenimiento GE por ID."""
    try:
        conn = get_db()
        cur = conn.cursor()
        cur.execute("""
            SELECT fecha, localizacion, marca, modelo, horas,
                   checklist, mediciones, observaciones_generales, operario
            FROM mantenimiento_ge WHERE id = %s
        """, (ge_id,))
        row = cur.fetchone()
        cur.close(); conn.close()
        if not row:
            return "No encontrado", 404
        datos = {
            'fecha': row[0], 'localizacion': row[1], 'marca': row[2],
            'modelo': row[3], 'horas': row[4],
            'checklist': row[5] if isinstance(row[5], dict) else {},
            'mediciones': row[6] if isinstance(row[6], dict) else {},
            'observaciones_generales': row[7] or '',
            'operario': row[8] or '',
        }
        pdf_bytes = generar_pdf_mantenimiento_ge(datos)
        from flask import Response
        loc = datos['localizacion'].replace(' ', '_')
        fecha = datos['fecha'].replace('/', '')
        filename = f"mantto_ge_{loc}_{fecha}.pdf"
        return Response(pdf_bytes, mimetype='application/pdf',
            headers={'Content-Disposition': f'inline; filename="{filename}"'})
    except Exception as e:
        return f"Error: {e}", 500



# ── Panel Mantenimientos GE TBSA ──────────────────────────────────────────────
@app.route('/mantenimientos-ge')
def panel_mantenimientos_ge():
    try:
        conn = get_db(); cur = conn.cursor()
        cur.execute("""
            SELECT id, fecha, localizacion, marca, modelo, horas,
                   checklist, mediciones, observaciones_generales, operario, created_at
            FROM mantenimiento_ge
            ORDER BY created_at DESC
        """)
        rows = cur.fetchall(); cur.close(); conn.close()
    except Exception as e:
        rows = []

    filas = ""
    for r in rows:
        mid, fecha, loc, marca, modelo, horas, checklist, mediciones, obs, op, cat = r
        # Contar checks OK/NO
        try:
            import json as _json
            cl = _json.loads(checklist) if isinstance(checklist, str) else (checklist or {})
            ok_count = sum(1 for v in cl.values() if v.get('resultado') == 'OK')
            no_count = sum(1 for v in cl.values() if v.get('resultado') == 'NO')
            checks = f"<span style='color:#2e7d32'>✓ {ok_count}</span>"
            if no_count:
                checks += f" <span style='color:#c62828'>✗ {no_count}</span>"
        except:
            checks = "—"

        badge_color = "#c62828" if no_count > 0 else "#2e7d32"
        estado_txt = "⚠️ Incidencia" if no_count > 0 else "✅ OK"
        estado_color = "#fff3e0" if no_count > 0 else "#e8f5e9"

        filas += f"""<tr class="clickable" onclick="window.location='/mantto_ge/{mid}/pdf'">
            <td><b>{fecha or '—'}</b></td>
            <td>{loc or '—'}</td>
            <td>{marca or '—'} {modelo or ''}</td>
            <td>{horas or '—'} h</td>
            <td>{checks}</td>
            <td style="background:{estado_color};text-align:center;font-weight:600;color:{badge_color}">{estado_txt}</td>
            <td>{op or '—'}</td>
            <td><a href='/mantto_ge/{mid}/pdf' onclick='event.stopPropagation()' style='color:#1a3a5c;font-weight:600'>📄 PDF</a></td>
            <td onclick='event.stopPropagation()'><form method='POST' action='/mantenimientos-ge/{mid}/borrar' onsubmit=\"return confirm('¿Borrar este mantenimiento?')\" style='margin:0'><button type='submit' style='background:#c62828;color:white;border:none;border-radius:6px;padding:3px 10px;cursor:pointer;font-size:11px'>🗑️</button></form></td>
        </tr>"""

    sin_reg = "<tr><td colspan=8 class='empty'>Sin mantenimientos registrados</td></tr>"

    html = f"""<!DOCTYPE html><html><head><meta charset='utf-8'>
    <meta name='viewport' content='width=device-width,initial-scale=1'>
    <title>Mantenimientos GE — Instapalma</title>
    <style>
      * {{ box-sizing:border-box; margin:0; padding:0 }}
      body {{ font-family:-apple-system,BlinkMacSystemFont,'Segoe UI',sans-serif; background:#f0f2f5; color:#333 }}
      header {{ background:#1a3a5c; color:white; padding:20px 30px; display:flex; align-items:center; justify-content:space-between; flex-wrap:wrap; gap:10px }}
      header h1 {{ font-size:22px; font-weight:700 }}
      header p {{ font-size:13px; opacity:.75; margin-top:2px }}
      .nav {{ display:flex; gap:12px; flex-wrap:wrap }}
      .nav a {{ color:rgba(255,255,255,.85); text-decoration:none; font-size:13px; font-weight:500; padding:6px 12px; border-radius:6px; background:rgba(255,255,255,.1) }}
      .nav a:hover {{ background:rgba(255,255,255,.2) }}
      .kpis {{ display:flex; gap:16px; padding:20px 30px; flex-wrap:wrap }}
      .kpi {{ background:white; border-radius:10px; padding:16px 24px; box-shadow:0 1px 4px rgba(0,0,0,.08); min-width:120px }}
      .kpi .num {{ font-size:28px; font-weight:700; color:#1a3a5c }}
      .kpi .lbl {{ font-size:12px; color:#888; margin-top:2px }}
      .kpi.warn .num {{ color:#c62828 }}
      .wrap {{ padding:0 30px 30px; overflow-x:auto }}
      table {{ width:100%; border-collapse:collapse; background:white; border-radius:10px; overflow:hidden; box-shadow:0 1px 4px rgba(0,0,0,.08); font-size:13px }}
      th {{ background:#1a3a5c; color:white; padding:12px 10px; text-align:left; font-size:11px; text-transform:uppercase; letter-spacing:.5px; white-space:nowrap }}
      td {{ padding:10px; border-bottom:1px solid #f0f0f0; vertical-align:middle }}
      tr:last-child td {{ border-bottom:none }}
      tr.clickable:hover td {{ background:#eef3fa; cursor:pointer }}
      .empty {{ text-align:center; padding:60px; color:#aaa; font-size:15px }}
      .back {{ display:inline-block; margin:20px 30px; color:#1a3a5c; text-decoration:none; font-weight:600; font-size:14px }}
    </style></head><body>
    <header>
      <div><h1>⚡ Mantenimientos Grupos Electrógenos</h1><p>TBSA — Instapalma</p></div>
      <nav class="nav">
        <a href="/">🏠 Dashboard</a>
        <a href="/partes">📋 Partes</a>
        <a href="/vehiculos">🚐 Vehículos</a>
      </nav>
    </header>
    <div class='kpis'>
      <div class='kpi'><div class='num'>{len(rows)}</div><div class='lbl'>Total mantenimientos</div></div>
    </div>
    <div class='wrap'><table>
    <thead><tr>
      <th>Fecha</th><th>Ubicación</th><th>Marca / Modelo</th><th>Horas</th>
      <th>Checks</th><th>Estado</th><th>Técnico</th><th>PDF</th><th></th>
    </tr></thead>
    <tbody>{filas if rows else sin_reg}</tbody>
    </table></div>
    <a href='/' class='back'>← Dashboard</a>
    </body></html>"""
    from flask import Response
    return Response(html, mimetype='text/html')

if __name__ == '__main__':
    port = int(os.environ.get('PORT', 5000))
    app.run(host='0.0.0.0', port=port)

# ══════════════════════════════════════════════════════════════════════════════
# WEB — Gestión de Herramienta /herramienta
# ══════════════════════════════════════════════════════════════════════════════

@app.route('/herramienta/asignar_personal/<int:mid>', methods=['GET', 'POST'])
def web_asignar_personal(mid):
    """Asigna una o varias unidades del almacén a una persona."""
    from flask import redirect, request as req
    import re as _re_assign
    import unicodedata as _ud_assign
    conn = None
    try:
        conn = get_db(); cur = conn.cursor()
        cur.execute('SELECT nombre, tipo, stock_almacen FROM herramienta WHERE id=%s FOR UPDATE', (mid,))
        row = cur.fetchone()
        if not row:
            cur.close(); conn.close()
            return redirect('/herramienta')
        nombre, tipo, stock = row
        if req.method == 'GET':
            cur.execute('SELECT DISTINCT propietario FROM herramienta_personal WHERE propietario IS NOT NULL ORDER BY propietario')
            propietarios = [r[0] for r in cur.fetchall()]
            cur.close(); conn.close()
            opciones = ''.join(f'<option value="{p}">' for p in propietarios)
            return f'''<!DOCTYPE html><html><head><meta charset="utf-8"><title>Asignar herramienta a personal</title>
            <style>{CSS_BASE} form{{max-width:480px;margin:32px auto;background:white;padding:26px;border-radius:10px;box-shadow:0 2px 10px rgba(0,0,0,.1)}}
            label{{display:block;font-weight:600;margin:14px 0 5px}} input{{width:100%;padding:10px;border:1px solid #ccc;border-radius:7px;box-sizing:border-box}}
            .btn{{background:#5c3a1a;color:white;padding:11px 22px;border:0;border-radius:7px;font-weight:700;cursor:pointer;margin-top:18px}}
            .back{{color:#1a3a5c;text-decoration:none}}</style></head><body>
            <header><div><h1>👷 Asignar herramienta a personal</h1><p>Instapalma</p></div></header>
            <form method="POST">
              <p><b>Herramienta:</b> {nombre}<br><b>Tipo:</b> {tipo}<br><b>Stock disponible:</b> {stock} ud.</p>
              <label>Operario / propietario</label><input name="propietario" list="propietarios" required placeholder="Nombre completo">
              <datalist id="propietarios">{opciones}</datalist>
              <label>Unidades</label><input name="qty" type="number" min="1" max="{stock}" value="1" required>
              <button class="btn" type="submit">👷 Asignar a personal</button>
            </form><div style="text-align:center"><a class="back" href="/herramienta">← Volver a herramienta</a></div>
            </body></html>'''
        propietario = req.form.get('propietario', '').strip()
        try:
            cantidad = int(req.form.get('qty', 1) or 1)
        except Exception:
            cantidad = 0
        if not propietario or cantidad < 1 or cantidad > (stock or 0):
            cur.close(); conn.close()
            return redirect(f'/herramienta/asignar_personal/{mid}')
        tipo_personal = 'epi' if (tipo or '').lower() in ('epi', 'epis') else 'herramienta'
        # Buscar una asignación equivalente para agrupar unidades en una sola fila.
        def _norm_assign(text):
            return ''.join(c for c in _ud_assign.normalize('NFD', str(text).lower()) if _ud_assign.category(c) != 'Mn').strip()
        cur.execute('SELECT id, articulo FROM herramienta_personal WHERE propietario=%s AND tipo=%s FOR UPDATE', (propietario, tipo_personal))
        existente = None
        base_norm = _norm_assign(nombre)
        for pid_, articulo_ in cur.fetchall():
            m_ = _re_assign.match(r'^\s*\d+\s+(.+?)\s*$', articulo_ or '')
            base_ = (m_.group(1) if m_ else articulo_ or '').strip()
            if _norm_assign(base_) == base_norm:
                existente = (pid_, articulo_)
                break
        if existente:
            pid_, articulo_ = existente
            m_ = _re_assign.match(r'^\s*(\d+)\s+(.+?)\s*$', articulo_ or '')
            actual = int(m_.group(1)) if m_ else 1
            base_ = (m_.group(2) if m_ else articulo_).strip()
            cur.execute('UPDATE herramienta_personal SET articulo=%s WHERE id=%s', (f'{actual + cantidad} {base_}', pid_))
        else:
            cur.execute('INSERT INTO herramienta_personal (propietario, articulo, tipo) VALUES (%s,%s,%s)',
                        (propietario, f'{cantidad} {nombre}' if cantidad > 1 else nombre, tipo_personal))
        cur.execute('UPDATE herramienta SET stock_almacen=stock_almacen-%s, updated_at=NOW() WHERE id=%s', (cantidad, mid))
        conn.commit(); cur.close(); conn.close()
        try:
            notify_supervisors(
                f'👷 *Asignación de herramienta desde almacén*\\n'
                f'🔧 {nombre}\\n👷 Operario: {propietario}\\n➖ {cantidad} ud.\\n'
                f'📦 Stock almacén restante: {stock-cantidad} ud.'
            )
        except Exception as _e:
            print(f'Notif asignación personal: {_e}')
        return redirect('/herramienta')
    except Exception as e:
        if conn:
            try: conn.rollback()
            except Exception: pass
            try: conn.close()
            except Exception: pass
        print(f'Error asignación herramienta personal: {e}')
        return redirect('/herramienta')


@app.route('/herramienta/traspasar_personal/<int:pid>', methods=['POST'])
def web_traspasar_personal(pid):
    """Traspasa una o varias unidades de una asignación personal al almacén."""
    from flask import redirect, request as req
    import re as _re_transfer
    conn = None
    try:
        conn = get_db(); cur = conn.cursor()
        cur.execute('SELECT articulo, propietario, tipo FROM herramienta_personal WHERE id=%s FOR UPDATE', (pid,))
        row = cur.fetchone()
        if not row:
            cur.close(); conn.close()
            return redirect('/herramienta')
        articulo, propietario, tipo = row
        m_qty = _re_transfer.match(r'^\s*(\d+)\s+(.+?)\s*$', articulo or '')
        disponibles = int(m_qty.group(1)) if m_qty else 1
        nombre_almacen = (m_qty.group(2) if m_qty else articulo).strip()
        try:
            cantidad = int(req.form.get('qty', disponibles) or disponibles)
        except Exception:
            cantidad = 0
        if cantidad < 1 or cantidad > disponibles:
            cur.close(); conn.close()
            return redirect('/herramienta')
        tipo_almacen = 'epis' if (tipo or '').lower() in ('epi', 'epis') else 'almacen'
        # Si ya existe en la tabla maestra, convertirlo en compartido y sumar unidades.
        cur.execute('''
            INSERT INTO herramienta (nombre, tipo, stock_almacen, propietario, observaciones)
            VALUES (%s, %s, %s, NULL, %s)
            ON CONFLICT (nombre) DO UPDATE SET
                tipo=EXCLUDED.tipo, stock_almacen=COALESCE(herramienta.stock_almacen,0)+EXCLUDED.stock_almacen,
                propietario=NULL, updated_at=NOW()
        ''', (nombre_almacen, tipo_almacen, cantidad,
              f'Traspasada desde herramienta personal de {propietario or "personal"}'))
        restante = disponibles - cantidad
        if restante:
            cur.execute('UPDATE herramienta_personal SET articulo=%s WHERE id=%s',
                        (f'{restante} {nombre_almacen}', pid))
        else:
            cur.execute('DELETE FROM herramienta_personal WHERE id=%s', (pid,))
        conn.commit(); cur.close(); conn.close()
        try:
            notify_supervisors(
                f'📦 *Traspaso herramienta personal → almacén*\\n'
                f'🔧 {nombre_almacen}\\n👷 Propietario anterior: {propietario or "Sin especificar"}\\n'
                f'➕ Stock almacén: +{cantidad} ud.'
            )
        except Exception as _e:
            print(f'Notif traspaso personal: {_e}')
    except Exception as e:
        if conn:
            try: conn.rollback()
            except Exception: pass
        print(f'Error traspaso herramienta personal: {e}')
        if conn:
            try: conn.close()
            except Exception: pass
    return redirect('/herramienta')


@app.route('/herramienta')
def web_herramienta():
    conn = get_db(); cur = conn.cursor()
    cur.execute("SELECT id, nombre, tipo, stock_almacen, observaciones FROM herramienta ORDER BY tipo, nombre")
    items = cur.fetchall()
    cur.execute("""
        SELECT ho.id, h.nombre, ho.nombre_operario, ho.obra, ho.fecha_alta
        FROM herramienta_obra ho
        JOIN herramienta h ON h.id = ho.herramienta_id
        WHERE ho.activo = true
        ORDER BY ho.fecha_alta DESC
    """)
    en_obra = cur.fetchall()
    cur.execute("""
        SELECT hp.id, hp.articulo, hp.propietario, hp.tipo
        FROM herramienta_personal hp
        ORDER BY hp.propietario, hp.articulo
    """)
    personal = cur.fetchall()
    cur.close(); conn.close()

    def _fila_almacen(i):
        accion_personal = (
            f"<a href='/herramienta/asignar_personal/{i[0]}' style='background:#5c3a1a;color:white;border-radius:6px;padding:5px 8px;text-decoration:none;margin-right:6px;font-size:11px'>👷→ Personal</a>"
            if (i[3] or 0) > 0 else ''
        )
        return (
            f"<tr><td>{i[1]}</td><td><span class='tag tag-{(i[2] or '').lower()}'>{i[2]}</span></td><td style='text-align:center'><b>{i[3]}</b></td><td>{i[4] or ''}</td>"
            f"<td style='white-space:nowrap'>{accion_personal}<a href='/herramienta/editar/{i[0]}' style='margin-right:8px'>✏️</a><a href='/herramienta/borrar/{i[0]}' onclick=\"return confirm('¿Eliminar herramienta? Si tiene unidades en obra no se podrá.')\">🗑️</a></td></tr>"
        )
    filas_almacen = ''.join(_fila_almacen(i) for i in items)
    filas_obra = "".join(
        f"<tr><td>{o[1]}</td><td>{nombre_operario(o[2]) if o[2] else ''}</td><td>{o[3]}</td><td>{str(o[4])[:10]}</td>"
        f"<td style='white-space:nowrap'><a href='/herramienta/editar_obra/{o[0]}' style='margin-right:8px'>✏️</a><a href='/herramienta/baja_obra/{o[0]}' onclick='return confirm(\"¿Confirmar baja?\")'>🔙 Baja</a></td></tr>"
        for o in en_obra
    )
    def _fila_personal(p):
        pid, articulo, propietario, tipo = p
        import re as _re_personal_row
        m_qty = _re_personal_row.match(r'^\s*(\d+)\s+(.+?)\s*$', articulo or '')
        disponibles = int(m_qty.group(1)) if m_qty else 1
        cantidad = (
            f"<input name='qty' type='number' min='1' max='{disponibles}' value='1' style='width:46px;padding:4px;margin-right:4px' title='Unidades a traspasar'>"
            if disponibles > 1 else "<input type='hidden' name='qty' value='1'>"
        )
        accion = (
            f"<form method='POST' action='/herramienta/traspasar_personal/{pid}' style='display:inline'>"
            f"{cantidad}<button type='submit' style='background:#2e7d32;color:white;border:0;border-radius:6px;padding:5px 9px;cursor:pointer;font-size:11px' "
            f"onclick=\"return confirm('¿Traspasar unidades de {articulo} de {propietario or 'personal'} al almacén?')\">📦→ Almacén</button></form>"
        )
        return f"<tr><td>{articulo}</td><td>{propietario or ''}</td><td>{tipo or ''}</td><td>{accion}</td></tr>"
    filas_pers = ''.join(_fila_personal(p) for p in personal)

    return f"""<!DOCTYPE html><html><head><meta charset='utf-8'><title>Herramienta — Instapalma</title>
    <style>{CSS_BASE}
    .tabs{{display:flex;gap:8px;margin:16px 0}}
    .tab{{padding:8px 18px;border-radius:20px;background:#eee;cursor:pointer;font-weight:600;font-size:13px;border:none}}
    .tab.active{{background:#1a3a5c;color:white}}
    .section{{display:none}}.section.active{{display:block}}
    table{{width:100%;border-collapse:collapse;font-size:13px}}
    th{{background:#1a3a5c;color:white;padding:8px;text-align:left}}
    td{{padding:7px 8px;border-bottom:1px solid #eee}}
    tr:hover td{{background:#f5f7ff}}
    .tag{{padding:2px 8px;border-radius:10px;font-size:11px;font-weight:700}}
    .tag-almacen{{background:#d4f0d4;color:#1a5c1a}}
    .tag-personal{{background:#d4e8f0;color:#1a3a5c}}
    .tag-epis{{background:#f0ecd4;color:#5c4a1a}}
    .btn-add{{background:#1a3a5c;color:white;padding:9px 20px;border-radius:8px;border:none;font-weight:700;cursor:pointer;text-decoration:none;display:inline-block;margin-bottom:12px}}
    </style>
    <script>
    function showTab(t){{document.querySelectorAll('.section').forEach(s=>s.classList.remove('active'));document.querySelectorAll('.tab').forEach(b=>b.classList.remove('active'));document.getElementById(t).classList.add('active');event.target.classList.add('active');}}
    </script></head><body>
    <header><div><h1>🔧 Herramienta</h1><p>Instapalma</p></div></header>
    <div class='container'>
    <div class='tabs'>
      <button class='tab active' onclick='showTab("almacen")'>📦 Almacén ({len(items)})</button>
      <button class='tab' onclick='showTab("obra")'>🏗️ En Obra ({len(en_obra)})</button>
      <button class='tab' onclick='showTab("pers")'>👷 Personal ({len(personal)})</button>
      <a href='/herramienta/revisiones' class='tab' style='text-decoration:none'>📋 Revisiones</a>
      <a href='/admin/usuarios' class='btn-add' style='margin-left:8px;background:#555'>📱 Usuarios bot</a>
    </div>

    <div id='almacen' class='section active'>
      <a href='/herramienta/nuevo' class='btn-add'>+ Nueva herramienta</a>
      <a href='/herramienta/alta_obra' class='btn-add' style='margin-left:8px;background:#2e7d32'>📤 Alta en obra</a>
      <table><tr><th>Nombre</th><th>Tipo</th><th>Stock</th><th>Observaciones</th><th></th></tr>
      {filas_almacen if filas_almacen else "<tr><td colspan='5' style='text-align:center;color:#999'>Sin herramienta registrada</td></tr>"}
      </table>
    </div>

    <div id='obra' class='section'>
      <a href='/herramienta/devolucion' class='btn-add' style='background:#c0392b;margin-bottom:12px'>&#128257; Devolución a almacén</a>
      <table><tr><th>Herramienta</th><th>Operario</th><th>Obra</th><th>Fecha alta</th><th></th></tr>
      {filas_obra if filas_obra else "<tr><td colspan='5' style='text-align:center;color:#999'>Nada en obra ahora mismo</td></tr>"}
      </table>
    </div>

    <div id='pers' class='section'>
      <table><tr><th>Herramienta / EPI</th><th>Operario</th><th>Descripción</th><th>Acción</th></tr>
      {filas_pers if filas_pers else "<tr><td colspan='4' style='text-align:center;color:#999'>Sin asignaciones personales</td></tr>"}
      </table>
    </div>

    <div style='margin-top:24px'>
      <a href='https://bot-production-66b8.up.railway.app/herramienta/pdf/todo' class='btn-add' style='background:#2d7a2d'>📄 PDF completo</a>
      <a href='https://bot-production-66b8.up.railway.app/herramienta/pdf/almacen' class='btn-add' style='background:#1a3a5c;margin-left:8px'>📦 PDF almacén</a>
      <a href='https://bot-production-66b8.up.railway.app/herramienta/pdf/obra' class='btn-add' style='background:#5c3a1a;margin-left:8px'>🏗️ PDF obra</a>
    </div>
    </div>
<div style='padding:8px 30px 20px'><a href='/' class='back'>🏠 Dashboard</a></div>
</body></html>"""


@app.route('/herramienta/nuevo', methods=['GET','POST'])
@app.route('/herramienta/nuevo', methods=['GET','POST'])
def web_herramienta_nuevo():
    return web_herramienta_form(mid=None)

@app.route('/herramienta/editar/<int:mid>', methods=['GET','POST'])
def web_herramienta_form(mid=None):
    from flask import request as req
    if req.method == 'POST':
        nombre  = req.form.get('nombre','').strip()
        tipo    = req.form.get('tipo','almacen').strip()
        stock   = int(req.form.get('stock_almacen', 1) or 1)
        obs     = req.form.get('observaciones','').strip()
        conn = get_db(); cur = conn.cursor()
        if mid:
            cur.execute("UPDATE herramienta SET nombre=%s, tipo=%s, stock_almacen=%s, observaciones=%s, updated_at=NOW() WHERE id=%s",
                (nombre, tipo, stock, obs, mid))
        else:
            cur.execute("INSERT INTO herramienta (nombre, tipo, stock_almacen, observaciones) VALUES (%s,%s,%s,%s) ON CONFLICT (nombre) DO UPDATE SET tipo=%s, stock_almacen=%s, observaciones=%s, updated_at=NOW()",
                (nombre, tipo, stock, obs, tipo, stock, obs))
        conn.commit(); cur.close(); conn.close()
        from flask import redirect
        return redirect('/herramienta')

    datos = {'nombre':'','tipo':'almacen','stock_almacen':1,'observaciones':''}
    if mid:
        conn = get_db(); cur = conn.cursor()
        cur.execute("SELECT nombre, tipo, stock_almacen, observaciones FROM herramienta WHERE id=%s", (mid,))
        r = cur.fetchone(); cur.close(); conn.close()
        if r: datos = {'nombre':r[0],'tipo':r[1],'stock_almacen':r[2],'observaciones':r[3] or ''}
    titulo = 'Editar herramienta' if mid else 'Nueva herramienta'
    return f"""<!DOCTYPE html><html><head><meta charset='utf-8'><title>{titulo}</title>
    <style>{CSS_BASE} label{{display:block;margin:12px 0 4px;font-size:13px;font-weight:600;color:#555}}
    input,select,textarea{{width:100%;padding:10px;border:1px solid #ddd;border-radius:8px;font-size:14px;box-sizing:border-box}}
    .btn{{background:#1a3a5c;color:white;padding:12px 28px;border:none;border-radius:8px;font-size:15px;font-weight:700;cursor:pointer;margin-top:16px}}</style></head><body>
    <header><div><h1>🔧 {titulo}</h1><p>Instapalma</p></div></header>
    <div style='max-width:500px;margin:30px auto;background:white;padding:28px;border-radius:12px;box-shadow:0 2px 8px rgba(0,0,0,.1)'>
    <form method='POST'>
    <label>Nombre</label><input name='nombre' value='{datos["nombre"]}' required>
    <label>Tipo</label>
    <select name='tipo'>
      <option value='almacen' {'selected' if datos["tipo"]=='almacen' else ''}>📦 Almacén (compartida)</option>
      <option value='personal' {'selected' if datos["tipo"]=='personal' else ''}>👷 Personal</option>
      <option value='epis' {'selected' if datos["tipo"]=='epis' else ''}>🦺 EPIs</option>
    </select>
    <label>Unidades en almacén</label><input name='stock_almacen' type='number' value='{datos["stock_almacen"]}' min='0'>
    <label>Observaciones</label><textarea name='observaciones' rows='3'>{datos["observaciones"]}</textarea>
    <button class='btn' type='submit'>Guardar</button>
    </form></div>
    <div style='padding:8px 30px 20px'><a href='/herramienta' class='back'>← Herramienta</a> &nbsp; <a href='/' class='back'>🏠 Dashboard</a></div></body></html>"""


@app.route('/herramienta/alta_obra', methods=['GET','POST'])
def web_alta_obra():
    from flask import request as req, redirect
    if req.method == 'POST':
        hid   = int(req.form.get('herramienta_id', 0))
        obra  = req.form.get('obra', '').strip()
        resp_ = req.form.get('responsable', '').strip()
        if not hid or not obra:
            return redirect('/herramienta')
        conn = get_db(); cur = conn.cursor()
        cur.execute('SELECT nombre, stock_almacen FROM herramienta WHERE id=%s', (hid,))
        row = cur.fetchone()
        if row and row[1] > 0:
            cur.execute('UPDATE herramienta SET stock_almacen = stock_almacen - 1, updated_at=NOW() WHERE id=%s', (hid,))
            cur.execute('INSERT INTO herramienta_obra (herramienta_id, herramienta_nombre, nombre_operario, obra, activo) VALUES (%s,%s,%s,%s,true)', (hid, row[0], resp_, obra))
            conn.commit()
            # Notificar al supervisor
            try:
                notify_supervisors(f"📤 *Alta herramienta en obra*\n🔧 {row[0]}\n🏗️ Obra: {obra}\n👷 Responsable: {resp_ or 'Sin especificar'}")
            except Exception as _e:
                print(f"Notif alta obra: {_e}")
        cur.close(); conn.close()
        return redirect('/herramienta')
    # GET — formulario
    conn = get_db(); cur = conn.cursor()
    cur.execute("SELECT id, nombre, stock_almacen FROM herramienta WHERE tipo='almacen' AND stock_almacen > 0 ORDER BY nombre")
    disponibles = cur.fetchall()
    cur.close(); conn.close()
    opciones = ''.join(f"<option value='{h[0]}'>{h[1]} (stock: {h[2]})</option>" for h in disponibles)
    return f"""<!DOCTYPE html><html><head><meta charset='utf-8'><title>Alta en Obra</title>
    <style>{CSS_BASE} form{{max-width:480px;margin:32px auto;background:white;padding:24px;border-radius:12px;box-shadow:0 2px 12px rgba(0,0,0,.1)}}
    label{{display:block;font-weight:600;margin-top:14px;margin-bottom:4px}}
    select,input{{width:100%;padding:9px 12px;border:1px solid #ccc;border-radius:8px;font-size:14px;box-sizing:border-box}}
    .btn{{background:#1a3a5c;color:white;padding:11px 24px;border:none;border-radius:8px;font-weight:700;cursor:pointer;width:100%;margin-top:18px;font-size:15px}}
    .back{{display:inline-block;margin-bottom:16px;color:#1a3a5c;text-decoration:none;font-weight:600}}
    </style></head><body><div class='container'>
    <a href='/herramienta' class='back'>← Volver</a>
    <form method='POST'>
    <h2>📤 Alta en Obra</h2>
    <label>Herramienta</label><select name='herramienta_id'>{opciones}</select>
    <label>Obra</label><input name='obra' placeholder='Nombre de la obra' required>
    <label>Responsable</label><input name='responsable' placeholder='Nombre del operario (opcional)'>
    <button class='btn' type='submit'>Asignar a obra</button>
    </form></div>
<div style='padding:8px 30px 20px'><a href='/' class='back'>🏠 Dashboard</a></div>
</body></html>"""

@app.route('/herramienta/editar_obra/<int:oid>', methods=['GET','POST'])
def web_editar_obra(oid):
    from flask import request as req, redirect
    conn = get_db(); cur = conn.cursor()
    if req.method == 'POST':
        obra        = req.form.get('obra','').strip()
        nombre_op   = req.form.get('nombre_operario','').strip()
        fecha_alta  = req.form.get('fecha_alta','').strip() or None
        cur.execute(
            'UPDATE herramienta_obra SET obra=%s, nombre_operario=%s, fecha_alta=COALESCE(%s::date, fecha_alta) WHERE id=%s',
            (obra, nombre_op, fecha_alta, oid)
        )
        conn.commit(); cur.close(); conn.close()
        return redirect('/herramienta#obra')
    cur.execute(
        'SELECT ho.id, h.nombre, ho.nombre_operario, ho.obra, ho.fecha_alta FROM herramienta_obra ho JOIN herramienta h ON h.id=ho.herramienta_id WHERE ho.id=%s',
        (oid,)
    )
    r = cur.fetchone(); cur.close(); conn.close()
    if not r: return 'No encontrado', 404
    oid_, nombre, nombre_op, obra, fecha_alta = r
    fecha_str = str(fecha_alta)[:10] if fecha_alta else ''
    return f"""<!DOCTYPE html><html><head><meta charset='utf-8'><title>Editar herramienta en obra</title>
    <style>{CSS_BASE} form{{max-width:420px;margin:32px auto;background:white;padding:28px;border-radius:12px;box-shadow:0 2px 12px rgba(0,0,0,.1)}}
    label{{display:block;font-weight:600;margin-top:14px;font-size:13px}} input{{width:100%;padding:9px;border:1px solid #ddd;border-radius:8px;font-size:14px;box-sizing:border-box;margin-top:4px}}
    .btn{{background:#1a3a5c;color:white;padding:11px 28px;border:none;border-radius:8px;font-weight:700;cursor:pointer;margin-top:20px;font-size:15px;width:100%}}</style></head><body>
    <header><div><h1>✏️ Editar en obra</h1><p>Instapalma</p></div></header>
    <div class='container'><form method='POST'>
    <p style='font-weight:700;font-size:16px'>{nombre}</p>
    <label>Obra / Ubicación<input name='obra' value='{obra}' required></label>
    <label>Responsable<input name='nombre_operario' value='{nombre_op or ''}'></label>
    <label>Fecha alta<input type='date' name='fecha_alta' value='{fecha_str}'></label>
    <button class='btn' type='submit'>💾 Guardar cambios</button>
    </form><p style='text-align:center;margin-top:16px'><a href='/herramienta'>← Herramienta</a> &nbsp; <a href='/'>🏠 Dashboard</a></p></div>
    </body></html>""" 



@app.route('/herramienta/devolucion', methods=['GET', 'POST'])
def web_devolucion():
    from flask import request as req2, redirect
    if req2.method == 'POST':
        oids = req2.form.getlist('oids')
        if oids:
            conn = get_db(); cur = conn.cursor()
            for oid in oids:
                try:
                    oid_int = int(oid)
                    cur.execute("SELECT herramienta_id FROM herramienta_obra WHERE id=%s", (oid_int,))
                    row = cur.fetchone()
                    if row:
                        cur.execute("UPDATE herramienta SET stock_almacen = stock_almacen + 1, updated_at=NOW() WHERE id=%s", (row[0],))
                        cur.execute("DELETE FROM herramienta_obra WHERE id=%s", (oid_int,))
                except Exception as e:
                    print(f"Error devolucion {oid}: {e}")
            conn.commit()
            try:
                notify_supervisors(f"📥 *Devolución herramienta al almacén*\n{len(oids)} unidad(es) devuelta(s)")
            except Exception as _e:
                print(f"Notif devolucion: {_e}")
            cur.close(); conn.close()
        return redirect('/herramienta')
    # GET: mostrar lista de herramienta en obra
    conn = get_db(); cur = conn.cursor()
    sql = ('SELECT ho.id, h.nombre, ho.nombre_operario, ho.obra, ho.fecha_alta::text'
           ' FROM herramienta_obra ho'
           ' JOIN herramienta h ON h.id = ho.herramienta_id'
           ' WHERE ho.activo = true'
           ' ORDER BY h.nombre, ho.nombre_operario')
    cur.execute(sql)
    en_obra = cur.fetchall()
    cur.close(); conn.close()
    def _fila(o):
        fecha = str(o[4])[:10] if o[4] else '-'
        operario = o[2] or '-'
        obra = o[3] or '-'
        return ('<tr>'
            '<td style="width:36px;text-align:center"><input type="checkbox" name="oids" value="%s" style="width:18px;height:18px;cursor:pointer"></td>'
            '<td><b>%s</b></td>'
            '<td>%s</td>'
            '<td>%s</td>'
            '<td>%s</td>'
            '</tr>') % (o[0], o[1], operario, obra, fecha)
    filas = ''.join(_fila(o) for o in en_obra)
    empty = '<tr><td colspan="5" style="text-align:center;color:#999;padding:20px">No hay herramienta en obra ahora mismo</td></tr>'
    css = CSS_BASE
    return ('<!DOCTYPE html><html><head><meta charset="utf-8"><title>Devolucion a almacen - Instapalma</title>'
        '<style>' + css +
        'table{width:100%;border-collapse:collapse;font-size:14px}'
        'th{background:#1a3a5c;color:white;padding:10px 8px;text-align:left}'
        'td{padding:9px 8px;border-bottom:1px solid #eee}'
        'tr:hover td{background:#f5f7ff}'
        'input[type=checkbox]{accent-color:#1a3a5c}'
        '.btn{background:#c0392b;color:white;padding:11px 28px;border-radius:8px;border:none;font-weight:700;cursor:pointer;font-size:15px}'
        '.btn-back{background:#eee;color:#333;padding:10px 18px;border-radius:8px;text-decoration:none;font-size:13px;display:inline-block;margin-right:12px}'
        '.sel-all{font-size:12px;color:#1a3a5c;cursor:pointer;text-decoration:underline;margin-left:12px}'
        '</style>'
        '<script>'
        'function toggleAll(cb){document.querySelectorAll("input[name=oids]").forEach(c=>c.checked=cb.checked)}'
        '</script>'
        '</head><body>'
        '<header><div><h1>Devolucion a Almacen</h1><p>Instapalma</p></div></header>'
        '<div class="container">'
        '<a href="/herramienta" class="btn-back">&#8592; Herramienta</a>'
        '<p style="color:#555;font-size:13px;margin:0 0 14px">Marca las herramientas que se devuelven al almacen y pulsa Confirmar.</p>'
        '<form method="POST">'
        '<table>'
        '<tr>'
        '<th style="width:36px"><input type="checkbox" onchange="toggleAll(this)" style="width:18px;height:18px;cursor:pointer" title="Seleccionar todo"></th>'
        '<th>Herramienta</th><th>Operario</th><th>Obra</th><th>Fecha alta</th>'
        '</tr>'
        + (filas if filas else empty) +
        '</table>'
        '<div style="margin-top:20px">'
        '<a href="/herramienta" class="btn-back">Cancelar</a>'
        '<button type="submit" class="btn" onclick="return confirm(\'Devolver las herramientas seleccionadas al almacen?\')">&#128257; Confirmar devolucion</button>'
        '</div>'
        '</form>'
        '<div style="padding:8px 30px 20px"><a href="/" class="back">🏠 Dashboard</a></div>'
        '</div></body></html>')

@app.route('/herramienta/baja_obra/<int:oid>')
def web_baja_obra(oid):
    """Devuelve la herramienta al almacén desde la web."""
    try:
        conn = get_db(); cur = conn.cursor()
        cur.execute("SELECT herramienta_id FROM herramienta_obra WHERE id=%s", (oid,))
        row = cur.fetchone()
        if row:
            cur.execute("SELECT h.nombre, ho.nombre_operario, ho.obra FROM herramienta h JOIN herramienta_obra ho ON h.id=ho.herramienta_id WHERE ho.id=%s", (oid,))
            info = cur.fetchone()
            cur.execute("UPDATE herramienta SET stock_almacen = stock_almacen + 1, updated_at=NOW() WHERE id=%s", (row[0],))
            cur.execute("DELETE FROM herramienta_obra WHERE id=%s", (oid,))
            conn.commit()
            if info:
                try:
                    notify_supervisors(f"📥 *Baja herramienta (vuelta al almacén)*\n🔧 {info[0]}\n👷 Operario: {info[1] or 'Sin especificar'}\n🏗️ Obra: {info[2] or 'Sin especificar'}")
                except Exception as _e:
                    print(f"Notif baja obra: {_e}")
        cur.close(); conn.close()
    except Exception as e:
        print(f"Error baja_obra web: {e}")
    from flask import redirect
    return redirect('/herramienta')




@app.route('/herramienta/borrar/<int:mid>')
def web_herramienta_borrar(mid):
    from flask import redirect
    conn = get_db(); cur = conn.cursor()
    # Comprobar si tiene unidades en obra antes de borrar
    cur.execute("SELECT COUNT(*) FROM herramienta_obra WHERE herramienta_id=%s", (mid,))
    en_obra = cur.fetchone()[0]
    if en_obra > 0:
        cur.close(); conn.close()
        return '<p style="font-family:sans-serif;padding:20px">No se puede eliminar: tiene %d unidad(es) en obra. Haz la baja primero.</p><a href="/herramienta">Volver</a>' % en_obra
    cur.execute("DELETE FROM herramienta WHERE id=%s", (mid,))
    conn.commit(); cur.close(); conn.close()
    return redirect('/herramienta')

@app.route('/herramienta/revisiones')
def web_revisiones():
    conn = get_db(); cur = conn.cursor()
    cur.execute('SELECT id, fecha, trabajador, resultado, observaciones FROM herramienta_revisiones ORDER BY fecha DESC, trabajador')
    revs = cur.fetchall()
    cur.close(); conn.close()
    def _row(r):
        tc = 'ok' if r[3]=='ok' else 'inc'
        tt = 'OK' if r[3]=='ok' else 'Incidencia'
        o  = r[4] or '-'
        return '<tr><td>%s</td><td>%s</td><td><span class="tag tag-%s">%s</span></td><td>%s</td><td><a href="/herramienta/revisiones/editar/%s">&#9999;</a> <a href="/herramienta/revisiones/borrar/%s" onclick="return confirm(\'Eliminar?\')">&#128465;</a></td></tr>' % (r[1], nombre_operario(r[2]), tc, tt, o, r[0], r[0])
    filas = ''.join(_row(r) for r in revs)
    empty = '<tr><td colspan="5" style="text-align:center;color:#999">Sin revisiones registradas</td></tr>'
    css = CSS_BASE
    return ('<!DOCTYPE html><html><head><meta charset="utf-8"><title>Revisiones - Instapalma</title><style>' + css +
        'table{width:100%;border-collapse:collapse;font-size:13px}th{background:#1a3a5c;color:white;padding:8px;text-align:left}td{padding:7px 8px;border-bottom:1px solid #eee}tr:hover td{background:#f5f7ff}.tag{padding:2px 10px;border-radius:10px;font-size:11px;font-weight:700}.tag-ok{background:#d4f0d4;color:#1a5c1a}.tag-inc{background:#fde8d8;color:#8b2500}.btn{background:#1a3a5c;color:white;padding:9px 20px;border-radius:8px;border:none;font-weight:700;cursor:pointer;text-decoration:none;display:inline-block;margin-bottom:14px}.btn-back{background:#eee;color:#333;padding:8px 16px;border-radius:8px;text-decoration:none;font-size:13px;display:inline-block;margin-bottom:14px}' +
        '</style></head><body><header><div><h1>Revisiones de Herramienta</h1><p>Instapalma</p></div></header><div class="container">' +
        '<a href="/herramienta" class="btn-back">&#8592; Herramienta</a>' +
        '<a href="/herramienta/revisiones/nueva" class="btn" style="margin-left:10px">+ Nueva revision</a>' +
        '<table><tr><th>Fecha</th><th>Trabajador</th><th>Resultado</th><th>Observaciones</th><th></th></tr>' +
        (filas if filas else empty) +
        '</table></div>'
        '<div style="padding:8px 30px 20px"><a href="/" class="back">🏠 Dashboard</a></div>'
        '</body></html>')

@app.route('/herramienta/revisiones/nueva', methods=['GET','POST'])
@app.route('/herramienta/revisiones/editar/<int:rid>', methods=['GET','POST'])
def web_revision_form(rid=None):
    from flask import request as req2, redirect
    import datetime
    if req2.method == 'POST':
        fecha  = req2.form.get('fecha','').strip()
        trab   = req2.form.get('trabajador','').strip()
        result = req2.form.get('resultado','ok').strip()
        obs    = req2.form.get('observaciones','').strip()
        conn = get_db(); cur = conn.cursor()
        if rid:
            cur.execute('UPDATE herramienta_revisiones SET fecha=%s, trabajador=%s, resultado=%s, observaciones=%s WHERE id=%s', (fecha, trab, result, obs, rid))
        else:
            cur.execute('INSERT INTO herramienta_revisiones (fecha, trabajador, resultado, observaciones) VALUES (%s,%s,%s,%s)', (fecha, trab, result, obs))
        conn.commit(); cur.close(); conn.close()
        return redirect('/herramienta/revisiones')
    datos = {'fecha': str(datetime.date.today()), 'trabajador':'', 'resultado':'ok', 'observaciones':''}
    if rid:
        conn = get_db(); cur = conn.cursor()
        cur.execute('SELECT fecha, trabajador, resultado, observaciones FROM herramienta_revisiones WHERE id=%s', (rid,))
        r = cur.fetchone(); cur.close(); conn.close()
        if r: datos = {'fecha': str(r[0]), 'trabajador': r[1], 'resultado': r[2], 'observaciones': r[3] or ''}
    titulo = 'Editar revision' if rid else 'Nueva revision'
    sel_ok  = 'selected' if datos['resultado']=='ok' else ''
    sel_inc = 'selected' if datos['resultado']=='incidencia' else ''
    css = CSS_BASE
    return ('<!DOCTYPE html><html><head><meta charset="utf-8"><title>' + titulo + ' - Instapalma</title><style>' + css +
        '.form-group{margin-bottom:16px}label{display:block;font-weight:600;margin-bottom:4px;font-size:13px}input,select,textarea{width:100%;padding:9px 12px;border:1px solid #ccc;border-radius:8px;font-size:14px;box-sizing:border-box}textarea{height:100px;resize:vertical}.btn{background:#1a3a5c;color:white;padding:10px 28px;border-radius:8px;border:none;font-weight:700;cursor:pointer;font-size:15px}.btn-back{background:#eee;color:#333;padding:9px 18px;border-radius:8px;text-decoration:none;font-size:13px;display:inline-block;margin-right:10px}' +
        '</style></head><body><header><div><h1>' + titulo + '</h1><p>Instapalma</p></div></header><div class="container"><form method="POST">' +
        '<div class="form-group"><label>Fecha</label><input type="date" name="fecha" value="' + datos['fecha'] + '" required></div>' +
        '<div class="form-group"><label>Trabajador</label><input type="text" name="trabajador" value="' + datos['trabajador'] + '" placeholder="Nombre del trabajador" required></div>' +
        '<div class="form-group"><label>Resultado</label><select name="resultado"><option value="ok" ' + sel_ok + '>OK - Todo correcto</option><option value="incidencia" ' + sel_inc + '>Incidencia</option></select></div>' +
        '<div class="form-group"><label>Observaciones</label><textarea name="observaciones" placeholder="Herramienta faltante, estado, incidencias...">' + datos['observaciones'] + '</textarea></div>' +
        '<a href="/herramienta/revisiones" class="btn-back">Cancelar</a>' +
        '<button type="submit" class="btn">Guardar</button>' +
        '</form></div>'
        '<div style="padding:8px 30px 20px"><a href="/" class="back">🏠 Dashboard</a></div>'
        '</body></html>')

@app.route('/herramienta/revisiones/borrar/<int:rid>')
def web_revision_borrar(rid):
    from flask import redirect
    conn = get_db(); cur = conn.cursor()
    cur.execute('DELETE FROM herramienta_revisiones WHERE id=%s', (rid,))
    conn.commit(); cur.close(); conn.close()
    return redirect('/herramienta/revisiones')


@app.route('/admin/usuarios')
def admin_usuarios():
    conn = get_db(); cur = conn.cursor()
    cur.execute("""
        SELECT numero, paso, updated_at
        FROM conversaciones_db
        ORDER BY updated_at DESC
    """)
    rows = cur.fetchall()
    cur.close(); conn.close()

    def _nombre(num):
        limpio = num.replace('whatsapp:','').replace('+','').strip()
        return OPERARIOS.get(limpio, '—')

    def _tel(num):
        return num.replace('whatsapp:','').replace('+','').strip()

    filas = ''
    for r in rows:
        num = r[0]
        paso = r[1] or '—'
        updated = str(r[2])[:16] if r[2] else '—'
        nombre = _nombre(num)
        tel = _tel(num)
        conocido = '✅' if nombre != '—' else '❓'
        filas += (
            f"<tr>"
            f"<td>{conocido}</td>"
            f"<td><b>{nombre}</b></td>"
            f"<td style='font-family:monospace'>{tel}</td>"
            f"<td>{paso}</td>"
            f"<td>{updated}</td>"
            f"</tr>"
        )

    total = len(rows)
    conocidos = sum(1 for r in rows if _nombre(r[0]) != '—')
    desconocidos = total - conocidos

    return f'''<!DOCTYPE html>
<html><head><meta charset="utf-8"><title>Usuarios del bot — Instapalma</title>
<style>
{CSS_BASE}
body{{font-family:Arial,sans-serif;background:#f4f6f8;padding:20px}}
.card{{background:white;border-radius:12px;padding:20px;box-shadow:0 2px 8px rgba(0,0,0,.08);max-width:900px;margin:0 auto}}
h2{{color:#1a3a5c;margin-bottom:4px}}
.stats{{display:flex;gap:16px;margin-bottom:20px;flex-wrap:wrap}}
.stat{{background:#f0f4ff;border-radius:8px;padding:12px 20px;text-align:center}}
.stat b{{display:block;font-size:22px;color:#1a3a5c}}
.stat span{{font-size:12px;color:#666}}
table{{width:100%;border-collapse:collapse;font-size:13px}}
th{{background:#1a3a5c;color:white;padding:10px 8px;text-align:left}}
td{{padding:9px 8px;border-bottom:1px solid #eee}}
tr:hover td{{background:#f5f7ff}}
.btn-back{{background:#eee;color:#333;padding:9px 16px;border-radius:8px;text-decoration:none;font-size:13px;display:inline-block;margin-bottom:16px}}
</style></head>
<body>
<div class="card">
  <a href="/" class="btn-back">← Dashboard</a>
  <h2>📱 Usuarios del bot</h2>
  <p style="color:#666;font-size:13px;margin-bottom:16px">Teléfonos que han interactuado con el bot de WhatsApp</p>
  <div class="stats">
    <div class="stat"><b>{total}</b><span>Total</span></div>
    <div class="stat"><b>{conocidos}</b><span>Identificados</span></div>
    <div class="stat"><b style="color:#e67e22">{desconocidos}</b><span>Sin identificar</span></div>
  </div>
  <table>
    <tr><th></th><th>Nombre</th><th>Teléfono</th><th>Último paso</th><th>Última actividad</th></tr>
    {filas if filas else "<tr><td colspan='5' style='text-align:center;color:#999;padding:20px'>Sin registros</td></tr>"}
  </table>
</div>
<div style='padding:8px 30px 20px'><a href='/' class='back'>🏠 Dashboard</a></div>
</body></html>'''

@app.route('/herramienta/pdf/<modo>')
def web_herramienta_pdf(modo):
    """Genera y sirve PDF de herramienta: todo/almacen/obra/personal."""
    try:
        pdf_bytes = generar_pdf_herramienta(modo)
        from flask import Response
        return Response(pdf_bytes, mimetype='application/pdf',
            headers={'Content-Disposition': f'inline; filename="herramienta_{modo}.pdf"'})
    except Exception as e:
        return f"Error: {e}", 500

# ── Envío del informe operativo en PDF por WhatsApp (módulo independiente) ────
from informe_pdf import informe_pdf_bp
app.register_blueprint(informe_pdf_bp)

# ── Avisos por WhatsApp a trabajadores y clientes (módulo independiente) ─────
from avisos import avisos_bp
app.register_blueprint(avisos_bp)

# ── Plantillas de WhatsApp para avisos a clientes (Content API de Twilio) ────
from plantillas import plantillas_bp
app.register_blueprint(plantillas_bp)

# ── Endpoint MCP de solo lectura: partes, resúmenes y vehículos (MCP_TOKEN) ──
from mcp_server import crear_mcp_bp
app.register_blueprint(crear_mcp_bp(get_db, texto_devolucion_material, nombre_operario))

# ── Avisos de OT al operario y sus respuestas de cierre (app de OT de Claude) ──
try:
    import ot_respuestas as _ot_respuestas
    _ot_respuestas.asegurar_tablas()
except Exception as _e_ot_resp:
    print(f'Error creando tablas de avisos de OT: {_e_ot_resp}', flush=True)

# ── Agenda de Alberto por WhatsApp (tablero «Seguimiento operativo» de Claude) ──
try:
    import agenda_bot as _agenda_bot
    _agenda_bot.asegurar_tablas()
except Exception as _e_agenda_tablas:
    print(f'Error creando tablas de la agenda: {_e_agenda_tablas}', flush=True)

# ── Recordatorios de la agenda: hilo que se los envía a Alberto a su hora ──
try:
    import agenda_recordatorios as _agenda_recs
    _agenda_recs.iniciar()
except Exception as _e_agenda_recs:
    print(f'Error iniciando los recordatorios de la agenda: {_e_agenda_recs}', flush=True)

# ── Firma manual del cliente en los partes que el operario marca (enlace /firma/<token>) ──
try:
    import firma_cliente as _firma_cliente
    app.register_blueprint(_firma_cliente.crear_bp(get_db, notify_supervisors, nombre_operario,
                                                   al_firmar=enviar_parte_firmado))
    _firma_cliente.iniciar(get_db, notify_supervisors)
except Exception as _e_firma_ini:
    print(f'Error iniciando la firma del cliente: {_e_firma_ini}', flush=True)
