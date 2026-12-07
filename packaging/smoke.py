"""Check that an installed Studio serves the UI and bakes a real preview."""
import json
from pathlib import Path
import socket
import subprocess
import sys
import time
from urllib.error import URLError
from urllib.request import Request, urlopen


def post_assets(base, endpoint, fields, assets):
    boundary = 'DemakeItSmokeBoundary'
    parts = []
    for field, content in fields.items():
        parts.append(f'--{boundary}\r\nContent-Disposition: form-data; name="{field}"\r\n\r\n{content}\r\n'.encode())
    for name, content in assets.items():
        parts.append(f'--{boundary}\r\nContent-Disposition: form-data; name="asset"; filename="{name}"\r\n\r\n'.encode())
        parts.extend([content, b'\r\n'])
    parts.append(f'--{boundary}--\r\n'.encode())
    request = Request(f'{base}/api/{endpoint}', data=b''.join(parts),
                      headers={'Content-Type': f'multipart/form-data; boundary={boundary}'})
    with urlopen(request, timeout=30) as response:
        return json.load(response)


def main(executable):
    with socket.socket() as listener:
        listener.bind(('127.0.0.1', 0))
        port = listener.getsockname()[1]
    base = f'http://127.0.0.1:{port}'
    app = subprocess.Popen([str(Path(executable).absolute()), '--port', str(port)])
    try:
        for _ in range(100):
            if app.poll() is not None:
                raise RuntimeError(f'Studio exited with code {app.returncode}.')
            try:
                with urlopen(base, timeout=1) as response:
                    html = response.read()
                    for marker in (b'Sprite workshop', b'id="library-duplicate"', b'id="scene-remove-copy"'):
                        assert marker in html
                break
            except URLError:
                time.sleep(.1)
        else:
            raise RuntimeError('Studio did not start.')
        for resource in ('studio.js', 'studio-tools.js', 'studio.css',
                         'library-archive.js', 'library-index.js', 'library.js', 'gog.js', 'assembly.js'):
            with urlopen(f'{base}/{resource}', timeout=5) as response:
                assert len(response.read()) > 100
        with urlopen(base + '/sample.obj', timeout=5) as response:
            sample = response.read()
        fields = {'model': 'cube.obj', 'style': 'isometric', 'size': '32', 'directions': '1'}
        result = post_assets(base, 'bake', fields, {'cube.obj': sample})
        assert result['triangles'] == 12
        assert len(result['frames']) == 1 and result['frames'][0]['png'].startswith('iVBOR')
        assets = {'cube.obj': sample, 'cube-1.obj': sample}
        composition = [{'path': name, 'offset': [index * 2, 0, 0]} for index, name in enumerate(assets)]
        fields.update(model='sprite-scene.glb', options=json.dumps({'composition': composition}))
        preview = post_assets(base, 'inspect', fields, assets)
        assert [part['path'] for part in preview['preview_parts']] == list(assets)
        for original, copy in zip(preview['preview_parts'][0]['triangles'], preview['preview_parts'][1]['triangles']):
            assert all(all(abs(b - a - shift) < 1e-6 for a, b, shift in zip(p, q, (2, 0, 0)))
                       for p, q in zip(original, copy))
        result = post_assets(base, 'bake', fields, assets)
        assert result['triangles'] == 24 and result['composition'] == composition
        assert len(result['frames']) == 1 and result['frames'][0]['png'].startswith('iVBOR')
        print('Installed Studio served its interface, previewed model offsets, and baked both scene models.')
    finally:
        app.terminate()
        app.wait(timeout=10)


if __name__ == '__main__':
    main(sys.argv[1])
