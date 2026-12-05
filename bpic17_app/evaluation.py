"""PM4Py evaluation of the exact log and Petri net produced by discovery."""

from dataclasses import dataclass
from math import isfinite
from multiprocessing import get_context
from multiprocessing.connection import Connection
from time import perf_counter
from typing import Any, Callable

import pandas as pd
import pm4py
from pm4py.objects.petri_net.obj import Marking, PetriNet


@dataclass(frozen=True)
class DiscoveredPetriNet:
    net: PetriNet
    initial: Marking
    final: Marking
    log: pd.DataFrame
    algorithm: str
    lifecycle: str
    top_k_variants: int
    noise_threshold: float | None
    cases: int
    events: int
    activities: int
    pm4py_version: str
    discovery_seconds: float


METRIC_DESCRIPTIONS = {
    "Soundness": "Whether the workflow can complete properly without deadlocks or dead transitions.",
    "Fitness": "How well the model can replay the observed event log.",
    "Precision": "How much the model restricts behavior beyond what was observed.",
    "Generalization": "How broadly the model may accommodate similar behavior beyond the sample.",
    "Simplicity": "How structurally simple the Petri net is by PM4Py's default measure.",
}


@dataclass(frozen=True)
class Metric:
    status: str
    value: float | None = None
    detail: str = ""


@dataclass(frozen=True)
class EvaluationResult:
    model: DiscoveredPetriNet
    metrics: dict[str, Metric]
    seconds: float


SOUNDNESS_TIMEOUT_SECONDS = 60


def _diagnostics(value: Any) -> str:
    if isinstance(value, dict):
        parts = []
        for key, item in value.items():
            name = getattr(key, "value", key)
            if isinstance(item, (str, int, float, bool)) and item:
                parts.append(f"{name}: {item}")
            elif isinstance(item, (list, tuple, set)) and item:
                messages = [message for message in item if isinstance(message, str) and message]
                detail = " / ".join(messages[:4]) if messages else f"{len(item)} item(s)"
                parts.append(f"{name}: {detail}")
        return " · ".join(parts[:8])
    return value if isinstance(value, str) else ""


def _soundness(net: PetriNet, initial: Marking, final: Marking) -> Metric:
    try:
        response = pm4py.check_soundness(net, initial, final)
        sound, diagnostics = response if isinstance(response, tuple) else (response, None)
        if not isinstance(sound, bool):
            raise ValueError("PM4Py did not return a Boolean soundness status.")
        return Metric("Sound" if sound else "Not Sound", detail=_diagnostics(diagnostics))
    except Exception as error:
        return Metric("N/A", detail=f"{type(error).__name__}: {error}")


def _send_soundness(output: Connection, net: PetriNet, initial: Marking, final: Marking) -> None:
    with output:
        output.send(_soundness(net, initial, final))


def bounded_soundness(
    net: PetriNet, initial: Marking, final: Marking, *, timeout: float = SOUNDNESS_TIMEOUT_SECONDS,
) -> Metric:
    """Give PM4Py's coverability search a deadline without stopping a GUI thread."""
    context = get_context("spawn")
    reader, writer = context.Pipe(duplex=False)
    process = context.Process(target=_send_soundness, args=(writer, net, initial, final))
    with reader, writer:
        try:
            process.start()
        except Exception as error:
            return Metric("N/A", detail=f"Could not start PM4Py soundness: {error}")
        writer.close()
        try:
            if reader.poll(timeout):
                return reader.recv()
            return Metric("N/A", detail=f"PM4Py soundness exceeded the {timeout:g} s time limit.")
        except (EOFError, OSError) as error:
            return Metric("N/A", detail=f"PM4Py soundness process exited without a result ({type(error).__name__}).")
        finally:
            process.join(0.5)
            if process.is_alive():
                process.terminate()
                process.join()
            process.close()


def evaluate_petri_net(
    model: DiscoveredPetriNet, *,
    soundness: Callable[[PetriNet, Marking, Marking], Metric] = _soundness,
) -> EvaluationResult:
    """Run each required PM4Py check independently with default arguments."""
    start = perf_counter()
    log = model.log
    petri = (model.net, model.initial, model.final)
    try:
        soundness_result = soundness(*petri)
    except Exception as error:
        soundness_result = Metric("N/A", detail=f"{type(error).__name__}: {error}")
    metrics = {"Soundness": soundness_result}

    calls = {
        "Fitness": lambda: pm4py.fitness_token_based_replay(log, *petri)["log_fitness"],
        "Precision": lambda: pm4py.precision_token_based_replay(log, *petri),
        "Generalization": lambda: pm4py.generalization_tbr(log, *petri),
        "Simplicity": lambda: pm4py.simplicity_petri_net(*petri),
    }
    for name, compute in calls.items():
        try:
            value = float(compute())
            if not isfinite(value):
                raise ValueError("PM4Py did not return a finite score.")
            metrics[name] = Metric("OK", value)
        except Exception as error:
            metrics[name] = Metric("N/A", detail=f"{type(error).__name__}: {error}")
    return EvaluationResult(model, metrics, perf_counter() - start)
