"""Path inputs shared by the public API."""

import os
from typing import TypeAlias

PathInput: TypeAlias = str | os.PathLike[str]
