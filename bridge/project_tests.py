"""Run selected standalone unittest modules from memory on macOS."""
import json
import subprocess
from project_handoff import read

RUNNER = r'''
import sys, resource, ctypes, json, unittest
from importlib.util import spec_from_loader
sources=json.load(sys.stdin)
resource.setrlimit(resource.RLIMIT_CPU,(3,3))
resource.setrlimit(resource.RLIMIT_FSIZE,(0,0))
sandbox=ctypes.CDLL('/usr/lib/libsandbox.dylib').sandbox_init
if sandbox(b'(version 1)(deny default)',0,None)!=0:sys.exit(2)
class Modules:
    def find_spec(self, name, path=None, target=None):
        if name in sources:return spec_from_loader(name,self)
    def create_module(self, spec):return None
    def exec_module(self, module):
        name=module.__name__
        exec(compile(sources[name],name+'.py','exec'),module.__dict__)
sys.meta_path.insert(0,Modules())
if sources.keys() & sys.modules.keys():sys.exit(2)
suite=unittest.TestSuite()
for name in sources:
    if name.startswith('test_'):
        suite.addTests(unittest.defaultTestLoader.loadTestsFromModule(__import__(name)))
result=unittest.TestResult()
suite.run(result)
sys.exit(73 if result.testsRun and not result.skipped and result.wasSuccessful() else 1)
'''


def run_tests(work, names):
    sources = {name[:-3]: read(work, name).decode() for name in names}
    try:
        completed = subprocess.run(['/usr/bin/python3', '-IBS', '-c', RUNNER], cwd='/',
                       env={'PATH': '/usr/bin:/bin'}, input=json.dumps(sources).encode(),
                       stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, timeout=6, check=False)
        # A premature exit(0) is not evidence that the suite ran.
        if completed.returncode != 73:
            raise RuntimeError('Selected tests blocked')
    except (OSError, subprocess.SubprocessError):
        raise RuntimeError('Selected tests blocked') from None
