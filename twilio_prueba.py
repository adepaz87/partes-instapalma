"""
Pruebas de los números de Twilio, sin tocar lo que ya funciona.

  estado()            solo lectura: cuenta, números, remitentes de WhatsApp y uso de los últimos 7 días.
  prueba(origen, ...) envía UN WhatsApp de prueba desde el número `origen` a Alberto (y a nadie más).

No cambia ninguna configuración de Twilio ni el número que usa el bot (TWILIO_WA_NUMBER).
Nunca devuelve credenciales.
"""
import json
import os
import re
from collections import Counter
from datetime import datetime, timedelta, timezone

ALBERTO = '34690875940'
ERRORES = {
    '63016': 'ventana de 24 h cerrada: el destinatario debe escribir antes (o usar plantilla)',
    '63015': 'remitente de pruebas: el destinatario no está autorizado',
    '63007': 'el número no está dado de alta como remitente de WhatsApp',
    '63003': 'el destinatario no tiene WhatsApp',
    '63024': 'destinatario no válido',
    '63032': 'el usuario no puede recibir este mensaje (límite de Meta)',
    '63049': 'Meta no entregó el mensaje (calidad / marketing)',
    '21211': 'número de destino no válido',
    '21606': 'el número de origen no puede enviar por este canal',
}


def _client():
    from twilio.rest import Client
    return Client(os.environ.get('TWILIO_ACCOUNT_SID', ''), os.environ.get('TWILIO_AUTH_TOKEN', ''))


def _digitos(n):
    return re.sub(r'\D', '', str(n or ''))


def _host(url):
    """Solo esquema + host + ruta, sin parámetros (por si llevan algún token)."""
    if not url:
        return ''
    return re.sub(r'[?#].*$', '', str(url))


def _get_json(cl, url, params=None):
    r = cl.request('GET', url, params=params or {})
    if r.status_code >= 400:
        return {'_error': f'HTTP {r.status_code}'}
    try:
        return json.loads(r.text)
    except ValueError:
        return {'_error': 'respuesta no JSON'}


def _remitentes(cl):
    d = _get_json(cl, 'https://messaging.twilio.com/v2/Channels/Senders',
                  {'Channel': 'whatsapp', 'PageSize': 50})
    if '_error' in d:
        return [], d['_error']
    out = []
    for s in d.get('senders') or []:
        perfil = s.get('profile') or {}
        hooks = s.get('webhook') or {}
        out.append({
            'numero': '+' + _digitos(s.get('sender_id')),
            'estado': s.get('status'),
            'nombre': perfil.get('name'),
            'webhook': _host(hooks.get('callback_url')),
            'calidad': (s.get('properties') or {}).get('quality_rating'),
        })
    return out, None


def _uso(cl, numero, desde):
    """Mensajes de WhatsApp de los últimos días enviados desde / recibidos en `numero`."""
    wa = f'whatsapp:+{_digitos(numero)}'
    env = list(cl.messages.list(from_=wa, date_sent_after=desde, limit=200))
    rec = list(cl.messages.list(to=wa, date_sent_after=desde, limit=200))
    estados = Counter(str(m.status) for m in env)
    errores = Counter(str(m.error_code) for m in env if m.error_code)
    fechas = [m.date_sent for m in env + rec if m.date_sent]
    ultimo = max(fechas) if fechas else None
    return {
        'enviados': len(env), 'recibidos': len(rec),
        'estados_enviados': dict(estados),
        'errores': [{'codigo': c, 'veces': n, 'significado': ERRORES.get(c, '')} for c, n in errores.most_common(5)],
        'ultimo_mensaje': ultimo.isoformat() if ultimo else None,
    }


def estado(dias=7):
    cl = _client()
    sid = os.environ.get('TWILIO_ACCOUNT_SID', '')
    res = {'cuenta': {'sid_final': sid[-4:]},
           'numero_del_bot': os.environ.get('TWILIO_WA_NUMBER', 'whatsapp:+19784402048')}
    try:
        acc = cl.api.v2010.accounts(sid).fetch()
        res['cuenta'].update({'estado': acc.status, 'tipo': acc.type, 'nombre': acc.friendly_name})
    except Exception as e:
        res['cuenta']['error'] = str(e)[:200]
    try:
        b = cl.api.v2010.accounts(sid).balance.fetch()
        res['cuenta']['saldo'] = f'{b.balance} {b.currency}'
    except Exception as e:
        res['cuenta']['saldo_error'] = str(e)[:200]
    try:
        res['numeros'] = [{
            'numero': n.phone_number, 'nombre': n.friendly_name,
            'capacidades': {k: bool(v) for k, v in (n.capabilities or {}).items()},
            'sms_url': _host(n.sms_url), 'voice_url': _host(n.voice_url), 'estado': n.status,
        } for n in cl.incoming_phone_numbers.list(limit=50)]
    except Exception as e:
        res['numeros_error'] = str(e)[:200]
    rem, err = _remitentes(cl)
    res['whatsapp'] = rem
    if err:
        res['whatsapp_error'] = err
    desde = datetime.now(timezone.utc) - timedelta(days=int(dias))
    for r in rem:
        try:
            r['uso_%d_dias' % dias] = _uso(cl, r['numero'], desde)
        except Exception as e:
            r['uso_error'] = str(e)[:200]
    return res


def prueba(origen, texto=None):
    """Un WhatsApp de prueba desde `origen` SOLO a Alberto. Devuelve sid y estado tras unos segundos."""
    import time
    o = _digitos(origen)
    if len(o) < 8:
        raise ValueError('número de origen no válido')
    texto = (texto or '').strip()[:500] or (
        f'🧪 Prueba del número +{o} de Instapalma. Si te llega, responde a este chat con «OK».')
    cl = _client()
    msg = cl.messages.create(from_=f'whatsapp:+{o}', to=f'whatsapp:+{ALBERTO}', body=texto)
    res = {'sid': msg.sid, 'desde': f'+{o}', 'a': f'+{ALBERTO}', 'status': str(msg.status)}
    time.sleep(6)
    try:
        m = cl.messages(msg.sid).fetch()
        res['status'] = str(m.status)
        if m.error_code:
            c = str(m.error_code)
            res['error'] = {'codigo': c, 'significado': ERRORES.get(c, '')}
    except Exception as e:
        res['comprobacion_error'] = str(e)[:200]
    return res
