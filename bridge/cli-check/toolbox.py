"""Turn-local MCP projection with exact argument-bound grants."""
import json
import hashlib
import re
from pathlib import Path
import sys

TOOLS = {
    'inspect_first': 'Measure the first frame: dimensions, palette and pixel transparency counts.',
    'check_motion': 'Validate all ordered animation frames: dimensions, palette consistency and anchor drift.',
    'inspect_last': 'Measure only the last frame: dimensions, palette size and pixel transparency counts.',
    'compare_ends': 'Compare first and last frame counts and dimensions. Does not compare pixel positions or prove seamless looping.',
    'propose_pixels': 'Propose edits for human review. Use x,y=#RRGGBB tokens separated by spaces, | between frames.',
}

WORKSPACE_ARGS = {
    'oc_workspace_glob': ({'pattern'}, {'path'}, {'limit'}, set()),
    'oc_workspace_grep': ({'pattern'}, {'path', 'include'}, {'limit'}, set()),
    'oc_workspace_read': ({'path'}, set(), {'limit', 'offset'}, set()),
    'oc_workspace_edit': ({'path', 'oldString', 'newString'}, set(), set(), {'replaceAll'}),
    'oc_workspace_write': ({'path', 'content'}, set(), set(), set()),
    'oc_workspace_patch': ({'patchText'}, set(), set(), set()),
    'oc_workspace_shell': ({'command'}, {'workdir'}, set(), set()),
}
MCP_TOOLS = {'oc_mcp_tools', 'oc_mcp_call'}


def mcp_arguments(name, args):
    def label(value):
        return isinstance(value, str) and 1 <= len(value) <= 256 and value.isprintable()

    if not isinstance(args, dict):
        return False
    keys = args.keys()
    if name == 'oc_mcp_call':
        return (keys == {'server', 'tool', 'input'} and label(args['server']) and label(args['tool'])
                and isinstance(args['input'], dict)
                and len(json.dumps(args['input'], allow_nan=False)) <= 32768)
    if keys == {'server', 'tool'}:
        return label(args['server']) and label(args['tool'])
    return (keys <= {'query', 'offset'} and ('query' not in args or label(args['query']))
            and type(args.get('offset', 1)) is int and 1 <= args.get('offset', 1) <= 1000000)


def catalog(count):
    if type(count) is not int or not 1 <= count <= 8:
        raise ValueError('Frame count')
    return ['inspect_first'] if count == 1 else ['inspect_first', 'check_motion', 'inspect_last', 'compare_ends']


def grant_name(name, args):
    if name.startswith('oc_'):
        if name in ('oc_draft_sprite','oc_draft_image'):
            key = 'pixels' if name == 'oc_draft_sprite' else 'prompt'
            if not isinstance(args,dict) or set(args)!={key} or not isinstance(args[key],str):
                raise ValueError('Invalid draft')
            if key == 'pixels':
                grant_name('propose_pixels', args)
            elif not args[key].strip() or not args[key].isprintable() or len(args[key])>460:
                raise ValueError('Invalid prompt')
        elif name in MCP_TOOLS:
            try:
                valid = mcp_arguments(name, args)
            except (ValueError, RecursionError):
                valid = False
            if not valid:
                raise ValueError('Invalid MCP tool arguments')
        elif name in WORKSPACE_ARGS:
            required, optional, integers, booleans = WORKSPACE_ARGS[name]
            strings = required | optional
            if (not isinstance(args, dict) or not required <= args.keys() <= strings | integers | booleans
                    or any(not isinstance(args[key], str)
                           or len(args[key]) > (32768 if key in {'oldString', 'newString', 'content', 'patchText'} else 4096)
                           or (key not in {'newString', 'content'} and not args[key].strip())
                           for key in args.keys() & strings)
                    or any(type(args[key]) is not int or not 1 <= args[key] <= 1000000
                           for key in args.keys() & integers)
                    or any(type(args[key]) is not bool for key in args.keys() & booleans)):
                raise ValueError('Invalid workspace tool arguments')
        elif name == 'oc_read_listed':
            if (not isinstance(args,dict) or set(args) not in ({'path'},{'path','first','last'})
                    or not isinstance(args['path'],str) or len(args['path'])>161
                    or not re.fullmatch(r'[A-Za-z0-9_-]+(?:/[A-Za-z0-9_-]+)*/[A-Za-z0-9_-][A-Za-z0-9_.-]*',args['path'])
                    or any(type(value) is not int for key,value in args.items() if key!='path')):
                raise ValueError('Invalid listed file arguments')
        elif name == 'oc_propose_edit':
            if (not isinstance(args,dict) or set(args)!={'path','replacement'}
                    or not isinstance(args['path'],str) or len(args['path'])>165
                    or not isinstance(args['replacement'],str)
                    or not 0<len(args['replacement'].encode())<=2000):
                raise ValueError('Invalid project proposal')
        else:
            if not isinstance(args, dict):
                raise ValueError('Invalid arguments')
            if 'jsonField' in args:
                pointer = args['jsonField']
                if (not name.startswith(('oc_browse_', 'oc_opencode_', 'oc_rea_', 'oc_sprite_studio_'))
                        or name in ('oc_sprite_studio_validate_sprite', 'oc_sprite_studio_check_seamless_tile')
                        or not isinstance(pointer, str) or len(pointer) > 399
                        or not re.fullmatch(r'(?:/[a-zA-Z0-9_.-]{1,48}){1,8}(?:/@count)?', pointer)):
                    raise ValueError('Invalid JSON field selector')
            if any(type(value) is not int for key, value in args.items() if key != 'jsonField'):
                raise ValueError('Invalid arguments')
        return 'grant-' + hashlib.sha256(json.dumps([name,args],sort_keys=True).encode()).hexdigest()
    if name != 'propose_pixels':
        if args != {'scope': 'selection'}:
            raise ValueError('Invalid scope')
        return name
    spec = args.get('pixels') if isinstance(args, dict) else None
    if (not isinstance(spec,str) or set(args) != {'pixels'} or not 1 <= len(spec) <= 500
            or not re.fullmatch(r'[0-9a-fA-F,=# |]+', spec)):
        raise ValueError('Invalid proposal')
    return name + '-' + hashlib.sha256(spec.encode()).hexdigest()


def select(call, available):
    raw = call.get('rawInput')
    for name in available:
        if (call.get('title') == 'MCP Tool ' + name and isinstance(raw,dict)
                and raw == dict(Arguments=raw.get('Arguments'), ServerName='picker', ToolName=name)):
            grant_name(name, raw['Arguments'])
            return name
    raise ValueError('Unapproved tool')


def consume(folder, names, params):
    name = params.get('name')
    if name in names and not params.keys() - {'name', 'arguments', '_meta'}:
        consumed = None
        try:
            grant = folder / grant_name(name, params.get('arguments'))
            consumed = folder / (grant.name + '.consumed')
            grant.rename(consumed)
        except (FileNotFoundError, ValueError):
            pass
        else:
            try:
                return dict(content=[dict(type='text', text=consumed.read_text())])
            finally:
                consumed.unlink(missing_ok=True)
    return dict(isError=True, content=[dict(type='text', text='Unavailable')])


def serve(folder, names, definitions=None):
    line_limit = 1024 * 1024 if any(name in WORKSPACE_ARGS or name in MCP_TOOLS for name in names) else 16384
    for line in iter(lambda: sys.stdin.readline(line_limit + 1), ''):
        if not line.endswith('\n') or len(line) > line_limit:
            return
        msg = json.loads(line)
        if 'id' not in msg:
            continue
        response = dict(jsonrpc='2.0', id=msg['id'])
        method = msg['method']
        if method == 'initialize':
            response['result'] = dict(protocolVersion='2025-06-18', capabilities={'tools': {}},
                                      serverInfo=dict(name='picker', version='1'))
        elif method == 'tools/list':
            schema = dict(type='object', properties={'scope': dict(type='string', enum=['selection'])},
                          required=['scope'], additionalProperties=False)
            if names == ['propose_pixels']:
                schema = dict(type='object', properties={'pixels':dict(type='string',maxLength=500)},
                              required=['pixels'], additionalProperties=False)
            response['result'] = dict(tools=definitions or [dict(name=n, description=TOOLS[n], inputSchema=schema) for n in names])
        elif method == 'tools/call':
            response['result'] = consume(folder, names, msg['params'])
        elif method == 'ping':
            response['result'] = {}
        else:
            response['error'] = dict(code=-32601, message='Unavailable')
        print(json.dumps(response), flush=True)


if __name__ == '__main__':
    folder = Path(sys.argv[1])
    if sys.argv[2] == 'native':
        definitions = json.loads((folder/'catalog.json').read_text())
        serve(folder, [d['name'] for d in definitions], definitions)
    else:
        serve(folder, ['propose_pixels'] if sys.argv[2]=='draft' else catalog(int(sys.argv[2])))
