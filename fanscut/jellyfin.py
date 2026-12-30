"""Jellyfin: the few calls FansCut makes, to keep collections there.

They work with an API key alone on Jellyfin 10.9 to 12 (the X-Emby-Token header, which most
tools still send, is off by default from 12 on).
"""

from __future__ import annotations

import base64
from typing import Any

from marcarr.common.clients.base import BaseClient
from marcarr.common.errors import ClientError

PAGE = 500


class JellyfinClient(BaseClient):
    service = "Jellyfin"

    def __init__(self, base_url: str, api_key: str, timeout: float = 30, *, network: Any = None,
                 **kw: Any):
        super().__init__(base_url, timeout, {
            "Authorization": f'MediaBrowser Token="{api_key}"', "Accept": "application/json"},
            network=network, **kw)

    def info(self) -> dict[str, Any]:
        """{ServerName, Version, Id}; needs the key, so it tests it too."""
        found: dict[str, Any] = self._get("/System/Info")
        return found

    def items(self, **params: Any) -> list[dict[str, Any]]:
        out: list[dict[str, Any]] = []
        while True:
            page = self._get("/Items", {"recursive": "true", **params,
                                        "startIndex": len(out), "limit": PAGE})
            found = page.get("Items") or []
            out += found
            if not found or len(out) >= int(page.get("TotalRecordCount") or 0):
                return out

    def movies(self) -> list[dict[str, Any]]:
        """Every film, with its ids and file. Home videos count: a virtual movie is one."""
        return self.items(includeItemTypes="Movie,Video", fields="ProviderIds,Path",
                          collapseBoxSetItems="false")

    def box_sets(self) -> list[dict[str, Any]]:
        return self.items(includeItemTypes="BoxSet")

    def box_items(self, box: str) -> list[str]:
        return [str(i["Id"]) for i in self.items(parentId=box)]

    def create_box(self, name: str, items: list[str]) -> str:
        made = self.request("POST", "/Collections", params={
            "name": name, "ids": ",".join(items), "isLocked": "false"})
        if not made.get("Id"):
            raise ClientError("Jellyfin did not say which collection it made")
        return str(made["Id"])

    def change_box(self, method: str, box: str, items: list[str]) -> None:
        """POST adds films to a box set, DELETE takes them out."""
        self.request(method, f"/Collections/{box}/Items", params={"ids": ",".join(items)},
                     expect="none")

    def rename(self, item: str, name: str) -> None:
        # Jellyfin replaces the whole item, and only shows a whole one to a user
        users = self._get("/Users")
        admin = next((u["Id"] for u in users if (u.get("Policy") or {}).get("IsAdministrator")),
                     None)
        if admin is None:
            raise ClientError("Jellyfin has no administrator to rename with")
        whole = self._get(f"/Items/{item}", {"userId": admin})
        locked = sorted({*(whole.get("LockedFields") or []), "Name"})
        self.request("POST", f"/Items/{item}", expect="none", json={
            **whole, "Name": name, "SortName": name, "ForcedSortName": name,
            "LockedFields": locked, "Tags": whole.get("Tags") or [],
            "ProviderIds": whole.get("ProviderIds") or {}})

    def set_poster(self, item: str, jpeg: bytes) -> None:
        self.request("POST", f"/Items/{item}/Images/Primary", data=base64.b64encode(jpeg),
                     headers={"Content-Type": "image/jpeg"}, expect="none")

    def delete_box(self, box: str) -> None:
        self.request("DELETE", f"/Items/{box}", expect="none")
