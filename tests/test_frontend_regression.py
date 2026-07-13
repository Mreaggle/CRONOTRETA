from pathlib import Path


APP_JS = Path(__file__).parents[1] / "app" / "static" / "app.js"


def _function_source(source: str, name: str) -> str:
    start = source.index(f"function {name}(")
    opening = source.index("{", start)
    depth = 0
    for index in range(opening, len(source)):
        if source[index] == "{":
            depth += 1
        elif source[index] == "}":
            depth -= 1
            if depth == 0:
                return source[start : index + 1]
    raise AssertionError(f"Função JavaScript incompleta: {name}")


def test_preparation_events_patch_existing_dom_instead_of_replacing_it() -> None:
    source = APP_JS.read_text(encoding="utf-8")
    queue_render = _function_source(source, "queueRender")
    incremental_update = _function_source(source, "updatePreparationView")

    assert '[data-preparation-root]' in queue_render
    assert "preparationUpdateQueued" in queue_render
    assert "updatePreparationView()" in queue_render
    assert "app.replaceChildren" not in queue_render
    assert "app.replaceChildren" not in incremental_update
    assert source.count("app.replaceChildren(") == 1


def test_preparation_metrics_have_stable_incremental_targets() -> None:
    source = APP_JS.read_text(encoding="utf-8")
    render_preparation = _function_source(source, "renderPreparation")
    render_metric = _function_source(source, "metric")
    incremental_update = _function_source(source, "updatePreparationView")

    for target in (
        "preparationRoot",
        "prepStage",
        "prepProgress",
        "prepFill",
        "prepSummary",
        "prepMetric",
    ):
        assert target in render_preparation + render_metric

    for selector in (
        "data-prep-stage",
        "data-prep-progress",
        "data-prep-fill",
        "data-prep-summary",
        "data-prep-metric",
    ):
        assert selector in incremental_update


def test_read_only_replay_scrolls_to_current_turn_instead_of_bottom() -> None:
    source = APP_JS.read_text(encoding="utf-8")
    render = _function_source(source, "render")
    focus_scroll = _function_source(source, "scrollDialogueToTurn")
    turnstarted_handler = source[
        source.index('player.addEventListener("turnstarted"') :
        source.index('player.addEventListener("turnfinished"')
    ]

    assert "playbackFocusTurnId" in render
    assert "scrollDialogueToTurn(state.playbackFocusTurnId)" in render
    assert "scrollDialogueToBottom()" in render
    assert 'block: "center"' in focus_scroll
    assert "scrollIntoView" in focus_scroll
    assert "playbackFocusTurnId: id" in turnstarted_handler


def test_config_exposes_more_playback_speed_choices_before_generation() -> None:
    source = APP_JS.read_text(encoding="utf-8")
    render_config = _function_source(source, "renderConfig")

    assert "rateOptions" in render_config
    assert '[0.7, "0,7× · lento"]' in render_config
    assert '[0.9, "0,9×"]' in render_config
    assert '[1.25, "1,25×"]' in render_config
    assert '[1.5, "1,5× · rápido"]' in render_config
