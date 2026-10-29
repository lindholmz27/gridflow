class FixedTimeController:
    """Run the imported SUMO programs without overriding their timing or state."""

    def reset(self, tls_ids: list[str]) -> None:
        pass

    def step(self, sim_time: float) -> None:
        pass
