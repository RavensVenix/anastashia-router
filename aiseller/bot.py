#!/usr/bin/env python3
# t.me/naylieenyan
"""Bot Telegram penjualan akses 9router-pro + gateway QRIS GoPay (UI ringkas, 1 pesan/edit)."""
import json, os, re, hmac, secrets, time, threading, html, sqlite3, urllib.parse, urllib.request, urllib.error
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from datetime import datetime, timezone, timedelta

BASE = os.path.dirname(os.path.abspath(__file__))
CFG_PATH = os.path.join(BASE, 'config.json')
ORDERS_PATH = os.path.join(BASE, 'orders.json')
LOG_PATH = os.path.join(BASE, 'bot.log')
USERS_PATH = os.path.join(BASE, 'users.json')
ONLINE_WINDOW = timedelta(minutes=10)

TIER_ORDER = ['all', 'starter', 'plus', 'pro']


def log(m):
    try:
        with open(LOG_PATH, 'a') as f:
            f.write('%s [@naylieenyan] %s\n' % (time.strftime('%Y-%m-%d %H:%M:%S'), m))
    except Exception:
        pass


def cfg():
    with open(CFG_PATH, encoding='utf-8') as f:
        return json.load(f)


def load_orders():
    try:
        with open(ORDERS_PATH, encoding='utf-8') as f:
            return json.load(f)
    except Exception:
        return {}


def save_orders(o):
    with open(ORDERS_PATH, 'w', encoding='utf-8') as f:
        json.dump(o, f, indent=1)


def tg(method, payload, timeout=70):
    token = cfg()['bot_token']
    req = urllib.request.Request('https://api.telegram.org/bot%s/%s' % (token, method),
                                 data=json.dumps(payload).encode(),
                                 headers={'Content-Type': 'application/json'}, method='POST')
    try:
        with urllib.request.urlopen(req, timeout=timeout) as r:
            return json.loads(r.read() or b'{}')
    except Exception as e:
        log('tg %s err %s' % (method, e))
        return {'ok': False}


def router(method, path, body=None):
    c = cfg()
    req = urllib.request.Request(c['router_url'] + path,
                                 data=None if body is None else json.dumps(body).encode(),
                                 method=method,
                                 headers={'x-9r-cli-token': c['router_token'], 'Content-Type': 'application/json'})
    try:
        with urllib.request.urlopen(req, timeout=60) as r:
            return json.loads(r.read() or b'{}')
    except urllib.error.HTTPError as e:
        return {'error': e.code, 'body': e.read().decode('utf-8', 'replace')[:300]}
    except Exception as e:
        return {'error': str(e)[:200]}


def gopay(path, method='GET'):
    c = cfg().get('gateway') or {}
    if not c.get('url'):
        return {}
    req = urllib.request.Request(c['url'] + path, method=method, headers={'X-Api-Key': c.get('key', '')})
    try:
        with urllib.request.urlopen(req, timeout=30) as r:
            return json.loads(r.read() or b'{}')
    except Exception as e:
        log('gopay err %s' % str(e)[:150])
        return {}


def esc(s):
    return html.escape(str(s), quote=False)


def rupiah(n):
    return 'Rp' + '{:,}'.format(int(n)).replace(',', '.')


def pkg_by_id(pid):
    for p in cfg()['packages']:
        if p['id'] == pid:
            return p
    return None


def tier_rank(t):
    try:
        return TIER_ORDER.index(t)
    except ValueError:
        return 0


def models_for(p):
    """Model yang boleh dipakai paket ini (kumulatif sampai tier paket)."""
    tiers = cfg().get('model_tiers') or {}
    rank = tier_rank(p.get('tier', 'all'))
    out = []
    for t in TIER_ORDER[:rank + 1]:
        for m in tiers.get(t, []):
            if m not in out:
                out.append(m)
    return out


def short_model(mid):
    return mid.split('/')[-1]


def model_names(ms):
    seen, out = set(), []
    for m in ms:
        n = short_model(m)
        k = n.lower().replace('.', '-').replace('unsensored', 'uncensored')
        if k not in seen:
            seen.add(k)
            out.append(n)
    return out


def pkg_duration(p):
    if p['kind'] == 'unli':
        return '%s jam' % p['hours'] if p['hours'] < 24 else '%d hari' % (p['hours'] // 24)
    return '{:,}'.format(p['tokens']).replace(',', '.') + ' token'


def send(chat_id, text, kb=None, edit=None, parse='HTML'):
    payload = {'chat_id': chat_id, 'text': text, 'parse_mode': parse,
               'disable_web_page_preview': True}
    if kb is not None:
        payload['reply_markup'] = kb
    if edit:
        payload['message_id'] = edit
        r = tg('editMessageText', payload)
        if r.get('ok'):
            return edit
        return None
    r = tg('sendMessage', payload)
    return (r.get('result') or {}).get('message_id')


def is_owner(uid):
    return uid is not None and uid == cfg().get('owner_id')

def menu_kb(chat=None):
    rows = [[
        {'text': '📦 Daftar Paket', 'callback_data': 'list'},
        {'text': '🔑 Key Saya', 'callback_data': 'mykeys'}],
        [{'text': '🏆 Top Model', 'callback_data': 'top'}]]
    if is_owner(chat):
        rows.append([{'text': '🛠 Admin', 'callback_data': 'adm:menu'}])
    return {'inline_keyboard': rows}


def load_users():
    try:
        with open(USERS_PATH, encoding='utf-8') as f:
            return json.load(f)
    except Exception:
        return {}

def track_user(user):
    uid = user.get('id')
    if not uid:
        return
    try:
        now = datetime.now(timezone.utc).isoformat()
        with LOCK:
            users = load_users()
            key = str(uid)
            users[key] = {'first': users.get(key, {}).get('first', now), 'last': now}
            with open(USERS_PATH, 'w', encoding='utf-8') as f:
                json.dump(users, f)
    except Exception as e:
        log('track err %s' % str(e)[:150])

def router_requests_today():
    wita = timezone(timedelta(hours=8))
    start = datetime.now(wita).replace(hour=0, minute=0, second=0, microsecond=0)
    cutoff = start.astimezone(timezone.utc).strftime('%Y-%m-%dT%H:%M:%S.000Z')
    con = sqlite3.connect('file:%s?mode=ro' % cfg()['router_db'], uri=True, timeout=5)
    try:
        return con.execute('SELECT COUNT(*) FROM usageHistory WHERE timestamp >= ?', (cutoff,)).fetchone()[0]
    finally:
        con.close()

def bot_stats():
    now = datetime.now(timezone.utc)
    users = load_users()
    ids = set(users)
    try:
        ids |= {str(o['user_id']) for o in load_orders().values() if o.get('user_id')}
    except Exception as e:
        log('stat orders err %s' % str(e)[:150])
    online = 0
    for u in users.values():
        try:
            if now - datetime.fromisoformat(u['last']) <= ONLINE_WINDOW:
                online += 1
        except Exception:
            pass
    try:
        req = router_requests_today()
    except Exception as e:
        log('stat req err %s' % str(e)[:150])
        req = 0
    return len(ids), online, req

def view_menu(chat, edit=None):
    c = cfg()
    n, on, req = bot_stats()
    stats = '♡ Terdaftar: %d\n♡ Online: %d\n♡ Request hari ini: %s' % (n, on, '{:,}'.format(req).replace(',', '.'))
    text = ('𓂃 ࣪˖ ִֶָ <b>%s</b> 𐙚\n\n%s\n\n%s\n\n୨୧ Silahkan pilih aksi dibawah yaa!'
            % (esc(c.get('shop_name', 'Naylie Shop')),
               esc(c.get('tagline', 'Menyediakan layanan AI untuk penggunaan vibecoding di setiap hari Anda ♡')),
               stats))
    send(chat, text, menu_kb(chat), edit=edit)


def view_packages(chat, edit=None):
    c = cfg()
    lines = ['📦 <b>Daftar Paket</b>']
    for group, label in (('unli', '🔓 Unli'), ('tokens', '🎟 Tokens')):
        ps = [p for p in c['packages'] if p['kind'] == group]
        if not ps:
            continue
        lines.append('')
        lines.append('<b>%s</b>' % label)
        for p in ps:
            lines.append('• %s — %s · %s' % (esc(p['name']), rupiah(p['price']), pkg_duration(p)))
    rows, row = [], []
    for p in c['packages']:
        row.append({'text': '%s · %s' % (p['name'], rupiah(p['price'])), 'callback_data': 'pkg:' + p['id']})
        if len(row) == 2:
            rows.append(row)
            row = []
    if row:
        rows.append(row)
    rows.append([{'text': '⬅️ Menu', 'callback_data': 'menu'}])
    send(chat, '\n'.join(lines), {'inline_keyboard': rows}, edit=edit)


def view_pkg_detail(chat, p, edit=None):
    ms = models_for(p)
    models = ', '.join(model_names(ms)) or '—'
    lines = ['<b>%s</b> — %s · %s' % (esc(p['name']), rupiah(p['price']), pkg_duration(p)),
             'FUP: %d RPM · %d concurrent' % (p['rpm'], p['concurrent']),
             '', '<b>Model (%d):</b> %s' % (len(model_names(ms)), esc(models))]
    kb = {'inline_keyboard': [
        [{'text': '💳 Beli sekarang', 'callback_data': 'order:' + p['id']}],
        [{'text': '⬅️ Daftar Paket', 'callback_data': 'list'}],
    ]}
    send(chat, '\n'.join(lines), kb, edit=edit)


def unique_key_name(user, p):
    base = (user.get('username') or str(user.get('id'))).replace('@', '')
    base = ''.join(ch for ch in base if ch.isalnum() or ch in '_-') or 'user'
    base = ('%s_%s' % (base, p['id']))[:40]
    r = router('GET', '/api/keys')
    names = {k.get('name', '').lower() for k in r.get('keys', [])} if isinstance(r, dict) else set()
    name = base
    i = 2
    while name.lower() in names:
        name = '%s-%d' % (base, i)
        i += 1
    return name


def issue_key(o, p):
    user = {'id': o['user_id'], 'username': o.get('username') or ''}
    name = unique_key_name(user, p)
    r = router('POST', '/api/keys', {'name': name})
    if 'key' not in r:
        log('create key failed %s' % json.dumps(r)[:200])
        return None, r
    kid, key = r['id'], r['key']
    upd = {'limits': {'rpm': p['rpm'], 'maxConcurrent': p['concurrent']}}
    if p['kind'] == 'unli':
        exp = datetime.now(timezone.utc) + timedelta(hours=p['hours'])
        upd['expiresAt'] = exp.isoformat()
    if p['kind'] == 'tokens':
        upd['quota'] = {'limit': p['tokens'], 'windowHours': 0, 'absolute': True}
    ms = models_for(p)
    if ms:
        upd['access'] = {'restricted': True, 'allow': ms}
    r2 = router('PUT', '/api/keys/%s' % kid, upd)
    if r2.get('error'):
        log('update key err %s' % json.dumps(r2)[:200])
    return {'id': kid, 'key': key, 'name': name, 'expires': upd.get('expiresAt'),
            'models': ms}, r2


def order_card(o, p, status='waiting'):
    ms = models_for(p)
    if status == 'waiting':
        lines = ['🧾 <b>Order #%s</b> — %s' % (o['id'], esc(p['name'])),
                 '%s · %s · %d RPM · %d concurrent' % (rupiah(o['price']), pkg_duration(p), p['rpm'], p['concurrent']),
                 '',
                 'Model: %s' % esc(', '.join(model_names(ms))),
                 '',
                 '💳 <a href="%s">Buka QRIS</a> (berlaku 5 menit)' % o.get('qris_url', ''),
                 '',
                 '<i>Key dikirim otomatis begitu pembayaran masuk.</i>']
        kb = {'inline_keyboard': [
            [{'text': '💳 Buka QRIS', 'url': o.get('qris_url', 'https://t.me')}],
            [{'text': '❌ Batalkan', 'callback_data': 'cancel:' + o['id']}]]}
        return '\n'.join(lines), kb
    if status == 'expired':
        return ('⏱ <b>Order #%s kedaluwarsa</b> — %s' % (o['id'], esc(p['name']))), \
               {'inline_keyboard': [[{'text': '🔄 Beli lagi', 'callback_data': 'order:' + p['id']}],
                                    [{'text': '⬅️ Menu', 'callback_data': 'menu'}]]}
    if status == 'rejected':
        return ('❌ <b>Order #%s ditolak admin</b>' % o['id']), \
               {'inline_keyboard': [[{'text': '⬅️ Menu', 'callback_data': 'menu'}]]}
    if status == 'cancelled':
        return ('♡ <b>Order #%s dibatalkan</b>\nJangan bayar QRIS sebelumnya ya sayang. Kalau sudah terlanjur bayar, kabari admin ya ♡' % o['id']), \
               {'inline_keyboard': [[{'text': '⬅️ Menu', 'callback_data': 'menu'}]]}
    return None, None


def key_card(o, p, k):
    c = cfg()
    ms = k.get('models') or models_for(p)
    lines = ['✅ <b>Lunas — key aktif</b> ♡',
             '<code>%s</code>' % esc(k['key']),
             '📦 %s · %s' % (esc(p['name']), pkg_duration(p) + (' · %d RPM · %d conc' % (p['rpm'], p['concurrent'])))]
    if k.get('expires'):
        lines.append('⏳ s/d %s UTC' % k['expires'][:16].replace('T', ' '))
    lines.append('Model: %s' % esc(', '.join(model_names(ms))))
    kb = {'inline_keyboard': [[{'text': '🌐 Base URL', 'url': c['public_base'] + '/v1'}],
                              [{'text': '🔑 Key Saya', 'callback_data': 'mykeys'},
                               {'text': '🏠 Menu', 'callback_data': 'menu'}]]}
    return '\n'.join(lines), kb


LOCK = threading.Lock()
CANCEL_STATES = ('cancelled', 'rejected')


def approve_kb(oid):
    return {'inline_keyboard': [[{'text': '✅ Approve', 'callback_data': 'ok:' + oid},
                                 {'text': '❌ Tolak', 'callback_data': 'no:' + oid}]]}


def user_tag(o):
    tag = '<a href="tg://user?id=%s">%s</a>' % (o['user_id'], esc(o.get('name') or o.get('username') or 'user'))
    return tag + (' · @%s' % esc(o['username']) if o.get('username') else '')


def order_report(oid, o, status):
    p = pkg_by_id(o['pkg'])
    head = '💰 <b>Order #%s</b> · %s · %s' % (oid, esc(p['name']) if p else esc(o['pkg']), rupiah(o['price']))
    return '\n'.join(x for x in [head, 'User: %s' % user_tag(o), status] if x)


def deliver(chat, text, kb=None, edit=None):
    if edit and send(chat, text, kb, edit=edit):
        return True
    return bool(send(chat, text, kb))


def report_admin(oid, o, status, chat=None, mid=None, kb=None):
    text = order_report(oid, o, status)
    if chat and mid:
        return deliver(chat, text, kb or {'inline_keyboard': []}, edit=mid)
    return deliver(cfg()['admin_id'], text, kb)


def update_order(oid, fields, allowed=None):
    with LOCK:
        orders = load_orders()
        o = orders.get(oid)
        if not o or (allowed and o.get('status') not in allowed):
            return None
        o.update(fields)
        save_orders(orders)
        return o


def approve_order(oid, chat=None, mid=None):
    with LOCK:
        orders = load_orders()
        o = orders.get(oid)
        if not o:
            return False
        done = o.get('status') == 'approved'
        if not done:
            p = pkg_by_id(o['pkg'])
            k, _ = issue_key(o, p)
            if k:
                o.update(status='approved', approved_at=datetime.now(timezone.utc).isoformat(), key_id=k['id'], key=k['key'], key_name=k.get('name'), expiresAt=k.get('expires'))
                save_orders(orders)
    if done:
        report_admin(oid, o, 'ℹ️ Order ini sudah diproses sebelumnya', chat, mid)
        return False
    if not k:
        log('approve gagal %s' % oid)
        report_admin(oid, o, '❌ Gagal membuat key di 9router-pro. Tekan Approve lagi.', chat, mid, approve_kb(oid))
        return False
    text, kb = key_card(o, p, k)
    sent = deliver(o.get('chat_id') or o['user_id'], text, kb, edit=o.get('msg_id') if o.get('chat_id') else None)
    log('approve %s terkirim=%s' % (oid, sent))
    report_admin(oid, o, '' if sent else '⚠️ Key dibuat tapi gagal dikirim ke user. Cek menu Admin → Semua Key', chat, mid)
    return True


def reject_order(oid, chat=None, mid=None):
    with LOCK:
        orders = load_orders()
        o = orders.get(oid)
        if not o:
            return False
        done = o.get('status') == 'approved'
        if not done:
            o['status'] = 'rejected'
            save_orders(orders)
    if done:
        report_admin(oid, o, 'ℹ️ Order ini sudah disetujui, tidak bisa ditolak', chat, mid)
        return False
    st = None
    if o.get('qris_id'):
        st = (gopay('/cancel-qris?qris_id=%s' % o['qris_id'], 'POST').get('data') or {}).get('status')
    text, kb = order_card(o, pkg_by_id(o['pkg']), 'rejected')
    sent = deliver(o.get('chat_id') or o['user_id'], text, kb, edit=o.get('msg_id') if o.get('chat_id') else None)
    status = '❌ Ditolak · user diberi tahu' if sent else '⚠️ Ditolak · gagal memberi tahu user'
    if st == 'PAID':
        status += '\n⚠️ QRIS sudah terbayar, cek dan refund manual'
    elif st not in ('CANCELLED', 'NOT_FOUND'):
        status += '\n⚠️ QRIS belum bisa dibatalkan di gateway, pembayaran masuk akan dilaporkan'
    report_admin(oid, o, status, chat, mid)
    log('reject %s terkirim=%s' % (oid, sent))
    return True


def notify_paid_after_cancel(oid, o):
    deliver(o.get('chat_id') or o['user_id'], '⚠️ Pembayaran order #%s masuk setelah dibatalkan. Admin akan memeriksanya dan mengabarimu.' % oid)
    report_admin(oid, o, '⚠️ Sudah dibayar setelah dibatalkan. Approve atau tolak?', None, None, approve_kb(oid))
    log('paid after cancel %s' % oid)


def on_paid(oid):
    with LOCK:
        orders = load_orders()
        o = orders.get(oid)
        if not o or o.get('status') in ('approved', 'paid_after_cancel', 'closed', 'expired'):
            return
        late = o.get('status') in CANCEL_STATES
        if late:
            o['status'] = 'paid_after_cancel'
            save_orders(orders)
    if late:
        notify_paid_after_cancel(oid, o)
    else:
        approve_order(oid)


def payment_watcher():
    while True:
        try:
            now = datetime.now(timezone.utc)
            for oid, o in list(load_orders().items()):
                if o.get('status') not in ('waiting_payment',) + CANCEL_STATES or not o.get('trx_id') or not o.get('created'):
                    continue
                exp = o.get('qris_expires')
                if exp and datetime.fromisoformat(exp.replace('Z', '+00:00')) < now:
                    if o['status'] in CANCEL_STATES:
                        update_order(oid, {'status': 'closed'}, CANCEL_STATES)
                        continue
                    o = update_order(oid, {'status': 'expired'}, ('waiting_payment',))
                    if o and o.get('chat_id') and o.get('msg_id'):
                        text, kb = order_card(o, pkg_by_id(o['pkg']), 'expired')
                        send(o['chat_id'], text, kb, edit=o['msg_id'])
                    continue
                q = urllib.parse.urlencode({'amount': int(o.get('pay_amount') or o['price']), 'trx_id': o['trx_id'], 'startTime': o['created']})
                if gopay('/check-payment?' + q).get('paid'):
                    on_paid(oid)
        except Exception as e:
            log('watcher err %s' % str(e)[:200])
        time.sleep(5)


def show_mykeys(chat, user, edit=None):
    r = router('GET', '/api/keys')
    keys = {k['id']: k for k in r.get('keys', [])} if isinstance(r, dict) and 'keys' in r else None
    if keys is not None:
        unlink_keys(lambda x: x not in keys)
    orders = load_orders()
    mine = [o for o in orders.values() if o['user_id'] == user.get('id') and o.get('key')]
    if not mine:
        return send(chat, '🔑 Kamu belum memiliki key!\nSilahkan beli paket nya terlebih dahulu ya ♡',
                    {'inline_keyboard': [[{'text': '📦 Daftar Paket', 'callback_data': 'list'}],
                                         [{'text': '⬅️ Menu', 'callback_data': 'menu'}]]}, edit=edit)
    keys = keys or {}
    base = cfg()['public_base'] + '/v1'
    lines = ['🔑 <b>Key kamu</b>']
    for o in sorted(mine, key=lambda x: x.get('created', ''), reverse=True)[:5]:
        k = keys.get(o['key_id']) or {}
        st = 'aktif' if k.get('isActive') else 'nonaktif'
        lines.append('')
        lines.append('<b>%s</b> · %s' % (esc(k.get('name') or o.get('key_name') or o['pkg']), st))
        lines.append('<code>%s</code>' % esc(o['key']))
        if o.get('expiresAt'):
            lines.append('⏳ s/d %s UTC' % o['expiresAt'][:16].replace('T', ' '))
    send(chat, '\n'.join(lines), {'inline_keyboard': [
        [{'text': '🌐 Base URL', 'url': base}],
        [{'text': '⬅️ Menu', 'callback_data': 'menu'}]]}, edit=edit)


ADM_PENDING = {}


def parse_iso(s):
    d = datetime.fromisoformat(s.replace('Z', '+00:00'))
    return d if d.tzinfo else d.replace(tzinfo=timezone.utc)


def fmt_exp(iso):
    return iso[:16].replace('T', ' ') + ' UTC' if iso else 'tanpa batas'


def admin_key(kid):
    r = router('GET', '/api/keys')
    if not isinstance(r, dict) or 'keys' not in r:
        return None
    return next((k for k in r['keys'] if k.get('id') == kid), None)


def unlink_keys(pred):
    try:
        orders = load_orders()
        hit = [o for o in orders.values() if o.get('key_id') and pred(o['key_id'])]
        for o in hit:
            o['key'] = None
            o['key_id'] = None
        if hit:
            save_orders(orders)
            log('%d key dilepas dari akun user' % len(hit))
    except Exception as e:
        log('unlink err %s' % str(e)[:200])


def admin_menu(chat, edit=None):
    send(chat, '୨୧ Pilih aksi dibawah ini ya sayang &lt;3', {'inline_keyboard': [
        [{'text': '📊 Reports', 'callback_data': 'adm:rep'}],
        [{'text': '🏆 Top → Pembeli aktif', 'callback_data': 'adm:topbc:buyers'}],
        [{'text': '🏆 Top → Semua user', 'callback_data': 'adm:topbc:users'}],
        [{'text': '📋 Semua Key', 'callback_data': 'adm:list'}],
        [{'text': '➕ Buat Key', 'callback_data': 'adm:new'}],
        [{'text': '⬅️ Menu', 'callback_data': 'menu'}]]}, edit=edit)


def admin_report_view(chat, edit=None):
    code, r = admin_reports()
    t, a = r['today'], r['all_time']
    lines = ['📊 <b>Reports</b> · %s' % r['today_date'], '']
    lines += ['<b>Hari ini</b>',
              '♡ Pendapatan: %s' % rupiah(t['revenue']),
              '♡ Transaksi: %d' % t['transactions'],
              '♡ Pembeli: %d' % t['buyers'], '']
    lines += ['<b>Total</b>',
              '♡ Pendapatan: %s' % rupiah(a['revenue']),
              '♡ Transaksi: %d' % a['transactions'],
              '♡ Pembeli: %d' % a['buyers'], '']
    if r['per_package_today']:
        lines.append('<b>Paket hari ini</b>')
        for x in r['per_package_today']:
            lines.append('• %s — %dx · %s' % (esc(x['name']), x['transactions'], rupiah(x['revenue'])))
        lines.append('')
    st = r['today_status']
    if st:
        lines.append('<b>Order hari ini</b>: ' + ' · '.join('%s %d' % (esc(k), v) for k, v in sorted(st.items())))
    lines.append('♡ Menunggu bayar / cek: %d' % r['pending_orders'])
    if r['manual_keys_all_time']:
        lines.append('♡ Key manual (tanpa bayar): %d' % r['manual_keys_all_time'])
    lines += ['', '<b>7 hari terakhir</b>']
    for d in r['last_7_days']:
        lines.append('%s · %s · %d trx · %d pembeli' % (d['date'][5:], rupiah(d['revenue']), d['transactions'], d['buyers']))
    kb = {'inline_keyboard': [
        [{'text': '🔄 Refresh', 'callback_data': 'adm:rep'}],
        [{'text': '⬅️ Admin', 'callback_data': 'adm:menu'}]]}
    send(chat, '\n'.join(lines), kb, edit=edit)


def admin_list(chat, edit=None):
    r = router('GET', '/api/keys')
    if not isinstance(r, dict) or 'keys' not in r:
        return send(chat, '⚠️ Gagal ambil data dari 9router-pro.',
                    {'inline_keyboard': [[{'text': '⬅️ Admin', 'callback_data': 'adm:menu'}]]}, edit=edit)
    ks = r['keys']
    rows = [[{'text': '%s · %s' % (k.get('name', '-'), 'aktif' if k.get('isActive') else 'nonaktif'),
              'callback_data': 'adm:k:' + k['id']}] for k in ks[:40]]
    rows.append([{'text': '⬅️ Admin', 'callback_data': 'adm:menu'}])
    head = '୨୧ <b>Semua Key</b> (%d)' % len(ks) if ks else '୨୧ Belum ada key.'
    send(chat, head, {'inline_keyboard': rows}, edit=edit)


def admin_new(chat, edit=None):
    rows = [[{'text': '%s · %s' % (p['name'], pkg_duration(p)), 'callback_data': 'adm:mk:' + p['id']}]
            for p in cfg()['packages']]
    rows.append([{'text': '⬅️ Admin', 'callback_data': 'adm:menu'}])
    send(chat, '୨୧ Pilih paket nya sayang', {'inline_keyboard': rows}, edit=edit)


def admin_make(chat, pid, edit=None):
    p = pkg_by_id(pid)
    if not p:
        return
    k, _ = issue_key({'user_id': chat, 'username': 'owner'}, p)
    if not k:
        return send(chat, '❌ Gagal membuat key di 9router-pro.', edit=edit)
    oid = str(int(time.time()))
    orders = load_orders()
    orders[oid] = {'id': oid, 'user_id': chat, 'username': 'owner', 'name': 'owner', 'pkg': p['id'],
                   'price': 0, 'status': 'approved', 'created': datetime.now(timezone.utc).isoformat(),
                   'chat_id': None, 'msg_id': None, 'key_id': k['id'], 'key': k['key'],
                   'key_name': k.get('name'), 'expiresAt': k.get('expires')}
    save_orders(orders)
    admin_detail(chat, k['id'], edit=edit)


def admin_detail(chat, kid, edit=None):
    k = admin_key(kid)
    if not k:
        return admin_list(chat, edit=edit)
    lim = k.get('limits') or {}
    allow = (k.get('access') or {}).get('allow') or []
    act = bool(k.get('isActive'))
    lines = ['🔑 <b>%s</b> · %s' % (esc(k.get('name', '-')), 'aktif' if act else 'nonaktif'),
             'Exp: %s' % fmt_exp(k.get('expiresAt')),
             'RPM: %s · Concurrent: %s' % (lim.get('rpm', '-'), lim.get('maxConcurrent', '-')),
             'Model: %d' % len(allow)]
    q = k.get('quota')
    if q:
        used = '{:,}'.format(int(k.get('quotaUsed') or 0)).replace(',', '.')
        total = '{:,}'.format(int(q.get('limit') or 0)).replace(',', '.')
        lines.append('Kuota: %s / %s token' % (used, total))
        acts = [[{'text': '➕ 10M token', 'callback_data': 'adm:quo:%s:10000000' % kid},
                 {'text': '➕ 30M token', 'callback_data': 'adm:quo:%s:30000000' % kid}]]
    else:
        acts = [[{'text': '⏱ +1 hari', 'callback_data': 'adm:ext:%s:24' % kid},
                 {'text': '⏱ +7 hari', 'callback_data': 'adm:ext:%s:168' % kid},
                 {'text': '⏱ +30 hari', 'callback_data': 'adm:ext:%s:720' % kid}]]
    rows = acts + [
        [{'text': '✏️ RPM', 'callback_data': 'adm:set:%s:rpm' % kid},
         {'text': '✏️ Concurrent', 'callback_data': 'adm:set:%s:maxConcurrent' % kid}],
        [{'text': '🔑 Lihat key', 'callback_data': 'adm:rev:' + kid},
         {'text': '⏸ Nonaktifkan' if act else '▶️ Aktifkan', 'callback_data': 'adm:tog:' + kid}],
        [{'text': '🗑 Hapus', 'callback_data': 'adm:del:' + kid}],
        [{'text': '⬅️ Semua Key', 'callback_data': 'adm:list'}]]
    send(chat, '\n'.join(lines), {'inline_keyboard': rows}, edit=edit)


def admin_extend(chat, kid, hours, mid):
    k = admin_key(kid)
    if k:
        now = datetime.now(timezone.utc)
        base = max(now, parse_iso(k['expiresAt'])) if k.get('expiresAt') else now
        r = router('PUT', '/api/keys/%s' % kid, {'expiresAt': (base + timedelta(hours=hours)).isoformat()})
        if r.get('error'):
            log('extend err %s' % json.dumps(r)[:200])
    admin_detail(chat, kid, edit=mid)


def admin_quota(chat, kid, amount, mid):
    k = admin_key(kid)
    if k:
        q = k.get('quota') or {}
        body = {'quota': {'limit': int(q.get('limit') or 0) + amount, 'windowHours': 0, 'absolute': True}}
        r = router('PUT', '/api/keys/%s' % kid, body)
        if r.get('error'):
            log('quota err %s' % json.dumps(r)[:200])
    admin_detail(chat, kid, edit=mid)


def admin_ask(chat, kid, field, mid):
    ADM_PENDING[chat] = {'kid': kid, 'field': field, 'mid': mid}
    send(chat, '✏️ Ketik angka baru untuk %s (contoh: 60):' % ('RPM' if field == 'rpm' else 'concurrent'),
         {'inline_keyboard': [[{'text': '⬅️ Batal', 'callback_data': 'adm:k:' + kid}]]}, edit=mid)


def admin_pending(chat, text):
    st = ADM_PENDING.get(chat)
    if not st or text.startswith('/'):
        return False
    ADM_PENDING.pop(chat, None)
    if not text.isdigit() or int(text) <= 0:
        send(chat, '❌ Harus angka lebih dari 0. Ulangi dari tombol Edit.')
        return True
    try:
        k = admin_key(st['kid'])
        if k:
            old = k.get('limits') or {}
            lim = {f: old[f] for f in ('rpm', 'maxConcurrent') if old.get(f) is not None}
            lim[st['field']] = int(text)
            r = router('PUT', '/api/keys/%s' % st['kid'], {'limits': lim})
            if r.get('error'):
                log('limits err %s' % json.dumps(r)[:200])
        admin_detail(chat, st['kid'], edit=st['mid'])
    except Exception as e:
        log('admin edit err %s' % str(e)[:200])
    return True


def admin_toggle(chat, kid, mid):
    k = admin_key(kid)
    if k:
        r = router('PUT', '/api/keys/%s' % kid, {'isActive': not k.get('isActive')})
        if r.get('error'):
            log('toggle err %s' % json.dumps(r)[:200])
    admin_detail(chat, kid, edit=mid)


def admin_reveal(chat, kid, mid):
    o = next((o for o in load_orders().values() if o.get('key_id') == kid and o.get('key')), None)
    kb = {'inline_keyboard': [[{'text': '⬅️ Detail', 'callback_data': 'adm:k:' + kid}]]}
    if not o:
        return send(chat, '🔒 Key ini tidak tersimpan di bot (dibuat langsung di 9router). Lihat di dashboard 9router.', kb, edit=mid)
    send(chat, '🔑 <code>%s</code>' % esc(o['key']), kb, edit=mid)


def admin_confirm_del(chat, kid, mid):
    send(chat, '୨୧ Yakin mau dihapus aja?',
         {'inline_keyboard': [[{'text': '✅ Ya, hapus', 'callback_data': 'adm:delok:' + kid}],
                              [{'text': '⬅️ Batal', 'callback_data': 'adm:k:' + kid}]]}, edit=mid)


def admin_delete(chat, kid, mid):
    r = router('DELETE', '/api/keys/%s' % kid)
    if r.get('error') and r.get('error') != 404:
        log('delete key err %s' % json.dumps(r)[:200])
        return admin_detail(chat, kid, edit=mid)
    unlink_keys(lambda x: x == kid)
    admin_list(chat, edit=mid)


def admin_callback(d, chat, mid):
    ADM_PENDING.pop(chat, None)
    p = d.split(':')
    try:
        if p[1] == 'topbc':
            top_broadcast_preview(chat, TOPBC_AUDIENCE_ADM.get(p[2], ''))
        elif d == 'adm:rep':
            admin_report_view(chat, edit=mid)
        elif d == 'adm:menu':
            admin_menu(chat, edit=mid)
        elif d == 'adm:list':
            admin_list(chat, edit=mid)
        elif d == 'adm:new':
            admin_new(chat, edit=mid)
        elif p[1] == 'mk':
            admin_make(chat, p[2], edit=mid)
        elif p[1] == 'k':
            admin_detail(chat, p[2], edit=mid)
        elif p[1] == 'ext':
            admin_extend(chat, p[2], int(p[3]), mid)
        elif p[1] == 'quo':
            admin_quota(chat, p[2], int(p[3]), mid)
        elif p[1] == 'set':
            admin_ask(chat, p[2], p[3], mid)
        elif p[1] == 'tog':
            admin_toggle(chat, p[2], mid)
        elif p[1] == 'rev':
            admin_reveal(chat, p[2], mid)
        elif p[1] == 'del':
            admin_confirm_del(chat, p[2], mid)
        elif p[1] == 'delok':
            admin_delete(chat, p[2], mid)
    except Exception as e:
        log('admin err %s' % str(e)[:200])


BCAST = {}
BCAST_LOCK = threading.Lock()
BCAST_TTL = 600
BCAST_MAX = 3000
BCAST_PAUSE = 0.05
BCAST_SYNC = False


def broadcast_recipients():
    keys = router_keys()
    if keys is None:
        return None
    now = datetime.now(timezone.utc)
    alive = set()
    for k in keys:
        if not k.get('isActive') or not k.get('id'):
            continue
        try:
            if k.get('expiresAt') and parse_iso(k['expiresAt']) <= now:
                continue
        except Exception:
            continue
        q = k.get('quota') or {}
        if q.get('limit') and float(k.get('quotaUsed') or 0) >= float(q['limit']):
            continue
        alive.add(k['id'])
    owner = cfg().get('owner_id')
    users = {}
    for o in load_orders().values():
        if o.get('status') != 'approved' or o.get('void') or o.get('key_id') not in alive:
            continue
        uid = o.get('user_id')
        if not isinstance(uid, int) or uid == owner:
            continue
        users.setdefault(uid, o.get('username') or '')
    return users


TOPBC_AUDIENCE = {'pembeli': 'buyers', 'semua': 'users'}
TOPBC_AUDIENCE_ADM = {'buyers': 'buyers', 'users': 'users'}
TOPBC_LABEL = {'buyers': 'pembeli dengan paket aktif', 'users': 'semua user yang pernah /start'}


def topbc_recipients(audience):
    if audience == 'buyers':
        return broadcast_recipients() or {}
    return starter_recipients()


def starter_recipients():
    owner = cfg().get('owner_id')
    out = {}
    for k in load_users():
        try:
            uid = int(k)
        except (TypeError, ValueError):
            continue
        if uid != owner:
            out[uid] = True
    return out


def bcast_edit_or_send(chat, text, mid=None, kb=None):
    if mid and send(chat, text, kb, edit=mid):
        return
    send(chat, text, kb)


def bcast_preview(chat, raw):
    parts = (raw or '').strip().split(None, 1)
    audience = TOPBC_AUDIENCE.get(parts[0].lower(), '') if parts else ''
    text = parts[1].strip() if len(parts) > 1 else ''
    if not audience or not text:
        return send(chat, '♡ Pakai: /broadcast pembeli isi pesan (pembeli paket aktif)\n♡ atau /broadcast semua isi pesan (semua user yang pernah /start)')
    if len(text) > BCAST_MAX:
        return send(chat, '♡ Pesan terlalu panjang, maksimal %d karakter.' % BCAST_MAX)
    if audience == 'buyers':
        if broadcast_recipients() is None:
            return send(chat, '⚠️ Router tidak bisa dihubungi, broadcast dibatalkan.')
    users = topbc_recipients(audience)
    if not users:
        return send(chat, '♡ Belum ada %s.' % TOPBC_LABEL[audience])
    token = secrets.token_urlsafe(9)
    now = time.time()
    with BCAST_LOCK:
        for t in [t for t, j in BCAST.items() if now - j['created'] > BCAST_TTL]:
            BCAST.pop(t, None)
    mid = send(chat, '\n'.join([
        '📣 <b>Preview broadcast</b>', '',
        '♡ Akan dikirim ke <b>%d</b> %s:' % (len(users), TOPBC_LABEL[audience]), '',
        esc(text)]),
        {'inline_keyboard': [[{'text': '✅ Kirim', 'callback_data': 'bc:go:' + token},
                              {'text': '❌ Batal', 'callback_data': 'bc:no:' + token}]]})
    with BCAST_LOCK:
        BCAST[token] = {'text': text, 'audience': audience, 'mid': mid, 'created': now}
    log('broadcast preview %s audience=%s n=%d' % (token, audience, len(users)))

def bcast_send(chat, mid, text, uids, background=True, raw=False, kb=None):
    if background and not BCAST_SYNC:
        threading.Thread(target=bcast_send, args=(chat, mid, text, uids, False, raw, kb), daemon=True).start()
        return
    body = text if raw else esc(text)
    ok_n = failed = 0
    for uid in uids:
        payload = {'chat_id': uid, 'text': body, 'parse_mode': 'HTML', 'disable_web_page_preview': True}
        if kb:
            payload['reply_markup'] = kb
        r = tg('sendMessage', payload)
        if r.get('ok'):
            ok_n += 1
        else:
            failed += 1
        time.sleep(BCAST_PAUSE)
    log('broadcast selesai: terkirim %d, gagal %d' % (ok_n, failed))
    bcast_edit_or_send(chat, '✅ <b>Broadcast selesai</b>\n♡ Terkirim: %d\n♡ Gagal: %d (user memblokir bot atau belum pernah /start)' % (ok_n, failed), mid)


def bcast_callback(d, chat, mid):
    _, action, token = d.split(':', 2)
    with BCAST_LOCK:
        job = BCAST.pop(token, None)
    if not job:
        return bcast_edit_or_send(chat, '♡ Broadcast ini sudah tidak aktif (sudah dikirim, dibatalkan, atau kadaluarsa).', mid)
    if time.time() - job['created'] > BCAST_TTL:
        return bcast_edit_or_send(chat, '⏱ Preview broadcast sudah kadaluarsa. Kirim /broadcast lagi ya.', mid)
    if action == 'no':
        log('broadcast dibatalkan %s' % token)
        return bcast_edit_or_send(chat, '♡ Broadcast dibatalkan.', mid)
    if action != 'go':
        return
    if job.get('kind') == 'top':
        uids = sorted(topbc_recipients(job.get('audience', 'users')))
        if not uids:
            return bcast_edit_or_send(chat, '♡ Belum ada user yang pernah memakai bot.', mid)
        try:
            text = top_broadcast_text()
        except Exception as e:
            log('top bc err %s' % str(e)[:150])
            return bcast_edit_or_send(chat, '⚠️ Data top model belum bisa dibaca, broadcast dibatalkan.', mid)
        if not text:
            return bcast_edit_or_send(chat, '♡ Belum ada request dalam 24 jam terakhir, broadcast dibatalkan.', mid)
        bcast_edit_or_send(chat, '📣 Mengirim Top Model ke <b>%d</b> user…' % len(uids), mid)
        return bcast_send(chat, mid, text, uids, raw=True, kb=TOP_BC_KB)
    audience = job.get('audience', 'buyers')
    if audience == 'buyers' and broadcast_recipients() is None:
        return bcast_edit_or_send(chat, '⚠️ Router tidak bisa dihubungi, broadcast dibatalkan.', mid)
    users = topbc_recipients(audience)
    if not users:
        return bcast_edit_or_send(chat, '♡ Tidak ada lagi %s.' % TOPBC_LABEL[audience], mid)
    bcast_edit_or_send(chat, '📣 Mengirim ke <b>%d</b> %s…' % (len(users), TOPBC_LABEL[audience]), mid)
    bcast_send(chat, mid, job['text'], sorted(users))



def handle_callback(cb):
    c = cfg()
    d = cb.get('data', '')
    cid = cb['id']
    msg = cb.get('message', {})
    chat = msg.get('chat', {}).get('id')
    mid = msg.get('message_id')
    user = cb.get('from', {})
    track_user(user)
    tg('answerCallbackQuery', {'callback_query_id': cid})

    if d.startswith('bc:'):
        if is_owner(user.get('id')):
            bcast_callback(d, chat, mid)
        return
    if d.startswith('adm:'):
        if is_owner(user.get('id')):
            admin_callback(d, chat, mid)
        return
    if d == 'top':
        top_view(chat, edit=mid)
        return
    if d == 'menu':
        view_menu(chat, edit=mid)
        return
    if d == 'buy' or d == 'list':
        view_packages(chat, edit=mid)
        return
    if d.startswith('pkg:'):
        p = pkg_by_id(d.split(':', 1)[1])
        if p:
            view_pkg_detail(chat, p, edit=mid)
        return
    if d.startswith('order:'):
        p = pkg_by_id(d.split(':', 1)[1])
        if not p:
            return
        started = datetime.now(timezone.utc)
        qr = gopay('/create-qris?amount=%d' % int(p['price'])).get('data') or {}
        if not qr.get('qris_id'):
            send(chat, '⚠️ QRIS belum bisa dibuat sekarang. Nominal ini mungkin sedang dipakai, coba lagi beberapa saat ya.',
                 {'inline_keyboard': [[{'text': '⬅️ Daftar Paket', 'callback_data': 'list'}]]}, edit=mid)
            return
        oid = str(int(time.time() * 1000))
        o = {
            'id': oid, 'user_id': user['id'], 'username': user.get('username', ''),
            'name': user.get('first_name', ''), 'pkg': p['id'], 'price': p['price'],
            'status': 'waiting_payment', 'created': started.isoformat(),
            'chat_id': chat, 'msg_id': mid, 'key_id': None, 'key': None,
            'qris_url': qr.get('qris_url'), 'qris_id': qr.get('qris_id'),
            'trx_id': qr.get('trx_id'), 'qris_expires': qr.get('expires_at'),
            'pay_amount': qr.get('amount') or p['price'],
        }
        with LOCK:
            orders = load_orders()
            orders[oid] = o
            save_orders(orders)
        text, kb = order_card(o, p, 'waiting')
        send(chat, text, kb, edit=mid)
        return
    if d.startswith('cancel:'):
        oid = d.split(':', 1)[1]
        o = load_orders().get(oid)
        if not o or o['user_id'] != user.get('id') or o.get('status') != 'waiting_payment':
            return
        st = (gopay('/cancel-qris?qris_id=%s' % o.get('qris_id'), 'POST').get('data') or {}).get('status')
        if st == 'PAID':
            on_paid(oid)
            return
        if st not in ('CANCELLED', 'NOT_FOUND'):
            send(chat, '⚠️ Pembatalan belum bisa diproses sekarang. Coba tekan Batalkan lagi sebentar lagi ya.')
            return
        o = update_order(oid, {'status': 'cancelled'}, ('waiting_payment',))
        if o:
            text, kb = order_card(o, pkg_by_id(o['pkg']), 'cancelled')
            send(chat, text, kb, edit=mid)
        return
    if d == 'mykeys':
        show_mykeys(chat, user, edit=mid)
        return
    if d.startswith('ok:') or d.startswith('no:'):
        if user.get('id') == c['admin_id']:
            oid = d.split(':', 1)[1]
            if d.startswith('ok:'):
                approve_order(oid, chat, mid)
            else:
                reject_order(oid, chat, mid)
        return


TOP_TTL = 30
TOP_ROWS = 10
TOP_LOCK = threading.Lock()
TOP_CACHE = {'at': 0.0, 'text': None}
TOP_BC_ROWS = 5
BULAN = ['Jan', 'Feb', 'Mar', 'Apr', 'Mei', 'Jun', 'Jul', 'Agu', 'Sep', 'Okt', 'Nov', 'Des']


def top_short(model):
    return (model or '?').split('/')[-1].lower().replace('unsensored', 'uncensored')


def compact_num(n):
    n = int(n)
    if n >= 1000000000:
        return '%.2fB' % (n / 1e9)
    if n >= 1000000:
        return '%.2fM' % (n / 1e6)
    if n >= 1000:
        return '%.1fK' % (n / 1e3)
    return str(n)


def top_aggregate():
    now = datetime.now(timezone.utc)
    since = (now - timedelta(hours=24)).strftime('%Y-%m-%dT%H:%M:%S.%f')[:-3] + 'Z'
    con = sqlite3.connect('file:%s?mode=ro' % cfg()['router_db'], uri=True, timeout=5)
    try:
        rows = con.execute(
            "SELECT model, COUNT(*), COALESCE(SUM(promptTokens), 0) + COALESCE(SUM(completionTokens), 0) "
            "FROM usageHistory WHERE timestamp >= ? AND status = 'ok' AND model IS NOT NULL GROUP BY model",
            (since,)).fetchall()
    finally:
        con.close()
    agg = {}
    for model, req, tok in rows:
        k = top_short(model)
        r, t = agg.get(k, (0, 0))
        agg[k] = (r + int(req), t + int(tok))
    ranked = sorted(agg.items(), key=lambda x: (-x[1][0], -x[1][1], x[0]))
    total_req = sum(r for r, _ in agg.values())
    total_tok = sum(t for _, t in agg.values())
    return ranked, len(agg), total_req, total_tok, now


def fmt_id(n):
    return '{:,}'.format(int(n)).replace(',', '.')


def top_table(ranked, n):
    lines = ['#  %-28s %8s %7s' % ('Model', 'Req', 'Token')]
    for i, (name, (r, t)) in enumerate(ranked[:n], 1):
        short = name if len(name) <= 28 else name[:27] + '…'
        lines.append('%-2d %-28s %8s %7s' % (i, esc(short), fmt_id(r), compact_num(t)))
    return '\n'.join(lines)


def top_models_text():
    ranked, models, total_req, total_tok, now = top_aggregate()
    wita = now.astimezone(timezone(timedelta(hours=8)))
    head = ['🏆 <b>Top Model — 24 Jam Terakhir</b>', '']
    if not ranked:
        return '\n'.join(head + ['♡ Belum ada request dalam 24 jam terakhir.'])
    head += ['♡ Total <b>%s</b> request · <b>%s</b> token' % (fmt_id(total_req), compact_num(total_tok)),
             '♡ Model aktif %d · update %s %s WITA' % (models, wita.day, BULAN[wita.month - 1] + ' ' + wita.strftime('%H:%M')), '']
    body = ['<pre>' + top_table(ranked, TOP_ROWS) + '</pre>']
    if len(ranked) > TOP_ROWS:
        body.append('<i>+%d model lainnya</i>' % (len(ranked) - TOP_ROWS))
    foot = ['', '୨୧ Diurutkan dari request terbanyak · token = input + output', 'Mau coba? ketik /paket ♡']
    return '\n'.join(head + body + foot)


def top_broadcast_text():
    ranked, models, total_req, total_tok, now = top_aggregate()
    if not ranked:
        return None
    shop = esc(cfg().get('shop_name', 'Naylie Shop'))
    head = ['📣 <b>Top Model Hari Ini</b> · %s' % shop,
            '♡ 24 jam terakhir · <b>%s</b> request · <b>%s</b> token' % (fmt_id(total_req), compact_num(total_tok)), '']
    body = ['<pre>' + top_table(ranked, TOP_BC_ROWS) + '</pre>']
    foot = ['', '♡ Pengen coba model favorit mereka? Cek paketnya ya ♡']
    return '\n'.join(head + body + foot)


TOP_KB = {'inline_keyboard': [
    [{'text': '📦 Daftar Paket', 'callback_data': 'list'}],
    [{'text': '⬅️ Menu', 'callback_data': 'menu'}]]}
TOP_BC_KB = {'inline_keyboard': [[{'text': '📦 Daftar Paket', 'callback_data': 'list'}]]}


def top_view(chat, edit=None):
    with TOP_LOCK:
        if TOP_CACHE['text'] is None or time.time() - TOP_CACHE['at'] > TOP_TTL:
            try:
                TOP_CACHE['text'] = top_models_text()
                TOP_CACHE['at'] = time.time()
            except Exception as e:
                log('top err %s' % str(e)[:150])
                return send(chat, '⚠️ Data top model belum bisa dibaca sekarang, coba lagi sebentar ya ♡',
                            {'inline_keyboard': [[{'text': '⬅️ Menu', 'callback_data': 'menu'}]]}, edit=edit)
        text = TOP_CACHE['text']
    if not send(chat, text, TOP_KB, edit=edit) and edit:
        send(chat, text, TOP_KB)


def top_broadcast_preview(chat, audience):
    if audience not in TOPBC_LABEL:
        return send(chat, '♡ Pakai: /topbc pembeli (pembeli paket aktif) atau /topbc semua (semua user yang pernah /start)')
    recipients = topbc_recipients(audience)
    if not recipients:
        return send(chat, '♡ Belum ada %s.' % TOPBC_LABEL[audience])
    try:
        text = top_broadcast_text()
    except Exception as e:
        log('top bc err %s' % str(e)[:150])
        return send(chat, '⚠️ Data top model belum bisa dibaca, broadcast dibatalkan.')
    if not text:
        return send(chat, '♡ Belum ada request dalam 24 jam terakhir, tidak ada yang dikirim.')
    token = secrets.token_urlsafe(9)
    now = time.time()
    with BCAST_LOCK:
        for t in [t for t, j in BCAST.items() if now - j['created'] > BCAST_TTL]:
            BCAST.pop(t, None)
    mid = send(chat, '\n'.join(['📣 <b>Preview broadcast Top Model</b>', '',
                                '♡ Akan dikirim ke <b>%d</b> %s:' % (len(recipients), TOPBC_LABEL[audience]), '',
                                text]),
               {'inline_keyboard': [[{'text': '✅ Kirim', 'callback_data': 'bc:go:' + token},
                                     {'text': '❌ Batal', 'callback_data': 'bc:no:' + token}]]})
    with BCAST_LOCK:
        BCAST[token] = {'kind': 'top', 'audience': audience, 'text': None, 'mid': mid, 'created': now}
    log('top broadcast preview %s audience=%s n=%d' % (token, audience, len(recipients)))


def handle_message(m):
    text = (m.get('text') or '').strip()
    chat = m.get('chat', {}).get('id')
    user = m.get('from', {})
    track_user(user)
    if is_owner(user.get('id')) and admin_pending(chat, text):
        return
    if text.startswith('/start') or text.startswith('/menu'):
        ADM_PENDING.pop(chat, None)
        view_menu(chat)
    elif text.startswith('/admin') and is_owner(user.get('id')):
        admin_menu(chat)
    elif text.startswith('/reports') and is_owner(user.get('id')):
        admin_report_view(chat)
    elif text.startswith('/broadcast') and is_owner(user.get('id')):
        bcast_preview(chat, text[len('/broadcast'):])
    elif text.split()[:1] == ['/topbc'] and is_owner(user.get('id')):
        parts = text.split()
        top_broadcast_preview(chat, TOPBC_AUDIENCE.get(parts[1].lower(), '') if len(parts) > 1 else '')
    elif text.split()[:1] == ['/top']:
        top_view(chat)
    elif text.startswith('/paket') or text.startswith('/list'):
        view_packages(chat)
    elif text.startswith('/key'):
        show_mykeys(chat, user)
    elif text.startswith('/help'):
        send(chat, '/start — menu\n/paket — daftar paket\n/key — key saya')


ADMIN_STARTED = time.time()
ADMIN_CFG_LOCK = threading.Lock()
ADMIN_LIVE = {'at': 0, 'models': set()}
APPROVABLE = ('waiting_payment', 'paid_after_cancel')
BLOCKED_PREFIX = ('kryzen/', 'nay/')
PKG_FIELDS = {
    'name': (str, 1, 40), 'price': (int, 1000, 1000000), 'hours': (int, 1, 8760),
    'tokens': (int, 1, 10 ** 10), 'rpm': (int, 1, 1000), 'concurrent': (int, 1, 100),
}


def save_cfg(c):
    tmp = CFG_PATH + '.tmp'
    fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    with os.fdopen(fd, 'w', encoding='utf-8') as f:
        json.dump(c, f, indent=2, ensure_ascii=False)
    os.replace(tmp, CFG_PATH)


def router_keys():
    r = router('GET', '/api/keys')
    return r['keys'] if isinstance(r, dict) and isinstance(r.get('keys'), list) else None


def live_models():
    if time.time() - ADMIN_LIVE['at'] > 60 or not ADMIN_LIVE['models']:
        r = router('GET', '/v1/models')
        ids = {m.get('id') for m in r.get('data', []) if isinstance(m, dict) and m.get('id')} if isinstance(r, dict) else set()
        if ids:
            ADMIN_LIVE.update(at=time.time(), models=ids)
    return ADMIN_LIVE['models']


def admin_status():
    reg, online, req = bot_stats()
    pending = sum(1 for o in load_orders().values() if o.get('status') in APPROVABLE)
    return 200, {'uptime_s': int(time.time() - ADMIN_STARTED), 'packages': len(cfg()['packages']),
                 'registered': reg, 'online': online, 'requests_today': req,
                 'pending_orders': pending, 'router_ok': bool(live_models())}


def admin_patch_package(pid, body):
    fields = {}
    for k, v in body.items():
        if k not in PKG_FIELDS:
            return 400, {'error': 'field tidak dikenal: %s' % k}
        typ, lo, hi = PKG_FIELDS[k]
        if typ is int:
            if isinstance(v, bool) or not isinstance(v, int) or not lo <= v <= hi:
                return 400, {'error': '%s harus angka %d-%d' % (k, lo, hi)}
        else:
            if not isinstance(v, str) or not lo <= len(v.strip()) <= hi:
                return 400, {'error': '%s harus teks %d-%d karakter' % (k, lo, hi)}
            v = v.strip()
        fields[k] = v
    if not fields:
        return 400, {'error': 'tidak ada field'}
    with ADMIN_CFG_LOCK:
        c = cfg()
        p = next((x for x in c['packages'] if x['id'] == pid), None)
        if not p:
            return 404, {'error': 'paket tidak ditemukan'}
        if ('hours' in fields and p['kind'] != 'unli') or ('tokens' in fields and p['kind'] != 'tokens'):
            return 400, {'error': 'field tidak cocok dengan jenis paket %s' % p['kind']}
        p.update(fields)
        save_cfg(c)
    log('admin paket %s %s' % (pid, json.dumps(fields, ensure_ascii=False)))
    return 200, p


def tier_effective(tier):
    tiers = cfg().get('model_tiers') or {}
    rank = tier_rank(tier)
    chain = TIER_ORDER[:rank + 1]
    own = list(tiers.get(tier, []))
    inherited = []
    for t in chain[:-1]:
        for m in tiers.get(t, []):
            if m not in own and m not in inherited:
                inherited.append(m)
    ids = []
    for t in chain:
        for m in tiers.get(t, []):
            if m not in ids:
                ids.append(m)
    return {'tier': tier, 'own': own, 'inherited': inherited,
            'total_ids': len(ids), 'total_names': len(model_names(ids))}


def admin_put_tier(tier, body):
    if tier not in TIER_ORDER:
        return 404, {'error': 'tier tidak dikenal'}
    models = body.get('models')
    if not isinstance(models, list) or len(models) > 60 or not all(isinstance(m, str) and m.strip() for m in models):
        return 400, {'error': 'models harus daftar teks'}
    clean = []
    for m in models:
        m = m.strip()
        if m.startswith(BLOCKED_PREFIX):
            return 400, {'error': 'model diblokir: %s' % m}
        if m not in clean:
            clean.append(m)
    live = live_models()
    if not live:
        return 503, {'error': 'router tidak bisa dihubungi, model belum bisa divalidasi'}
    bad = [m for m in clean if m not in live]
    if bad:
        return 400, {'error': 'model tidak ada di router', 'models': bad}
    with ADMIN_CFG_LOCK:
        c = cfg()
        c.setdefault('model_tiers', {})[tier] = clean
        save_cfg(c)
    log('admin tier %s = %d model' % (tier, len(clean)))
    return 200, {'tier': tier, 'models': clean}


def admin_orders(limit):
    rows = sorted(load_orders().values(), key=lambda o: o.get('created', ''), reverse=True)[:limit]
    out = []
    for o in rows:
        p = pkg_by_id(o.get('pkg'))
        out.append({'id': o['id'], 'user_id': o.get('user_id'), 'username': o.get('username') or '',
                    'name': o.get('name') or '', 'pkg': o.get('pkg'), 'pkg_name': p['name'] if p else o.get('pkg'),
                    'price': o.get('price'), 'status': o.get('status'), 'created': o.get('created'),
                    'key_name': o.get('key_name'), 'approvable': o.get('status') in APPROVABLE,
                    'rejectable': o.get('status') != 'approved'})
    return 200, out


def admin_order_action(oid, action):
    o = load_orders().get(oid)
    if not o:
        return 404, {'error': 'order tidak ditemukan'}
    if action == 'approve' and o.get('status') not in APPROVABLE:
        return 409, {'error': 'status %s tidak bisa di-approve' % o.get('status')}
    if action == 'reject' and o.get('status') == 'approved':
        return 409, {'error': 'order sudah approved'}
    ok = approve_order(oid) if action == 'approve' else reject_order(oid)
    log('admin order %s %s ok=%s' % (action, oid, bool(ok)))
    return 200, {'id': oid, 'ok': bool(ok)}


def admin_keys():
    keys = router_keys()
    if keys is None:
        return 503, {'error': 'router tidak bisa dihubungi'}
    out = []
    for k in keys:
        lim = k.get('limits') or {}
        q = k.get('quota') or {}
        out.append({'id': k.get('id'), 'name': k.get('name'), 'isActive': bool(k.get('isActive')),
                    'expiresAt': k.get('expiresAt'), 'rpm': lim.get('rpm'), 'concurrent': lim.get('maxConcurrent'),
                    'quota': q.get('limit'), 'quotaUsed': k.get('quotaUsed'),
                    'models': len((k.get('access') or {}).get('allow') or []),
                    'lastUsedAt': k.get('lastUsedAt'), 'masked': k.get('keyMasked')})
    return 200, out


def admin_create_key(body):
    p = pkg_by_id(body.get('pkg')) if isinstance(body.get('pkg'), str) else None
    if not p:
        return 400, {'error': 'paket tidak valid'}
    owner = cfg()['owner_id']
    k, _ = issue_key({'user_id': owner, 'username': 'owner'}, p)
    if not k:
        return 502, {'error': 'gagal membuat key di router'}
    oid = str(int(time.time() * 1000))
    with LOCK:
        orders = load_orders()
        orders[oid] = {'id': oid, 'user_id': owner, 'username': 'owner', 'name': 'owner', 'pkg': p['id'],
                       'price': 0, 'status': 'approved', 'created': datetime.now(timezone.utc).isoformat(),
                       'chat_id': None, 'msg_id': None, 'key_id': k['id'], 'key': k['key'],
                       'key_name': k.get('name'), 'expiresAt': k.get('expires')}
        save_orders(orders)
    log('admin key dibuat %s (%s)' % (k.get('name'), p['id']))
    return 200, {'id': k['id'], 'name': k['name'], 'key': k['key'], 'expires': k.get('expires')}


def admin_extend(kid, hours):
    if isinstance(hours, bool) or not isinstance(hours, int) or not 1 <= hours <= 8760:
        return 400, {'error': 'hours harus 1-8760'}
    keys = router_keys()
    if keys is None:
        return 503, {'error': 'router tidak bisa dihubungi'}
    k = next((x for x in keys if x.get('id') == kid), None)
    if not k:
        return 404, {'error': 'key tidak ditemukan'}
    if k.get('quota'):
        return 400, {'error': 'key kuota tidak memakai durasi'}
    now = datetime.now(timezone.utc)
    base = max(now, parse_iso(k['expiresAt'])) if k.get('expiresAt') else now
    new_exp = (base + timedelta(hours=hours)).isoformat()
    r = router('PUT', '/api/keys/%s' % kid, {'expiresAt': new_exp})
    if r.get('error'):
        return 502, {'error': 'gagal memperpanjang di router'}
    log('admin extend %s +%dh' % (k.get('name'), hours))
    return 200, {'id': kid, 'expiresAt': new_exp}


def admin_delete_key(kid):
    keys = router_keys()
    if keys is None:
        return 503, {'error': 'router tidak bisa dihubungi'}
    if not any(x.get('id') == kid for x in keys):
        return 404, {'error': 'key tidak ditemukan'}
    r = router('DELETE', '/api/keys/%s' % kid)
    if r.get('error') and r.get('error') != 404:
        return 502, {'error': 'gagal menghapus di router'}
    unlink_keys(lambda x: x == kid)
    log('admin key dihapus %s' % kid)
    return 200, {'id': kid, 'deleted': True}


WITA = timezone(timedelta(hours=8))


def order_day(o):
    ts = o.get('approved_at') or o.get('created')
    try:
        return parse_iso(ts).astimezone(WITA).date()
    except Exception:
        return None


def paid_orders():
    return [o for o in load_orders().values() if o.get('status') == 'approved' and int(o.get('price') or 0) > 0 and not o.get('void')]


def admin_reports():
    today = datetime.now(WITA).date()
    paid = paid_orders()
    all_orders = list(load_orders().values())
    today_paid = [o for o in paid if order_day(o) == today]
    pkg_names = {p['id']: p['name'] for p in cfg()['packages']}

    def summary(rows):
        return {'revenue': sum(int(o['price']) for o in rows), 'transactions': len(rows),
                'buyers': len({o.get('user_id') for o in rows})}

    per_pkg = {}
    for o in today_paid:
        e = per_pkg.setdefault(o.get('pkg'), {'pkg': o.get('pkg'), 'name': pkg_names.get(o.get('pkg'), o.get('pkg')), 'transactions': 0, 'revenue': 0})
        e['transactions'] += 1
        e['revenue'] += int(o['price'])

    days = []
    for i in range(6, -1, -1):
        d = today - timedelta(days=i)
        rows = [o for o in paid if order_day(o) == d]
        days.append({'date': d.isoformat(), **summary(rows)})

    status_today = {}
    for o in all_orders:
        if order_day(o) == today:
            st = o.get('status') or 'unknown'
            status_today[st] = status_today.get(st, 0) + 1

    return 200, {
        'today_date': today.isoformat(),
        'today': summary(today_paid),
        'all_time': summary(paid),
        'pending_orders': sum(1 for o in all_orders if o.get('status') in APPROVABLE),
        'today_status': status_today,
        'per_package_today': sorted(per_pkg.values(), key=lambda x: -x['revenue']),
        'last_7_days': days,
        'manual_keys_all_time': sum(1 for o in all_orders if int(o.get('price') or 0) == 0 and o.get('status') == 'approved'),
    }


def dispatch(method, path, query, body):
    if method == 'GET':
        if path == '/status':
            return admin_status()
        if path == '/packages':
            return 200, cfg()['packages']
        if path == '/tiers':
            return 200, cfg().get('model_tiers', {})
        if path == '/tiers/effective':
            return 200, [tier_effective(t) for t in TIER_ORDER]
        if path == '/reports':
            return admin_reports()
        if path == '/orders':
            try:
                limit = min(max(int(query.get('limit', ['30'])[0]), 1), 100)
            except ValueError:
                limit = 30
            return admin_orders(limit)
        if path == '/keys':
            return admin_keys()
    if method == 'POST' and path == '/keys':
        return admin_create_key(body)
    m = re.fullmatch(r'/packages/([a-z0-9]{1,20})', path)
    if method == 'PATCH' and m:
        return admin_patch_package(m.group(1), body)
    m = re.fullmatch(r'/tiers/([a-z]{1,10})', path)
    if method == 'PUT' and m:
        return admin_put_tier(m.group(1), body)
    m = re.fullmatch(r'/orders/([0-9]{1,20})/(approve|reject)', path)
    if method == 'POST' and m:
        return admin_order_action(m.group(1), m.group(2))
    m = re.fullmatch(r'/keys/([0-9a-f-]{36})/(extend|delete)', path)
    if method == 'POST' and m:
        if m.group(2) == 'delete':
            return admin_delete_key(m.group(1))
        return admin_extend(m.group(1), body.get('hours'))
    return 404, {'error': 'not found'}


class AdminHandler(BaseHTTPRequestHandler):
    server_version = 'aiseller'
    sys_version = ''

    def log_message(self, fmt, *args):
        return

    def _send(self, code, obj):
        data = json.dumps(obj, ensure_ascii=False).encode('utf-8')
        self.send_response(code)
        self.send_header('Content-Type', 'application/json')
        self.send_header('Content-Length', str(len(data)))
        self.end_headers()
        self.wfile.write(data)

    def _authorized(self):
        tok = str(cfg().get('admin_token') or '')
        got = self.headers.get('X-Bot-Admin-Token') or ''
        return bool(tok) and hmac.compare_digest(got.encode('utf-8'), tok.encode('utf-8'))

    def _handle(self, method):
        if not self._authorized():
            return self._send(401, {'error': 'unauthorized'})
        n = int(self.headers.get('Content-Length') or 0)
        if n > 65536:
            return self._send(413, {'error': 'body terlalu besar'})
        body = {}
        if n:
            try:
                body = json.loads(self.rfile.read(n) or b'{}')
            except Exception:
                return self._send(400, {'error': 'json tidak valid'})
        if not isinstance(body, dict):
            return self._send(400, {'error': 'body harus objek'})
        u = urllib.parse.urlsplit(self.path)
        try:
            code, out = dispatch(method, u.path, urllib.parse.parse_qs(u.query), body)
        except Exception as e:
            log('admin err %s' % str(e)[:200])
            code, out = 500, {'error': 'internal error'}
        self._send(code, out)

    def do_GET(self):
        self._handle('GET')

    def do_POST(self):
        self._handle('POST')

    def do_PUT(self):
        self._handle('PUT')

    def do_PATCH(self):
        self._handle('PATCH')


def admin_server():
    c = cfg()
    if not c.get('admin_token'):
        log('admin panel nonaktif: admin_token kosong')
        return
    port = int(c.get('admin_port', 8799))
    try:
        srv = ThreadingHTTPServer(('127.0.0.1', port), AdminHandler)
    except Exception as e:
        log('admin bind err %s' % str(e)[:200])
        return
    log('admin panel listen 127.0.0.1:%d' % port)
    srv.serve_forever()


OFFSET_PATH = os.path.join(BASE, 'offset.json')


def load_offset():
    try:
        with open(OFFSET_PATH, encoding='utf-8') as f:
            return int(json.load(f)['offset'])
    except Exception:
        return None


def save_offset(value):
    tmp = OFFSET_PATH + '.tmp'
    with open(tmp, 'w', encoding='utf-8') as f:
        json.dump({'offset': value}, f)
    os.replace(tmp, OFFSET_PATH)


def main():
    tg('setMyCommands', {'commands': [
        {'command': 'start', 'description': 'Menu utama'},
        {'command': 'paket', 'description': 'Daftar paket'},
        {'command': 'key', 'description': 'Key saya'},
        {'command': 'top', 'description': 'Top model 24 jam'},
        {'command': 'help', 'description': 'Bantuan'},
    ]})
    threading.Thread(target=payment_watcher, daemon=True).start()
    threading.Thread(target=admin_server, daemon=True).start()
    log('bot start v2')
    offset = load_offset()
    if offset is None:
        last = tg('getUpdates', {'offset': -1, 'timeout': 0}, timeout=20).get('result') or []
        offset = last[-1]['update_id'] + 1 if last else 0
        save_offset(offset)
        log('offset awal %d (antrean lama dilewati)' % offset)
    while True:
        try:
            r = tg('getUpdates', {'offset': offset, 'timeout': 50, 'allowed_updates': ['message', 'callback_query']}, timeout=70)
            if not r.get('ok'):
                time.sleep(3)
                continue
            batch = r.get('result', [])
            for u in batch:
                offset = u['update_id'] + 1
                try:
                    if 'callback_query' in u:
                        handle_callback(u['callback_query'])
                    elif 'message' in u:
                        handle_message(u['message'])
                except Exception as e:
                    log('handler err %s' % str(e)[:200])
            if batch:
                save_offset(offset)
        except Exception as e:
            log('loop err %s' % str(e)[:200])
            time.sleep(3)


if __name__ == '__main__':
    main()
