"""Check that an installed Studio serves the UI and bakes a real preview."""
import json
from pathlib import Path
import subprocess
import sys
import time
from urllib.error import URLError
from urllib.request import Request, urlopen


def main(executable):
    port = 18766
    base = f'http://127.0.0.1:{port}'
    app = subprocess.Popen([str(Path(executable).absolute()), '--port', str(port)])
    try:
        for _ in range(100):
            if app.poll() is not None:
                raise RuntimeError(f'Studio exited with code {app.returncode}.')
            try:
                with urlopen(base, timeout=1) as response:
                    assert b'Sprite workshop' in response.read()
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
        boundary = 'DemakeItSmokeBoundary'
        parts = []
        for field, content in {'model': 'cube.obj', 'style': 'isometric', 'size': '32', 'directions': '1'}.items():
            parts.append(f'--{boundary}\r\nContent-Disposition: form-data; name="{field}"\r\n\r\n{content}\r\n'.encode())
        parts.append(f'--{boundary}\r\nContent-Disposition: form-data; name="asset"; filename="cube.obj"\r\n\r\n'.encode())
        parts.extend([sample, f'\r\n--{boundary}--\r\n'.encode()])
        request = Request(base + '/api/bake', data=b''.join(parts),
                          headers={'Content-Type': f'multipart/form-data; boundary={boundary}'})
        with urlopen(request, timeout=20) as response:
            result = json.load(response)
        assert result['triangles'] == 12
        assert len(result['frames']) == 1 and result['frames'][0]['png'].startswith('iVBOR')
        print('Installed Studio served its interface and rendered a cube.')
    finally:
        app.terminate()
        app.wait(timeout=10)


if __name__ == '__main__':
    main(sys.argv[1])
