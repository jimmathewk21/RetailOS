import os
from dataclasses import dataclass
from pathlib import Path


@dataclass(frozen=True)
class Settings:
    data_dir: Path
    port: int = 0
    mode: str = "standalone"

    def __post_init__(self):
        if not self.data_dir.is_absolute():
            raise ValueError("RETAILOS_DATA_DIR must be an absolute path")
        if not 0 <= self.port <= 65535:
            raise ValueError("RETAILOS_PORT must be between 0 and 65535")
        if self.mode not in {"standalone", "master", "store"}:
            raise ValueError("RETAILOS_MODE must be standalone, master or store")

    @classmethod
    def from_env(cls):
        default = Path(os.environ.get("LOCALAPPDATA", Path.home() / ".local/share")) / "RetailOS" / "v2"
        mode = os.environ.get("RETAILOS_MODE", "standalone")
        if mode != "standalone" and not os.environ.get("RETAILOS_DATA_DIR"):
            raise ValueError("Master and Store require a dedicated RETAILOS_DATA_DIR")
        return cls(Path(os.environ.get("RETAILOS_DATA_DIR", default)),
                   int(os.environ.get("RETAILOS_PORT", "0")), mode)
