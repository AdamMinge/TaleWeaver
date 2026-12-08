"""The admin site on the in-memory app, for the admin web tests."""

import asyncio
import re
from dataclasses import dataclass
from typing import Any

from api_helpers import PASSWORD, MemoryApp, memory_app
from starlette.testclient import TestClient
from taleweaver_server.domain.llm import LLMClient
from taleweaver_server.domain.models import User, UserRole
from taleweaver_server.domain.ports import ImageGenerator


@dataclass
class Site:
    m: MemoryApp
    admin: User
    client: TestClient

    def login(self, username: str = "root", password: str = PASSWORD) -> Any:
        return self.client.post(
            "/admin/login",
            data={"username": username, "password": password},
            follow_redirects=False,
        )

    def csrf(self, path: str = "/admin") -> str:
        page = self.client.get(path).text
        found = re.search(r'name="csrf" value="([0-9a-f]+)"', page)
        assert found, page[:500]
        return found.group(1)

    def post(self, path: str, **form: str) -> Any:
        return self.client.post(path, data={"csrf": self.csrf(), **form}, follow_redirects=False)


def site(
    *, images: ImageGenerator | None = None, llm: LLMClient | None = None, **settings: Any
) -> Site:
    m = memory_app(images=images, llm=llm, **settings)
    admin = asyncio.run(m.add_user("root", role=UserRole.ADMIN))
    asyncio.run(m.add_user("mira"))
    return Site(m, admin, TestClient(m.app, base_url="http://testserver"))
