import os
from dataclasses import dataclass
from pathlib import Path


@dataclass(frozen=True)
class Settings:
    data_dir: Path
    port: int = 0

    def __post_init__(self):
        if not self.data_dir.is_absolute():
            raise ValueError("RETAILOS_DATA_DIR must be an absolute path")
        if not 0 <= self.port <= 65535:
            raise ValueError("RETAILOS_PORT must be between 0 and 65535")

    @classmethod
    def from_env(cls):
        default = Path(os.environ.get("LOCALAPPDATA", Path.home() / ".local/share")) / "RetailOS" / "v2"
        return cls(Path(os.environ.get("RETAILOS_DATA_DIR", default)),
                   int(os.environ.get("RETAILOS_PORT", "0")))
