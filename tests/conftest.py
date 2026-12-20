import pytest


@pytest.fixture
def fast_ai(monkeypatch):
    """Back every difficulty with the one-step greedy agent so API tests run quickly.

    Preset ids, seats, validation and records are the real ones; only the choice of
    move differs. Tests of real Boreas searches through the API do not use this.
    """
    from api import controller
    from engine.agents import GreedyAgent

    def make_agent(preset, seed):
        controller.normalize_preset(preset)
        return GreedyAgent(seed)

    monkeypatch.setattr(controller, "make_agent", make_agent)
