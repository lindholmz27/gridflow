from dataclasses import dataclass


@dataclass
class RunMetrics:
    avg_travel_time_s: float
    avg_waiting_time_s: float
    avg_queue_length: float
    throughput_vehicles: int
    avg_stops_per_vehicle: float
    seed: int


@dataclass
class _VehicleMetrics:
    depart_time: float
    waiting_time: float = 0.0
    stops: int = 0
    previous_speed: float | None = None


@dataclass
class _Accumulator:
    travel_time: float = 0.0
    waiting_time: float = 0.0
    stops: int = 0
    arrivals: int = 0
    queue_sum: float = 0.0
    measurement_steps: int = 0

    def arrive(self, vehicle: _VehicleMetrics, arrival_time: float) -> None:
        self.travel_time += arrival_time - vehicle.depart_time
        self.waiting_time += vehicle.waiting_time
        self.stops += vehicle.stops
        self.arrivals += 1

    def result(self, seed: int) -> RunMetrics:
        return RunMetrics(
            avg_travel_time_s=self.travel_time / self.arrivals if self.arrivals else 0.0,
            avg_waiting_time_s=self.waiting_time / self.arrivals if self.arrivals else 0.0,
            avg_queue_length=(
                self.queue_sum / self.measurement_steps if self.measurement_steps else 0.0
            ),
            throughput_vehicles=self.arrivals,
            avg_stops_per_vehicle=self.stops / self.arrivals if self.arrivals else 0.0,
            seed=seed,
        )
