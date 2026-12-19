from benchmarks.match import play_game, summarize
from core.config import GameConfig
from engine.search import SearchConfig


def test_paired_games_alternate_colours_and_summarize_consistently():
    config, search_config = GameConfig(round_limit=3), SearchConfig(time_budget_s=None, max_nodes=30)
    games = [
        play_game("boreas", "random", 0, config, search_config),
        play_game("random", "boreas", 0, config, search_config),
    ]
    assert games[0]["players"]["WHITE"]["agent"] == "boreas" and games[1]["players"]["BLACK"]["agent"] == "boreas"
    assert games[0]["players"]["WHITE"]["depth_mean"] is not None
    summary = summarize(games, ("boreas", "random"))
    boreas, rand = summary["0:boreas"], summary["1:random"]
    assert boreas["wins"] == rand["losses"] and boreas["losses"] == rand["wins"]
    assert sum(boreas[k] for k in ("wins", "losses", "draws")) == 2
    again = play_game("boreas", "random", 0, config, search_config)
    assert again["plies"] == games[0]["plies"] and again["reason"] == games[0]["reason"]


def test_result_records_serialize_configs_and_never_overwrite(tmp_path, monkeypatch):
    import json

    from benchmarks import records

    monkeypatch.setattr(records, "RESULTS_DIR", tmp_path)
    payload = {"game_config": GameConfig(), "search_config": SearchConfig(), "meta": records.run_metadata()}
    first = records.write_result("unit", payload)
    second = records.write_result("unit", payload)
    assert first != second and first.exists() and second.exists()
    data = json.loads(first.read_text())
    assert data["game_config"]["max_factories_per_player"] == 2
    assert data["game_config"]["weather_transitions"]["CLEAR"]["SNOWFALL"] == 0.25
    assert data["search_config"]["weights"]["win"] == 100_000.0
    assert isinstance(data["meta"]["git_dirty"], bool)
