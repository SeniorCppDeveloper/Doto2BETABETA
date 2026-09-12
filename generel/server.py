import socket
import threading
import json
import random
import sys

HOST = '0.0.0.0'
PORT = 5555

clients = {}
lock = threading.Lock()
next_id = 1

KILL_BONUS_HP = 20
KILL_BONUS_DAMAGE = 0.05
DEATH_PENALTY_HP = 10
DEATH_PENALTY_DAMAGE = 0.03


def broadcast(data, exclude=None):
    msg = (json.dumps(data) + '\n').encode('utf-8')
    with lock:
        for cid, c in list(clients.items()):
            if cid == exclude:
                continue
            try:
                c['socket'].sendall(msg)
            except Exception:
                pass


def send_to(cid, data):
    msg = (json.dumps(data) + '\n').encode('utf-8')
    with lock:
        c = clients.get(cid)
        if c:
            try:
                c['socket'].sendall(msg)
            except Exception:
                pass


def handle_client(sock, cid):
    buffer = b''
    try:
        while True:
            data = sock.recv(4096)
            if not data:
                break
            buffer += data
            while b'\n' in buffer:
                line, buffer = buffer.split(b'\n', 1)
                if not line.strip():
                    continue
                try:
                    msg = json.loads(line.decode('utf-8'))
                except Exception:
                    continue
                process_message(cid, msg)
    except Exception as e:
        print(f"[client {cid}] error: {e}")
    finally:
        with lock:
            if cid in clients:
                name = clients[cid]['name']
                del clients[cid]
                print(f"[server] {name} disconnected")
                broadcast({'type': 'player_left', 'id': cid})
        try:
            sock.close()
        except Exception:
            pass


def process_message(cid, msg):
    mtype = msg.get('type')

    if mtype == 'join':
        name = msg.get('name', f'Player{cid}')
        char = msg.get('char', 'Tinker')
        with lock:
            clients[cid]['name'] = name
            clients[cid]['char'] = char
            clients[cid]['x'] = random.randint(200, 1000)
            clients[cid]['y'] = random.randint(200, 600)
            clients[cid]['hp'] = 100
            clients[cid]['max_hp'] = 100
            clients[cid]['kills'] = 0
            clients[cid]['deaths'] = 0
            clients[cid]['alive'] = True
            clients[cid]['damage_mult'] = 1.0
            clients[cid]['angle'] = 0
        print(f"[server] {name} joined as {char}")

        with lock:
            all_players = {str(k): {
                'name': v['name'], 'char': v['char'],
                'x': v['x'], 'y': v['y'], 'hp': v['hp'], 'max_hp': v['max_hp'],
                'kills': v['kills'], 'deaths': v['deaths']
            } for k, v in clients.items()}
        send_to(cid, {'type': 'welcome', 'id': cid, 'players': all_players})
        broadcast({'type': 'player_joined', 'id': cid,
                   'name': name, 'char': char,
                   'x': clients[cid]['x'], 'y': clients[cid]['y']}, exclude=cid)

    elif mtype == 'state':
        with lock:
            c = clients.get(cid)
            if not c:
                return
            c['x'] = msg.get('x', c['x'])
            c['y'] = msg.get('y', c['y'])
            c['angle'] = msg.get('angle', c['angle'])
        broadcast({'type': 'state', 'id': cid,
                   'x': msg.get('x'), 'y': msg.get('y'),
                   'angle': msg.get('angle')}, exclude=cid)

    elif mtype == 'damage':
        target_id = msg.get('target')
        base_damage = msg.get('damage', 0)
        killed = False
        with lock:
            attacker = clients.get(cid)
            target = clients.get(target_id)
            if not attacker or not target or not target['alive']:
                return
            final_damage = base_damage * attacker['damage_mult']
            target['hp'] -= final_damage
            if target['hp'] <= 0:
                killed = True
                target['alive'] = False
                target['hp'] = 0
                target['deaths'] += 1
                attacker['kills'] += 1
                attacker['damage_mult'] = max(0.3, attacker['damage_mult'] + KILL_BONUS_DAMAGE)
                attacker['max_hp'] = max(50, attacker['max_hp'] + KILL_BONUS_HP)
                target['damage_mult'] = max(0.3, target['damage_mult'] - DEATH_PENALTY_DAMAGE)
                target['max_hp'] = max(50, target['max_hp'] - DEATH_PENALTY_HP)

        if killed:
            broadcast({'type': 'kill', 'killer': cid, 'victim': target_id,
                       'killer_name': clients[cid]['name'],
                       'victim_name': clients[target_id]['name']})
            broadcast({'type': 'stat_update', 'id': cid,
                       'hp': clients[cid]['hp'], 'max_hp': clients[cid]['max_hp'],
                       'kills': clients[cid]['kills'], 'deaths': clients[cid]['deaths']})
            broadcast({'type': 'stat_update', 'id': target_id,
                       'hp': clients[target_id]['hp'], 'max_hp': clients[target_id]['max_hp'],
                       'kills': clients[target_id]['kills'], 'deaths': clients[target_id]['deaths']})
        else:
            broadcast({'type': 'stat_update', 'id': target_id,
                       'hp': clients[target_id]['hp'],
                       'max_hp': clients[target_id]['max_hp'],
                       'kills': clients[target_id]['kills'],
                       'deaths': clients[target_id]['deaths']})

    elif mtype == 'cc':
        target_id = msg.get('target')
        kind = msg.get('kind')
        duration = msg.get('duration', 200)
        from_x = msg.get('from_x', 0)
        from_y = msg.get('from_y', 0)
        with lock:
            attacker = clients.get(cid)
            target = clients.get(target_id)
            if not attacker or not target:
                return
        broadcast({'type': 'cc',
                   'target': target_id,
                   'kind': kind,
                   'duration': duration,
                   'from_x': from_x,
                   'from_y': from_y}, exclude=cid)

    elif mtype == 'respawn':
        with lock:
            c = clients.get(cid)
            if not c:
                return
            c['hp'] = c['max_hp']
            c['alive'] = True
            c['x'] = random.randint(200, 1000)
            c['y'] = random.randint(200, 600)
        broadcast({'type': 'respawn', 'id': cid,
                   'x': c['x'], 'y': c['y'], 'hp': c['hp']})

    elif mtype == 'chat':
        text = msg.get('text', '')[:100]
        with lock:
            name = clients[cid]['name'] if cid in clients else 'Unknown'
        broadcast({'type': 'chat', 'name': name, 'text': text})


def main():
    global next_id
    server = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    server.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)

    try:
        server.bind((HOST, PORT))
    except OSError as e:
        print(f"[server] Cannot bind port {PORT}: {e}")
        print(f"[server] Try: fuser -k {PORT}/tcp")
        sys.exit(1)

    server.listen(10)
    print(f"[server] Started on {HOST}:{PORT}")

    try:
        while True:
            sock, addr = server.accept()
            sock.settimeout(30)
            with lock:
                cid = next_id
                next_id += 1
                clients[cid] = {
                    'socket': sock, 'name': f'Player{cid}', 'char': 'Tinker',
                    'x': 0, 'y': 0, 'hp': 100, 'max_hp': 100,
                    'kills': 0, 'deaths': 0, 'alive': True,
                    'damage_mult': 1.0, 'angle': 0
                }
            print(f"[server] New connection {addr} -> id={cid}")
            t = threading.Thread(target=handle_client, args=(sock, cid), daemon=True)
            t.start()
    except KeyboardInterrupt:
        print("\n[server] Stopping...")
    finally:
        server.close()


if __name__ == '__main__':
    main()
