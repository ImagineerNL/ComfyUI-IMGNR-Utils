"""Small stand-ins for the parts of ComfyUI that the nodes import, so that the tests run without ComfyUI."""
import atexit
import importlib
import os
import shutil
import sys
import tempfile
import types

sys.dont_write_bytecode = True
PACK_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
PACKAGE = "imgnr_pack_under_test"


class Routes:
    """Keeps the route functions, so that tests can call them."""
    def __init__(self):
        self.handlers = {}

    def _add(self, path):
        def decorator(func):
            self.handlers[path] = func
            return func
        return decorator

    get = post = _add


class Request:
    def __init__(self, data):
        self.data = data

    async def json(self):
        return self.data


def _module(name, **attributes):
    module = types.ModuleType(name)
    module.__dict__.update(attributes)
    sys.modules[name] = module
    return module


def load(module_name, files=None):
    """
    Imports a fresh copy of one of our modules, with an empty user folder.
    files: {filename: text} to put in the DIY-nodes folder first.
    """
    user_dir = tempfile.mkdtemp(prefix="imgnr_test_")
    atexit.register(shutil.rmtree, user_dir, ignore_errors=True)
    diy_dir = os.path.join(user_dir, "IMGNR_Utils", "DIY-nodes")
    os.makedirs(diy_dir)
    for name, text in (files or {}).items():
        with open(os.path.join(diy_dir, name), "w", encoding="utf-8") as f:
            f.write(text)

    routes = Routes()
    _module("folder_paths", get_user_directory=lambda: user_dir,
            get_output_directory=lambda: os.path.join(user_dir, "output"), base_path=user_dir)
    _module("server", PromptServer=types.SimpleNamespace(instance=types.SimpleNamespace(
        routes=routes, add_on_prompt_handler=lambda handler: None)))
    _module("aiohttp", web=types.SimpleNamespace(
        json_response=lambda data, **kw: data, Response=lambda **kw: kw))
    _module("nodes", NODE_CLASS_MAPPINGS={}, NODE_DISPLAY_NAME_MAPPINGS={})

    for name in [n for n in sys.modules if n.split(".")[0] == PACKAGE]:
        del sys.modules[name]
    _module(PACKAGE, __path__=[PACK_DIR])
    module = importlib.import_module(f"{PACKAGE}.{module_name}")
    module.test_routes = routes.handlers
    return module
