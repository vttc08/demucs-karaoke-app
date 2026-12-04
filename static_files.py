"""Static file serving that always revalidates.

App scripts and templates change together on every update, but their URLs do
not carry a version. Without ``Cache-Control`` browsers may heuristically reuse
a stale script for days (e.g. an old ``settings.js`` against a new
``settings.html`` throws before filling the form). ``no-cache`` keeps the
cached copy but forces a conditional request, which is a cheap 304 when the
ETag still matches.
"""
from __future__ import annotations

from fastapi.staticfiles import StaticFiles
from starlette.types import Scope


class RevalidatingStaticFiles(StaticFiles):
    async def get_response(self, path: str, scope: Scope):
        response = await super().get_response(path, scope)
        response.headers.setdefault("Cache-Control", "no-cache")
        return response
