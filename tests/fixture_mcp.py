"""Synthetic tools for native_smoke.py only."""
import json
from pathlib import Path
import sys

server = sys.argv[1]
names = ['get_pixel', 'get_region', 'validate_sprite', 'check_seamless_tile'] if server == 'sprite-studio' else ['status', 'tabs', 'snapshot'] + [f'item{i}' for i in range(65)]
tools = []
if server == 'sprite-studio':
    names.extend(('get_palette_usage', 'sprite_apply_pixel_edits'))
if server == 'imagegen':
    names = ['generate_image']
if server == 'gateway':
    names = ['echo_nested', 'app_only']
for name in names:
    props = {}
    if name == 'snapshot':
        props = {'tab': {'type': 'integer'}, 'frames': {'type': 'boolean'},
                 'maxItems': {'type': 'integer'}, 'mode': {'type': 'string'}}
    if name == 'echo_nested':
        props = {'payload': {'type': 'object', 'properties': {'message': {'type': 'string'}}}}
    if name in ('get_pixel', 'get_region'):
        fields = ('x', 'y', 'frame', 'layer')
        if name == 'get_region':
            fields += ('width', 'height')
        props = {k: {'type': 'integer'} for k in fields}
    if name == 'get_palette_usage':
        props = {key: {'type': 'integer'} for key in ('top', 'frame', 'layer')}
    if name in ('validate_sprite', 'check_seamless_tile'):
        fields = ('frame','all_layers','check_holes','check_orphans') if name == 'validate_sprite' else ('tile_width','tile_height','frame','fix_seams','dry_run')
        props = {k: {'type':'integer' if k in ('frame','tile_width','tile_height') else 'boolean'} for k in fields}
    tools.append(dict(name=name, description='fixture', inputSchema=dict(type='object', properties=props)))
    if name == 'app_only':
        tools[-1]['_meta'] = {'ui': {'visibility': ['app'], 'resourceUri': 'ui://fixture/hidden'}}

for line in sys.stdin:
    request = json.loads(line)
    if 'id' not in request:
        continue
    result = {}
    if request['method'] == 'initialize':
        result = dict(protocolVersion='2025-06-18', capabilities={'tools': {}}, serverInfo=dict(name=server, version='1'))
    elif request['method'] == 'tools/list':
        result = dict(tools=tools)
    elif request['method'] == 'tools/call':
        params = request['params']
        with (Path.home() / 'calls').open('a') as log:
            print(json.dumps([params['name'], params.get('arguments', {})]), file=log)
        text = 'region-ok' if params['name'] == 'get_region' else 'fixture-ok'
        if params['name'] == 'echo_nested':
            text = 'gateway-result:' + params['arguments']['payload']['message']
        if params['name'] == 'snapshot':
            text = '- heading "Synthetic browser outline"'
        if params['name'] == 'get_palette_usage':
            text = json.dumps({'colors': [{'hex': '#4189ab', 'count': 4}]})
        if params['name'] == 'validate_sprite':
            text = json.dumps({'holes':['private-coordinate']*17})
            if params['arguments']['frame'] == 1:
                text = ("## 🛡️ Sprite QA Report [frame:1, layer:0]\n"
                        "- **Enclosed Holes**: ⚠️ Found 1 hole(s):\n  - Hole #1: 1 px at center (2, 2), bbox: 1×1\n"
                        "- **Stray/Orphan Pixels**: ✅ None detected\n")
        if params['name'] == 'check_seamless_tile':
            text = 'seam-fixture'
            if params['arguments']['tile_width'] == 8:
                text = "✅ All 1 tile(s) (8×8) are 100% SEAMLESS!"
            if params['arguments']['tile_width'] == 4:
                text = ("⚠️ Seamless tile errors detected across 1 tile(s): 1 horizontal mismatches, 0 vertical mismatches.\n"
                        "💡 Pass fix_seams: true to auto-correct.")
        if params.get('arguments', {}).get('width') == 16:
            text = json.dumps({'items':[{'color':'blue'}], 'excluded':'large' * 120})
        if params.get('arguments', {}).get('width') == 15:
            prefix = 'region-fixture '
            text = prefix.ljust(1899, 'a') + '🟢excluded-tail'
        result = dict(content=[dict(type='text', text=text)])
    print(json.dumps(dict(jsonrpc='2.0', id=request['id'], result=result)), flush=True)
