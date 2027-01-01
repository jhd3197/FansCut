"""Repository identity, limits and errors shared by Community file readers."""

from dataclasses import dataclass

from marcarr.common.errors import AppError

MAX_RECIPE = 2_000_000


class CommunityError(AppError):
    pass


@dataclass
class Repo:
    owner: str
    name: str

    @property
    def slug(self) -> str:
        return f"{self.owner}/{self.name}"

    @property
    def url(self) -> str:
        return f"https://github.com/{self.slug}"
