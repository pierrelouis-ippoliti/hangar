"""
Provenance: which code produced a run, and on what hardware.

A run record keeps the git commit and whether the checkout had changes, so
a result can be traced to the exact code behind it. A release run refuses a
checkout with changes, since its commit wouldn't describe the code that ran.
It also keeps the hardware the embedding model ran on.
"""

from pydantic import BaseModel, ConfigDict, Field

from hangar.core.config import CommitHash


class CodeVersion(BaseModel):
    """
    The git commit of a checkout, and whether the checkout had changes.

    Attributes:
        commit: The commit checked out, as 40 hex characters.
        dirty: Whether files were changed or untracked, so that the code
            that ran differs from the commit.
    """

    model_config = ConfigDict(frozen=True, extra="forbid")

    commit: CommitHash
    dirty: bool


class Hardware(BaseModel):
    """
    Where a model ran, as the model reported it while running.

    Attributes:
        device: The torch device, such as ``cpu`` or ``cuda:0``.
        gpu: The GPU's name, such as ``NVIDIA T600 Laptop GPU``, when the
            device is a CUDA GPU; otherwise None.
    """

    model_config = ConfigDict(frozen=True, extra="forbid")

    device: str = Field(min_length=1)
    gpu: str | None
