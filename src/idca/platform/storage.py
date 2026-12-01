import hashlib
from pathlib import Path

from idca.platform.config import get_settings


def sha256_of(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


class LocalStorage:
    """本地文件存储。接口保持稳定，后续可替换为 MinIO 实现。"""

    def __init__(self, root: Path | None = None) -> None:
        self.root = Path(root or get_settings().storage_root)

    def save(self, tenant_id: str, document_id: str, filename: str, data: bytes) -> Path:
        target_dir = self.root / tenant_id / document_id
        target_dir.mkdir(parents=True, exist_ok=True)
        target = target_dir / Path(filename).name
        target.write_bytes(data)
        return target
