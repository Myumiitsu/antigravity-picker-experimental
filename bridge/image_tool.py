"""One explicitly approved prompt, one subscription image, no project inputs."""
import hashlib
import json
import os
from pathlib import Path
import pwd
import secrets
import selectors
import time
import struct
import subprocess
import tempfile
from project_handoff import check, directory_base, read_bytes


def generate(prompt, target):
    home = Path(pwd.getpwuid(os.getuid()).pw_dir)
    server = home/'.npm/_npx/8327fd19fb840f2d/node_modules/codex-imagegen-mcp'
    check(json.loads((server/'package.json').read_text())['version'] == '0.2.3')
    args = dict(prompt=prompt, output_path=str(target), output_format='png', n=1,
                overwrite=False, include_preview=False, aspect_ratio='1:1')
    calls = [dict(id=1, method='initialize', params=dict(protocolVersion='2025-06-18',
             capabilities={}, clientInfo=dict(name='picker', version='1'))),
             dict(method='notifications/initialized'),
             dict(id=2, method='tools/call', params=dict(name='generate_image', arguments=args))]
    data = ''.join(json.dumps(dict(jsonrpc='2.0', **c))+'\n' for c in calls)
    proc = subprocess.Popen(['/usr/local/bin/node', server/'dist/src/cli.js'], cwd=target.parent,
                            env=dict(HOME=str(home), PATH='/usr/local/bin:/usr/bin:/bin'),
                            stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL)
    try:
        proc.stdin.write(data.encode())
        proc.stdin.flush()
        end = time.monotonic() + 580
        pending = b''
        with selectors.DefaultSelector() as selector:
            selector.register(proc.stdout, selectors.EVENT_READ)
            while True:
                check(selector.select(max(0, end - time.monotonic())))
                block = os.read(proc.stdout.fileno(), 65536)
                check(block and len(pending) + len(block) <= 1048576)
                pending += block
                while b'\n' in pending:
                    line, pending = pending.split(b'\n', 1)
                    reply = json.loads(line)
                    if reply.get('id') == 2:
                        check(not reply['result'].get('isError'))
                        return
    finally:
        proc.stdin.close()
        proc.stdout.close()
        if proc.poll() is None:
            proc.terminate()
            try:
                proc.wait(3)
            except subprocess.TimeoutExpired:
                proc.kill()
                proc.wait()


def request(root, prompt, approve, run=generate):
    check(root.is_absolute() and root.resolve() == root and root.is_dir())
    identity = directory_base(root)
    check(0 < len(prompt) <= 460 and prompt.isprintable())
    name = 'image-' + secrets.token_hex(8) + '.png'
    if not approve('image', f'ChatGPT image MCP · one square PNG · uses image quota · {root/name}\n'
                   'Prompt only, no project files or history:\n' + json.dumps(prompt, ensure_ascii=False)):
        return 'Image generation declined.'
    check(identity == directory_base(root))
    with tempfile.TemporaryDirectory() as tmp:
        run(prompt, Path(tmp)/'generated.png')
        data = read_bytes(Path(tmp), 'generated.png', 32*1024*1024)
    check(data.startswith(b'\x89PNG\r\n\x1a\n\0\0\0\rIHDR') and data.endswith(b'IEND\xaeB`\x82'))
    width, height = struct.unpack_from('>II', data, 16)
    check(0 < width <= 8192 and 0 < height <= 8192)
    fd = os.open(root, os.O_DIRECTORY | os.O_NOFOLLOW)
    try:
        st = os.fstat(fd)
        check(identity == f'directory:{st.st_dev}:{st.st_ino}')
        out = os.open(name, os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW, 0o600, dir_fd=fd)
        with os.fdopen(out, 'wb') as file:
            file.write(data)
    finally:
        os.close(fd)
    return f'{name} · {width}×{height} · SHA-256 {hashlib.sha256(data).hexdigest()}'
