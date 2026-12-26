"""GNINA (CNN-scored) docking engine backend wrapping SminaEngine."""

from __future__ import annotations

import threading

from carbondock.core.config import VinaConfig
from carbondock.core.paths import ToolRegistry
from carbondock.core.runner import OutputCallback
from carbondock.engines.smina_engine import SminaEngine


class GninaEngine(SminaEngine):
    """Execute GNINA docking/rescoring jobs with CNN scoring options."""

    def __init__(
        self,
        cnn_scoring: str = "rescore",
        config: VinaConfig | None = None,
        tools: ToolRegistry | None = None,
        cancel_event: threading.Event | None = None,
        on_output: OutputCallback | None = None,
        *,
        cnn_model: str = "default",
        no_gpu: bool = False,
    ) -> None:
        super().__init__(
            use_gnina=True,
            cnn_scoring=cnn_scoring,
            config=config,
            tools=tools,
            cancel_event=cancel_event,
            on_output=on_output,
            cnn_model=cnn_model,
            no_gpu=no_gpu,
        )
