from controllers.base import _traci


class ActuatedController:
    """Select pre-loaded actuated programs and delegate phase timing to SUMO."""

    def __init__(self, program_id: str = "actuated") -> None:
        self.program_id = program_id

    def reset(self, tls_ids: list[str]) -> None:
        light = _traci().trafficlight
        for tls_id in tls_ids:
            if not any(logic.programID == self.program_id
                       for logic in light.getAllProgramLogics(tls_id)):
                raise RuntimeError(
                    f"Traffic light '{tls_id}' has no '{self.program_id}' program. "
                    "Generate it with scenarios.build_actuated_programs and load the "
                    "additional-file through the scenario's additional_files setting "
                    "or SUMO's --additional-files option."
                )
        for tls_id in tls_ids:
            light.setProgram(tls_id, self.program_id)

    def step(self, sim_time: float) -> None:
        pass
