"""User-owned provider settings. No secrets or user endpoints in public projections."""
from __future__ import annotations

import base64
import json
import os
from pathlib import Path
import re
import tempfile
from urllib.parse import urlsplit

from .. import llm_router
from .session import SessionError, checked_path

# Editable examples from the shipped model templates. Never probe providers on setup.
SAMPLES = {
    'deepseek': 'deepseek-flash', 'minimax': 'MiniMax-Text-01', 'qwen': 'qwen-plus',
    'glm': 'glm-4-flash', 'kimi': 'moonshot-v1-32k', 'doubao': 'doubao-pro-32k',
    'gemini': 'gemini-2.5-flash', 'openai': 'gpt-5.4-mini', 'claude': 'claude-sonnet-4-6',
    'xai': 'grok-3-mini',
}


def presets():
    return [dict(vendor=k, model=SAMPLES.get(k, ''), base_url=v)
            for k, v in llm_router.VENDOR_DEFAULT_BASE_URLS.items()] + [dict(vendor='custom', model='', base_url='')]


def validate(fields):
    invalid = SessionError('INVALID_MODEL', '请核对厂商、模型名、接口地址和密钥，地址不能包含账号、查询参数或片段。')
    if not isinstance(fields, dict) or set(fields) != {'vendor', 'model', 'base_url', 'api_key'}:
        raise invalid
    if not all(isinstance(x, str) and x.strip() and len(x) <= 4096 for x in fields.values()):
        raise invalid
    vendor, model, url, key = (fields[k].strip() for k in ('vendor', 'model', 'base_url', 'api_key'))
    vendor = vendor.lower()
    try:
        llm_router.model_endpoint(url)
        parts = urlsplit(url)
    except ValueError:
        raise invalid from None
    if (vendor not in (*llm_router.VENDOR_DEFAULT_BASE_URLS, 'custom')
            or not re.fullmatch(r'[\w.+:/-]{1,128}', model) or '://' in model
            or not llm_router.usable_api_key(key) or not re.fullmatch(r'[!-~]+', key)
            or key in model or key in vendor or re.match(r'(?i)(sk-|bearer\b)', model)
            or re.search(r'[\\\x00-\x20\x7f?#]', url)
            or (parts.scheme == 'http' and parts.hostname not in ('127.0.0.1', 'localhost', '::1'))):
        raise invalid
    return llm_router.LlmConfig(url.rstrip('/'), key, model, vendor)


def _protect(data, *, decrypt=False):
    """Bind the Windows file to the current Windows account without third-party packages."""
    import ctypes as ct
    from ctypes import wintypes as wt

    class Blob(ct.Structure):
        _fields_ = [('size', wt.DWORD), ('ptr', ct.c_void_p)]

    buf = ct.create_string_buffer(data)
    source, output = Blob(len(data), ct.addressof(buf)), Blob()
    api = ct.windll.crypt32
    transform = api.CryptUnprotectData if decrypt else api.CryptProtectData
    if not transform(ct.byref(source), None, None, None, None, 1, ct.byref(output)):
        raise OSError('无法使用本机账户保护配置。')
    try:
        return ct.string_at(output.ptr, output.size)
    finally:
        ct.windll.kernel32.LocalFree(ct.c_void_p(output.ptr))


class PrivateStore:
    """Only the launcher supplies the directory. Never accept a path over HTTP."""
    def __init__(self, directory, project=None):
        self.directory = Path(directory) if directory else None
        self.project = Path(project).resolve() if project else None
        self.original = None

    def _path(self):
        directory = self.directory
        if not directory or not directory.is_absolute() or '..' in directory.parts:
            raise ValueError
        path = checked_path(directory/'user_models.json')
        if self.project and path.resolve().is_relative_to(self.project):
            raise ValueError
        for parent in path.parents:
            if (parent.name.lower() == '.git' or (parent/'.git').exists()
                    or (parent.is_dir() and next(parent.glob('*.eprj3'), None))):
                raise ValueError
        if path.exists() and (not path.is_file() or path.stat().st_nlink != 1):
            raise ValueError
        return path

    def load(self):
        if self.directory is None:
            return []
        try:
            path = self._path()
            if not path.exists():
                return []
            raw = path.read_bytes()
            obj = json.loads(raw)
            if os.name == 'nt':
                obj = json.loads(_protect(base64.b64decode(obj['dpapi'], validate=True), decrypt=True))
            if not isinstance(obj['models'], list):
                raise ValueError
            configs = [validate(item) for item in obj['models']]
            self.original = raw
            return configs
        except (OSError, ValueError, TypeError, KeyError):
            # Never replace a malformed, inaccessible or foreign user's store.
            self.directory = None
            return []

    def save(self, configs):
        try:
            path = self._path()
            path.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
            payload = json.dumps({'models': [dict(vendor=c.vendor_label, model=c.model, base_url=c.base_url,
                                                  api_key=c.api_key) for c in configs]}).encode()
            if os.name == 'nt':
                payload = json.dumps({'dpapi': base64.b64encode(_protect(payload)).decode('ascii')}).encode()
            # Another panel may have saved since this process started. Do not lose its changes.
            lock = path.with_suffix('.lock')
            with lock.open('xb'):
                pass
            try:
                if (path.read_bytes() if path.exists() else None) != self.original:
                    raise ValueError
                tmp = tempfile.NamedTemporaryFile(dir=path.parent, delete=False)
                try:
                    with tmp:
                        tmp.write(payload)
                        tmp.flush()
                        os.fsync(tmp.fileno())
                    os.replace(tmp.name, path)
                    self.original = payload
                finally:
                    Path(tmp.name).unlink(missing_ok=True)
            finally:
                lock.unlink(missing_ok=True)
        except (OSError, ValueError, TypeError):
            raise SessionError('PRIVATE_STORE', '本机私有配置不可写或已变化，请重新启动工作台，或选择仅本次有效。') from None
