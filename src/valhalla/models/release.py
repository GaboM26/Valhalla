from pydantic import BaseModel, ConfigDict, Field


class Release(BaseModel):
    """What a signature vouches for. The version is included so an old installer can't be passed off as a new one."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    version: str = Field(pattern=r"^[0-9]{1,5}\.[0-9]{1,5}\.[0-9]{1,5}$")
    sha256: str = Field(pattern=r"^[0-9a-f]{64}$")
    size: int = Field(gt=0, le=500_000_000)

    def is_newer_than(self, version: str) -> bool:
        return _numbers(self.version) > _numbers(version)


def _numbers(version: str) -> tuple:
    return tuple(int(part) for part in version.split("."))
